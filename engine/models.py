"""Data shapes shared by the rules, the LLM and the API."""
from typing import Literal

from pydantic import BaseModel, Field

Mode = Literal["founder", "cto"]
Cloud = Literal["aws", "gcp", "azure"]
# Component keys are fixed so CTO mode can diff "current" against "target" mechanically.
Key = Literal[
    "app_platform", "serverless", "load_balancer", "app_servers", "orchestration",
    "postgres", "read_replicas", "distributed_db", "partitioning", "object_storage",
    "cache", "cdn", "search", "queue_workers", "realtime", "multi_az", "multi_region",
    "payments", "auth", "monitoring", "ci_cd", "secrets", "backups",
]


class Requirements(BaseModel):
    dau: int = Field(50_000, ge=1, le=1_000_000_000, description="Daily active users")
    req_per_user: int = Field(100, ge=1, le=100_000, description="API requests per active user per day")
    peak_multiplier: float = Field(3, ge=1, le=100, description="Peak traffic divided by average traffic")
    read_write_ratio: float = Field(10, ge=0, le=10_000, description="Reads per write")
    p95_ms: int = Field(300, ge=10, le=60_000, description="p95 latency target in milliseconds")
    uptime: float = Field(99.9, ge=90, le=99.999, description="Uptime target in percent")
    mrr: float = Field(0, ge=0, le=1e10, description="Monthly recurring revenue in USD")
    budget_pct: float = Field(10, ge=1, le=100, description="Share of MRR available for infrastructure, percent")
    mb_per_user_month: float = Field(2, ge=0, le=100_000, description="New data per active user per month, MB")
    team_size: int = Field(3, ge=1, le=10_000, description="Engineers who will build and run it")
    cloud: Cloud = "aws"


class Features(BaseModel):
    realtime: bool = Field(False, description="Live updates: chat, tracking, collaboration, live feeds")
    files_media: bool = Field(False, description="Users upload or view files, images, audio or video")
    payments: bool = Field(False, description="Takes payments or subscriptions")
    search: bool = Field(False, description="Full-text or faceted search")
    background_jobs: bool = Field(False, description="Emails, notifications, media processing, reports or other slow work")
    health_data: bool = Field(False, description="Stores health or medical data")
    eu_users: bool = Field(False, description="Serves users in the EU")
    multi_region_users: bool = Field(False, description="Users spread over several continents")
    region: str = Field("", description="Main user region, e.g. 'India' or 'US + EU'")


class Metrics(BaseModel):
    avg_rps: float
    peak_rps: float
    peak_reads: float
    peak_writes: float
    storage_gb_year: float
    db_gb_year: float
    budget: float
    downtime_min_month: float


class Component(BaseModel):
    key: Key
    name: str
    layer: str
    product: str
    why: str
    rule: str
    monthly_usd: float = 0


class Design(BaseModel):
    metrics: Metrics
    components: list[Component]
    warnings: list[str]
    total_usd: float
    # CTO mode only: target vs current
    add: list[Key] = []
    keep: list[Key] = []
    remove: list[Key] = []


# ---- LLM outputs ----

class Analysis(BaseModel):
    features: Features
    requirements: Requirements
    current: list[Key] = Field(description="CTO mode: components the existing system already has. Empty in founder mode.")
    assumptions: list[str] = Field(description="Each number or feature you guessed, and why, one short line each")


class Entity(BaseModel):
    name: str
    store: str
    fields: str = Field(description="Key fields, indexes, partition key")


class Endpoint(BaseModel):
    method: str
    path: str
    purpose: str


class Phase(BaseModel):
    name: str
    steps: list[str]


class Details(BaseModel):
    summary: str = Field(description="2-3 sentences: the shape of the system and its main trade-off")
    data_model: list[Entity]
    api: list[Endpoint]
    phases: list[Phase] = Field(description="Founder: build plan from MVP. CTO: migration plan from the current system, safest order first")
    risks: list[str]
    suggestions: list[str] = Field(description="Changes you would make to the rule-based architecture, each with its reason. Empty if none")


class DesignRequest(BaseModel):
    mode: Mode = "founder"
    description: str = Field("", max_length=4000)
    current_stack: str = Field("", max_length=2000)
    requirements: Requirements = Requirements()
    features: Features = Features()
    current: list[Key] = []
    details: Details | None = None


class AnalyzeRequest(BaseModel):
    mode: Mode = "founder"
    description: str = Field(min_length=10, max_length=4000)
    current_stack: str = Field("", max_length=2000)
