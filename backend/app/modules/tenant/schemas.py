from pydantic import BaseModel, Field

from app.models import TenantType


class TenantCreate(BaseModel):
    name: str
    domain: str | None = None
    tenant_type: TenantType = TenantType.both
    phone: str | None = None
    address: str | None = None
    country_code: str | None = Field(default=None, max_length=4)
    base_currency: str | None = Field(default=None, max_length=10)
    timezone: str | None = Field(default=None, max_length=64)
    factory_profile: str | None = Field(default=None, max_length=32)
    plan_code: str | None = Field(default=None, max_length=64)
    # Milestone 3: preferred company login slug (claimed for Free BH; requested-only for pending factory).
    login_subdomain: str | None = Field(default=None, max_length=40)


class TenantResponse(BaseModel):
    id: int
    name: str
    domain: str | None
    tenant_type: TenantType
    company_code: str | None
    is_active: bool
    # Only returned by POST /tenants: one-time key the creator sends as bootstrap_key when
    # registering the first (admin) user of this tenant.
    bootstrap_token: str | None = None
    activation_status: str | None = None
    country_code: str | None = None
    base_currency: str | None = None

    model_config = {"from_attributes": True}
