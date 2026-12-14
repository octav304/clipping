from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

UTC = Annotated[datetime, PlainSerializer(lambda d: d.isoformat() + "Z" if d else None, return_type=str, when_used="json")]
UTCOpt = Annotated[datetime | None, PlainSerializer(lambda d: d.isoformat() + "Z" if d else None, return_type=str | None, when_used="json")]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ campaigns
Aspect = Literal["9:16", "1:1", "4:5", "16:9"]
CampaignStatus = Literal["draft", "active", "paused", "completed", "archived"]


def _clean_tags(v: list[str], prefix: str) -> list[str]:
    out = []
    for t in v or []:
        t = t.strip()
        if not t:
            continue
        if not t.startswith(prefix):
            t = prefix + t.lstrip("#@")
        if t not in out:
            out.append(t)
    return out


class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    creator: str = ""
    description: str = ""
    requirements: str = ""
    hashtags: list[str] = []
    mentions: list[str] = []
    min_duration: float = Field(20, gt=0, le=600)
    max_duration: float = Field(60, gt=0, le=900)
    preferred_duration: float = Field(40, gt=0, le=900)
    aspect_ratio: Aspect = "9:16"
    target_clips: int = Field(20, ge=1, le=500)
    preset_id: int | None = None
    allowed_source: str = ""
    status: CampaignStatus = "active"

    @field_validator("hashtags")
    @classmethod
    def _h(cls, v):
        return _clean_tags(v, "#")

    @field_validator("mentions")
    @classmethod
    def _m(cls, v):
        return _clean_tags(v, "@")

    def check(self):
        if self.min_duration > self.max_duration:
            raise ValueError("Minimum duration cannot be greater than maximum duration.")
        if not (self.min_duration <= self.preferred_duration <= self.max_duration):
            raise ValueError("Preferred duration must be between the minimum and maximum duration.")
        return self


class CampaignPatch(BaseModel):
    name: str | None = None
    creator: str | None = None
    description: str | None = None
    requirements: str | None = None
    hashtags: list[str] | None = None
    mentions: list[str] | None = None
    min_duration: float | None = None
    max_duration: float | None = None
    preferred_duration: float | None = None
    aspect_ratio: Aspect | None = None
    target_clips: int | None = None
    preset_id: int | None = None
    allowed_source: str | None = None
    status: CampaignStatus | None = None


class CampaignOut(ORM):
    id: int
    name: str
    creator: str
    description: str
    requirements: str
    hashtags: list[str]
    mentions: list[str]
    min_duration: float
    max_duration: float
    preferred_duration: float
    aspect_ratio: str
    target_clips: int
    preset_id: int | None
    allowed_source: str
    status: str
    created_at: UTC
    updated_at: UTC
    # computed
    video_count: int = 0
    clip_count: int = 0
    approved_count: int = 0
    exported_count: int = 0
    pending_count: int = 0


# --------------------------------------------------------------------- videos
class VideoOut(ORM):
    id: int
    campaign_id: int
    filename: str
    origin: str
    origin_url: str | None
    duration: float | None
    width: int | None
    height: int | None
    fps: float | None
    size_bytes: int | None
    has_audio: bool
    language: str | None
    import_status: str
    proxy_status: str
    transcript_status: str
    analysis_status: str
    error: str | None
    source_confirmed: bool
    created_at: UTC
    thumbnail_url: str | None = None
    proxy_url: str | None = None
    video_url: str | None = None
    candidate_count: int = 0
    clip_count: int = 0
    campaign_name: str | None = None


class VideoPatch(BaseModel):
    filename: str | None = None
    source_confirmed: bool | None = None
    language: str | None = None


class ImportUrlIn(BaseModel):
    url: str
    source_confirmed: bool = False


class ImportPathIn(BaseModel):
    path: str
    source_confirmed: bool = False


# ----------------------------------------------------------------- transcript
class Word(BaseModel):
    w: str
    s: float
    e: float


class Segment(BaseModel):
    id: int | None = None
    start: float
    end: float
    text: str
    speaker: str | None = None
    words: list[Word] = []


class TranscriptOut(ORM):
    id: int
    video_id: int
    language: str | None
    provider: str
    model: str
    word_timing: str
    segments: list[dict[str, Any]]
    revision: int
    updated_at: UTC


class TranscriptPatch(BaseModel):
    segments: list[Segment]


class TranscribeIn(BaseModel):
    language: str | None = None  # None/auto = detect. e.g. "ro", "en"
    provider: str | None = None
    force: bool = False


# ----------------------------------------------------------------- candidates
class AnalyzeIn(BaseModel):
    target_clips: int | None = None
    min_duration: float | None = None
    max_duration: float | None = None
    preferred_duration: float | None = None
    min_score: float = 0
    oversample: float = Field(2.5, ge=1.0, le=6.0)
    weights: dict[str, float] | None = None
    language: str | None = None
    llm_provider: str | None = None
    replace_existing: bool = True  # drop pending candidates from earlier runs


class CandidateOut(ORM):
    id: int
    video_id: int
    campaign_id: int
    start: float
    end: float
    duration: float
    title: str
    category: str
    transcript_text: str
    keywords: list[str]
    hook_strength: float
    context_completeness: float
    standalone_quality: float
    audience_interest: float
    story_structure: float
    value_score: float
    score: float
    score_breakdown: dict[str, Any]
    rationale: str
    provider: str
    recommended: bool
    status: str
    created_at: UTC


class CandidatePatch(BaseModel):
    start: float | None = None
    end: float | None = None
    title: str | None = None
    category: str | None = None
    status: Literal["pending", "approved", "rejected"] | None = None


class ManualMomentIn(BaseModel):
    """A moment picked by a person (e.g. by selecting text in the transcript). It gets no AI score — it is not an AI result."""
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    title: str | None = Field(None, max_length=300)
    category: str = "other"
    approve: bool = True
    snap_to_words: bool = True  # move the edges outward to whole words so nothing is cut mid-word


class SplitIn(BaseModel):
    at: float  # seconds in the SOURCE video (not in the clip)


class DuplicateIn(BaseModel):
    preset_id: int | None = None  # re-style the copy with another preset; default = same settings as the original
    title: str | None = Field(None, max_length=300)
    settings: dict[str, Any] | None = None  # partial override applied on top


class BulkCandidateAction(BaseModel):
    ids: list[int] | None = None
    action: Literal["approve", "reject", "reset", "approve_recommended"]
    video_id: int | None = None
    campaign_id: int | None = None
    min_score: float | None = None


class AutopilotIn(BaseModel):
    """One click from source videos to rendered clips. Every step is a real job; nothing is skipped silently."""
    video_ids: list[int] | None = None  # default: every imported video of the campaign that has no clips/candidates yet
    llm_provider: str | None = None
    language: str | None = None
    max_clips_per_video: int | None = Field(None, ge=1, le=100)  # default: the campaign's target (or what analysis recommends)
    min_score: float = Field(0, ge=0, le=100)
    generate: bool = True  # False = stop after approving, so you can still look at the moments
    preset_id: int | None = None
    settings: dict[str, Any] | None = None


class GenerateIn(BaseModel):
    candidate_ids: list[int] | None = None  # default: all approved & not yet generated in scope
    campaign_id: int | None = None
    video_id: int | None = None
    preset_id: int | None = None
    settings: dict[str, Any] | None = None  # extra overrides


# ---------------------------------------------------------------------- clips
class ClipOut(ORM):
    id: int
    campaign_id: int
    video_id: int
    candidate_id: int | None
    number: int
    title: str
    category: str
    score: float
    start: float
    end: float
    duration: float = 0
    preset_id: int | None
    settings: dict[str, Any]
    caption_words: list[dict[str, Any]] | None
    post_text: str
    status: str
    approval: str
    export_status: str
    out_duration: float | None
    out_width: int | None
    out_height: int | None
    out_size: int | None
    manual_checks: dict[str, bool]
    qc: dict[str, Any] | None = None
    cover_time: float | None = None
    error: str | None
    created_at: UTC
    updated_at: UTC
    # computed
    thumbnail_url: str | None = None
    video_url: str | None = None
    campaign_name: str | None = None
    source_name: str | None = None
    filename: str | None = None
    needs_render: bool = False
    compliance: dict[str, Any] | None = None
    job_id: int | None = None
    progress: float | None = None


class ClipPatch(BaseModel):
    title: str | None = None
    category: str | None = None
    start: float | None = None
    end: float | None = None
    settings: dict[str, Any] | None = None  # deep-merged partial
    caption_words: list[dict[str, Any]] | None = None
    post_text: str | None = None
    approval: Literal["pending", "approved", "rejected"] | None = None
    manual_checks: dict[str, bool] | None = None
    preset_id: int | None = None
    cover_time: float | None = None


class BulkClipIn(BaseModel):
    ids: list[int] | None = None
    # alternatively select by scope
    campaign_id: int | None = None
    video_id: int | None = None
    action: Literal["approve", "reject", "reset", "apply_preset", "update_settings", "rerender", "delete", "regenerate_captions", "set_post_text"]
    preset_id: int | None = None
    settings: dict[str, Any] | None = None
    post_text: str | None = None
    keep_manual_crop: bool = True


# -------------------------------------------------------------------- presets
class PresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    settings: dict[str, Any] = {}


class PresetOut(ORM):
    id: int
    key: str | None
    name: str
    description: str
    builtin: bool
    settings: dict[str, Any]


# ----------------------------------------------------------------------- jobs
class JobOut(ORM):
    id: int
    type: str
    status: str
    campaign_id: int | None
    ref_type: str | None
    ref_id: int | None
    label: str
    progress: float
    message: str
    error: str | None
    attempts: int
    created_at: UTC
    started_at: UTCOpt
    finished_at: UTCOpt
    depends_on: int | None = None
    result: dict[str, Any] = {}


class JobDetail(JobOut):
    log: str = ""


# -------------------------------------------------------------------- exports
class ExportSettings(BaseModel):
    resolution: int | None = Field(None, ge=240, le=2160)  # short side; None = as rendered
    fps: int | None = Field(None, ge=10, le=120)
    codec: Literal["h264", "h265", "vp9"] | None = None
    crf: int | None = Field(None, ge=0, le=51)
    audio_bitrate: str | None = Field(None, pattern=r"^\d{2,3}k$")


class ExportInclude(BaseModel):
    srt: bool = False          # subtitles file per clip (matches the rendered video)
    vtt: bool = False
    cover: bool = False        # JPEG cover frame per clip
    post_text: bool = False    # the clip's post text as .txt (only for clips that have one)


class ExportIn(BaseModel):
    clip_ids: list[int] | None = None
    campaign_id: int | None = None
    video_id: int | None = None
    only_approved: bool = False
    profile: Literal["upload", "high_quality", "small_file"] | None = None
    settings: ExportSettings = ExportSettings()
    filename_template: str | None = Field(None, max_length=200)
    include: ExportInclude = ExportInclude()
    allow_noncompliant: bool = True


class ExportOut(ORM):
    id: int
    campaign_id: int | None
    kind: str
    filename: str
    clip_ids: list[int]
    settings: dict[str, Any]
    size_bytes: int | None
    status: str
    error: str | None
    created_at: UTC
    download_url: str | None = None
    job_id: int | None = None
    progress: float | None = None
