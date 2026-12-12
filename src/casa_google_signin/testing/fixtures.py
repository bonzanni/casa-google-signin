"""Pytest fixtures for the library's tests and every plugin's tests.

A plugin's root conftest takes them all with
`from casa_google_signin.testing.fixtures import *`.
"""
from __future__ import annotations

import contextlib
import json
import secrets
from dataclasses import dataclass
from pathlib import Path

import pytest

from . import network_guard
from .. import durable, erasure, locks, records, token_store
from ..auth import GoogleAuth
from ..auth_flow import collect_pass, recover
from .example import EXAMPLE_CONFIG
from .fake_casa import FakeCasa, state_hash
from .fake_google_accounts import FakeGoogleAccounts

__all__ = ["no_network", "signin_world", "make_signin_world"]

_SLOT_FILES = {
    "active": token_store.ACTIVE_NAME,
    "staged": token_store.STAGED_NAME,
    "notices": token_store.NOTICE_NAME,
    "epoch": token_store.EPOCH_NAME,
}

CURRENT = object()      # "as the session and the store are now", as an argument default


@pytest.fixture(autouse=True)
def no_network():
    """No test reaches Google or any other host, and nothing asks Google to
    revoke a token. Yields the guard: `.revokes` and `.attempts` list what was
    refused. Either list non-empty fails the test at teardown, also when the
    code under test caught the error. A test that patches urlopen for its own
    call answers locally and is unaffected."""
    with network_guard() as guard:
        yield guard
    guard.check()


@dataclass
class Write:
    """One write or removal of a file in the data directory."""
    kind: str               # "write" or "unlink"
    name: str               # the file's name
    payload: object         # what was written; None for a removal
    held: bool              # whether this process held the sign-in lock at that moment


class ProcessStopped(BaseException):
    """The process stopped at this point: a kill, a power loss. Not an
    Exception, so no handler in the code under test turns it into an
    ordinary failure; the test catches it and goes on with a new session on
    the same data directory."""


class Session:
    """What an erase needs of the session that runs it: its sign-in, and a
    way to take the process out of service."""

    def __init__(self, auth: GoogleAuth):
        self.auth = auth
        self.left = 0

    def leave(self) -> None:
        self.left += 1
        self.auth.deactivate()


class SignInWorld:
    """One data directory with the sessions that share it, Google's account
    side and Casa, for a test.

    `auth` is the session a test acts as; `configure` starts another one on
    the same directory, with another address or OAuth client, as a restart
    with changed values does. Earlier sessions keep running with what they
    were started with: hold on to their `auth` to act as them.
    """

    SECRET = "client-secret"

    def __init__(self, config, root: Path, monkeypatch):
        self.config = config
        self.dir = Path(root) / "data"
        self.operator = "operator@example.com"
        self.client = "client-example"
        self._monkeypatch = monkeypatch
        self.google = FakeGoogleAccounts().install(monkeypatch)
        self.casa = FakeCasa(Path(root), monkeypatch, product=config.product, plugin=config.slug)
        self.cb = self.casa.cb
        self.auth = self.configure(self.operator)

    @property
    def store(self):
        return self.auth.store

    # ── Sessions ─────────────────────────────────────────────────────────────

    def configure(self, address: str, client: str | None = None) -> GoogleAuth:
        """A restart with `address` (and `client`) configured: a new session
        on the same data directory, which becomes `auth`."""
        config = self.config
        self._monkeypatch.setenv(config.client_id_env, client or self.client)
        self._monkeypatch.setenv(config.client_secret_env, self.SECRET)
        self._monkeypatch.setenv(config.user_email_env, address)
        fresh = GoogleAuth(config, str(self.dir))
        fresh.read_env()
        self.auth = fresh
        return fresh

    def restart(self) -> GoogleAuth:
        """The same configuration in a new process: nothing in service."""
        return self.configure(self.auth.subject_email, self.auth.client_id)

    # ── Casa and Google, for one sign-in ─────────────────────────────────────

    def attempt(self, token: str | None = None, *, account: str | None = None, scopes=CURRENT,
                epoch=CURRENT, owner=None, awaiting: bool = False, claimed: bool = False,
                query=None, minted_ts="next", meta=CURRENT, outcome=None,
                state: str | None = None) -> str:
        """A sign-in link as Casa lists it, minted by this session (or by
        `owner`), and, unless `awaiting`, used: its result is ready, and its
        code exchanges for `token`, granted by `account` with `scopes`.
        `claimed` is a result a collector picked up and never acked.
        Returns the flow's hash."""
        state = state or secrets.token_urlsafe(32)
        h = state_hash(state)
        if meta is CURRENT:
            meta = records.link_meta_payload(
                self.config.slug, self.store.epoch() if epoch is CURRENT else epoch,
                owner or self.auth.owner)
        if not awaiting and outcome is None and query is None:
            query = [["code", f"code-{h}"]]
            self.google.code(f"code-{h}", token or f"rt-{h[:8]}",
                             account or self.auth.subject_email,
                             self.config.scopes if scopes is CURRENT else scopes)
        self.casa.attempt(state, meta, minted_ts=minted_ts, query=query, outcome=outcome)
        if claimed:
            self.cb.collect(h)
            self.casa.claim(h)
        return h

    def connect(self, token: str, account: str | None = None, **attempt) -> dict:
        """A complete sign-in by this session: a used link, then a collect."""
        self.attempt(token, account=account, **attempt)
        return collect_pass(self.auth, self.cb)

    def stage(self, token: str = "rt-staged", *, account: str | None = None, scopes=CURRENT,
              age: float = 0.0, flow: str | None = None, minted_ts: float | None = None) -> str:
        """A grant of this session in the staged slot, written `age` seconds
        ago and not yet verified. Returns its flow."""
        flow = flow or secrets.token_hex(32)
        scopes = self.config.scopes if scopes is CURRENT else scopes
        self.google.issue(token, account or self.auth.subject_email,
                          client=self.auth.client_id, scopes=scopes)
        with locks.collect_lock(self.dir):
            self.store.stage(token, flow, minted_ts or self.casa.next_mint_time(), scopes,
                             self.auth.owner)
            if age:
                path = self.dir / token_store.STAGED_NAME
                raw = json.loads(path.read_text())
                durable.durable_write(path, dict(raw, staged_ts=raw["staged_ts"] - age))
        return flow

    def active(self, token: str = "rt-active", *, account: str | None = None, owner=None,
               scopes=CURRENT, flow: str | None = None, generation: float | None = None,
               epoch=CURRENT) -> records.Credential:
        """A stored sign-in, as a completed sign-in of this session (or of
        `owner`) left it; Google holds its grant for that owner's client.
        Returns the record as stored."""
        owner = owner or self.auth.owner
        scopes = self.config.scopes if scopes is CURRENT else scopes
        account = account or owner.address
        self.google.issue(token, account, client=owner.client, scopes=scopes)
        with locks.collect_lock(self.dir):
            self.store.write_active(records.Credential(
                refresh_token=token, flow=flow or secrets.token_hex(32),
                generation=generation or self.casa.next_mint_time(), account=account,
                scopes=tuple(scopes), epoch=self.store.epoch() if epoch is CURRENT else epoch,
                owner=owner))
        return records.parse_active(self.raw("active"))

    def collect(self, auth: GoogleAuth | None = None) -> dict:
        return collect_pass(auth or self.auth, self.cb)

    def recover(self, auth: GoogleAuth | None = None, wait: float = 0.0) -> str:
        return recover(auth or self.auth, self.cb, wait)

    def erase(self, keep_sign_in: bool = False, auth: GoogleAuth | None = None, **kwargs) -> dict:
        """One of the two erases, run by this session."""
        return erasure.erase(Session(auth or self.auth), keep_sign_in=keep_sign_in, **kwargs)

    # ── The data directory ───────────────────────────────────────────────────

    def files(self) -> dict[str, bytes]:
        """Every file of the data directory with its bytes. Read with `open`,
        so it still works while `unreadable` is in force."""
        out = {}
        if self.dir.is_dir():
            for path in sorted(self.dir.iterdir()):
                if path.is_file():
                    with open(path, "rb") as handle:
                        out[path.name] = handle.read()
        return out

    def held(self) -> str:
        """Everything in the data directory's files, as one text: a token
        that is not in it is not stored here."""
        return " ".join(data.decode("utf-8", "replace") for data in self.files().values())

    def raw(self, slot: str):
        """The JSON a sign-in file holds, as it is on disk."""
        with open(self.dir / _SLOT_FILES[slot], "rb") as handle:
            return json.loads(handle.read())

    @contextlib.contextmanager
    def unreadable(self, slot: str):
        """While open, reading that sign-in file ("active", "staged",
        "notices" or "epoch") fails as a file the process may not read does.
        The file itself is untouched."""
        name = _SLOT_FILES[slot]
        real = Path.read_bytes

        def read_bytes(path, *args, **kwargs):
            if path.name == name:
                raise PermissionError(13, "Permission denied")
            return real(path, *args, **kwargs)

        with self._monkeypatch.context() as patch:
            patch.setattr(Path, "read_bytes", read_bytes)
            yield

    @contextlib.contextmanager
    def patched(self, target, name: str, value):
        """While open, `target.name` is `value`."""
        with self._monkeypatch.context() as patch:
            patch.setattr(target, name, value)
            yield

    @contextlib.contextmanager
    def stop_at(self, target, name: str, *, after: bool = False, when=None):
        """While open, the process stops (ProcessStopped) when
        `target.name` is called: before the call does anything, or, with
        `after`, right after it returned. `when(*args, **kwargs)` narrows it
        to the calls it answers True for."""
        real = getattr(target, name)

        def stopping(*args, **kwargs):
            if when is not None and not when(*args, **kwargs):
                return real(*args, **kwargs)
            if after:
                real(*args, **kwargs)
            raise ProcessStopped(f"stopped {'after' if after else 'at'} {name}")

        with self._monkeypatch.context() as patch:
            patch.setattr(target, name, stopping)
            yield

    @contextlib.contextmanager
    def writes(self):
        """While open, records every write and removal of a file in the data
        directory (the durable helpers the store writes through, and the
        erase's deletions), with whether this process held the sign-in lock
        at that moment. Yields the list."""
        seen: list[Write] = []
        real_write, real_unlink = durable.durable_write, durable.unlink_durably
        real_remove = erasure._remove
        directory = self.dir.resolve()

        def note(kind, path, payload):
            path = Path(path)
            if path.parent.resolve() == directory:
                seen.append(Write(kind, path.name, payload, locks.held(directory)))

        def durable_write(path, payload):
            note("write", path, payload)
            return real_write(path, payload)

        def unlink_durably(path):
            note("unlink", path, None)
            return real_unlink(path)

        def remove(path):
            note("unlink", path, None)
            return real_remove(path)

        with self._monkeypatch.context() as patch:
            patch.setattr(durable, "durable_write", durable_write)
            patch.setattr(durable, "unlink_durably", unlink_durably)
            patch.setattr(erasure, "_remove", remove)
            yield seen


@pytest.fixture
def make_signin_world(tmp_path, monkeypatch):
    """Builds the sign-in world for a plugin's own configuration:
    `make_signin_world(config)`. One world per test."""
    def make(config) -> SignInWorld:
        return SignInWorld(config, tmp_path, monkeypatch)
    return make


@pytest.fixture
def signin_world(make_signin_world) -> SignInWorld:
    """The sign-in world for the example configuration: the real sign-in
    code on a temporary data directory, the real callback client over a
    temporary spool, and stand-ins for what Google's account side and Casa
    do. A plugin's conftest defines its own with `make_signin_world`."""
    return make_signin_world(EXAMPLE_CONFIG)
