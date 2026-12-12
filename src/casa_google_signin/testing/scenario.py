"""One long run through every path of the sign-in, for the tests that must
hold on all of them at once: no request to a revoke endpoint, every write
under the lock, every written file a complete record.

`every_sign_in_path(world)` drives the real code in a `SignInWorld` through
each way a sign-in can go: connected, replaced, refused for each reason,
kept, dropped, settled by a recovery, left to another session, removed after
a dead answer, erased both ways. It asserts only that each step went the way
it is named, so a test that wraps it knows the path really ran; what a test
checks about the whole run (the guard, a spy) is the test's own.
"""
from __future__ import annotations

from .. import auth_flow, erasure, locks
from ..auth_flow import STAGE_VERIFY_LIMIT_S, start
from ..errors import RefreshTerminal
from .fixtures import ProcessStopped, SignInWorld

__all__ = ["every_sign_in_path"]

JO = "jo@example.org"


def every_sign_in_path(world: SignInWorld) -> list[str]:
    """Run every path; returns the names of the steps, in order."""
    done: list[str] = []
    config = world.config
    scopes = config.scopes
    operator = world.auth

    def step(name: str, went_as_named: bool = True) -> None:
        assert went_as_named, f"the step {name!r} did not go as it is named"
        done.append(name)

    # A link, and a first sign-in through it.
    start(world.auth, world.cb)
    step("a link is made", len(world.casa.waiting()) == 1)
    step("an unused link is left alone", world.collect()["promoted"] is False)
    step("a sign-in connects", world.connect("rt-first")["promoted"])
    step("a grant is served, then refreshed again",
         bool(world.auth.google_grant()[0]) and bool(world.auth.google_grant(force_refresh=True)[0]))
    world.auth.probe_refresh("rt-first", scopes)
    step("a probe refreshes without writing")

    # Sign-ins that are not connected, each for its own reason.
    world.attempt("rt-other-account", account=JO)
    step("another account's sign-in is dropped", world.collect()["promoted"] is False)
    world.attempt("rt-partial", scopes=scopes[:-1])
    step("a sign-in without every permission is dropped", world.collect()["promoted"] is False)
    world.attempt("rt-no-scope", scopes=None)
    step("a sign-in for which Google named no scope is dropped", world.collect()["promoted"] is False)
    world.attempt("rt-nobody")
    world.google.withholds_account = True
    step("a sign-in with no verified address is dropped", world.collect()["promoted"] is False)
    world.google.withholds_account = False
    world.attempt(query=[["error", "access_denied"]])
    step("a denied sign-in is acked", world.collect()["promoted"] is False)
    world.attempt(query=[["code", "one"], ["code", "two"]])
    step("an unusable answer is acked", world.collect()["promoted"] is False)
    world.attempt(outcome="expired")
    step("an attempt Casa ended is acked", world.collect()["promoted"] is False)
    world.attempt("rt-no-mint-time", minted_ts=None)
    step("a link without a mint time is never staged", world.collect()["promoted"] is False)
    world.attempt("rt-too-old", minted_ts=1700000000.0)
    step("a link older than the sign-in is discarded", world.collect()["promoted"] is False)
    lost = world.attempt("rt-lost", claimed=True)
    (world.casa.spool / "results" / f".collect-{lost}-deadbeef").unlink()
    step("a result that was lost is acked", world.collect()["promoted"] is False)

    # The exchange, failing each way, then working.
    spent = world.attempt("rt-spent")
    world.google.spend(f"code-{spent}")
    step("a dead code is acked", world.collect()["status"] == "ok")
    kept = world.attempt("rt-second")
    world.google.exchange_down = True
    step("a busy token endpoint ends the pass", world.collect()["status"] == "retry_later")
    world.google.exchange_down = False
    world.casa.claim(kept)
    world.google.refused_clients.add(world.client)
    step("a refused client ends the pass", world.collect()["status"] == "configuration_error")
    world.google.refused_clients.clear()
    step("a newer sign-in replaces the stored one", world.collect()["promoted"])

    # A stage Google cannot verify: kept, connected by a recovery, or dropped.
    world.attempt("rt-third")
    world.google.identity_down = True
    step("a stage Google cannot verify yet is kept", world.collect()["status"] == "retry_later")
    world.google.identity_down = False
    step("a recovery connects the kept stage", world.recover() == "promoted")
    step("its notice is relayed", world.collect()["status"] == "ok")
    world.stage("rt-unverifiable", age=STAGE_VERIFY_LIMIT_S + 60)
    world.google.unreachable("rt-unverifiable")
    step("a stage past the limit is dropped", world.collect()["status"] == "ok")
    world.stage("rt-dead-stage")
    world.google.kill("rt-dead-stage")
    step("a recovery settles a dead stage", world.recover() == "settled")
    step("and the next collect says so", world.collect()["messages"] != [config.texts.empty_pass])
    world.stage("rt-interrupted", account=JO)
    try:
        with world.stop_at(world.cb, "ack"):
            world.recover()
    except ProcessStopped:
        pass
    step("a decision interrupted by a stop is finished later", world.collect(world.restart())["status"] == "ok")

    # A restart, and a sign-in whose activation fails.
    step("a restarted process brings the sign-in into service",
         world.recover() == "none" and world.auth.in_service)

    def failing():
        raise RuntimeError("runtime not rebuilt")
    world.auth.on_activate = failing
    world.attempt("rt-fourth")
    step("a failed activation is not connected", world.collect()["status"] == "retry_later")
    world.auth.on_activate = None
    step("and connects once the activation works", world.recover() == "none" and world.auth.in_service)

    # A grant that lacks a permission, and a newer complete one adopted.
    incomplete = world.restart()
    incomplete.activate(world.active("rt-incomplete", scopes=scopes[:-1]))
    world.active("rt-complete")
    step("a newer complete sign-in is adopted", bool(incomplete.google_grant()[0]))

    # Another session: its link, its stage, its sign-in, its notice.
    other = world.configure(JO, "client-other")
    world.stage("rt-theirs-stage")
    world.attempt("rt-theirs-link")
    mine = world.configure(operator.subject_email, operator.client_id)
    step("another session's link and stage are left alone", world.collect(mine)["promoted"] is False)
    step("and its own session finishes them",
         world.recover(other) == "promoted" and world.collect(other)["promoted"])
    step("another session's sign-in is not brought into service",
         world.recover(mine) == "none" and not mine.in_service)

    # A sign-in Google no longer honours.
    world.google.kill("rt-theirs-link")
    gone = world.configure(JO, "client-other")
    step("a dead sign-in is removed by its own session",
         world.recover(gone) == "none" and world.store.load_active() is None)
    try:
        gone.google_grant()
    except RefreshTerminal:
        step("and nothing is served without one")

    # The erases.
    mine = world.configure(operator.subject_email, operator.client_id)
    step("a sign-in to erase", world.connect("rt-last")["promoted"])
    world.stage("rt-last-stage")
    start(world.auth, world.cb)
    (world.dir / "items.db").write_text("the plugin's own data")
    step("the data-only erase keeps the sign-in",
         world.erase(keep_sign_in=True)["erasure"] == "complete" and world.store.load_active() is not None)
    with locks.collect_lock(world.dir), world.patched(erasure, "ERASE_LOCK_WAIT_S", 0.05):
        step("an erase that finds the lock held changes nothing",
             world.erase()["erasure"] == "incomplete")
    remove = erasure._remove

    def refuse_the_sign_in(path):
        if path.name == "oauth_token.json":
            raise PermissionError(13, "Permission denied")
        remove(path)
    with world.patched(erasure, "_remove", refuse_the_sign_in):
        step("an erase that cannot delete a file is incomplete", world.erase()["erasure"] == "incomplete")
    step("nothing from before the erase is used",
         world.recover(world.restart()) == "none" and world.collect()["promoted"] is False)
    step("the full erase completes", world.erase()["erasure"] == "complete")
    step("a sign-in after the erase connects", world.connect("rt-after")["promoted"])
    step("and is erased again", world.erase()["erasure"] == "complete")
    assert auth_flow.collect_pass(world.auth, world.cb)["promoted"] is False
    return done
