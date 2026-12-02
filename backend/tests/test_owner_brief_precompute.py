"""Wave 2: owner-brief cache key + rules precompute helper.

Run: docker compose exec -T backend pytest tests/test_owner_brief_precompute.py -q
"""

from __future__ import annotations

from datetime import date

from app.modules.governed_ai.owner_brief_precompute import owner_brief_cache_key


def test_owner_brief_cache_key_stable():
    assert owner_brief_cache_key(42, date(2026, 5, 1)) == "governed_ai:owner_brief:42:2026-05-01"
    assert owner_brief_cache_key(1, date(2026, 1, 2)) != owner_brief_cache_key(2, date(2026, 1, 2))
