"""Google's account side, for tests: the token endpoint and OpenID userinfo.

The fake sits at the two boundaries the library reaches Google's accounts
through, so the library's own code runs unchanged above it:

- `google.oauth2.credentials.Credentials.refresh`, which every refresh of a
  stored grant goes through. It is answered from the credentials' own
  refresh token and client ID, with the errors google-auth itself raises.
- `urllib.request.urlopen`, for the code exchange (a POST to the token
  endpoint) and the userinfo request (a GET). Any other URL goes on to
  whatever `urlopen` was installed before, which under the `no_network`
  fixture records it and refuses.

A grant belongs to the OAuth client it was issued to: the same refresh token
used by another client is answered `invalid_grant`, exactly as a dead one is.
That is what a session still running on an old client ID sees, and why such
a session must never take the answer as a dead sign-in.

Nothing here knows a revoke endpoint: a request to one falls through to the
network guard, which fails the test.
"""
from __future__ import annotations

import datetime
import io
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from google.auth import _helpers
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from ..auth import TOKEN_URI
from ..userinfo import USERINFO_URL

LIVE, DEAD, RETRYABLE = "live", "dead", "retryable"


@dataclass
class Grant:
    account: str                # the address Google verified for it
    client: str                 # the OAuth client it was issued to
    scopes: tuple[str, ...]
    state: str = LIVE           # LIVE, DEAD or RETRYABLE (Google cannot be reached for it)


class _Response:
    def __init__(self, payload: dict):
        self._body = io.BytesIO(json.dumps(payload).encode())
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *args):
        return self._body.read(*args)


def _http_error(url: str, status: int, payload: dict) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, status, "error", {}, io.BytesIO(json.dumps(payload).encode()))


class FakeGoogleAccounts:
    def __init__(self):
        self.grants: dict[str, Grant] = {}
        self.refused_clients: set[str] = set()     # clients Google answers `invalid_client`
        self.exchange_down = False                 # the token endpoint answers 503 to an exchange
        self.withholds_account = False             # userinfo answers without a verified address
        self.identity_down = False                 # userinfo answers 503
        self.refreshes: list[tuple[str, str]] = []     # (refresh token, client) of every refresh asked
        self.exchanges: list[tuple[str, str]] = []     # (code, client) of every exchange asked
        self.identity_calls: list[str] = []            # the refresh token behind every identity asked
        self._codes: dict[str, tuple[str, str, tuple[str, ...] | None]] = {}
        self._spent: set[str] = set()
        self._access: dict[str, str] = {}              # access token -> refresh token
        self._count = 0

    # ── What Google holds ────────────────────────────────────────────────────

    def issue(self, token: str, account: str, *, client: str, scopes) -> None:
        """A live grant: `token`, issued to `client` for `account`."""
        self.grants[token] = Grant(account, client, tuple(scopes))

    def kill(self, token: str) -> None:
        """The user removed the access: every refresh answers invalid_grant."""
        self.grants[token].state = DEAD

    def unreachable(self, token: str, down: bool = True) -> None:
        """Google cannot be reached for this token (a retryable failure)."""
        self.grants[token].state = RETRYABLE if down else LIVE

    def code(self, code: str, token: str, account: str, scopes) -> None:
        """An authorization code: its exchange, once, issues `token` for
        `account` to the client that posts it. `scopes` None answers without
        a scope field."""
        self._codes[code] = (token, account, None if scopes is None else tuple(scopes))

    def spend(self, code: str) -> None:
        """The code was exchanged already: Google answers invalid_grant."""
        self._spent.add(code)

    def works(self, token: str) -> bool:
        """Whether the grant is still valid at Google."""
        grant = self.grants.get(token)
        return grant is not None and grant.state != DEAD

    # ── The two boundaries ───────────────────────────────────────────────────

    def install(self, monkeypatch) -> "FakeGoogleAccounts":
        previous = urllib.request.urlopen
        fake = self

        def refresh(credentials, request):
            fake._refresh(credentials)

        def urlopen(*args, **kwargs):
            # urlopen's own signature: `url` positionally or by keyword. What
            # is not Google's account side goes on exactly as it was passed,
            # so the network guard below sees every form.
            request = args[0] if args else kwargs.get("url")
            url = str(getattr(request, "full_url", request))
            if url == TOKEN_URI:
                return fake._exchange(request)
            if url == USERINFO_URL:
                return fake._userinfo(request)
            return previous(*args, **kwargs)

        monkeypatch.setattr(Credentials, "refresh", refresh)
        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        return self

    def _refresh(self, credentials) -> None:
        token, client = credentials.refresh_token, credentials.client_id
        self.refreshes.append((token, client))
        if client in self.refused_clients:
            raise RefreshError("invalid_client: Unauthorized",
                               {"error": "invalid_client", "error_description": "Unauthorized"})
        grant = self.grants.get(token)
        if grant is None or grant.state == DEAD or grant.client != client:
            raise RefreshError("invalid_grant: Bad Request",
                               {"error": "invalid_grant", "error_description": "Bad Request"})
        if grant.state == RETRYABLE:
            raise RefreshError("server_error: backend error",
                               {"error": "server_error", "error_description": "backend error"},
                               retryable=True)
        if credentials.scopes and set(credentials.scopes) - set(grant.scopes):
            raise RefreshError("invalid_scope: Bad Request",
                               {"error": "invalid_scope", "error_description": "Bad Request"})
        credentials.token = self._access_token(token)
        credentials.expiry = _helpers.utcnow() + datetime.timedelta(hours=1)

    def _access_token(self, refresh_token: str) -> str:
        self._count += 1
        access = f"at-{self._count}"
        self._access[access] = refresh_token
        return access

    def _exchange(self, request):
        form = dict(urllib.parse.parse_qsl((request.data or b"").decode()))
        code, client = form.get("code", ""), form.get("client_id", "")
        self.exchanges.append((code, client))
        if self.exchange_down:
            raise _http_error(TOKEN_URI, 503, {"error": "server_error"})
        if client in self.refused_clients:
            raise _http_error(TOKEN_URI, 401, {"error": "invalid_client",
                                               "error_description": "Unauthorized"})
        if code not in self._codes or code in self._spent:
            raise _http_error(TOKEN_URI, 400, {"error": "invalid_grant",
                                               "error_description": "Bad Request"})
        self._spent.add(code)
        token, account, scopes = self._codes[code]
        self.issue(token, account, client=client, scopes=scopes or ())
        answer = {"access_token": self._access_token(token), "refresh_token": token,
                  "expires_in": 3600, "token_type": "Bearer"}
        if scopes is not None:
            answer["scope"] = " ".join(scopes)
        return _Response(answer)

    def _userinfo(self, request):
        bearer = request.get_header("Authorization", "")
        refresh_token = self._access.get(bearer.removeprefix("Bearer "))
        self.identity_calls.append(refresh_token)
        if self.identity_down:
            raise _http_error(USERINFO_URL, 503, {})
        if refresh_token is None:
            raise _http_error(USERINFO_URL, 401, {})
        if self.withholds_account:
            return _Response({"sub": "1"})
        return _Response({"sub": "1", "email": self.grants[refresh_token].account,
                          "email_verified": True})

    def identity(self, credentials) -> str:
        """Whose grant, for a plugin whose identity is not userinfo: pass it
        as `PluginConfig.identity`. Answers as userinfo would."""
        refresh_token = self._access.get(credentials.token)
        self.identity_calls.append(refresh_token)
        if self.identity_down or refresh_token is None:
            raise OSError("the identity service is unavailable")
        return "" if self.withholds_account else self.grants[refresh_token].account
