"""One session's Google sign-in: its configuration, the OAuth protocol, and
the grant it has in service.

A session is one server process with the address and the OAuth client it was
started with. Those two make its owner key. Every stored record names the
owner that made it, and this session refreshes, activates, adopts and removes
only records it owns (`owns`): another client's `invalid_grant` says nothing
about a token, and a session still running on an old configuration must
never delete or serve over the current sign-in.

Nothing here asks Google to revoke a token. Google's revoke endpoint ends
every client of the Google Cloud project, the other plugins' sign-ins
included. A token this plugin lets go of is deleted, and stays valid at
Google until the user removes the app's access there.

`store` owns the files and `auth_flow` the order of a sign-in. This module
takes no lock: `load_active` writes (it removes a dead sign-in), so its
caller holds the sign-in lock.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request as AuthRequest
from google.oauth2.credentials import Credentials

from . import records
from .config import PluginConfig
from .errors import (ExchangeConfigError, ExchangeRetryable, ExchangeTerminal,
                     RefreshConfigError, RefreshRetryable, RefreshScopeError,
                     RefreshTerminal, SignInUnreadable)
from .records import Credential, Owner
from .token_store import TokenStore

TOKEN_URI = "https://oauth2.googleapis.com/token"
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"

# The `${VAR}` form Casa writes into a plugin's .mcp.json. When the host
# starts the server before the secret is wired, the variable arrives holding
# its own template text: non-empty, so a presence check would pass it, and
# everything built from it (the authorization URL, the code exchange, every
# refresh) would be answered `invalid_client`. An unresolved template is
# missing configuration and fails where absence fails. Anchored and narrow on
# purpose: a real secret is an opaque string, and a looser match would refuse
# one that merely contains these characters.
_UNEXPANDED = re.compile(r"\$\{[A-Z_][A-Z0-9_]*\}")

# The OAuth2 error codes that mean the grant itself is dead: the only answers
# that justify deleting a stored refresh token or discarding an authorization
# code. `invalid_grant` (RFC 6749 §5.2) is what Google returns for a revoked
# or expired refresh token and for a spent, expired or mismatched code;
# `invalid_token` (RFC 6750 §3.1) is the same verdict under another name.
# Everything else that is not retryable (`invalid_client` after a rotated
# secret, `unauthorized_client`, `redirect_uri_mismatch`, an error raised
# before any request, a body that cannot be parsed) is a configuration
# failure, and that is the default side: destroying a working sign-in needs
# positive evidence that it is dead.
_CREDENTIAL_DEAD_CODES = frozenset({"invalid_grant", "invalid_token"})


def _server_side(status: int | None) -> bool:
    """An answer that says nothing about the grant: the endpoint was busy or
    failing, whatever its body says."""
    return status is not None and (status == 429 or status >= 500)


def _grant_refused(status: int | None, code: str) -> bool:
    """Google's definite refusal of the grant itself: a 4xx answer whose
    error code names the grant. The only answer that removes anything."""
    return status is not None and 400 <= status < 500 and code in _CREDENTIAL_DEAD_CODES


class _Answered:
    """google-auth's transport, keeping the HTTP status of the last answer
    it received: google-auth's RefreshError does not carry the status."""

    def __init__(self):
        self._transport = AuthRequest()
        self.status: int | None = None

    def __call__(self, *args, **kwargs):
        response = self._transport(*args, **kwargs)
        self.status = response.status
        return response

_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]*")


def owner_of(auth) -> Owner:
    """The owner key of the session `auth`: its configured address and its
    OAuth client ID. A link, a stage, a stored sign-in and a notice carry the
    key of the session that made them."""
    return Owner(auth.subject_email, auth.client_id)


def missing_scopes(wanted, granted) -> list[str]:
    """Every scope of `wanted` that `granted` lacks, in `wanted`'s order. A
    grant may carry more than was asked for; extras never count."""
    return [scope for scope in wanted if scope not in granted]


def _refresh_error_code(exc) -> str:
    """The OAuth2 error code a google-auth RefreshError carries, or "".

    google-auth raises `RefreshError("<error>: <description>", <body>,
    retryable=...)`, so the parsed body is read first and the message only as
    a fallback, from `args[0]`: an exception with several arguments
    stringifies to the whole tuple. A RefreshError raised before any request
    carries neither and yields "".
    """
    args = getattr(exc, "args", ())
    for arg in args:
        if isinstance(arg, dict):
            code = arg.get("error")
            if isinstance(code, str) and code.strip():
                return code.strip().lower()
    text = args[0] if args and isinstance(args[0], str) else str(exc)
    head = text.split(":", 1)[0].strip().lower()
    return head if _ERROR_CODE.fullmatch(head) else ""


class GoogleAuth:
    def __init__(self, config: PluginConfig, data_dir: str):
        self.config = config
        self.store = TokenStore(data_dir, read_fault_text=config.texts.read_fault)
        # Run by `activate` once the grant is in place. The plugin's server
        # assigns it and rebuilds there whatever it derives from the grant,
        # so a failure raises inside `activate`, before any caller acks a
        # sign-in on the strength of it. It must not call Google: an
        # activation can run under the sign-in lock.
        self.on_activate = None
        self._user_email: str | None = None
        self._client_id: str | None = None
        self._client_secret: str | None = None
        self._credentials = None
        self._in_service = False
        self._active_refresh_token: str | None = None
        self._active_scopes: tuple[str, ...] = ()
        self._active_generation: float | None = None
        self._active_epoch: int | None = None

    # ── Configuration ────────────────────────────────────────────────────────

    def read_env(self) -> None:
        """Read the session's three environment variables, once, at start-up.
        Exits the process when one is missing, empty or still an unexpanded
        `${...}` template.

        The address is stripped and lower-cased before anything is checked,
        so an address of spaces only is missing configuration, not an owner
        key that matches nothing.
        """
        config = self.config
        values = {name: os.environ.get(name, "") for name in (
            config.client_id_env, config.client_secret_env, config.user_email_env)}
        values[config.user_email_env] = values[config.user_email_env].strip()
        missing = [name for name, value in values.items() if not value]
        if missing:
            print(f"{config.log_prefix} misconfigured: missing env var(s): {', '.join(missing)}",
                  file=sys.stderr)
            sys.exit(1)
        unexpanded = [name for name, value in values.items() if _UNEXPANDED.fullmatch(value)]
        if unexpanded:
            # Named apart from "missing": the remedy is the host's, which has
            # to resolve the secret and start the server again.
            print(f"{config.log_prefix} misconfigured: unexpanded ${{...}} placeholder(s) in env "
                  f"var(s): {', '.join(unexpanded)}. The host has not resolved them yet: wire "
                  "the secrets and start a new session.", file=sys.stderr)
            sys.exit(1)
        self._client_id = values[config.client_id_env]
        self._client_secret = values[config.client_secret_env]
        self._user_email = records.normalise(values[config.user_email_env])

    @property
    def subject_email(self) -> str | None:
        """The configured address, stripped and lower-cased."""
        return self._user_email

    @property
    def client_id(self) -> str | None:
        return self._client_id

    @property
    def owner(self) -> Owner:
        return owner_of(self)

    def owns(self, cred: Credential) -> bool:
        """Whether a stored record is this session's: made with this OAuth
        client, for this configured address, and (an active record) verified
        by Google for that address.

        Both stored addresses are compared stripped and lower-cased, so a
        record is never another session's for its letter case alone.
        """
        if self._user_email is None or self._client_id is None:
            return False
        return (cred.owner.client == self._client_id
                and records.normalise(cred.owner.address) == self._user_email
                and (cred.account is None or records.normalise(cred.account) == self._user_email))

    def other_session_text(self, owner: Owner) -> str:
        """The sentence for a record `owner` made when it is not this
        session's: it names the other address when that is what differs,
        otherwise the OAuth client."""
        texts = self.config.texts
        if records.normalise(owner.address) != self._user_email:
            return texts.other_session_address.format(
                address=records.normalise(owner.address), configured=self._user_email)
        return texts.other_session_client

    def missing_scopes(self, granted) -> list[str]:
        """Every configured scope `granted` lacks, in configured order."""
        return missing_scopes(self.config.scopes, granted)

    # ── The grant in service ─────────────────────────────────────────────────

    @property
    def in_service(self) -> bool:
        """True only while a grant is active and the activation hook of that
        activation returned."""
        return self._in_service

    @property
    def credentials(self) -> Credentials | None:
        return self._credentials

    @property
    def active_refresh_token(self) -> str | None:
        """The refresh token in service; None when out of service."""
        return self._active_refresh_token

    @property
    def active_scopes(self) -> tuple[str, ...]:
        """The scopes recorded on the grant in service; () when out of service."""
        return self._active_scopes

    @property
    def active_generation(self) -> float | None:
        """The mint time of the sign-in in service; None when out of service."""
        return self._active_generation

    @property
    def active_epoch(self) -> int | None:
        """The sign-in epoch the grant in service was read in; None when out
        of service. A full erase in any process raises the stored epoch, and
        a caller that compares the two before each call stops serving a grant
        from before the erase."""
        return self._active_epoch

    def load_active(self) -> bool:
        """Bring the stored sign-in into service. The caller holds the
        sign-in lock.

        A record that is not this session's is neither refreshed nor touched.
        An owned record gets one refresh: only Google's answer that the grant
        is dead removes it; every other failure keeps it. True when the
        process is in service on it.
        """
        log = self.config.log_prefix
        cred = self.store.load_active()
        if cred is None:
            return False
        if not self.owns(cred):
            # Not refreshed: another client's invalid_grant would say nothing
            # about the token, and no refresh failure here may remove it.
            print(f"{log}: {self.other_session_text(cred.owner)}", file=sys.stderr)
            return False
        try:
            refreshed = self._refresh(cred.refresh_token, cred.scopes)
        except RefreshTerminal as exc:
            print(f"{log}: the stored sign-in is no longer valid ({exc}); it was removed. "
                  f"Run {self.config.tools.setup}.", file=sys.stderr)
            self.store.remove_active()
            return False
        except RefreshScopeError as exc:
            print(f"{log}: the stored sign-in lacks a permission ({exc}); it is kept. "
                  f"Run {self.config.tools.setup}.", file=sys.stderr)
            return False
        except RefreshConfigError as exc:
            # The client was refused, not the grant: the token works again as
            # soon as the configuration is right.
            print(f"{log}: the OAuth client configuration was rejected ({exc}); "
                  "the stored sign-in is kept.", file=sys.stderr)
            return False
        except RefreshRetryable as exc:
            print(f"{log}: could not refresh right now ({exc}); the stored sign-in is kept.",
                  file=sys.stderr)
            return False
        except Exception as exc:
            # Unknown means keep: an unclassified failure may not destroy a
            # working sign-in.
            print(f"{log}: could not verify the stored sign-in right now ({exc}); it is kept.",
                  file=sys.stderr)
            return False
        # The refreshed object is handed through: rebuilding it from the
        # refresh token would throw away the access token just fetched.
        try:
            self.activate(cred, credentials=refreshed)
        except SignInUnreadable:
            raise
        except Exception as exc:
            # The activation hook failed. The sign-in stays on disk and the
            # process is out of service.
            print(f"{log}: could not bring the stored sign-in into service ({exc}); it is kept.",
                  file=sys.stderr)
            return False
        return True

    def activate(self, cred: Credential, credentials=None, *, epoch: int | None = None) -> None:
        """Put `cred` in service, then run `on_activate`.

        `credentials` lets a caller that has just refreshed hand the live
        object through. `epoch` is the sign-in epoch `cred` was read in.
        Omitted, it is read here, which is right only for a caller that read
        `cred` under the sign-in lock and still holds it: an erase raises the
        epoch and deletes under that lock, so the two reads cannot straddle
        one.

        The process is in service only once the hook has returned. A hook
        that raises leaves it out of service, and the error reaches the
        caller: a sign-in whose runtime could not be built is not connected,
        and its flow must not be acked.
        """
        active_epoch = self.store.epoch() if epoch is None else epoch
        live = credentials or self.credentials_for(cred.refresh_token, cred.scopes)
        self._in_service = False
        self._credentials = live
        self._active_refresh_token = cred.refresh_token
        self._active_scopes = tuple(cred.scopes)
        self._active_generation = cred.generation
        self._active_epoch = active_epoch
        if self.on_activate is not None:
            try:
                self.on_activate()
            except BaseException:
                self.deactivate()
                raise
        self._in_service = True

    def deactivate(self) -> None:
        """Leave service. Runs no hook and changes nothing on disk."""
        self._in_service = False
        self._credentials = None
        self._active_refresh_token = None
        self._active_scopes = ()
        self._active_generation = None
        self._active_epoch = None

    def google_grant(self, force_refresh: bool = False) -> tuple[str, tuple[str, ...]]:
        """(access token, scopes in service) for one call to Google.

        Refreshes when there is no access token yet, when it has expired, or
        when `force_refresh` (Google answered 401). When the grant in service
        lacks a configured scope, another process may have finished the
        re-consent since: the stored sign-in is adopted first if it is this
        session's, newer and complete.

        The caller judges the scopes returned. A grant that still lacks a
        scope is not refreshed: the caller refuses it before sending
        anything, and a refresh would only add a round trip whose failure
        hides the re-consent instruction. Refresh failures raise as
        RefreshTerminal, RefreshRetryable or RefreshConfigError; nothing is
        removed from the store here.
        """
        if not self._in_service:
            raise RefreshTerminal("no sign-in is in service")
        if self.missing_scopes(self._active_scopes):
            self._adopt_newer_grant()
        credentials = self._credentials
        if not self._in_service or credentials is None:
            raise RefreshTerminal("no sign-in is in service")
        if self.missing_scopes(self._active_scopes):
            return credentials.token, self._active_scopes
        if force_refresh or not credentials.valid:
            self._refresh_in_place(credentials)
        return credentials.token, self._active_scopes

    def _adopt_newer_grant(self) -> None:
        try:
            cred = self.store.load_active()
        except SignInUnreadable:
            return                      # a read for one call: nothing to adopt
        if cred is None or self.missing_scopes(cred.scopes) or not self.owns(cred):
            return
        if self._active_generation is not None and cred.generation <= self._active_generation:
            return
        # Read without the sign-in lock, so the epoch read now may be newer
        # than the one `cred` was activated under. The epoch in service is
        # kept: if it is no longer current, the next per-call check leaves
        # service and recovers afresh.
        self.activate(cred, epoch=self._active_epoch)

    # ── The OAuth protocol ───────────────────────────────────────────────────

    def credentials_for(self, refresh_token: str, scopes) -> Credentials:
        """google-auth credentials for a stored grant. They ask only for the
        recorded scopes that are also configured: a recorded scope beyond
        those could fail the refresh with `invalid_scope`. With none, the
        refresh carries no scope parameter and Google answers with whatever
        the grant holds."""
        return Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=TOKEN_URI,
            client_id=self._client_id,
            client_secret=self._client_secret,
            scopes=[scope for scope in scopes if scope in self.config.scopes] or None,
        )

    def _refresh(self, refresh_token: str, scopes) -> Credentials:
        credentials = self.credentials_for(refresh_token, scopes)
        self._refresh_in_place(credentials)
        return credentials

    def _refresh_in_place(self, credentials: Credentials) -> None:
        """Refresh `credentials`; a failure is raised as one of three kinds."""
        transport = _Answered()
        try:
            credentials.refresh(transport)
        except RefreshError as exc:
            # google-auth marks the error retryable when the token endpoint
            # answered with a retryable status or code, after its own
            # retries; it leaves a 502 unmarked, so the status is judged
            # here too. Calling either dead would delete a working refresh
            # token over an outage. getattr: an exception without the
            # attribute is judged by the status and its code alone.
            if getattr(exc, "retryable", False) or _server_side(transport.status):
                raise RefreshRetryable(str(exc)) from exc
            code = _refresh_error_code(exc)
            if _grant_refused(transport.status, code):
                raise RefreshTerminal(str(exc)) from exc
            if code == "invalid_scope":
                raise RefreshScopeError(str(exc)) from exc
            raise RefreshConfigError(str(exc)) from exc
        except Exception as exc:
            raise RefreshRetryable(str(exc)) from exc

    def refresh_and_verify(self, refresh_token: str) -> str:
        """Refresh, then ask whose grant it is: the address Google verified,
        stripped and lower-cased, or "" when Google names none.

        The refresh carries no scope parameter: this asks only whose grant
        it is. What the grant covers is judged from its recorded scopes.
        Anything the plugin's identity call raises that is not one of the
        refresh errors is retryable: the grant itself has just refreshed.
        """
        credentials = self._refresh(refresh_token, ())
        try:
            account = self.config.identity(credentials)
        except (RefreshTerminal, RefreshRetryable, RefreshConfigError):
            raise
        except Exception as exc:
            raise RefreshRetryable(str(exc)) from exc
        if not isinstance(account, str):
            raise RefreshRetryable("the identity check did not answer with an address")
        return records.normalise(account)

    def probe_refresh(self, refresh_token: str, scopes=()) -> None:
        """Refresh once and keep nothing: is this grant still good?

        `scopes` are the grant's recorded scopes, so the probe refreshes it
        as the product's calls will. Raises as `_refresh_in_place` does;
        writes nothing and changes nothing in service.
        """
        self._refresh(refresh_token, scopes)

    def build_auth_url(self, redirect_uri: str, state: str) -> str:
        """The authorization URL for Casa's callback endpoint. `redirect_uri`
        is read from Casa by the caller, never derived: Google matches it
        byte for byte."""
        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.config.scopes),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        return f"{AUTH_URI}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, redirect_uri: str) -> dict:
        """Exchange an authorization code for tokens. Writes nothing and
        changes nothing in service. Raises ExchangeTerminal (the code is
        dead), ExchangeConfigError (the client or the request was refused)
        or ExchangeRetryable."""
        body = urllib.parse.urlencode({
            "code": code,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }).encode()
        request = urllib.request.Request(TOKEN_URI, data=body, method="POST")
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with urllib.request.urlopen(request) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            error, detail = _error_report(exc)
            if exc.code == 429 or exc.code >= 500:
                raise ExchangeRetryable(f"Token exchange retryable ({exc.code}): {detail}")
            # Not every refusal means the code is dead. After a rotated
            # client secret Google answers `invalid_client`, and with a wrong
            # redirect URI `redirect_uri_mismatch`: the code is still good.
            # Only a code that names the grant is terminal; a refusal that
            # cannot be classified stays on the configuration side.
            if error in _CREDENTIAL_DEAD_CODES:
                raise ExchangeTerminal(f"Token exchange failed ({exc.code}): {detail}")
            raise ExchangeConfigError(
                f"Token exchange refused this OAuth client ({exc.code}): {detail}")
        except urllib.error.URLError as exc:
            raise ExchangeRetryable(f"Token exchange transport failure: {exc}")
        try:
            token_data = json.loads(raw)
        except ValueError:
            raise ExchangeTerminal("Token endpoint returned a 2xx whose body is not JSON.")
        if not isinstance(token_data, dict):
            raise ExchangeTerminal("Token endpoint returned a non-object body.")
        for field in ("refresh_token", "access_token"):
            value = token_data.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ExchangeTerminal(f"Token response is missing {field}.")
        return token_data


def _error_report(exc: urllib.error.HTTPError) -> tuple[str, str]:
    """(OAuth2 error code, detail for a person) from one read of the body:
    reading drains the stream, so a second reader would see an empty body.
    The code is "" when the body cannot supply one, which the caller treats
    as unclassified, not as a dead grant."""
    try:
        parsed = json.loads(exc.read().decode())
    except Exception:
        return "", "unparseable error body"
    if not isinstance(parsed, dict):
        return "", "unparseable error body"
    raw = parsed.get("error")
    code = raw.strip().lower() if isinstance(raw, str) else ""
    return code, f"{parsed.get('error', 'unknown')} — {parsed.get('error_description', '')}"
