"""Enterprise AI Phase 2: cache version outbox.

ERP writers can call ``bump_module_version`` (same transaction as their write) to say "module X changed
for tenant T". The spec cache folds ``get_module_version`` into its key, so stale answers stop matching
without scanning Redis. Nothing calls this automatically yet; wiring writers is a later, per-module step.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_enterprise import AiCacheModuleVersion, AiCacheVersionOutbox

logger = logging.getLogger(__name__)


def _clean_module(module: str) -> str:
    return (module or "").strip().lower()[:64]


async def get_module_version(db: AsyncSession, tenant_id: int, module: str) -> int:
    row = (
        await db.execute(
            select(AiCacheModuleVersion.version).where(
                AiCacheModuleVersion.tenant_id == tenant_id,
                AiCacheModuleVersion.module == _clean_module(module),
            )
        )
    ).scalar_one_or_none()
    return int(row or 0)


async def bump_module_version(db: AsyncSession, tenant_id: int, module: str) -> int:
    """Increment the module version and append an outbox row. Caller commits."""
    mod = _clean_module(module)
    stmt = (
        pg_insert(AiCacheModuleVersion)
        .values(tenant_id=tenant_id, module=mod, version=1)
        .on_conflict_do_update(
            index_elements=["tenant_id", "module"],
            set_={"version": AiCacheModuleVersion.version + 1},
        )
        .returning(AiCacheModuleVersion.version)
    )
    new_version = int((await db.execute(stmt)).scalar_one())
    db.add(AiCacheVersionOutbox(tenant_id=tenant_id, module=mod, version_counter=new_version))
    return new_version
