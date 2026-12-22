"""Session-owned resume and approved profile endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ranker.api.auth import require_user
from ranker.api.errors import error_envelope
from ranker.llm.errors import LLMError, LLMOutputInvalid
from ranker.search.models import ErrorResponse
from ranker.services import profiles
from ranker.services.profile_models import ProfileUpdate, ProfileView, ResumeDraft
from ranker.services.resume_files import ResumeError, extract_multipart

router = APIRouter(
    prefix="/profile",
    tags=["profile"],
    responses={
        401: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
Owner = Annotated[UUID, Depends(require_user)]
_PRIVATE = {"Cache-Control": "no-store"}
_MESSAGES = {
    "invalid": "Choose a valid PDF, DOCX or UTF-8 TXT file.",
    "too_large": "Choose a file no larger than 5 MB with less embedded content.",
    "too_many_pages": "Choose a resume with at most 10 pages and 40,000 characters.",
    "encrypted": "Remove password protection and try again.",
    "scanned": "Choose a resume with selectable text.",
    "timeout": "Reading the file took too long. Try again with a simpler file.",
}
_UPLOAD = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


def _superseded() -> JSONResponse:
    return error_envelope(
        422,
        "resume_superseded",
        "This upload was replaced or deleted. Choose a file to start again.",
        headers=_PRIVATE,
    )


@router.post(
    "/resume",
    response_model=ResumeDraft,
    openapi_extra=_UPLOAD,
    responses={413: {"model": ErrorResponse}},
)
async def upload_resume(
    request: Request, response: Response, user: Owner
) -> ResumeDraft | JSONResponse:
    state = request.app.state
    response.headers.update(_PRIVATE)
    generation = await profiles.begin_resume(state.engine, user)
    if generation is None:
        return _superseded()
    try:
        resume = await extract_multipart(request.headers.get("content-type", ""), request.stream())
        draft = await profiles.parse_resume(state.engine, state.gateway, user, resume, generation)
    except ResumeError as exc:
        return error_envelope(
            413 if exc.code == "too_large" else 422, exc.code, _MESSAGES[exc.code], headers=_PRIVATE
        )
    except LLMOutputInvalid:
        return error_envelope(
            422,
            "profile_invalid",
            "Could not extract a profile. Try another resume or enter your details manually.",
            headers=_PRIVATE,
        )
    except LLMError, LookupError:
        return error_envelope(
            503,
            "provider_unavailable",
            "Resume analysis is unavailable. Try again later or enter your details manually.",
            headers=_PRIVATE,
        )
    if draft is None or not await profiles.save_resume(state.engine, user, resume, generation):
        return _superseded()
    return draft


@router.delete("/resume", status_code=204)
async def delete_resume(request: Request, response: Response, user: Owner) -> None:
    response.headers.update(_PRIVATE)
    await profiles.delete_resume(request.app.state.engine, user)


@router.get("")
async def get_profile(request: Request, response: Response, user: Owner) -> ProfileView:
    response.headers.update(_PRIVATE)
    return await profiles.get_profile(request.app.state.engine, user)


@router.put("", response_model=ProfileView)
async def update_profile(
    request: Request, response: Response, user: Owner, patch: ProfileUpdate
) -> ProfileView | JSONResponse:
    state = request.app.state
    response.headers.update(_PRIVATE)
    try:
        return await profiles.update_profile(
            state.engine, user, patch, state.embedder, state.settings.embed_model
        )
    except ValidationError:
        return error_envelope(
            422,
            "profile_invalid",
            "Check the profile fields and select a seniority level.",
            headers=_PRIVATE,
        )
    except profiles.EmbeddingUnavailable:
        return error_envelope(
            503,
            "embedding_unavailable",
            "Could not save your profile. Try again later.",
            headers=_PRIVATE,
        )
