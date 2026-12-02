from datetime import datetime

from typing import Any

from pydantic import BaseModel, Field

from app.models import CommissionMode, TenantType


class SettingsConfigResponse(BaseModel):
    tenant_id: int
    company_name: str
    company_code: str | None
    domain: str | None
    logo: str | None
    tenant_type: TenantType
    default_commission_mode: CommissionMode
    is_active: bool
    feature_flags: dict[str, Any] | None = None
    country_code: str | None = None
    timezone: str | None = None


class SettingsConfigUpdate(BaseModel):
    company_name: str = Field(min_length=2, max_length=255)
    domain: str | None = Field(default=None, max_length=255)
    logo: str | None = Field(default=None, max_length=512)
    tenant_type: TenantType
    default_commission_mode: CommissionMode | None = None
    feature_flags: dict[str, Any] | None = None
    country_code: str | None = Field(default=None, max_length=4)
    timezone: str | None = Field(default=None, max_length=64)


class BackupStatusResponse(BaseModel):
    enabled: bool
    provider: str
    retention_days: int
    last_backup_at: datetime | None
    # Same value as `state` (kept for older clients).
    last_backup_status: str
    last_backup_note: str | None
    # requested | running | completed | failed | unavailable
    state: str = "unavailable"
    requested_at: datetime | None = None
    size_bytes: int | None = None
    checksum_recorded: bool = False
    restore_available: bool = False


class BackupHistoryRow(BaseModel):
    id: int
    created_at: datetime
    status: str
    note: str | None
    initiated_by_user_id: int | None
    # server_backup | tenant_request
    kind: str = "server_backup"
    size_bytes: int | None = None


class SettingsRoleResponse(BaseModel):
    id: int
    tenant_id: int | None
    name: str
    display_name: str
    permissions: dict
    is_system: bool = False

    model_config = {"from_attributes": True}


class SettingsRoleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=2, max_length=128)
    permissions: dict = Field(default_factory=dict)


class SettingsRoleUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=128)
    permissions: dict | None = None


class SettingsUserResponse(BaseModel):
    id: int
    tenant_id: int
    role_id: int
    email: str
    username: str | None
    first_name: str | None
    last_name: str | None
    is_active: bool
    role_name: str
    designation: str | None = None
    authority_class: str | None = None
    is_tenant_super_admin: bool = False
    module_grants: list[str] = Field(default_factory=list)
    employee_id: int | None = None
    employee_label: str | None = None


class SettingsUserCreate(BaseModel):
    role_id: int | None = None
    email: str = Field(min_length=5, max_length=255)
    username: str | None = Field(default=None, min_length=3, max_length=128)
    password: str = Field(min_length=8, max_length=128)
    first_name: str | None = Field(default=None, max_length=128)
    last_name: str | None = Field(default=None, max_length=128)
    is_active: bool = True
    authority_class: str | None = Field(default=None, max_length=16)
    module_grants: list[str] | None = None
    employee_id: int | None = None


class SettingsUserUpdate(BaseModel):
    role_id: int | None = None
    email: str | None = Field(default=None, min_length=5, max_length=255)
    username: str | None = Field(default=None, min_length=3, max_length=128)
    first_name: str | None = Field(default=None, max_length=128)
    last_name: str | None = Field(default=None, max_length=128)
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    authority_class: str | None = Field(default=None, max_length=16)
    module_grants: list[str] | None = None
    employee_id: int | None = None
    clear_employee_link: bool = False


class LinkableEmployeeRow(BaseModel):
    id: int
    employee_code: str
    full_name: str
    designation_title: str | None = None
    label: str


class SettingsAuditLogRow(BaseModel):
    id: int
    tenant_id: int
    user_id: int | None
    username: str | None = None
    full_name: str | None = None
    action: str
    resource: str | None
    details: str | None
    ip_address: str | None = None
    user_agent: str | None = None
    location: str | None = None
    created_at: datetime


class SettingsAuditLogListResponse(BaseModel):
    items: list[SettingsAuditLogRow]
    total: int
    limit: int
    offset: int


class UserLoginSessionRow(BaseModel):
    id: int
    tenant_id: int
    user_id: int
    username: str | None = None
    full_name: str | None = None
    session_id: str
    login_at: datetime
    last_seen_at: datetime
    logout_at: datetime | None = None
    ended_reason: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    device_label: str | None = None
    location: str | None = None
    is_active: bool
    duration_seconds: int
    is_current: bool = False


class UserLoginSessionListResponse(BaseModel):
    items: list[UserLoginSessionRow]
    total: int
    limit: int
    offset: int


class SignOutOtherSessionsResponse(BaseModel):
    access_token: str
    tenant_id: int
    closed_count: int


class SettingsPricingResponse(BaseModel):
    """Current subscription/plan for the tenant (additive fields for freemium)."""
    plan: str = "trial"
    display_name: str = "Trial"
    max_users: int | None = None
    features: list[str] = Field(default_factory=lambda: ["Full access during trial"])
    subscription_status: str | None = None
    plan_version_id: int | None = None
    used_seats: int | None = None
    active_users: int | None = None
    pending_invitations: int | None = None
    max_seats: int | None = None
    billing_country_code: str | None = None
    billing_currency: str | None = None
    payment_instructions: str | None = None
    receiving_account_id: str | None = None
    available_upgrades: list[dict] = Field(default_factory=list)
    pending_payment_requests: list[dict] = Field(default_factory=list)
    entitlements: dict = Field(default_factory=dict)


class SettingsChequeTemplateRow(BaseModel):
    """Stub: one cheque template row."""
    id: int
    name: str
    is_default: bool = False


class SettingsChequeTemplatesListResponse(BaseModel):
    items: list[SettingsChequeTemplateRow]
    total: int

