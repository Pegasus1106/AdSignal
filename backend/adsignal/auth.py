"""Server-side advertiser authorization.

The browser never chooses its tenant. Each API key resolves to a principal
with a role and an explicit advertiser allowlist:

* ``storefront``: publishable, bound to exactly one advertiser; may only
  create orders, refunds, and event-audit records for that advertiser.
* ``agency``: may read reports and run validations for its listed advertisers.

Keys live in a git-ignored YAML file (``config/api_keys.local.yaml``) as
SHA-256 hashes. Generate it with ``python scripts/generate_dev_keys.py``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from fastapi import Depends, Header, HTTPException, status

from .config import REPO_ROOT

DEFAULT_KEYS_FILE = REPO_ROOT / "config" / "api_keys.local.yaml"
Role = Literal["storefront", "agency"]


@dataclass(frozen=True)
class Principal:
    key_id: str
    role: Role
    advertisers: frozenset[str]

    def require_advertiser(self, advertiser_id: str) -> str:
        if advertiser_id not in self.advertisers:
            # 404 rather than 403 so callers cannot probe which tenants exist.
            raise HTTPException(status.HTTP_404_NOT_FOUND, "advertiser not found")
        return advertiser_id

    @property
    def sole_advertiser(self) -> str:
        if len(self.advertisers) != 1:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "key is not bound to a single advertiser")
        return next(iter(self.advertisers))


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class _KeyEntry:
    principal: Principal
    secret_sha256: str


def parse_keys(raw: dict) -> list[_KeyEntry]:
    entries = []
    for k in raw.get("keys") or []:
        role = k["role"]
        advs = frozenset(k["advertisers"])
        if role not in ("storefront", "agency"):
            raise ValueError(f"key {k['key_id']}: unknown role {role}")
        if role == "storefront" and len(advs) != 1:
            raise ValueError(f"key {k['key_id']}: storefront keys must be bound to exactly one advertiser")
        entries.append(_KeyEntry(Principal(k["key_id"], role, advs), k["secret_sha256"]))
    return entries


class KeyStore:
    def __init__(self, entries: list[_KeyEntry]):
        self._entries = entries

    @classmethod
    def from_file(cls, path: Path) -> "KeyStore":
        if not path.exists():
            raise RuntimeError(f"API key file not found: {path}. Run: python scripts/generate_dev_keys.py")
        return cls(parse_keys(yaml.safe_load(path.read_text()) or {}))

    def authenticate(self, presented: str) -> Principal | None:
        digest = hash_secret(presented)
        match = None
        for e in self._entries:  # compare against every entry to keep timing uniform
            if hmac.compare_digest(digest, e.secret_sha256):
                match = e.principal
        return match


_store_override: KeyStore | None = None


def set_key_store(store: KeyStore | None) -> None:
    """Used by tests to inject keys."""
    global _store_override
    _store_override = store
    _file_store.cache_clear()


@lru_cache(maxsize=1)
def _file_store() -> KeyStore:
    return KeyStore.from_file(Path(os.environ.get("ADSIGNAL_API_KEYS_FILE", DEFAULT_KEYS_FILE)))


def key_store() -> KeyStore:
    return _store_override or _file_store()


def current_principal(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> Principal:
    if not x_api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing X-API-Key header")
    principal = key_store().authenticate(x_api_key)
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid API key")
    return principal


def require_role(role: Role):
    def dep(principal: Principal = Depends(current_principal)) -> Principal:
        if principal.role != role:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role} key required")
        return principal

    return dep
