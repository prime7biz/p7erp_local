"""Enterprise AI SEC-08: maker-checker and MCP tenant binding.

Maker-checker
-------------
``assert_maker_checker(actor_user_id, approver_user_id)`` raises ``MakerCheckerError`` when the same user
would both propose and approve an AI-assisted decision (or when either id is missing).

MCP / external tool tenant binding (documentation of the rule, enforced by callers)
----------------------------------------------------------------------------------
Any tool server (MCP or otherwise) that talks to Prime7 on behalf of an AI agent MUST:
1. Take the tenant from the authenticated session / token, never from a model-supplied argument
   (``parse_tool_arguments`` already drops ``tenant_id``).
2. Call ``assert_tenant_bound(session_tenant_id, requested_tenant_id)`` when a tenant id is present in the
   request at all; a mismatch is an error and must look like "not found" to the caller.
3. Run the DB work under ``bind_session_tenant`` (RLS) so a bug cannot read another tenant's rows.
"""

from __future__ import annotations


class MakerCheckerError(PermissionError):
    pass


class TenantBindError(PermissionError):
    pass


def assert_maker_checker(actor_user_id: int | None, approver_user_id: int | None) -> None:
    if actor_user_id is None or approver_user_id is None:
        raise MakerCheckerError("Both a proposer and an approver are required.")
    if int(actor_user_id) == int(approver_user_id):
        raise MakerCheckerError("The person who proposed a decision cannot approve it.")


def assert_tenant_bound(session_tenant_id: int | None, requested_tenant_id: int | None) -> None:
    """Allow ``requested_tenant_id`` None (use the session tenant); otherwise it must match exactly."""
    if session_tenant_id is None:
        raise TenantBindError("No tenant is bound to this session.")
    if requested_tenant_id is not None and int(requested_tenant_id) != int(session_tenant_id):
        raise TenantBindError("Not found.")
