# AI guard test pack (P0-4)

Doc 07 asked for `tests/ai/test_guard_*.py`. First slice (2026-12-02):

| Guard | File(s) |
|-------|---------|
| Tenant bind / MCP tenant match | `test_guard_tenant.py` (this folder) |
| Permission fail-closed (finance/HR) | `../test_ai_permissions_fail_closed.py` |
| Commit / approval token gate | `../test_ai_approval_hardening.py` |
| Rate-limit memory path + bucket key | `../test_ai_wave0_screen_and_pi.py`, `test_guard_rate_and_circuit.py` |
| Circuit breaker memory path | `test_guard_rate_and_circuit.py` |
| MCP writes stay SIMULATION / L4 blocked | `../test_ai_wave3_platform_guards.py` |
| MCP permission + `.write` fail-closed | `../test_mcp_wave3_closeout.py` |
| Offline eval T6/T7 | `eval/` |

Still optional later: Redis rate-limit integration against a live Redis, full per-tool permission matrix, paid-LLM tenant required (already in `../test_paid_llm_tenant_required.py`).
