import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 1536
TZ = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class Deployment(Base):
    __tablename__ = "deployments"
    __table_args__ = (
        UniqueConstraint("repo_full_name", "environment", "commit_sha"),
        Index("ix_deployments_lookup", "service", "environment", "deployed_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service: Mapped[str] = mapped_column(String(100))
    environment: Mapped[str] = mapped_column(String(50))
    version: Mapped[str | None] = mapped_column(String(100))
    commit_sha: Mapped[str] = mapped_column(String(40))
    repo_full_name: Mapped[str] = mapped_column(String(200))
    deployed_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class LogPattern(Base):
    __tablename__ = "log_patterns"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service: Mapped[str] = mapped_column(String(100))
    environment: Mapped[str] = mapped_column(String(50))
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    message_template: Mapped[str] = mapped_column(Text)
    exception_type: Mapped[str | None] = mapped_column(String(200))
    http_status_code: Mapped[int | None] = mapped_column(Integer)
    occurrence_count: Mapped[int] = mapped_column(BigInteger, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class PatternMinuteCount(Base):
    __tablename__ = "pattern_minute_counts"
    pattern_id: Mapped[int] = mapped_column(
        ForeignKey("log_patterns.id", ondelete="CASCADE"), primary_key=True
    )
    minute_bucket: Mapped[datetime] = mapped_column(TZ, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class RawLogSample(Base):
    __tablename__ = "raw_log_samples"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    pattern_id: Mapped[int] = mapped_column(
        ForeignKey("log_patterns.id", ondelete="CASCADE"), index=True
    )
    masked_sample: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(TZ)


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        Index(
            "uq_incidents_open_dedupe",
            "dedupe_key",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index(
            "ix_incidents_cooldown",
            "dedupe_key",
            "resolved_at",
            postgresql_where=text("status = 'resolved'"),
        ),
        Index(
            "ix_incidents_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service: Mapped[str] = mapped_column(String(100))
    environment: Mapped[str] = mapped_column(String(50))
    pattern_id: Mapped[int] = mapped_column(ForeignKey("log_patterns.id"))
    status: Mapped[str] = mapped_column(String(20), default="open")
    severity: Mapped[str] = mapped_column(String(20))
    detection_rule: Mapped[str] = mapped_column(String(50))
    dedupe_key: Mapped[str] = mapped_column(String(400))
    suspected_deployment_id: Mapped[int | None] = mapped_column(ForeignKey("deployments.id"))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(String(50))
    resolved_at: Mapped[datetime | None] = mapped_column(TZ)
    notified_at: Mapped[datetime | None] = mapped_column(TZ)
    last_notified_severity: Mapped[str | None] = mapped_column(String(20))
    reopened_count: Mapped[int] = mapped_column(Integer, default=0)
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class IncidentAnalysis(Base):
    __tablename__ = "incident_analyses"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    prompt_version: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(Text)
    probable_cause: Mapped[str] = mapped_column(Text)
    suggested_actions: Mapped[list] = mapped_column(JSONB)
    confidence: Mapped[str] = mapped_column(String(20))
    evidence: Mapped[dict] = mapped_column(JSONB)
    llm_model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"
    __table_args__ = (Index("ix_analysis_jobs_status_run_after", "status", "run_after"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    job_type: Mapped[str] = mapped_column(String(30), default="analyze")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    locked_until: Mapped[datetime | None] = mapped_column(TZ)
    run_after: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
