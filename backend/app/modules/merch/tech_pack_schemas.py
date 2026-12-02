"""Pydantic schemas for structured Tech Pack MVP."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator


class MeasurementIn(BaseModel):
    pom_code: str = Field(min_length=1, max_length=64)
    pom_name: str = Field(min_length=1, max_length=255)
    size_label: str = Field(default="BASE", max_length=32)
    value_cm: Decimal | None = None
    tolerance_cm: Decimal | None = None
    sort_order: int = 0
    notes: str | None = None

    @field_validator("pom_code", "pom_name", "size_label")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


class ConstructionNoteIn(BaseModel):
    section: str = Field(default="GENERAL", max_length=64)
    body: str = Field(min_length=1)
    sort_order: int = 0

    @field_validator("section", "body")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


class AttachmentIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    content_type: str | None = Field(default=None, max_length=128)
    storage_key: str | None = Field(default=None, max_length=512)
    kind: str = Field(default="ARTWORK", max_length=32)
    notes: str | None = None
    sort_order: int = 0

    @field_validator("file_name", "kind")
    @classmethod
    def _strip_req(cls, v: str) -> str:
        return (v or "").strip()


class TechPackCreate(BaseModel):
    style_id: int
    order_id: int | None = None
    title: str = Field(min_length=1, max_length=255)
    notes: str | None = None
    measurements: list[MeasurementIn] = Field(default_factory=list)
    construction_notes: list[ConstructionNoteIn] = Field(default_factory=list)
    attachments: list[AttachmentIn] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        return (v or "").strip()


class TechPackUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    status: str | None = Field(default=None, max_length=24)
    measurements: list[MeasurementIn] | None = None
    construction_notes: list[ConstructionNoteIn] | None = None
    attachments: list[AttachmentIn] | None = None


class TechPackListItem(BaseModel):
    id: int
    style_id: int
    order_id: int | None
    version_no: int
    status: str
    title: str
    revision_of_id: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


class TechPackDetail(TechPackListItem):
    notes: str | None = None
    measurements: list[dict[str, Any]] = Field(default_factory=list)
    construction_notes: list[dict[str, Any]] = Field(default_factory=list)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
