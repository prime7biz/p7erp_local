"""Build a tenant's data export ZIP: UTF-8 CSV files + manifest.json.

Safety rules:
- Only rows with this ``tenant_id`` are read (tables without tenant_id are skipped).
- Columns that look like secrets are never written (see ``is_denied_column``).
- Text cells that start with = + - @ are prefixed with a quote (CSV formula injection).
- HR tables are exported only when the requester has the matching HR permission.
- Nothing is deleted; this is a read-only copy.
"""

from __future__ import annotations

import csv
import io
import json
import secrets
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Numeric, Table, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.storage import get_media_root
from app.database import Base

MAX_ROWS_PER_TABLE = 200_000
PAGE_SIZE = 2000

# (csv file name, table name). Missing tables are recorded in the manifest, never fatal.
BUSINESS_TABLES: tuple[tuple[str, str], ...] = (
    ("customers", "customers"),
    ("vendors", "vendors"),
    ("items", "items"),
    ("styles", "garment_styles"),
    ("inquiries", "inquiries"),
    ("quotations", "quotations"),
    ("orders", "orders"),
    ("purchase_orders", "purchase_orders"),
    ("grns", "goods_receiving"),
    ("grn_items", "goods_receiving_items"),
    ("master_contracts", "master_contracts"),
    ("proforma_invoices", "proforma_invoices"),
    ("btb_lcs", "btb_lcs"),
    ("export_cases", "export_cases"),
    ("account_groups", "account_groups"),
    ("chart_of_accounts", "chart_of_accounts"),
    ("vouchers", "vouchers"),
    ("voucher_lines", "voucher_lines"),
)

# HR tables and the columns that need an extra permission.
HR_TABLE = ("hr_employees", "hr_employees")
HR_PAYROLL_COLUMNS = frozenset(
    {
        "bank_account_name", "bank_account_number", "bank_name", "bank_branch", "bank_routing_no",
        "salary_payment_method", "mobile_is_bkash",
    }
)
HR_IDENTITY_COLUMNS = frozenset(
    {
        "national_id", "birth_registration_no", "father_name", "mother_name", "spouse_name", "religion",
        "date_of_birth", "blood_group", "marital_status",
    }
)

_DENY_PARTS = ("password", "totp", "secret", "token", "api_key", "hash", "private_key", "device_pin", "device_key")
# Exact names that would otherwise slip past the substring denylist (e.g. attendance device PINs).
_DENY_EXACT = frozenset(
    {
        "attendance_device_pin",
        "device_pin",
        "device_api_key",
        "device_secret",
    }
)


def is_denied_column(name: str) -> bool:
    """Secret-looking columns are never exported."""
    n = name.lower()
    if n in _DENY_EXACT:
        return True
    return any(part in n for part in _DENY_PARTS)


def path_inside_dir(path: Path, expected_dir: Path) -> bool:
    """True when ``path`` resolves strictly under ``expected_dir`` (not a prefix-sibling)."""
    try:
        resolved = path.resolve()
        base = expected_dir.resolve()
        return resolved.is_relative_to(base)
    except (OSError, ValueError, RuntimeError):
        return False


def safe_csv_cell(value: Any) -> Any:
    """Neutralise spreadsheet formulas in text; keep numbers/dates readable."""
    if value is None:
        return ""
    if isinstance(value, (Decimal, int, float, bool)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _export_columns(table: Table, *, allow_payroll: bool, allow_identity: bool) -> list[str]:
    cols: list[str] = []
    for name in table.c.keys():
        if is_denied_column(name):
            continue
        if table.name == HR_TABLE[1]:
            if name in HR_PAYROLL_COLUMNS and not allow_payroll:
                continue
            if name in HR_IDENTITY_COLUMNS and not allow_identity:
                continue
        cols.append(name)
    return cols


async def _write_table_csv(
    db: AsyncSession,
    zf: zipfile.ZipFile,
    *,
    file_stem: str,
    table: Table,
    tenant_id: int,
    columns: list[str],
) -> int:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    pk = list(table.primary_key.columns)
    order_col = pk[0] if pk else table.c[columns[0]]
    selected = [table.c[c] for c in columns]
    written = 0
    offset = 0
    while written < MAX_ROWS_PER_TABLE:
        rows = (
            await db.execute(
                select(*selected)
                .where(table.c.tenant_id == tenant_id)
                .order_by(order_col)
                .offset(offset)
                .limit(PAGE_SIZE)
            )
        ).all()
        if not rows:
            break
        for row in rows:
            writer.writerow([safe_csv_cell(v) for v in row])
        written += len(rows)
        offset += PAGE_SIZE
    zf.writestr(f"{file_stem}.csv", buf.getvalue().encode("utf-8-sig"))
    return written


async def _write_stock_summary(db: AsyncSession, zf: zipfile.ZipFile, tenant_id: int) -> int:
    table = Base.metadata.tables.get("stock_movements")
    if table is None or "tenant_id" not in table.c:
        return 0
    rows = (
        await db.execute(
            select(
                table.c.item_id,
                table.c.warehouse_id,
                table.c.movement_type,
                func.sum(table.c.quantity),
                # movement_value is stored as text: only add up clean numbers.
                func.sum(
                    case(
                        (table.c.movement_value.op("~")(r"^-?[0-9]+(\.[0-9]+)?$"), cast(table.c.movement_value, Numeric(24, 4))),
                        else_=None,
                    )
                ),
            )
            .where(table.c.tenant_id == tenant_id)
            .group_by(table.c.item_id, table.c.warehouse_id, table.c.movement_type)
            .order_by(table.c.item_id, table.c.warehouse_id, table.c.movement_type)
            .limit(MAX_ROWS_PER_TABLE)
        )
    ).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["item_id", "warehouse_id", "movement_type", "total_quantity", "total_value"])
    for row in rows:
        writer.writerow([safe_csv_cell(v) for v in row])
    zf.writestr("stock_summary.csv", buf.getvalue().encode("utf-8-sig"))
    return len(rows)


def export_directory(tenant_id: int) -> Path:
    return get_media_root() / str(tenant_id) / "tenant_exports"


def new_private_file_name() -> str:
    """Unguessable random name; never derived from tenant data."""
    return f"{secrets.token_urlsafe(32)}.zip"


async def build_export_zip(
    db: AsyncSession,
    *,
    tenant_id: int,
    target_path: Path,
    allow_hr_payroll: bool,
    allow_hr_identity: bool,
) -> dict[str, Any]:
    """Write the ZIP to ``target_path`` and return the manifest dict."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "tenant_id": tenant_id,
        "files": {},
        "skipped": {},
        "hr_payroll_columns_included": bool(allow_hr_payroll),
        "hr_identity_columns_included": bool(allow_hr_identity),
        "max_rows_per_table": MAX_ROWS_PER_TABLE,
    }
    plan = list(BUSINESS_TABLES)
    if allow_hr_payroll or allow_hr_identity:
        plan.append(("hr_employees", HR_TABLE[1]))
    else:
        manifest["skipped"]["hr_employees"] = "requires hr.payroll.manage or hr.identity.manage"

    with zipfile.ZipFile(target_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for stem, table_name in plan:
            table = Base.metadata.tables.get(table_name)
            if table is None:
                manifest["skipped"][stem] = "table not found"
                continue
            if "tenant_id" not in table.c:
                manifest["skipped"][stem] = "no tenant_id column"
                continue
            columns = _export_columns(table, allow_payroll=allow_hr_payroll, allow_identity=allow_hr_identity)
            if not columns:
                manifest["skipped"][stem] = "no exportable columns"
                continue
            count = await _write_table_csv(
                db, zf, file_stem=stem, table=table, tenant_id=tenant_id, columns=columns
            )
            manifest["files"][f"{stem}.csv"] = {"rows": count, "columns": columns}
        count = await _write_stock_summary(db, zf, tenant_id)
        manifest["files"]["stock_summary.csv"] = {"rows": count}
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    return manifest
