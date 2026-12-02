"""Structured Tech Pack models (flag ``structured_tech_pack_v1``, default OFF)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class StructuredTechPack(Base):
    __tablename__ = "structured_tech_packs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "style_id",
            "version_no",
            name="uq_structured_tech_packs_tenant_style_version",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    style_id: Mapped[int] = mapped_column(
        ForeignKey("garment_styles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    revision_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("structured_tech_packs.id", ondelete="SET NULL"), nullable=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class TechPackMeasurement(Base):
    __tablename__ = "tech_pack_measurements"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tech_pack_id: Mapped[int] = mapped_column(
        ForeignKey("structured_tech_packs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pom_code: Mapped[str] = mapped_column(String(64), nullable=False)
    pom_name: Mapped[str] = mapped_column(String(255), nullable=False)
    size_label: Mapped[str] = mapped_column(String(32), nullable=False, default="BASE")
    value_cm: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    tolerance_cm: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class TechPackConstructionNote(Base):
    __tablename__ = "tech_pack_construction_notes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tech_pack_id: Mapped[int] = mapped_column(
        ForeignKey("structured_tech_packs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    section: Mapped[str] = mapped_column(String(64), nullable=False, default="GENERAL")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class TechPackAttachment(Base):
    __tablename__ = "tech_pack_attachments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tech_pack_id: Mapped[int] = mapped_column(
        ForeignKey("structured_tech_packs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="ARTWORK")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
