"""Minimal merchandising document PDFs (reportlab) for mobile Save PDF / Share."""

from __future__ import annotations

import io
from typing import Any, Sequence

from app.models import Tenant


def render_simple_doc_pdf(
    *,
    tenant: Tenant,
    title: str,
    lines: Sequence[tuple[str, Any]],
) -> bytes:
    return render_sectioned_doc_pdf(
        tenant=tenant,
        title=title,
        sections=[("Details", list(lines))],
    )


def render_sectioned_doc_pdf(
    *,
    tenant: Tenant,
    title: str,
    sections: Sequence[tuple[str, Sequence[tuple[str, Any]]]],
) -> bytes:
    """Multi-section PDF (header + named sections). Used by Tech Pack export."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 20 * mm
    company = (tenant.name or "Company").strip()
    c.setFont("Helvetica-Bold", 14)
    c.drawString(20 * mm, y, company[:90])
    y -= 8 * mm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(20 * mm, y, title[:90])
    y -= 10 * mm

    def _ensure_space(need_mm: float = 14) -> None:
        nonlocal y
        if y < need_mm * mm:
            c.showPage()
            y = height - 20 * mm

    for section_title, lines in sections:
        _ensure_space(20)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(20 * mm, y, (section_title or "Section")[:90])
        y -= 7 * mm
        c.setFont("Helvetica", 10)
        if not lines:
            _ensure_space()
            c.drawString(22 * mm, y, "—")
            y -= 6 * mm
            continue
        for label, value in lines:
            _ensure_space()
            text = f"{label}: {value if value not in (None, '') else '—'}"
            # Wrap long lines roughly by character budget.
            chunk = text[:110]
            c.drawString(22 * mm, y, chunk)
            y -= 5.5 * mm
            rest = text[110:]
            while rest:
                _ensure_space()
                c.drawString(24 * mm, y, rest[:108])
                y -= 5.5 * mm
                rest = rest[108:]
        y -= 3 * mm

    c.showPage()
    c.save()
    return buf.getvalue()
