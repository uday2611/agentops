from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .core import Base, Structured, now


class Record:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    created_at = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class WorkspaceRecord(Record):
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)


class User(Record, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(Text)


class SessionToken(Record, Base):
    __tablename__ = "session_tokens"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at = mapped_column(DateTime(timezone=True))


class Workspace(Record, Base):
    __tablename__ = "workspaces"
    name: Mapped[str] = mapped_column(String(100))
    demo: Mapped[bool] = mapped_column(default=False)


class Member(Record, Base):
    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))


class Provider(WorkspaceRecord, Base):
    __tablename__ = "model_providers"
    __table_args__ = (UniqueConstraint("workspace_id", "provider"),)
    provider: Mapped[str] = mapped_column(String(20))
    encrypted_key: Mapped[bytes | None]
    models = mapped_column(Structured, default=list, nullable=False)


class Agent(WorkspaceRecord, Base):
    __tablename__ = "agents"
    name: Mapped[str] = mapped_column(String(100))
    archived: Mapped[bool] = mapped_column(default=False)
    config = mapped_column(Structured, nullable=False)
    revision: Mapped[int] = mapped_column(default=1)


class AgentVersion(WorkspaceRecord, Base):
    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "revision"),)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"))
    revision: Mapped[int]
    config = mapped_column(Structured, nullable=False)


class Dataset(WorkspaceRecord, Base):
    __tablename__ = "datasets"
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")


class TestCase(WorkspaceRecord, Base):
    __tablename__ = "test_cases"
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    data = mapped_column(Structured, nullable=False)


class Benchmark(WorkspaceRecord, Base):
    __tablename__ = "benchmark_runs"
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="benchmark")
    config = mapped_column(Structured, nullable=False)


class Execution(WorkspaceRecord, Base):
    __tablename__ = "executions"
    __table_args__ = (Index("ix_execution_queue", "status", "created_at"),)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    correlation_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(16), default="QUEUED")
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    config = mapped_column(Structured, nullable=False)
    case = mapped_column(Structured, nullable=False)
    output: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at = mapped_column(DateTime(timezone=True))
    finished_at = mapped_column(DateTime(timezone=True))
    lease_until = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    estimated_cost: Mapped[float | None]


class Result(WorkspaceRecord, Base):
    __tablename__ = "benchmark_results"
    benchmark_id: Mapped[str] = mapped_column(ForeignKey("benchmark_runs.id", ondelete="CASCADE"), index=True)
    execution_id: Mapped[str] = mapped_column(ForeignKey("executions.id", ondelete="CASCADE"), unique=True)
    case_key: Mapped[str] = mapped_column(String(36))


class ExecutionEvent(WorkspaceRecord, Base):
    __tablename__ = "execution_events"
    execution_id: Mapped[str] = mapped_column(ForeignKey("executions.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="ok")
    duration_ms: Mapped[float | None]
    details = mapped_column(Structured, default=dict, nullable=False)


class Evaluation(WorkspaceRecord, Base):
    __tablename__ = "evaluation_runs"
    execution_id: Mapped[str] = mapped_column(ForeignKey("executions.id", ondelete="CASCADE"), index=True)
    score: Mapped[float | None]
    passed: Mapped[bool | None]
    config = mapped_column(Structured, nullable=False)


class Score(WorkspaceRecord, Base):
    __tablename__ = "evaluation_scores"
    __table_args__ = (UniqueConstraint("evaluation_id", "metric"),)
    evaluation_id: Mapped[str] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"))
    metric: Mapped[str] = mapped_column(String(30))
    score: Mapped[float | None]
    explanation: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(30))
    evidence = mapped_column(Structured, default=list, nullable=False)


class ToolCall(WorkspaceRecord, Base):
    __tablename__ = "tool_calls"
    execution_id: Mapped[str] = mapped_column(ForeignKey("executions.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(40))
    arguments = mapped_column(Structured, nullable=False)
    response = mapped_column(Structured)
    success: Mapped[bool]


class Price(WorkspaceRecord, Base):
    __tablename__ = "pricing_registry"
    __table_args__ = (UniqueConstraint("workspace_id", "provider", "model", "effective_at"),)
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    effective_at = mapped_column(DateTime(timezone=True), nullable=False)
    input_per_million: Mapped[float]
    output_per_million: Mapped[float]


class AlertRule(WorkspaceRecord, Base):
    __tablename__ = "alert_rules"
    name: Mapped[str] = mapped_column(String(100))
    metric: Mapped[str] = mapped_column(String(30))
    threshold: Mapped[float]
    window_minutes: Mapped[int]
    severity: Mapped[str] = mapped_column(String(12))
    enabled: Mapped[bool] = mapped_column(default=True)


class Alert(WorkspaceRecord, Base):
    __tablename__ = "alerts"
    rule_id: Mapped[str] = mapped_column(ForeignKey("alert_rules.id", ondelete="CASCADE"), index=True)
    value: Mapped[float]
    status: Mapped[str] = mapped_column(String(16), default="OPEN")


class Notification(WorkspaceRecord, Base):
    __tablename__ = "notifications"
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    message: Mapped[str] = mapped_column(String(240))


class AuditLog(WorkspaceRecord, Base):
    __tablename__ = "audit_logs"
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(80))
    subject: Mapped[str] = mapped_column(String(100), default="")


class UsageRecord(WorkspaceRecord, Base):
    __tablename__ = "usage_records"
    execution_id: Mapped[str] = mapped_column(ForeignKey("executions.id", ondelete="CASCADE"), unique=True)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    estimated_cost: Mapped[float | None]
    price_id: Mapped[str | None] = mapped_column(ForeignKey("pricing_registry.id", ondelete="SET NULL"))


class ModelConfiguration(WorkspaceRecord, Base):
    __tablename__ = "model_configurations"
    __table_args__ = (UniqueConstraint("workspace_id", "provider", "model"),)
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
