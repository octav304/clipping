"""ORM models. Only portable column types are used so PostgreSQL can replace SQLite."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.utcnow()


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    creator: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[str] = mapped_column(Text, default="")  # free text, one requirement per line
    hashtags: Mapped[list[str]] = mapped_column(JSON, default=list)
    mentions: Mapped[list[str]] = mapped_column(JSON, default=list)
    min_duration: Mapped[float] = mapped_column(Float, default=20.0)
    max_duration: Mapped[float] = mapped_column(Float, default=60.0)
    preferred_duration: Mapped[float] = mapped_column(Float, default=40.0)
    aspect_ratio: Mapped[str] = mapped_column(String(10), default="9:16")
    target_clips: Mapped[int] = mapped_column(Integer, default=20)
    preset_id: Mapped[int | None] = mapped_column(ForeignKey("presets.id", ondelete="SET NULL"), nullable=True)
    allowed_source: Mapped[str] = mapped_column(Text, default="")  # what source material the campaign allows
    status: Mapped[str] = mapped_column(String(20), default="active")  # draft|active|paused|completed|archived
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    videos: Mapped[list["SourceVideo"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")
    clips: Mapped[list["Clip"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")


class SourceVideo(Base):
    __tablename__ = "source_videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(500))
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)  # original file
    proxy_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    thumbnail_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    origin: Mapped[str] = mapped_column(String(20), default="upload")  # upload|url|path
    origin_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    has_audio: Mapped[bool] = mapped_column(Boolean, default=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # per-stage status: none|queued|running|done|failed
    import_status: Mapped[str] = mapped_column(String(20), default="queued")
    proxy_status: Mapped[str] = mapped_column(String(20), default="none")
    transcript_status: Mapped[str] = mapped_column(String(20), default="none")
    analysis_status: Mapped[str] = mapped_column(String(20), default="none")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # user confirms material is allowed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    campaign: Mapped[Campaign] = relationship(back_populates="videos")
    transcript: Mapped["Transcript | None"] = relationship(back_populates="video", cascade="all, delete-orphan", uselist=False)
    candidates: Mapped[list["Candidate"]] = relationship(back_populates="video", cascade="all, delete-orphan")
    clips: Mapped[list["Clip"]] = relationship(back_populates="video", cascade="all, delete-orphan")


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), unique=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    provider: Mapped[str] = mapped_column(String(50), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    word_timing: Mapped[str] = mapped_column(String(20), default="native")  # native|estimated
    # [{id,start,end,text,speaker,words:[{w,s,e}]}]
    segments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    revision: Mapped[int] = mapped_column(Integer, default=1)  # bumps on user edits
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    video: Mapped[SourceVideo] = relationship(back_populates="transcript")


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), index=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    analysis_run: Mapped[int] = mapped_column(Integer, default=1)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str] = mapped_column(String(50), default="other")
    transcript_text: Mapped[str] = mapped_column(Text, default="")
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    hook_strength: Mapped[float] = mapped_column(Float, default=0)
    context_completeness: Mapped[float] = mapped_column(Float, default=0)
    standalone_quality: Mapped[float] = mapped_column(Float, default=0)
    audience_interest: Mapped[float] = mapped_column(Float, default=0)
    story_structure: Mapped[float] = mapped_column(Float, default=0)
    value_score: Mapped[float] = mapped_column(Float, default=0)  # emotional/informational value
    score: Mapped[float] = mapped_column(Float, default=0)
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # weights, penalties, rationale
    rationale: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(50), default="")
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)  # inside the target-N selection
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected|generated
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    video: Mapped[SourceVideo] = relationship(back_populates="candidates")

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class Preset(Base):
    __tablename__ = "presets"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True)  # builtin identifier
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(300), default="")
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # overrides over DEFAULT_SETTINGS
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Clip(Base):
    __tablename__ = "clips"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("candidates.id", ondelete="SET NULL"), nullable=True)
    number: Mapped[int] = mapped_column(Integer, default=0)  # per-campaign sequential number (filenames)
    title: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str] = mapped_column(String(50), default="other")
    score: Mapped[float] = mapped_column(Float, default=0)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    preset_id: Mapped[int | None] = mapped_column(ForeignKey("presets.id", ondelete="SET NULL"), nullable=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # fully resolved edit settings
    caption_words: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)  # [{w,s,e,hl}] absolute times
    post_text: Mapped[str] = mapped_column(Text, default="")  # caption/description used for compliance
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|rendering|ready|failed|cancelled
    approval: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    export_status: Mapped[str] = mapped_column(String(20), default="none")  # none|exported
    output_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    thumbnail_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    out_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    out_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    out_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    out_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    render_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # hash of inputs of the last good render
    manual_checks: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)  # campaign checklist ticks
    qc: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # automatic technical checks of the last render
    cover_time: Mapped[float | None] = mapped_column(Float, nullable=True)  # seconds into the rendered clip; None = auto
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    campaign: Mapped[Campaign] = relationship(back_populates="clips")
    video: Mapped[SourceVideo] = relationship(back_populates="clips")

    __table_args__ = (UniqueConstraint("campaign_id", "number", name="uq_clip_campaign_number"),)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued|running|succeeded|failed|cancelled
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    ref_type: Mapped[str | None] = mapped_column(String(20), nullable=True)  # video|clip|campaign|export
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str] = mapped_column(String(300), default="")
    depends_on: Mapped[int | None] = mapped_column(Integer, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0..1, only ever set from real work done
    message: Mapped[str] = mapped_column(String(500), default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    log: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Export(Base):
    __tablename__ = "exports"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="zip")  # zip|file
    filename: Mapped[str] = mapped_column(String(300), default="")
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    clip_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|ready|failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Asset(Base):
    """A reusable file attached to clips: a logo/watermark image or a background-music track."""

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)  # logo|music
    name: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)  # music only
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)  # logo only
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, default=None)
