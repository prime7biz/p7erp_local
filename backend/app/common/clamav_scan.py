"""Shared ClamAV INSTREAM scanner (HR secure files + AI knowledge uploads).

When ``HR_CLAMAV_HOST`` (settings ``hr_clamav_host``) is empty, scanning is a no-op.
When the host is set: connection failures and non-clean replies fail closed (503);
infected files return 400.
"""

from __future__ import annotations

import logging
import socket
import struct

from fastapi import HTTPException, status

from app.config import get_settings

logger = logging.getLogger(__name__)


def clamav_scan_bytes(data: bytes, *, log_prefix: str = "clamav") -> None:
    """Scan ``data`` with ClamAV when a scanner host is configured.

    Clean replies must contain ``OK`` and must not contain ``FOUND``.
    Any other reply (empty, ERROR, truncated) fails closed with 503.
    """
    host = (getattr(get_settings(), "hr_clamav_host", "") or "").strip()
    if not host:
        return
    name, _, port = host.partition(":")
    try:
        with socket.create_connection((name, int(port or 3310)), timeout=15) as sock:
            sock.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                chunk = data[i : i + 65536]
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.sendall(struct.pack("!L", 0))
            reply = sock.recv(4096).decode(errors="replace")
    except OSError as exc:
        logger.warning("%s_scan_unavailable: %s", log_prefix, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File scanner unavailable; try again later",
        ) from exc
    cleaned = (reply or "").strip()
    if "FOUND" in cleaned:
        logger.warning("%s_infected: %s", log_prefix, cleaned)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File rejected by the virus scanner",
        )
    # ClamAV INSTREAM success looks like "stream: OK" — require OK, fail closed otherwise.
    if "OK" not in cleaned:
        logger.warning("%s_scan_unclear_reply: %s", log_prefix, cleaned[:200])
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File scanner returned an unclear result; try again later",
        )
