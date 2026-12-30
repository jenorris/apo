"""Google OIDC auth for a public Apo MCP endpoint.

Each persona has its own Google OAuth client registration. This server is a
resource server (``RemoteAuthProvider``): the identity provider is the
authorization server, and this module verifies the bearer token on each call.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from pydantic import AnyHttpUrl

from fastmcp.server.auth import (
    AccessToken,
    AuthProvider,
    JWTVerifier,
    RemoteAuthProvider,
    TokenVerifier,
)

logger = logging.getLogger(__name__)

GOOGLE_JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ["https://accounts.google.com", "accounts.google.com"]


class AuthConfigError(Exception):
    pass


@dataclass(frozen=True)
class Persona:
    name: str
    client_id: str
    client_secret: str | None
    allowed_emails: frozenset[str]
    # History milestone author for this persona (D6); None = "<name>:<email>".
    history_name: str | None = None
    # Vault scope, same shape and meaning as a tokens-file entry (see
    # :func:`parse_vault_scope`). Empty ``vaults`` = unscoped, as before.
    vaults: tuple[str, ...] = ()
    default_vault: str | None = None
    read_only_vaults: tuple[str, ...] = ()

    def scope_claims(self) -> dict[str, Any]:
        if not self.vaults:
            return {}
        return scope_claims({
            "vaults": list(self.vaults),
            "default_vault": self.default_vault or self.vaults[0],
            "read_only_vaults": list(self.read_only_vaults),
        })


# Access-token claims VaultScopeMiddleware reads. Verifiers own them: any value
# an upstream token carries under these names is dropped before ours are set.
SCOPE_CLAIMS = ("apo_vaults", "apo_default_vault", "apo_read_only_vaults")


def parse_vault_scope(label: str, entry: dict) -> dict | None:
    """Validate an entry's vault scope; ``None`` when the entry is unscoped.

    Shared by tokens-file clients and ``mcp-auth.json`` personas::

        "vaults": ["family", "inbox"],        # the only vaults this caller may touch
        "default_vault": "inbox",             # optional; defaults to vaults[0]
        "read_only_vaults": ["family"]        # optional; a subset of vaults

    Returns ``{"vaults": [...], "default_vault": str}`` plus
    ``"read_only_vaults": [...]`` when that list is non-empty. Vault names are
    not checked against the registry here (it can change at runtime); an
    unknown name simply never matches a request.
    """
    _refuse_near_miss_scope_keys(label, entry)
    if "vaults" not in entry:
        if entry.get("read_only_vaults"):
            raise AuthConfigError(
                f"{label}: 'read_only_vaults' needs 'vaults' (read-only vaults must also be listed in vaults)"
            )
        if entry.get("default_vault") is not None:
            raise AuthConfigError(
                f"{label}: 'default_vault' needs 'vaults'; without 'vaults' the entry would be unscoped"
            )
        return None
    vaults = entry["vaults"]
    if (
        not isinstance(vaults, list)
        or not vaults
        or not all(isinstance(v, str) and v.strip() for v in vaults)
    ):
        raise AuthConfigError(f"{label}: 'vaults' must be a non-empty list of vault ids")
    vaults = list(dict.fromkeys(v.strip() for v in vaults))
    default = entry.get("default_vault") or vaults[0]
    if not isinstance(default, str) or default.strip() not in vaults:
        raise AuthConfigError(f"{label}: default_vault {default!r} is not in its vaults")
    out: dict[str, Any] = {"vaults": vaults, "default_vault": default.strip()}
    ro = entry.get("read_only_vaults")
    if ro is None:
        return out
    if not isinstance(ro, list) or not all(isinstance(v, str) and v.strip() for v in ro):
        raise AuthConfigError(f"{label}: 'read_only_vaults' must be a list of vault ids")
    ro = list(dict.fromkeys(v.strip() for v in ro))
    if extra := [v for v in ro if v not in vaults]:
        raise AuthConfigError(
            f"{label}: read_only_vaults {extra} are not in its vaults; "
            "a read-only vault must also be listed in vaults"
        )
    if ro:
        out["read_only_vaults"] = ro
    return out


# The scope keys an entry may carry. A key that looks like a scope key but is not
# one of these (``vault``, ``readonly_vaults``, ``Vaults`` ...) is a config error:
# ignoring it would leave the entry unscoped, the opposite of what was meant.
SCOPE_KEYS = frozenset({"vaults", "default_vault", "read_only_vaults"})


def _refuse_near_miss_scope_keys(label: str, entry: dict) -> None:
    def scope_like(key: str) -> bool:
        squashed = "".join(ch for ch in key.lower() if ch.isalnum())
        return any(part in squashed for part in ("vault", "scope", "readonly"))

    bad = sorted(k for k in entry if isinstance(k, str) and k not in SCOPE_KEYS and scope_like(k))
    if bad:
        raise AuthConfigError(
            f"{label}: unknown scope key(s) {bad}; expected {sorted(SCOPE_KEYS)}"
        )


def scope_claims(scope: dict | None) -> dict[str, Any]:
    """Access-token claims for a parsed scope (``{}`` when unscoped)."""
    if not scope or not scope.get("vaults"):
        return {}
    claims: dict[str, Any] = {
        "apo_vaults": list(scope["vaults"]),
        "apo_default_vault": scope.get("default_vault") or scope["vaults"][0],
    }
    if scope.get("read_only_vaults"):
        claims["apo_read_only_vaults"] = list(scope["read_only_vaults"])
    return claims


@dataclass(frozen=True)
class AuthSettings:
    personas: tuple[Persona, ...]
    issuer: list[str]
    base_url: str


def load_persona_config(config_path: Path) -> AuthSettings:
    """Load and validate the ``~/.apo/mcp-auth.json``-shaped persona config.

    See ``docs/systemd/apo-mcp.service.example`` for the schema with
    placeholder values — real client secrets never belong in this repo.
    """
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except OSError as e:
        raise AuthConfigError(f"cannot read auth config {config_path}: {e}") from e
    except json.JSONDecodeError as e:
        raise AuthConfigError(f"invalid JSON in auth config {config_path}: {e}") from e

    personas_raw = raw.get("personas")
    if not personas_raw:
        raise AuthConfigError(f"auth config {config_path} has no personas")

    personas = []
    for p in personas_raw:
        if not isinstance(p, dict):
            raise AuthConfigError(f"persona entries must be objects in {config_path}")
        try:
            scope = parse_vault_scope(f"persona {p.get('name')!r} in {config_path}", p) or {}
            personas.append(
                Persona(
                    name=p["name"],
                    client_id=p["client_id"],
                    client_secret=p.get("client_secret"),
                    allowed_emails=frozenset(e.lower() for e in p["allowed_emails"]),
                    history_name=_history_name(p.get("history_name"), p["name"], config_path),
                    vaults=tuple(scope.get("vaults") or ()),
                    default_vault=scope.get("default_vault"),
                    read_only_vaults=tuple(scope.get("read_only_vaults") or ()),
                )
            )
        except KeyError as e:
            raise AuthConfigError(f"persona entry missing {e} in {config_path}") from e

    issuer_raw = raw.get("issuer") or GOOGLE_ISSUERS[0]
    issuer = GOOGLE_ISSUERS if issuer_raw in GOOGLE_ISSUERS else [issuer_raw]

    base_url = raw.get("base_url")
    if not base_url:
        raise AuthConfigError(f"auth config {config_path} missing base_url")

    return AuthSettings(personas=tuple(personas), issuer=issuer, base_url=base_url)


def _history_name(value: Any, persona: str, config_path: Path) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or "\n" in value:
        raise AuthConfigError(f"persona {persona!r}: history_name must be a one-line string in {config_path}")
    name = value.strip()
    if name.casefold() in RESERVED_AUTHORS:
        raise AuthConfigError(
            f"persona {persona!r}: history_name {name!r} is reserved for unauthenticated surfaces "
            f"({', '.join(sorted(RESERVED_AUTHORS))}) in {config_path}"
        )
    clash = {n for n in _other_config_names("APO_MCP_TOKENS_FILE", _token_names_in) if n.casefold() == name.casefold()}
    if clash:
        raise AuthConfigError(
            f"persona {persona!r}: history_name {name!r} is also a token client name in "
            f"$APO_MCP_TOKENS_FILE; milestone authors would be indistinguishable"
        )
    return name


# Milestone authors written when no caller identity is bound (history_stamp.author():
# APO_SURFACE, else "apo"). A token client or persona alias with one of these names
# would be indistinguishable from an unauthenticated write in history sidecars.
RESERVED_AUTHORS = frozenset({"apo", "cli", "mcp"})


def _token_names_in(raw: Any) -> list[str]:
    clients = raw.get("clients") if isinstance(raw, dict) else None
    return [n for n in clients if isinstance(n, str)] if isinstance(clients, dict) else []


def _history_names_in(raw: Any) -> list[str]:
    personas = raw.get("personas") if isinstance(raw, dict) else None
    if not isinstance(personas, list):
        return []
    return [p["history_name"].strip() for p in personas
            if isinstance(p, dict) and isinstance(p.get("history_name"), str) and p["history_name"].strip()]


def _other_config_names(env: str, pick) -> list[str]:
    """Names from the *other* auth config (tokens file or persona config) when one is
    configured for this process, so token client names and persona history aliases
    cannot collide. An unreadable or invalid file is skipped here: its own loader
    reports it."""
    path = (os.environ.get(env) or "").strip()
    if not path:
        return []
    try:
        return pick(json.loads(Path(path).expanduser().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


class PersonaGoogleTokenVerifier(JWTVerifier):
    """Validates a Google-issued OIDC ID token against >=1 client registrations.

    Wraps FastMCP's stock ``JWTVerifier`` — which already enforces
    signature, issuer, audience-in-set, and expiry — with the one check it
    can't express: which persona's *own* client registration the token's
    ``aud`` names, and whether the token's ``email`` is on THAT persona's
    allowlist. That second check is what makes two separate Google OAuth
    clients safe to accept on one endpoint: a token whose ``aud`` names one
    persona's client but whose ``email`` belongs to the other person is
    rejected, even though the base verifier trusts that ``aud`` value.
    """

    def __init__(
        self,
        *,
        personas: tuple[Persona, ...],
        issuer: list[str],
        jwks_uri: str,
        http_client: httpx.AsyncClient | None = None,
        base_url: AnyHttpUrl | str | None = None,
    ):
        if not personas:
            raise AuthConfigError("at least one persona is required")
        super().__init__(
            jwks_uri=jwks_uri,
            issuer=issuer,
            audience=[p.client_id for p in personas],
            algorithm="RS256",
            base_url=base_url,
            http_client=http_client,
        )
        self._by_client_id = {p.client_id: p for p in personas}

    async def verify_token(self, token: str) -> AccessToken | None:
        access = await self.load_access_token(token)
        if access is None:
            return None

        aud = access.claims.get("aud")
        candidates = aud if isinstance(aud, list) else [aud]
        persona = next(
            (self._by_client_id[a] for a in candidates if a in self._by_client_id),
            None,
        )
        if persona is None:
            logger.warning(
                "Bearer token rejected: aud %r matches no configured persona", aud
            )
            return None

        email = (access.claims.get("email") or "").lower()
        if not email or email not in persona.allowed_emails:
            logger.warning(
                "Bearer token rejected for persona %s: email %r not allow-listed",
                persona.name,
                email,
            )
            return None

        access.claims["persona"] = persona.name
        # Scope and author come from mcp-auth.json only, never from the identity token.
        for key in (*SCOPE_CLAIMS, "apo_history_name"):
            access.claims.pop(key, None)
        access.claims.update(persona.scope_claims())
        if persona.history_name:
            access.claims["apo_history_name"] = persona.history_name
        access.scopes = sorted(set(access.scopes) | {f"persona:{persona.name}"})
        return access


def _metadata_issuer(issuer: list[str]) -> str:
    for u in issuer:
        if u.startswith("http://") or u.startswith("https://"):
            return u
    return "https://accounts.google.com"


def build_auth_provider(
    config_path: Path | str,
    *,
    base_url_override: str | None = None,
    issuer_override: list[str] | None = None,
    jwks_uri_override: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> RemoteAuthProvider:
    """Build the FastMCP ``auth=`` provider for the portal MCP endpoint.

    ``issuer_override``/``jwks_uri_override``/``http_client`` exist so tests
    (and, if ever needed, a non-Google dev IdP) can point verification at a
    mocked OIDC provider instead of the real accounts.google.com.
    """
    settings = load_persona_config(Path(config_path).expanduser())
    base_url = base_url_override or settings.base_url
    issuer = issuer_override or settings.issuer

    verifier = PersonaGoogleTokenVerifier(
        personas=settings.personas,
        issuer=issuer,
        jwks_uri=jwks_uri_override or GOOGLE_JWKS_URI,
        http_client=http_client,
        base_url=base_url,
    )
    return RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[AnyHttpUrl(_metadata_issuer(issuer))],
        base_url=base_url,
        resource_name=os.environ.get("APO_MCP_RESOURCE_NAME", "Apo MCP"),
    )


class StaticBearerTokenVerifier(TokenVerifier):
    """Shared-secret bearer auth for machine clients on a private network.

    The tokens file maps a client name to the SHA-256 hex digest of its token
    (``{"clients": {"ledger-service": {"sha256": "<hex>"}}}``), so the file on
    disk never holds a usable secret. Each client keeps its own plaintext
    token and can be revoked by deleting its entry and restarting the server.

    An entry may also carry a vault scope —
    ``{"sha256": ..., "vaults": ["atlas", "grid"], "default_vault": "atlas",
    "read_only_vaults": ["grid"]}`` — surfaced as access-token claims
    (``apo_vaults`` / ``apo_default_vault`` / ``apo_read_only_vaults``) and
    enforced by :class:`apo_engine.vault_scope.VaultScopeMiddleware`.
    Entries without ``vaults`` are unscoped, exactly as before.

    An entry with an ``admin`` policy (see :mod:`apo_engine.ext.auth.token_admin`) is
    an *admin* client: it is accepted only by :meth:`verify_admin` (the
    ``/admin/clients`` API) and refused on ``/mcp``, so an admin token is never
    also an unscoped MCP client.

    Built with ``tokens_path`` (:meth:`from_file`), the verifier re-reads the
    file when it changes (mtime/size/inode), so issuing or revoking a client
    needs no restart. A changed file that fails to parse is logged and the
    previous clients stay in force. A file that disappears revokes every
    client until it returns.
    """

    def __init__(
        self,
        digests: dict[str, str],
        scopes: dict[str, dict] | None = None,
        admins: dict[str, Any] | None = None,
        tokens_path: Path | str | None = None,
    ):
        super().__init__()
        if not digests:
            raise AuthConfigError("token auth needs at least one client digest")
        self._set(digests, scopes or {}, admins or {})
        self._path = Path(tokens_path).expanduser() if tokens_path else None
        self._stamp = self._stat()

    @classmethod
    def from_file(cls, tokens_path: Path | str) -> "StaticBearerTokenVerifier":
        p = Path(tokens_path)
        return cls(load_token_digests(p), load_token_scopes(p), load_token_admins(p), tokens_path=p)

    def _set(self, digests: dict[str, str], scopes: dict[str, dict], admins: dict[str, Any]) -> None:
        self._digests = {name: d.lower() for name, d in digests.items()}
        self._scopes = scopes
        self._admins = admins

    def _stat(self):
        if self._path is None:
            return None
        try:
            st = os.stat(self._path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def _maybe_reload(self) -> None:
        if self._path is None:
            return
        stamp = self._stat()
        if stamp == self._stamp:
            return
        self._stamp = stamp
        if stamp is None:
            # The file is gone (or unreadable). Fail closed: deleting the
            # tokens file must revoke, not leave the last clients in force.
            # They come back when the file does (its stamp changes again).
            self._set({}, {}, {})
            logger.error("tokens file %s is missing; refusing every client until it returns", self._path)
            return
        try:
            digests = load_token_digests(self._path)
            scopes = load_token_scopes(self._path)
            admins = load_token_admins(self._path)
            if not digests:
                raise AuthConfigError("no clients")
        except AuthConfigError as exc:
            logger.error("tokens file changed but is invalid; keeping the previous clients: %s", exc)
            return
        self._set(digests, scopes, admins)
        logger.info("token clients reloaded: %d client(s)", len(digests))

    def _match(self, token: str) -> str | None:
        self._maybe_reload()
        presented = hashlib.sha256(token.encode("utf-8")).hexdigest()
        for name, digest in self._digests.items():
            if hmac.compare_digest(presented, digest):
                return name
        return None

    async def verify_token(self, token: str) -> AccessToken | None:
        name = self._match(token)
        if name is None:
            logger.warning("Bearer token rejected: no matching client digest")
            return None
        if name in self._admins:
            logger.warning("Bearer token rejected on /mcp: %s is an admin client", name)
            return None
        claims = scope_claims(self._scopes.get(name))
        return AccessToken(token=token, client_id=name, scopes=[], claims=claims)

    def verify_admin(self, token: str) -> tuple[str, Any] | None:
        """``(client name, AdminPolicy)`` for an admin token, else None."""
        name = self._match(token)
        if name is None or name not in self._admins:
            return None
        return name, self._admins[name]


def _read_token_clients(tokens_path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(Path(tokens_path).expanduser().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuthConfigError(f"cannot read tokens file {tokens_path}: {exc}") from exc
    clients = raw.get("clients") if isinstance(raw, dict) else None
    if not isinstance(clients, dict):
        raise AuthConfigError("tokens file needs a top-level 'clients' object")
    return clients


def _check_token_client_names(names: list[str]) -> None:
    reserved = sorted(n for n in names if n.strip().casefold() in RESERVED_AUTHORS)
    if reserved:
        raise AuthConfigError(
            f"client name(s) {reserved} are reserved for unauthenticated surfaces "
            f"({', '.join(sorted(RESERVED_AUTHORS))}); rename the client"
        )
    aliases = {a.casefold() for a in _other_config_names("APO_MCP_AUTH_CONFIG", _history_names_in)}
    clash = sorted(n for n in names if n.strip().casefold() in aliases)
    if clash:
        raise AuthConfigError(
            f"client name(s) {clash} equal a persona history_name in $APO_MCP_AUTH_CONFIG; "
            "milestone authors would be indistinguishable"
        )


def load_token_digests(tokens_path: Path) -> dict[str, str]:
    digests: dict[str, str] = {}
    clients = _read_token_clients(tokens_path)
    _check_token_client_names([n for n in clients if isinstance(n, str)])
    for name, entry in clients.items():
        digest = entry.get("sha256") if isinstance(entry, dict) else None
        if not isinstance(digest, str) or len(digest) != 64:
            raise AuthConfigError(f"client {name!r} needs a 64-char 'sha256' digest")
        digests[name] = digest
    return digests


def load_token_scopes(tokens_path: Path) -> dict[str, dict]:
    """Per-client vault scopes: ``{name: {"vaults": [...], "default_vault": str}}``
    (plus ``read_only_vaults`` when set; see :func:`parse_vault_scope`).

    Only clients whose entry has ``vaults`` appear. ``default_vault`` defaults
    to the first listed vault and must be one of them; ``read_only_vaults``
    must be a subset of ``vaults``.
    """
    scopes: dict[str, dict] = {}
    for name, entry in _read_token_clients(tokens_path).items():
        if not isinstance(entry, dict):
            continue
        scope = parse_vault_scope(f"client {name!r}", entry)
        if scope is not None:
            scopes[name] = scope
    return scopes


def load_token_admins(tokens_path: Path) -> dict[str, Any]:
    """Admin clients: ``{name: AdminPolicy}`` for entries with an ``admin`` policy."""
    from apo_engine.ext.auth.token_admin import AdminPolicy

    admins: dict[str, Any] = {}
    for name, entry in _read_token_clients(tokens_path).items():
        if not isinstance(entry, dict) or "admin" not in entry:
            continue
        try:
            admins[name] = AdminPolicy.parse(name, entry["admin"])
        except ValueError as exc:
            raise AuthConfigError(str(exc)) from exc
    return admins


def build_auth_provider_from_env() -> AuthProvider | None:
    """Construct the auth provider from ``APO_MCP_AUTH`` and its config env.

    ``APO_MCP_AUTH=google`` (+ ``APO_MCP_AUTH_CONFIG``) is the public portal
    endpoint; ``APO_MCP_AUTH=token`` (+ ``APO_MCP_TOKENS_FILE``) is static
    bearer auth for machine clients reaching a tailnet-exposed instance.

    Returns ``None`` when auth is not enabled (``APO_MCP_AUTH`` unset) so the
    existing no-auth stdio/loopback path is unaffected — every other client
    (Claude Code, Cursor, each Hermes gateway) keeps working exactly as
    before.
    """
    kind = (os.environ.get("APO_MCP_AUTH") or "").strip().lower()
    if not kind:
        return None
    if kind == "token":
        tokens_path = os.environ.get("APO_MCP_TOKENS_FILE")
        if not tokens_path:
            raise AuthConfigError("APO_MCP_AUTH=token requires APO_MCP_TOKENS_FILE")
        return StaticBearerTokenVerifier.from_file(Path(tokens_path))
    if kind != "google":
        raise AuthConfigError(
            f"unsupported APO_MCP_AUTH={kind!r}; expected 'google' or 'token'"
        )

    config_path = os.environ.get("APO_MCP_AUTH_CONFIG")
    if not config_path:
        raise AuthConfigError("APO_MCP_AUTH=google requires APO_MCP_AUTH_CONFIG")

    issuer_override = None
    if os.environ.get("APO_MCP_AUTH_ISSUER"):
        issuer_override = [os.environ["APO_MCP_AUTH_ISSUER"]]

    return build_auth_provider(
        config_path,
        base_url_override=os.environ.get("APO_MCP_AUTH_BASE_URL"),
        issuer_override=issuer_override,
        jwks_uri_override=os.environ.get("APO_MCP_AUTH_JWKS_URI"),
    )
