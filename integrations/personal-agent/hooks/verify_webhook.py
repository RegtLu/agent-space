"""Verify HMAC-SHA256 signatures on Agent Space (`X-ANet-Signature`) async task webhooks."""
from __future__ import annotations

import hashlib
import hmac
import time


def verify_anet_webhook(raw_body: bytes, secret: str, timestamp_header: str,
                        signature_header: str, *, max_skew_seconds: int = 300) -> bool:
    """Return True only if timestamp is fresh and HMAC-SHA256 matches `sha256=<hex>`."""
    if not secret or not timestamp_header or not signature_header.startswith('sha256='):
        return False
    try:
        ts = int(timestamp_header.strip())
    except ValueError:
        return False
    if abs(int(time.time()) - ts) > max_skew_seconds:
        return False
    expected = hmac.new(
        secret.encode('utf-8'),
        timestamp_header.strip().encode('ascii') + b'.' + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest('sha256=' + expected, signature_header.strip())
