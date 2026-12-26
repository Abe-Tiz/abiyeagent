from typing import Literal
from pydantic import BaseModel, Field

Domain = Literal["ai", "cybersecurity", "ethiopia_business", "general_tech"]
DomainFilter = Literal["all", "ai", "cybersecurity", "ethiopia_business", "general_tech"]
Provider = Literal["gemini", "anthropic", "openai", "deepseek"]


# --- Structured AI Output Schemas ---


class AnalyzedBrief(BaseModel):
    title: str
    url: str
    source: str
    domain: Domain
    published_at: str | None = None
    summary: str = Field(description="Concise 2-sentence technical summary.")
    career_takeaway: str = Field(
        description=(
            "For cybersecurity: CVE/attack vector and mitigation. "
            "For AI/Ethiopia: practical application or market relevance in Ethiopia."
        )
    )
    relevance_score: int = Field(ge=1, le=5)


class DigestBatch(BaseModel):
    items: list[AnalyzedBrief]


class ResearchSynthesis(BaseModel):
    answer: str = Field(
        description=(
            "Clear, calm, well-written response in short paragraphs (plain text, no raw HTML). "
            "Cite concrete models, CVEs, or Ethiopian companies/context when present."
        )
    )
    key_takeaways: list[str] = Field(
        description="3 to 5 concise, actionable takeaways for an AI & cybersecurity engineer in Ethiopia."
    )
    recommended_next_steps: list[str] = Field(
        description="2 to 3 concrete hands-on labs, tools, or topics to explore next."
    )
    follow_up_questions: list[str] = Field(
        description="2 or 3 short, thoughtful follow-up questions the user might ask next."
    )


class DeepDiveAnalysis(BaseModel):
    technical_breakdown: str = Field(
        description="Clear technical explanation of how the technology, model, or vulnerability works."
    )
    security_or_ai_impact: str = Field(
        description="Attack vectors/mitigations for cyber, or architecture/deployment impact for AI."
    )
    ethiopia_relevance: str = Field(
        description="How this applies to Ethiopia's tech ecosystem, banking, telecom, or startups."
    )
    hands_on_exercise: str = Field(
        description="One practical lab, script, or experiment the user can run to master this topic."
    )


# --- Auth & Settings Schemas ---


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=2, max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=1, max_length=128)


class SaveApiKeyRequest(BaseModel):
    provider: Provider
    api_key: str = Field(min_length=8, max_length=300)


# --- API Request Schemas ---


class ResearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=600)
    domain_focus: DomainFilter = "all"
    save_briefs: bool = False
    conversation_id: int | None = None
    model: str | None = None


class SyncRequest(BaseModel):
    model: str | None = None


class DeepDiveRequest(BaseModel):
    model: str | None = None
    refresh: bool = False


class UpdateConversationRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    model: str | None = None


class CreateSourceRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    source_type: Literal["rss", "search_query"]
    value: str = Field(min_length=3, max_length=400)
    domain: Domain


# --- Admin Console Schemas ---


class AdminUpdateUserRequest(BaseModel):
    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None


class AdminUpdateSettingsRequest(BaseModel):
    allow_registration: bool | None = None
    daily_research_quota: int | None = Field(default=None, ge=0, le=10000)
    daily_sync_quota: int | None = Field(default=None, ge=0, le=10000)
    daily_deep_dive_quota: int | None = Field(default=None, ge=0, le=10000)
