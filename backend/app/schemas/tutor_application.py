from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator
from typing import Optional, List, Dict
from datetime import datetime, date
from app.models.tutor_application import ApplicationStatus, VerificationStatus


MAX_URL_LENGTH = 500

# Fields whose value is rendered as a link (the admin review panel, the public
# tutor profile). Only http(s) may be stored: a `javascript:` or `data:` URL
# saved here would run in the reviewing admin's session when clicked.
EVIDENCE_URL_FIELDS = (
    "id_document_url",
    "qualification_file_url",
    "english_proof_url",
    "intro_video_url",
)


def safe_http_url(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > MAX_URL_LENGTH:
        raise ValueError(f"must be at most {MAX_URL_LENGTH} characters")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("must be an http(s) link")
    return value


class TutorApplicationStep1(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    country: str = Field(..., min_length=1, max_length=50)
    date_of_birth: Optional[date] = None


class TutorApplicationStep2(BaseModel):
    id_verification_provider: Optional[str] = Field(None, max_length=50)
    id_verification_id: Optional[str] = Field(None, max_length=100)
    id_document_url: Optional[HttpUrl] = None
    qualification_type: Optional[str] = Field(None, max_length=50)
    qualification_file_url: Optional[HttpUrl] = None

    @field_validator("id_document_url", "qualification_file_url")
    @classmethod
    def _url_fits(cls, value):
        if value is not None and len(str(value)) > MAX_URL_LENGTH:
            raise ValueError(f"must be at most {MAX_URL_LENGTH} characters")
        return value


class TutorApplicationStep3(BaseModel):
    english_proof_type: Optional[str] = Field(None, max_length=50)
    english_score: Optional[str] = Field(None, max_length=50)
    english_proof_url: Optional[HttpUrl] = None

    @field_validator("english_proof_url")
    @classmethod
    def _url_fits(cls, value):
        if value is not None and len(str(value)) > MAX_URL_LENGTH:
            raise ValueError(f"must be at most {MAX_URL_LENGTH} characters")
        return value


class TutorApplicationStep4(BaseModel):
    intro_video_url: Optional[HttpUrl] = None
    years_experience: int = Field(0, ge=0, le=50)

    @field_validator("intro_video_url")
    @classmethod
    def _url_fits(cls, value):
        if value is not None and len(str(value)) > MAX_URL_LENGTH:
            raise ValueError(f"must be at most {MAX_URL_LENGTH} characters")
        return value


class TutorApplicationStep5(BaseModel):
    specialties: List[str] = Field(default_factory=list, max_length=30)
    languages: List[str] = Field(default_factory=list, max_length=20)


class TutorApplicationStep6(BaseModel):
    availability: Optional[str] = Field(None, max_length=10000)


class TutorApplicationStep7(BaseModel):
    # Consents must default to False. A previous `True` default (plus an
    # `if step7 else True` fallback in the submit handler) recorded an
    # applicant as having accepted the code of conduct, privacy agreement and
    # recording consent even when they never supplied step 7 at all.
    tech_confirmed: bool = False
    code_of_conduct_accepted: bool = False
    privacy_agreement_accepted: bool = False
    recording_consent: bool = False


class TutorApplicationStep8(BaseModel):
    reference_1_name: Optional[str] = Field(None, max_length=100)
    reference_1_email: Optional[EmailStr] = None
    reference_2_name: Optional[str] = Field(None, max_length=100)
    reference_2_email: Optional[EmailStr] = None
    background_check_provider: Optional[str] = Field(None, max_length=50)


class TutorApplicationCreate(BaseModel):
    step1: TutorApplicationStep1
    step2: Optional[TutorApplicationStep2] = None
    step3: Optional[TutorApplicationStep3] = None
    step4: Optional[TutorApplicationStep4] = None
    step5: Optional[TutorApplicationStep5] = None
    step6: Optional[TutorApplicationStep6] = None
    step7: Optional[TutorApplicationStep7] = None
    step8: Optional[TutorApplicationStep8] = None


class TutorApplicationUpdate(BaseModel):
    """Applicant-editable draft fields for PATCH /tutor/applications/me.

    Reviewer-owned fields (verification statuses/flags, admin_notes,
    demo_lesson_score) are deliberately absent: they are attestations made
    by staff, never data the applicant supplies. The endpoint additionally
    filters writes through APPLICANT_WRITABLE_FIELDS as defence in depth.
    """
    full_name: Optional[str] = Field(None, min_length=1, max_length=100)
    country: Optional[str] = Field(None, min_length=1, max_length=50)
    date_of_birth: Optional[date] = None
    id_verification_provider: Optional[str] = Field(None, max_length=50)
    id_verification_id: Optional[str] = Field(None, max_length=100)
    id_document_url: Optional[str] = None
    qualification_type: Optional[str] = Field(None, max_length=50)
    qualification_file_url: Optional[str] = None
    english_proof_type: Optional[str] = Field(None, max_length=50)
    english_score: Optional[str] = Field(None, max_length=50)
    english_proof_url: Optional[str] = None
    intro_video_url: Optional[str] = None
    years_experience: Optional[int] = Field(None, ge=0, le=50)
    specialties: Optional[List[str]] = Field(None, max_length=30)
    languages: Optional[List[str]] = Field(None, max_length=20)
    availability_json: Optional[str] = Field(None, max_length=10000)
    tech_confirmed: Optional[bool] = None
    code_of_conduct_accepted: Optional[bool] = None
    privacy_agreement_accepted: Optional[bool] = None
    recording_consent: Optional[bool] = None
    reference_1_name: Optional[str] = Field(None, max_length=100)
    reference_1_email: Optional[EmailStr] = None
    reference_2_name: Optional[str] = Field(None, max_length=100)
    reference_2_email: Optional[EmailStr] = None
    background_check_provider: Optional[str] = Field(None, max_length=50)

    @field_validator(*EVIDENCE_URL_FIELDS)
    @classmethod
    def _only_http_links(cls, value: Optional[str]) -> Optional[str]:
        return safe_http_url(value)


class TutorApplicationStatusUpdate(BaseModel):
    status: ApplicationStatus
    admin_notes: Optional[str] = None
    demo_lesson_score: Optional[int] = Field(None, ge=0, le=100)


class TutorApplicationApplicantRead(BaseModel):
    """What an applicant may learn about their own application.

    This is the default view; the staff view below extends it. Verification
    outcomes, the demo score and the review date are the applicant's own
    results, so they stay. What a reviewer *thinks* - the notes and who wrote
    them - belongs to the internal file, not to the person being reviewed.
    """

    id: int
    user_id: int
    status: ApplicationStatus
    current_step: int

    full_name: str
    country: str
    date_of_birth: Optional[date] = None

    id_verification_provider: Optional[str] = None
    id_verification_id: Optional[str] = None
    id_document_url: Optional[str] = None
    id_verification_status: VerificationStatus

    qualification_type: Optional[str] = None
    qualification_file_url: Optional[str] = None
    qualification_verified: bool

    english_proof_type: Optional[str] = None
    english_score: Optional[str] = None
    english_proof_url: Optional[str] = None
    english_verified: bool

    intro_video_url: Optional[str] = None
    years_experience: int

    specialties: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)

    availability_json: Optional[str] = None

    tech_confirmed: bool
    code_of_conduct_accepted: bool
    privacy_agreement_accepted: bool
    recording_consent: bool

    reference_1_name: Optional[str] = None
    reference_1_email: Optional[str] = None
    reference_2_name: Optional[str] = None
    reference_2_email: Optional[str] = None
    background_check_provider: Optional[str] = None
    background_check_status: VerificationStatus

    demo_lesson_score: Optional[int] = None
    reviewed_at: Optional[datetime] = None

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("specialties", mode="before")
    @classmethod
    def parse_specialties(cls, v):
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v or []

    @field_validator("languages", mode="before")
    @classmethod
    def parse_languages(cls, v):
        if isinstance(v, str):
            return [l.strip() for l in v.split(",") if l.strip()]
        return v or []


class TutorApplicationRead(TutorApplicationApplicantRead):
    """The staff view: the applicant's data plus the internal review file."""

    admin_notes: Optional[str] = None
    reviewed_by: Optional[int] = None


class TutorApplicationListResponse(BaseModel):
    applications: List[TutorApplicationRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class StepCompletion(BaseModel):
    step: int
    title: str
    complete: bool
    missing: List[str] = Field(default_factory=list)


class ApplicationCompleteness(BaseModel):
    steps: List[StepCompletion]
    incomplete_steps: List[int] = Field(default_factory=list)
    can_submit: bool


class ApplicationStageView(BaseModel):
    """One published review stage, placed on the applicant's rail."""

    key: str
    title: str
    description: str
    state: str  # complete | current | upcoming
    indicative_days: str


class ApplicationCheckView(BaseModel):
    """One piece of evidence, with the outcome a reviewer recorded."""

    id: str
    label: str
    state: str  # pending | verified | failed


class ApplicationStatusView(BaseModel):
    """Where an application stands, said in terms the applicant can act on."""

    has_application: bool = False
    status: Optional[str] = None
    submitted: bool = False
    waiting_on: str = "you"  # you | school | nobody
    action_required: Optional[str] = None
    can_reapply: bool = False
    stages: List[ApplicationStageView] = Field(default_factory=list)
    checks: List[ApplicationCheckView] = Field(default_factory=list)
    last_update: Optional[datetime] = None


class RequirementDocument(BaseModel):
    id: str
    title: str
    description: str
    required: bool
    accepted_formats: List[str] = Field(default_factory=list)
    max_size_mb: Optional[int] = None
    examples: List[str] = Field(default_factory=list)


class ReviewStage(BaseModel):
    key: str
    title: str
    description: str
    indicative_days: str


class TutorRequirementsRead(BaseModel):
    """Content for the public Step 0 requirements page (no session required)."""

    version: str
    updated_at: datetime
    eligibility: List[str]
    documents: List[RequirementDocument]
    review_stages: List[ReviewStage]
    policies: List[Dict[str, str]]
    disclaimer: str
    total_steps: int