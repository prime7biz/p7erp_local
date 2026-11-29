"""New effective-dated wage schedule version (HR figures from the circular). Pure API + DB tests.

Run: docker compose exec backend pytest tests/test_hr_bd_wage_schedule_version.py -q
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.modules.hr_localization.rules_service import effective_rules
from tests.bd_hr_fixtures import api_client
from tests.merch_fixtures import create_merch_tenant_with_user

BD = "/api/v1/hr/localization/bd-rmg"
NEW_FROM = "2026-12-01"
CIRCULAR = "Test circular: minimum wage schedule (HR entry)"


async def _setup(db, *, role_name="manager"):
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"hr.access": True})
    role.name = "manager"
    await db.commit()
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{BD}/apply")).status_code == 200
        rs_id = (await c.post(f"{BD}/rules/seed-official")).json()["rule_set"]["id"]
        assert (await c.post(f"{BD}/rules/{rs_id}/approve")).status_code == 200
    role.name = role_name
    await db.commit()
    await db.refresh(tenant)
    return tenant, user, role, rs_id


async def _rates(c, rs_id):
    return (await c.get(f"{BD}/rules/{rs_id}")).json()["rates"]


def _rows(rates, bump=Decimal("1000")):
    """HR-style figures: every grade up by the same amount, gross recomputed so it adds up."""
    out = []
    for r in rates:
        basic = Decimal(r["basic"]) + bump
        house, medical = Decimal(r["house_rent"]), Decimal(r["medical"])
        transport, food, other = Decimal(r["transport"]), Decimal(r["food"]), Decimal(r["other_allowance"])
        gross = basic + house + medical + transport + food + other
        out.append(
            {
                "rate_code": r["rate_code"],
                "basic": str(basic),
                "house_rent": str(house),
                "medical": str(medical),
                "transport": str(transport),
                "food": str(food),
                "gross": str(gross),
            }
        )
    return out


def _body(rows, effective_from=NEW_FROM, circular=CIRCULAR):
    return {"effective_from": effective_from, "circular_reference": circular, "rates": rows}


@pytest.mark.asyncio
async def test_new_version_is_a_draft_copy_and_the_2023_set_is_unchanged(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        before = await _rates(c, rs_2023)
        r = await c.post(f"{BD}/rules/new-version", json=_body(_rows(before)))
        assert r.status_code == 201, r.text
        draft = r.json()
        assert draft["status"] == "DRAFT"
        assert draft["effective_from"] == NEW_FROM
        assert draft["source_refs"]["copied_from_rule_set_id"] == rs_2023
        after = await _rates(c, rs_2023)
        assert after == before, "the approved 2023 grade rows must not change"
        listed = (await c.get(f"{BD}/rules")).json()
        old = next(x for x in listed if x["id"] == rs_2023)
        assert old["status"] == "APPROVED" and old["effective_to"] is None


@pytest.mark.asyncio
async def test_figures_must_add_up_to_gross(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = _rows(await _rates(c, rs_2023))
        rows[0]["gross"] = str(Decimal(rows[0]["gross"]) + Decimal("1"))
        r = await c.post(f"{BD}/rules/new-version", json=_body(rows))
        assert r.status_code == 400
        assert "basic + allowances" in r.json()["detail"]


@pytest.mark.asyncio
async def test_grades_must_not_pay_more_as_the_number_goes_up(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = _rows(await _rates(c, rs_2023))
        g2 = next(r for r in rows if r["rate_code"] == "W-G2")
        g1 = next(r for r in rows if r["rate_code"] == "W-G1")
        # Grade 2 pays more basic than Grade 1; gross is recomputed so only the grade order is wrong.
        g2["basic"] = str(Decimal(g1["basic"]) + Decimal("500"))
        g2["gross"] = str(
            Decimal(g2["basic"]) + Decimal(g2["house_rent"]) + Decimal(g2["medical"])
            + Decimal(g2["transport"]) + Decimal(g2["food"])
        )
        r = await c.post(f"{BD}/rules/new-version", json=_body(rows))
        assert r.status_code == 400
        assert "W-G2 must not pay more than W-G1" in r.json()["detail"]


@pytest.mark.asyncio
async def test_effective_date_must_be_the_first_of_a_month(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = _rows(await _rates(c, rs_2023))
        r = await c.post(f"{BD}/rules/new-version", json=_body(rows, effective_from="2026-12-15"))
        assert r.status_code == 400
        assert "1st of a month" in r.json()["detail"]


@pytest.mark.asyncio
async def test_effective_date_must_be_after_the_approved_schedule(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = _rows(await _rates(c, rs_2023))
        r = await c.post(f"{BD}/rules/new-version", json=_body(rows, effective_from="2023-12-01"))
        assert r.status_code == 400
        assert "must be after" in r.json()["detail"]


@pytest.mark.asyncio
async def test_every_grade_of_the_schedule_must_be_given(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = [r for r in _rows(await _rates(c, rs_2023)) if r["rate_code"] != "E-G4"]
        r = await c.post(f"{BD}/rules/new-version", json=_body(rows))
        assert r.status_code == 400
        assert "Missing grade(s): E-G4" in r.json()["detail"]


@pytest.mark.asyncio
async def test_a_second_version_with_the_same_start_date_is_refused(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = _rows(await _rates(c, rs_2023))
        assert (await c.post(f"{BD}/rules/new-version", json=_body(rows))).status_code == 201
        r = await c.post(f"{BD}/rules/new-version", json=_body(rows))
        assert r.status_code == 409


@pytest.mark.asyncio
async def test_clerk_cannot_create_a_version(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db, role_name="clerk")
    async with api_client(db, tenant, user) as c:
        r = await c.post(f"{BD}/rules/new-version", json=_body(_rows(await _rates(c, rs_2023))))
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_another_tenant_cannot_edit_a_draft(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    other, other_user, _, _ = await _setup(db)
    async with api_client(db, tenant, user) as c:
        rows = _rows(await _rates(c, rs_2023))
        draft = (await c.post(f"{BD}/rules/new-version", json=_body(rows))).json()
    async with api_client(db, other, other_user) as c:
        r = await c.put(f"{BD}/rules/{draft['id']}/draft", json={"circular_reference": CIRCULAR, "rates": rows})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_draft_can_be_edited_but_approved_figures_cannot(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        base = _rows(await _rates(c, rs_2023))
        draft = (await c.post(f"{BD}/rules/new-version", json=_body(base))).json()
        edited = _rows(await _rates(c, rs_2023), bump=Decimal("1500"))
        r = await c.put(f"{BD}/rules/{draft['id']}/draft", json={"circular_reference": "Corrected circular ref", "rates": edited})
        assert r.status_code == 200, r.text
        assert r.json()["source_refs"]["circular_reference"] == "Corrected circular ref"
        assert (await c.post(f"{BD}/rules/{draft['id']}/approve")).status_code == 200
        r = await c.put(f"{BD}/rules/{draft['id']}/draft", json={"circular_reference": CIRCULAR, "rates": edited})
        assert r.status_code == 409


@pytest.mark.asyncio
async def test_approval_ends_the_2023_set_the_day_before_and_rates_switch_on_the_date(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    async with api_client(db, tenant, user) as c:
        before = await _rates(c, rs_2023)
        draft = (await c.post(f"{BD}/rules/new-version", json=_body(_rows(before)))).json()
        assert (await c.post(f"{BD}/rules/{draft['id']}/approve")).status_code == 200
        old = (await c.get(f"{BD}/rules/{rs_2023}")).json()
        assert old["effective_to"] == "2026-11-30"
        assert await _rates(c, rs_2023) == before, "rate rows of the old schedule are never edited"

    await db.commit()
    before_date = await effective_rules(db, tenant.id, date(2026, 11, 30))
    on_date = await effective_rules(db, tenant.id, date(2026, 12, 1))
    assert before_date.rule_set.id == rs_2023
    assert on_date.rule_set.id == draft["id"]
