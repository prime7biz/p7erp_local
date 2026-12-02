"""Offline AI eval runner.

Usage (Docker)::

    docker compose exec backend python -m tests.ai.eval.run_eval

Exit code 0 when every scenario passes. Does not call live LLM providers.
"""

from __future__ import annotations

import asyncio
import sys

from tests.ai.eval.harness import run_all


async def _main() -> int:
    results = await run_all()
    failed = 0
    for row in results:
        mark = "PASS" if row.ok else "FAIL"
        if not row.ok:
            failed += 1
        print(f"[{mark}] {row.id}: {row.title} — {row.detail}")
    print(f"\n{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
