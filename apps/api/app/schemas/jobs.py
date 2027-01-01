from datetime import datetime

import nh3
from pydantic import BaseModel, field_validator


class JobListItem(BaseModel):
    slug: str
    title: str
    source_system: str
    source_organization: str
    organization: str | None = None
    source_url: str
    status: str
    role_kind: str
    location_text: str | None = None
    employment_type: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: str | None = None
    posted_at: datetime | None = None
    # When Hill Jobs first saw the listing; stands in for posted_at where the
    # source gives no date (HVAPS, CSOD)
    first_seen_at: datetime | None = None
    closing_at: datetime | None = None
    member_committees: list[str] | None = None


class JobDetail(JobListItem):
    source_job_id: str | None = None
    description_html: str
    description_text: str

    @field_validator("description_html")
    @classmethod
    def clean_description_html(cls, v: str) -> str:
        """Keep only safe HTML: it comes from other sites and the page renders it as is.

        Cleaned here rather than at ingest so that closed jobs, which are never
        ingested again, are covered too. Scripts go, and so do pasted-in fonts
        and styles.
        """
        return nh3.clean(v)


class OrganizationItem(BaseModel):
    name: str


class MemberItem(BaseModel):
    name: str
    chamber: str
    party: str
    state: str


class StateItem(BaseModel):
    code: str
    name: str


class CommitteeItem(BaseModel):
    id: str
    name: str
    chamber: str
    subcommittees: list["CommitteeItem"] = []


class JobSearchResponse(BaseModel):
    items: list[JobListItem]
    total: int
    # Set when q matched nothing and these are the results for this spelling instead
    corrected_query: str | None = None
    page: int = 1
    page_size: int = 20


class SitemapJobItem(BaseModel):
    """One open job for the web app's sitemap.xml."""

    slug: str
    updated_at: datetime | None = None
