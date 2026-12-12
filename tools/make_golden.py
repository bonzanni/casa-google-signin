#!/usr/bin/env python3
"""Write the golden data directories of the on-disk format. Run once.

    python tools/make_golden.py

`tests/golden/v4-0.1.0/` holds data directories exactly as the library's own
writers left them, and `tests/test_signin_contract.py` reads them with every
later version: a sign-in stored by 0.1.0 must still be a sign-in. So the set
is written once, by the version it is named after, committed, and never
written again: this script refuses to run when the directory is there. A
change of the format is a new directory beside it, made by a new script.

Each directory is made by driving the real sign-in code (a link, Casa's
redirect, a collect, a recovery, an erase) in the test world, with Google's
account side and Casa stood in for, and stopping the process at a write
where the directory shows an interrupted state. Nothing here writes a
sign-in file itself, so each directory is a state a real run leaves behind.
Every file is then copied byte for byte. Nothing in them is real: the
addresses are example.com's, the tokens and states are made-up words, and
the clock is fixed, so a second run on the same code would write the same
bytes.

    fresh/    never erased; a sign-in that a recovery connected, with its
              "connected" notice not yet relayed
    erased/   erased twelve times, then a sign-in that a recovery connected
              and whose "connected" notice a collect has relayed once; a
              later sign-in with another account, which a recovery decided
              on, queued the notice for, and stopped before its ack
    staged/   stopped right after the first grant was staged
    dropped/  a grant for which Google named no scope, in a collect that
              stopped after it wrote the decision to drop it
    link-meta.json   the meta of a link made at epoch 0 and of one at epoch 12
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LIBRARY / "src"))

import pytest  # noqa: E402

from casa_google_signin import token_store  # noqa: E402
from casa_google_signin.auth_flow import start  # noqa: E402
from casa_google_signin.testing import network_guard  # noqa: E402
from casa_google_signin.testing.example import EXAMPLE_CONFIG  # noqa: E402
from casa_google_signin.testing.fixtures import ProcessStopped, SignInWorld  # noqa: E402

GOLDEN = LIBRARY / "tests" / "golden" / "v4-0.1.0"
A = "a@example.com"
B = "b@example.com"


class Clock:
    """The wall clock the store stamps its records with: set by the
    scenario, half a second further at each reading."""

    def __init__(self):
        self.now = 0.0

    def at(self, moment: float) -> None:
        self.now = moment

    def __call__(self) -> float:
        self.now += 0.5
        return self.now


def _used_link(world: SignInWorld, clock: Clock, token: str, state: str, **attempt) -> str:
    """A link of this session that the user followed; the clock then stands
    two seconds after its mint. Returns its flow."""
    flow = world.attempt(token, state=state, **attempt)
    clock.at(world.casa.record(flow)["minted_ts"] + 2.0)
    return flow


def _staged_unverified(world: SignInWorld, clock: Clock, token: str, state: str, **attempt) -> dict:
    """A collect that exchanged the code and staged the grant while Google
    could not yet say whose it is. Returns the collect's answer."""
    _used_link(world, clock, token, state, **attempt)
    world.google.identity_down = True
    out = world.collect()
    world.google.identity_down = False
    assert out["status"] == "retry_later", out
    return out


def _stopped_at_ack(world: SignInWorld, step) -> None:
    """`step` (the world's collect or recovery) with the process stopped
    where it would ack: what it decided is written, the attempt is still at
    Casa."""
    try:
        with world.stop_at(world.cb, "ack"):
            step()
    except ProcessStopped:
        return
    raise AssertionError(f"the {step.__name__} did not reach its ack")


def fresh(world: SignInWorld, clock: Clock) -> dict:
    _staged_unverified(world, clock, "rt-golden-fresh", "golden-fresh")
    assert world.recover() == "promoted"
    start(world.auth, world.cb)
    return world.casa.minted[-1]


def erased(world: SignInWorld, clock: Clock) -> dict:
    assert world.recover() == "none"                 # any sign-in step takes the lock: the directory exists
    for _ in range(12):
        assert world.erase()["erasure"] == "complete"
    _staged_unverified(world, clock, "rt-golden-erased", "golden-erased")
    assert world.recover() == "promoted"             # connected with nobody listening: the notice is queued
    # The collect that stages the other account's grant relays that notice.
    out = _staged_unverified(world, clock, "rt-golden-erased-other", "golden-erased-other", account=B)
    assert out["messages"][0] == f"Example connected as {A}.", out
    _stopped_at_ack(world, world.recover)            # decided, noted, and stopped before the ack
    start(world.auth, world.cb)
    return world.casa.minted[-1]


def staged(world: SignInWorld, clock: Clock) -> None:
    _staged_unverified(world, clock, "rt-golden-staged", "golden-staged")


def dropped(world: SignInWorld, clock: Clock) -> None:
    _used_link(world, clock, "rt-golden-dropped", "golden-dropped", scopes=None)
    _stopped_at_ack(world, world.collect)


EXPECTED = {
    "fresh": {"collect.lock", "oauth_token.json", "pending_notices.json"},
    "erased": {"collect.lock", "sign_in_epoch", "oauth_token.json", "oauth_token.staged.json",
               "pending_notices.json"},
    "staged": {"collect.lock", "oauth_token.staged.json"},
    "dropped": {"collect.lock", "oauth_token.staged.json"},
}


def main() -> int:
    if GOLDEN.exists():
        print(f"{GOLDEN.relative_to(LIBRARY)} is already there. The golden set is written once "
              "and never again; a new format gets a new directory.", file=sys.stderr)
        return 1
    metas = []
    with tempfile.TemporaryDirectory() as scratch, network_guard() as guard:
        made = Path(scratch) / "made"
        for scenario in (fresh, erased, staged, dropped):
            with pytest.MonkeyPatch.context() as patch:
                clock = Clock()
                patch.setattr(token_store.time, "time", clock)
                world = SignInWorld(EXAMPLE_CONFIG, Path(scratch) / scenario.__name__, patch)
                world.configure(A)
                meta = scenario(world, clock)
                if meta is not None:
                    metas.append(meta)
                files = world.files()
                assert set(files) == EXPECTED[scenario.__name__], sorted(files)
                target = made / scenario.__name__
                target.mkdir(parents=True)
                for name, data in files.items():
                    (target / name).write_bytes(data)
        guard.check()
        assert [meta["epoch"] for meta in metas] == [0, 12], metas
        (made / "link-meta.json").write_text(json.dumps(metas, indent=2) + "\n", encoding="utf-8")
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(made, GOLDEN)
    for path in sorted(GOLDEN.rglob("*")):
        if path.is_file():
            print(path.relative_to(LIBRARY))
    return 0


if __name__ == "__main__":
    sys.exit(main())
