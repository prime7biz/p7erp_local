# Outbound webhooks — live ops note

**Flag:** `outbound_webhooks_v1` (default OFF, strict `true`).  
**UI:** Settings → Outbound webhooks (after Configuration enables the switch).  
**Catalog:** `order.confirmed`, `bom.frozen`, `po.issued`, `grn.posted`, `shipment.dispatched`, `voucher.posted` — see `/integrations`.

## Celery worker required for retries

Delivery rows are written in Postgres as `PENDING` when an event fires. The Celery task `integrations.outbound_webhook_deliver` POSTs to the customer HTTPS URL with HMAC header `X-Prime7-Signature`.

| Environment | Requirement |
|-------------|-------------|
| Local Docker | `docker compose up` includes `worker` (or start it). Without worker, rows stay PENDING until a worker processes them. |
| Production | Compose service **`worker` must be running** (same as payroll jobs / other Celery tasks). Deploy script starts worker after drain. |

**Check:**

```bash
docker compose -f docker-compose.prod.yml ps worker
docker compose -f docker-compose.prod.yml logs worker --tail 100 | grep outbound_webhook
```

**Manual retry (ops):** re-queue via Celery call for a delivery id only if you have an internal admin path; prefer fixing the receiver URL and waiting for backoff (1m, 2m, 4m… up to 5 attempts).

## Security

- Prefer HTTPS targets.  
- Rotate secrets from Settings (rotate_secret).  
- Never log full payloads with secrets.  
- Tenant isolation: endpoints and deliveries are `tenant_id` scoped + RLS when RLS is on.
