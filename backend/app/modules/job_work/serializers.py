"""Response builders for inbound job work."""

from __future__ import annotations

from app.models.customer import Customer
from app.models.job_work import (
    JobWorkBill,
    JobWorkContract,
    JobWorkDeliverable,
    JobWorkDelivery,
    JobWorkDeliveryLine,
    JobWorkMaterial,
    JobWorkMaterialLedger,
    JobWorkReceipt,
)
from app.modules.job_work.money import ZERO, d, q4, s4
from app.modules.job_work.schemas import (
    BillOut,
    ContractDetail,
    ContractListItem,
    DeliverableOut,
    DeliveryLineOut,
    DeliveryOut,
    LedgerOut,
    MaterialOut,
    ReceiptOut,
)


def material_remaining(m: JobWorkMaterial) -> str:
    rem = q4(m.qty_received) - q4(m.qty_consumed) - q4(m.qty_returned)
    if rem < ZERO:
        rem = ZERO
    return s4(rem)


def billable_qty(contract: JobWorkContract) -> str:
    rem = q4(contract.qty_delivered_accepted) - q4(contract.qty_billed)
    if rem < ZERO:
        rem = ZERO
    return s4(rem)


def deliverable_out(row: JobWorkDeliverable) -> DeliverableOut:
    return DeliverableOut(
        id=row.id,
        style_ref=row.style_ref,
        color=row.color,
        size=row.size,
        style_id=row.style_id,
        colorway_id=row.colorway_id,
        order_id=row.order_id,
        qty_ordered=row.qty_ordered,
        qty_produced=row.qty_produced,
        qty_delivered=row.qty_delivered,
        qty_rejected=row.qty_rejected,
        notes=row.notes,
    )


def material_out(
    row: JobWorkMaterial,
    *,
    item_code: str | None = None,
    item_name: str | None = None,
) -> MaterialOut:
    return MaterialOut(
        id=row.id,
        item_id=row.item_id,
        item_code=item_code,
        item_name=item_name,
        style_id=row.style_id,
        colorway_id=row.colorway_id,
        consumption_per_unit=row.consumption_per_unit,
        qty_planned=row.qty_planned,
        qty_received=row.qty_received,
        qty_consumed=row.qty_consumed,
        qty_returned=row.qty_returned,
        qty_remaining=material_remaining(row),
        notes=row.notes,
    )


def list_item(contract: JobWorkContract, customer: Customer | None) -> ContractListItem:
    return ContractListItem(
        id=contract.id,
        contract_no=contract.contract_no,
        customer_id=contract.customer_id,
        customer_name=customer.name if customer else None,
        status=contract.status,
        cm_rate=contract.cm_rate,
        currency=contract.currency,
        do_cutting=bool(contract.do_cutting),
        do_sewing=bool(contract.do_sewing),
        do_finishing=bool(contract.do_finishing),
        qty_ordered_total=contract.qty_ordered_total,
        qty_produced_total=contract.qty_produced_total,
        qty_delivered_accepted=contract.qty_delivered_accepted,
        qty_billed=contract.qty_billed,
        amount_billed=contract.amount_billed,
        amount_received=contract.amount_received,
        contract_date=contract.contract_date,
        created_at=contract.created_at,
    )


def detail_out(
    contract: JobWorkContract,
    *,
    customer: Customer | None,
    deliverables: list[JobWorkDeliverable],
    materials: list[JobWorkMaterial],
    item_labels: dict[int, tuple[str | None, str | None]] | None = None,
    cost_center_label: str | None = None,
    ar_account_label: str | None = None,
    revenue_account_label: str | None = None,
    default_ar_account_label: str | None = None,
    default_revenue_account_label: str | None = None,
    has_active_bills: bool = False,
    linked_order_code: str | None = None,
    linked_style_id: int | None = None,
) -> ContractDetail:
    labels = item_labels or {}
    terms = contract.terms_and_conditions
    if isinstance(terms, list):
        terms_out = [str(x) for x in terms]
    else:
        terms_out = None
    return ContractDetail(
        id=contract.id,
        contract_no=contract.contract_no,
        customer_id=contract.customer_id,
        customer_name=customer.name if customer else None,
        final_customer_id=contract.final_customer_id,
        final_customer_name=contract.final_customer_name,
        master_contract_id=contract.master_contract_id,
        proforma_invoice_id=contract.proforma_invoice_id,
        principal_ud_ref=contract.principal_ud_ref,
        status=contract.status,
        cm_rate=contract.cm_rate,
        currency=contract.currency,
        exchange_rate_default=contract.exchange_rate_default,
        vat_rate_pct=contract.vat_rate_pct,
        do_cutting=bool(contract.do_cutting),
        do_sewing=bool(contract.do_sewing),
        do_finishing=bool(contract.do_finishing),
        location_label=contract.location_label,
        contract_date=contract.contract_date,
        due_date=contract.due_date,
        notes=contract.notes,
        terms_and_conditions=terms_out,
        payment_terms=contract.payment_terms,
        our_signatory_name=contract.our_signatory_name,
        our_signatory_designation=contract.our_signatory_designation,
        principal_signatory_name=contract.principal_signatory_name,
        principal_signatory_designation=contract.principal_signatory_designation,
        contract_signed_date=contract.contract_signed_date,
        cost_center_id=contract.cost_center_id,
        ar_account_id=contract.ar_account_id,
        revenue_account_id=contract.revenue_account_id,
        cost_center_label=cost_center_label,
        ar_account_label=ar_account_label,
        revenue_account_label=revenue_account_label,
        default_ar_account_label=default_ar_account_label,
        default_revenue_account_label=default_revenue_account_label,
        has_active_bills=has_active_bills,
        linked_order_id=contract.linked_order_id,
        linked_order_code=linked_order_code,
        linked_style_id=linked_style_id,
        qty_ordered_total=contract.qty_ordered_total,
        qty_produced_total=contract.qty_produced_total,
        qty_delivered_accepted=contract.qty_delivered_accepted,
        qty_rejected_total=contract.qty_rejected_total,
        qty_billed=contract.qty_billed,
        amount_billed=contract.amount_billed,
        amount_received=contract.amount_received,
        billable_qty=billable_qty(contract),
        deliverables=[deliverable_out(x) for x in deliverables],
        materials=[
            material_out(
                x,
                item_code=labels.get(x.item_id, (None, None))[0],
                item_name=labels.get(x.item_id, (None, None))[1],
            )
            for x in materials
        ],
        created_at=contract.created_at,
        updated_at=contract.updated_at,
    )


def ledger_out(row: JobWorkMaterialLedger) -> LedgerOut:
    return LedgerOut(
        id=row.id,
        material_id=row.material_id,
        movement_kind=row.movement_kind,
        qty=s4(d(row.qty)),
        doc_no=row.doc_no,
        movement_date=row.movement_date,
        note=row.note,
        created_at=row.created_at,
    )


def delivery_out(row: JobWorkDelivery, lines: list[JobWorkDeliveryLine]) -> DeliveryOut:
    return DeliveryOut(
        id=row.id,
        delivery_no=row.delivery_no,
        delivery_date=row.delivery_date,
        reference_doc=row.reference_doc,
        notes=row.notes,
        qty_delivered=row.qty_delivered,
        qty_rejected=row.qty_rejected,
        qty_accepted=row.qty_accepted,
        lines=[
            DeliveryLineOut(
                id=ln.id,
                deliverable_id=ln.deliverable_id,
                style_ref=ln.style_ref,
                color=ln.color,
                size=ln.size,
                qty_delivered=ln.qty_delivered,
                qty_rejected=ln.qty_rejected,
            )
            for ln in lines
        ],
        created_at=row.created_at,
    )


def bill_out(
    row: JobWorkBill,
    *,
    voucher_number: str | None = None,
    reverse_voucher_number: str | None = None,
    ar_bill_no: str | None = None,
) -> BillOut:
    return BillOut(
        id=row.id,
        bill_no=row.bill_no,
        bill_date=row.bill_date,
        qty_billed=row.qty_billed,
        cm_rate=row.cm_rate,
        currency=row.currency,
        exchange_rate=row.exchange_rate,
        vat_rate_pct=row.vat_rate_pct,
        vat_amount=row.vat_amount,
        net_amount=row.net_amount,
        gross_amount=row.gross_amount,
        amount_received=row.amount_received,
        status=row.status,
        voucher_id=row.voucher_id,
        voucher_number=voucher_number,
        reverse_voucher_id=row.reverse_voucher_id,
        reverse_voucher_number=reverse_voucher_number,
        outstanding_bill_id=row.outstanding_bill_id,
        ar_bill_no=ar_bill_no,
        notes=row.notes,
        created_at=row.created_at,
    )


def receipt_out(
    row: JobWorkReceipt,
    *,
    voucher_number: str | None = None,
    cash_account_label: str | None = None,
) -> ReceiptOut:
    return ReceiptOut(
        id=row.id,
        bill_id=row.bill_id,
        receipt_no=row.receipt_no,
        receipt_date=row.receipt_date,
        amount=row.amount,
        currency=row.currency,
        exchange_rate=row.exchange_rate,
        cash_or_bank_account_id=row.cash_or_bank_account_id,
        cash_account_label=cash_account_label,
        status=row.status,
        voucher_id=row.voucher_id,
        voucher_number=voucher_number,
        notes=row.notes,
        created_at=row.created_at,
    )
