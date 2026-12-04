from datetime import datetime

from pydantic import BaseModel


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
    page: int = 1
    page_size: int = 20


class SitemapJobItem(BaseModel):
    """One open job for the web app's sitemap.xml."""

    slug: str
    updated_at: datetime | None = None
