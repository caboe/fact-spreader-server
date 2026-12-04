"""Opaque, HMAC-bound change-feed cursors (PROTOCOL §17.4).

A cursor encodes the last imported ``seq`` and the caller's ``instance_id``, signed with a
key derived from ``APP_SECRET_KEY``. It is not an enumerable global sequence, cannot be
reused by another peer and expires only with the secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

from app.core.config import Settings
from app.core.errors import AppError

CURSOR_CONTEXT = b"fcp-fed/1:cursor"


def _mac(settings: Settings, payload: bytes) -> bytes:
    return hmac.new(
        settings.secret_material, CURSOR_CONTEXT + b":" + payload, hashlib.sha256
    ).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def encode_cursor(settings: Settings, *, instance_id: str, seq: int) -> str:
    payload = json.dumps(
        {"i": instance_id, "s": seq}, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return f"{_b64(payload)}.{_b64(_mac(settings, payload))}"


def decode_cursor(settings: Settings, *, instance_id: str, cursor: str) -> int:
    """Return the sequence number or raise ``400 invalid_cursor``."""
    try:
        payload_b64, mac_b64 = cursor.split(".", 1)
        payload = _unb64(payload_b64)
        supplied = _unb64(mac_b64)
    except (ValueError, AttributeError) as exc:
        raise _invalid() from exc
    if not hmac.compare_digest(supplied, _mac(settings, payload)):
        raise _invalid()
    try:
        data = json.loads(payload)
        bound_instance = str(data["i"])
        seq = int(data["s"])
    except (ValueError, KeyError, TypeError) as exc:
        raise _invalid() from exc
    if bound_instance != instance_id or seq < 0:
        raise _invalid()
    return seq


def cursor_position(settings: Settings, *, instance_id: str, cursor: str | None) -> int | None:
    """Best-effort position for the admin view; an invalid cursor is simply unknown."""
    if not cursor:
        return None
    try:
        return decode_cursor(settings, instance_id=instance_id, cursor=cursor)
    except AppError:
        return None


def _invalid() -> AppError:
    return AppError(400, "invalid_cursor", "The change cursor is invalid.")
