"""HTTP API routers (mounted under /api by ranker.main)."""

from fastapi import APIRouter

from ranker.api import (
    admin,
    auth,
    chat,
    conversations,
    health,
    interactions,
    jobs,
    memory,
    meta,
    profile,
    recommendations,
    search,
    session,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(session.router)
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(search.router)
api_router.include_router(jobs.router)  # after search: /jobs/search is not a job ID
api_router.include_router(meta.router)
api_router.include_router(profile.router)
api_router.include_router(interactions.router)
api_router.include_router(recommendations.router)
api_router.include_router(conversations.router)
api_router.include_router(memory.router)
api_router.include_router(chat.router)
