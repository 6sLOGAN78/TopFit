"""Import the reviewed company mapping. Report job-weighted coverage without disclosing names."""

import asyncio
import json
from collections.abc import Mapping
from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator
from sqlalchemy import text

from ranker.config_loader import load_config
from ranker.db import create_engine_from_settings
from ranker.ingest.normalize.company import is_placeholder_company, normalize_company_name
from ranker.ingest.normalize.dealbreakers import CompanyStage
from ranker.settings import get_settings


class CompanyTag(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    industry: str | None = Field(min_length=1, max_length=80)
    stage: CompanyStage
    source: HttpUrl
    reviewed_on: date

    @model_validator(mode="after")
    def check_source(self) -> Self:
        if self.source.scheme != "https" or self.reviewed_on > date.today():
            raise ValueError("HTTPS evidence and a completed review are required")
        if self.industry in (None, "unknown") and self.stage == "unknown":
            raise ValueError("empty company tag")
        return self


class CompanyTags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    companies: dict[str, CompanyTag] = Field(max_length=300)

    @model_validator(mode="after")
    def check_keys(self) -> Self:
        for key in self.companies:
            if not key or normalize_company_name(key) != key or is_placeholder_company(key):
                raise ValueError("use canonical, non-placeholder company keys")
        return self


def company_tags() -> CompanyTags:
    return load_config("company_tags.yaml", CompanyTags)


def coverage(counts: Mapping[str | None, int], tags: CompanyTags) -> dict[str, int | float | None]:
    total = sum(counts.values())
    covered = industry = stage = companies = 0
    for key, n in counts.items():
        if key and (tag := tags.companies.get(key)):
            companies += 1
            covered += n
            if tag.industry not in (None, "unknown"):
                industry += n
            if tag.stage != "unknown":
                stage += n
    return dict(
        jobs=total,
        companies_tagged=companies,
        jobs_tagged=covered,
        unknown_share=(total - covered) / total if total else None,
        unknown_industry_share=(total - industry) / total if total else None,
        unknown_stage_share=(total - stage) / total if total else None,
    )


async def main() -> None:
    engine = create_engine_from_settings(get_settings())
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT c.normalized_name, count(*) FROM jobs j LEFT JOIN companies c "
                    "ON c.id=j.company_id WHERE j.status='active' AND j.canonical_job_id IS NULL "
                    "GROUP BY c.normalized_name"
                )
            )
            counts: dict[str | None, int] = {row[0]: row[1] for row in rows}
        print(json.dumps(coverage(counts, company_tags())))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
