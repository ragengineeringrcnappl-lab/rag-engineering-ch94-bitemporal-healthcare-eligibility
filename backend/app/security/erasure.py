"""Governed erasure by cryptographic shredding.

Ledger rows are never deleted: the audit trail and the history of coverage decisions must survive.
Instead, each member's direct identifiers (display name and source aliases) are encrypted with a
per-member data-encryption key (DEK). The DEK is stored wrapped by a key-encryption key (KEK).
Erasing a member deletes the wrapped DEK and the alias rows. The remaining ledger rows refer only
to the pseudonymous member ID, which is the minimum needed to keep the audit trail intact.

Production: the KEK lives in Azure Key Vault (or an HSM), not in an environment variable.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken


class ErasedError(Exception):
    """The member's key is gone, so the protected field can no longer be read."""


def kek_from_secret(secret: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def new_dek() -> str:
    return Fernet.generate_key().decode("ascii")


def wrap_dek(dek: str, kek: Fernet) -> str:
    return kek.encrypt(dek.encode("ascii")).decode("ascii")


def unwrap_dek(wrapped: str, kek: Fernet) -> str:
    try:
        return kek.decrypt(wrapped.encode("ascii")).decode("ascii")
    except InvalidToken as exc:
        raise ErasedError("key unavailable") from exc


def encrypt_field(text: str, dek: str) -> str:
    return Fernet(dek.encode("ascii")).encrypt(text.encode("utf-8")).decode("ascii")


def decrypt_field(token: str | None, dek: str | None) -> str:
    if token is None or dek is None:
        raise ErasedError("member erased")
    try:
        return Fernet(dek.encode("ascii")).decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ErasedError("member erased") from exc


def alias_hash(source_system: str, alias: str, pepper: str) -> str:
    """Keyed lookup hash for a source alias. Without the pepper the hash cannot be reversed by guessing."""
    message = f"{source_system}|{alias.strip().upper()}".encode("utf-8")
    return hmac.new(pepper.encode("utf-8"), message, hashlib.sha256).hexdigest()
