# AI-assisted document → form autofill

Stateless extraction: uploaded files are **not** stored on disk or in the database. Bytes are processed in memory and discarded.

## API (authenticated, tenant-scoped)

Base path: `/api/v1/ai-extract` (same prefix as other v1 routes).

| Method | Path | Body | Response |
|--------|------|------|----------|
| `POST` | `/customer-form` | `multipart/form-data` field `file` | `CustomerExtractionResponse` |
| `POST` | `/inquiry-form` | `multipart/form-data` field `file` | `InquiryExtractionResponse` |
| `POST` | `/lc` | `multipart/form-data` field `file` | `LcExtractionResponse` (permission `ai.lc_extract`) |
| `POST` | `/pi` | `multipart/form-data` field `file` | `PiExtractionResponse` (permission `ai.pi_extract`) |
| `POST` | `/shipping-doc` | `multipart/form-data` field `file` | `ShippingDocExtractionResponse` (permission `ai.shipping_extract`) |
| `POST` | `/hr/cv` | `multipart/form-data` field `file` | `HrDocExtractionResponse` (HR OCR flag + `ai.hr_extract`) |
| `POST` | `/hr/national-id` | `multipart/form-data` field `file` | `HrDocExtractionResponse` |
| `POST` | `/hr/medical-certificate` | `multipart/form-data` field `file` | `HrDocExtractionResponse` |
| `POST` | `/hr/birth-certificate` | `multipart/form-data` field `file` | `HrDocExtractionResponse` |

**Allowed types:** `image/png`, `image/jpeg`, `image/jpg`, `image/webp`, `application/pdf`  
**Max size:** 10 MB  
**Rate limit:** Uses the same **heavy** bucket as `ai-tool` (`ai_rate_limit_heavy_per_window`).

### Provider

Outside automated tests, `_get_provider()` in `backend/app/modules/ai_extract/service.py` returns **`GeminiExtractionProvider`** (it returns a clear “unavailable” warning when Gemini is not configured). The **`StubExtractionProvider`** is used only when `APP_ENV` is `test`/`testing` or `PYTEST_CURRENT_TEST` is set.

### Response shapes (summary)

- **Customer:** `success`, `document_type`, `fields` (map of field key → `{ value, confidence, source_text? }`), `unmapped_text[]`, `warnings[]`, `duplicate_warnings[]` (possible existing customers by email/name).
- **Inquiry:** same idea plus `items[]` (garment lines), `candidate_matches` (`customer` / `style` ranked suggestions from master data).
- **PI:** after extraction, string field values, `source_text`, and `unmapped_text` are passed through `redact_pii_for_external_provider` (emails / phones / cards). Raw PDF/image bytes sent to multimodal vision **cannot** be regex-redacted before upload — keep access behind `ai.pi_extract`.

## Frontend

| Area | Location |
|------|----------|
| Customer / vendor | `CustomerCreatePage`, `CustomerEditPage`, vendor create/edit flows |
| Inquiry | `InquiryCreatePage`, Inquiry Workbench (`InquiryWorkbenchPage`) |
| Quotation / logistics | quotation workspace + logistics shipping where wired |
| Commercial PI / LC / BTB | `ProformaInvoiceFormPage` (PI), `MasterContractsPage` (LC), `BtbLcsPage` (BTB LC import) — review-then-apply only |
| GRN shipping doc | `GoodsReceivingPage` — BL/AWB/packing-list extract into header fields (challan / invoice / vehicle / notes / date) |
| HR OCR | HR employee workspace / onboarding capture cards (flag-gated) |
| Reusable widgets | `frontend/src/components/ai-extract/` |
| Hooks | `frontend/src/hooks/useDocumentExtraction.ts`, `useCommercialDocExtraction.ts` |
| Types + helpers | `frontend/src/types/extraction.ts`, `frontend/src/utils/extractionHelpers.ts` |
| API client | `api.extractCustomerForm`, `api.extractInquiryForm`, `api.extractPiDocument`, `api.extractLcDocument`, `api.extractShippingDocument`, HR extract helpers |

**Governed rule:** extraction never auto-saves and never auto-posts. Numbers on MSC vs PI amount checks use the Decimal ERP discrepancy service (`GET /commercial/master-contracts/{id}/discrepancy-check`), not the LLM.

## Manual test checklist

1. Log in, select tenant, open **New customer**.
2. Upload a small PNG/JPEG/PDF → **Extract data** → review panel shows fields; apply one field → input gets left-border highlight.
3. **Clear imported data** clears extraction state (form values stay unless user changed them).
4. Open **New inquiry** → upload file → suggested customer/style buttons set IDs without auto-creating records.
5. Open **BTB LCs** / **Goods receiving** → upload LC or shipping doc → review/apply only; Save / Create still requires the normal button.
6. **Save** only persists when using the normal Save button (extraction never auto-saves).
