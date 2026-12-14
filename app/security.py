"""Ephemeral in-memory AES-256-GCM vault for short-lived Garmin credentials & MFA state.

Passwords and Garmin MFA session cookies are NEVER written to disk, databases, or logs.
Each process generates a fresh 256-bit key in volatile memory; entries expire automatically
and are deleted immediately upon first consumption (pop).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def compute_account_hash(email: str, year: int) -> str:
    """One-way SHA-256 lookup key for normalized email + year (never stores plaintext email)."""
    normalized = f"{email.strip().lower()}:{int(year)}".encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()


def create_password_verifier(password: str) -> str:
    """Create a memory-hard random-salted scrypt verifier (never stores plaintext password)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}:{dk.hex()}"


def verify_password(password: str, verifier: str) -> bool:
    """Constant-time verification of a password against a stored scrypt verifier."""
    try:
        salt_hex, dk_hex = verifier.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except (ValueError, AttributeError):
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(actual, expected)


@dataclass
class _SealedRecord:
    nonce: bytes
    ciphertext: bytes
    expires_at: float


class EphemeralVault:
    """In-memory AES-256-GCM encrypted store with TTL and one-time pop semantics."""

    def __init__(self, default_ttl_seconds: int = 300) -> None:
        self._key = AESGCM.generate_key(bit_length=256)
        self._aesgcm = AESGCM(self._key)
        self._default_ttl = default_ttl_seconds
        self._records: dict[str, _SealedRecord] = {}
        self._lock = threading.Lock()

    def seal(self, record_id: str, payload: dict[str, Any], ttl_seconds: int | None = None) -> None:
        """Encrypt a JSON-serializable dict in memory under `record_id`."""
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl
        nonce = os.urandom(12)
        plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        aad = record_id.encode("utf-8")
        ciphertext = self._aesgcm.encrypt(nonce, plaintext, aad)
        expires_at = time.monotonic() + ttl
        with self._lock:
            self._purge_expired_locked()
            self._records[record_id] = _SealedRecord(
                nonce=nonce,
                ciphertext=ciphertext,
                expires_at=expires_at,
            )

    def pop(self, record_id: str) -> dict[str, Any] | None:
        """Decrypt and immediately remove the record for `record_id`."""
        with self._lock:
            self._purge_expired_locked()
            record = self._records.pop(record_id, None)
        if record is None or time.monotonic() > record.expires_at:
            return None
        aad = record_id.encode("utf-8")
        plaintext = self._aesgcm.decrypt(record.nonce, record.ciphertext, aad)
        return json.loads(plaintext.decode("utf-8"))

    def delete(self, record_id: str) -> None:
        """Explicitly discard an entry if present."""
        with self._lock:
            self._records.pop(record_id, None)

    def has(self, record_id: str) -> bool:
        with self._lock:
            self._purge_expired_locked()
            return record_id in self._records

    def _purge_expired_locked(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._records.items() if now > v.expires_at]
        for k in expired:
            self._records.pop(k, None)


class SlidingWindowRateLimiter:
    """Lightweight in-memory per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, *, max_requests: int, window_seconds: float) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            timestamps = [t for t in self._hits.get(key, []) if t > cutoff]
            if len(timestamps) >= max_requests:
                self._hits[key] = timestamps
                return False
            timestamps.append(now)
            self._hits[key] = timestamps
            # Periodic cleanup to keep memory bounded
            if len(self._hits) > 2000:
                stale = [k for k, ts in self._hits.items() if not ts or ts[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)
            return True
