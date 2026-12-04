"""Enterprise AI Phases 2-6 tables (all tenant-scoped, all behind strict-OFF tenant flags).

- ``ai_cache_version_outbox`` / ``ai_cache_module_versions`` (migration 347): lets ERP writers say
  "module X changed for tenant T" so the analytical spec cache can fold a version into its key.
- ``ai_decision_cases`` (migration 348): the 10-step AI decision lifecycle (recommendation only;
  nothing here ever writes to ERP business records).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AiCacheVersionOutbox(Base):
    __tablename__ = "ai_cache_version_outbox"
    __table_args__ = (Index("ix_ai_cache_outbox_tenant_module", "tenant_id", "module", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    module: Mapped[str] = mapped_column(String(64), nullable=False)
    version_counter: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class AiCacheModuleVersion(Base):
    __tablename__ = "ai_cache_module_versions"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    module: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class AiDecisionCase(Base):
    __tablename__ = "ai_decision_cases"
    __table_args__ = (Index("ix_ai_decision_cases_tenant_status", "tenant_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DETECTED")
    # Ordered list of {"from", "to", "by_user_id", "at", "note"} transitions (append-only).
    history_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    last_actor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
