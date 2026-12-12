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

import re
import urllib.parse

from .. import auth_flow, erasure, locks
from ..auth import AUTH_URI
from ..auth_flow import STAGE_VERIFY_LIMIT_S, start
from ..errors import RefreshTerminal
from ..token_store import ACTIVE_NAME, EPOCH_NAME, STAGED_NAME
from .fake_casa import state_hash
from .fixtures import ProcessStopped, SignInWorld

__all__ = ["every_sign_in_path"]

JO = "jo@example.org"


def _fits(text: str, template: str) -> bool:
    """Whether `text` is `template` with its placeholders filled in."""
    parts = re.split(r"\{[a-z_]+\}", template)
    return re.fullmatch(".+".join(map(re.escape, parts)), text, re.S) is not None


def every_sign_in_path(world: SignInWorld) -> list[str]:
    """Run every path; returns the names of the steps, in order."""
    done: list[str] = []
    config = world.config
    texts = config.texts
    scopes = config.scopes
    operator = world.auth

    def step(name: str, went_as_named: bool = True) -> None:
        assert went_as_named, f"the step {name!r} did not go as it is named"
        done.append(name)

    def says(out: dict, template: str, *, status: str = "ok", promoted: bool = False) -> bool:
        """The collect answered `status` and `promoted`, with a sentence of
        `template` among what it said."""
        return (out["status"] == status and out["promoted"] is promoted
                and any(_fits(message, template) for message in out["messages"]))

    def stored() -> str | None:
        """The refresh token of the stored sign-in of the epoch in force."""
        active = world.store.load_active()
        return None if active is None else active.refresh_token

    def acked(flow: str) -> bool:
        return flow in world.casa.acked

    def staged() -> bool:
        return (world.dir / STAGED_NAME).exists()

    def refused(flow: str, template: str, *, exchanged: bool = True) -> bool:
        """The attempt `flow` was acked with a sentence of `template`, and the
        stored sign-in and the staged slot are as they were."""
        held, before = stored(), len(world.google.exchanges)
        out = world.collect()
        return (says(out, template) and acked(flow) and stored() == held and not staged()
                and (len(world.google.exchanges) > before) is exchanged)

    # A link, and a first sign-in through it.
    link = urllib.parse.urlsplit(start(world.auth, world.cb)["auth_url"])
    carried = urllib.parse.parse_qs(link.query).get("state", [""])
    waiting = world.casa.waiting()
    step("a link is made",
         link._replace(query="").geturl() == AUTH_URI
         and len(waiting) == 1 and [state_hash(state) for state in carried] == waiting)
    step("an unused link is left alone",
         world.collect() == {"status": "ok", "messages": [texts.empty_pass], "promoted": False}
         and world.casa.waiting() == waiting)
    step("a sign-in connects",
         world.connect("rt-first")["promoted"] and stored() == "rt-first" and world.auth.in_service)
    served = world.auth.google_grant()[0]
    refreshed = world.auth.google_grant(force_refresh=True)[0]
    step("a grant is served, then refreshed again",
         bool(served) and bool(refreshed) and refreshed != served
         and world.google.refreshes[-1] == ("rt-first", world.client))
    files, asked = world.files(), len(world.google.refreshes)
    with world.writes() as written:
        world.auth.probe_refresh("rt-first", scopes)
    step("a probe refreshes without writing",
         world.google.refreshes[asked:] == [("rt-first", world.client)]
         and written == [] and world.files() == files)

    # Sign-ins that are not connected, each for its own reason.
    flow = world.attempt("rt-other-account", account=JO)
    step("another account's sign-in is dropped", refused(flow, texts.wrong_account))
    flow = world.attempt("rt-partial", scopes=scopes[:-1])
    step("a sign-in without every permission is dropped", refused(flow, texts.missing_scopes_drop))
    flow = world.attempt("rt-no-scope", scopes=None)
    step("a sign-in for which Google named no scope is dropped",
         refused(flow, texts.missing_scopes_drop))
    flow = world.attempt("rt-nobody")
    world.google.withholds_account = True
    step("a sign-in with no verified address is dropped", refused(flow, texts.no_account))
    world.google.withholds_account = False
    flow = world.attempt(query=[["error", "access_denied"]])
    step("a denied sign-in is acked", refused(flow, texts.not_granted, exchanged=False))
    flow = world.attempt(query=[["code", "one"], ["code", "two"]])
    step("an unusable answer is acked", refused(flow, texts.callback_unusable, exchanged=False))
    flow = world.attempt(outcome="expired")
    step("an attempt Casa ended is acked", refused(flow, texts.done_expired, exchanged=False))
    flow = world.attempt("rt-no-mint-time", minted_ts=None)
    step("a link without a mint time is never staged", refused(flow, texts.no_mint_time, exchanged=False))
    flow = world.attempt("rt-too-old", minted_ts=1700000000.0)
    step("a link older than the sign-in is discarded", refused(flow, texts.superseded, exchanged=False))
    lost = world.attempt("rt-lost", claimed=True)
    (world.casa.spool / "results" / f".collect-{lost}-deadbeef").unlink()
    step("a result that was lost is acked", refused(lost, texts.result_lost, exchanged=False))

    # The exchange, failing each way, then working.
    spent = world.attempt("rt-spent")
    world.google.spend(f"code-{spent}")
    step("a dead code is acked", refused(spent, texts.exchange_terminal))
    kept = world.attempt("rt-second")
    world.google.exchange_down = True
    step("a busy token endpoint ends the pass",
         says(world.collect(), texts.exchange_retry, status="retry_later")
         and not acked(kept) and stored() == "rt-first")
    world.google.exchange_down = False
    world.casa.claim(kept)
    world.google.refused_clients.add(world.client)
    step("a refused client ends the pass",
         says(world.collect(), texts.exchange_config, status="configuration_error")
         and not acked(kept) and stored() == "rt-first")
    world.google.refused_clients.clear()
    step("a newer sign-in replaces the stored one",
         world.collect()["promoted"] and acked(kept) and stored() == "rt-second")

    # A stage Google cannot verify: kept, connected by a recovery, or dropped.
    world.attempt("rt-third")
    world.google.identity_down = True
    step("a stage Google cannot verify yet is kept",
         says(world.collect(), texts.stage_retry, status="retry_later")
         and staged() and stored() == "rt-second")
    world.google.identity_down = False
    step("a recovery connects the kept stage",
         world.recover() == "promoted" and stored() == "rt-third" and not staged())
    step("its notice is relayed",
         says(world.collect(), texts.connected) and stored() == "rt-third")
    world.stage("rt-unverifiable", age=STAGE_VERIFY_LIMIT_S + 60)
    world.google.unreachable("rt-unverifiable")
    step("a stage past the limit is dropped",
         says(world.collect(), texts.dropped) and not staged() and stored() == "rt-third")
    world.stage("rt-dead-stage")
    world.google.kill("rt-dead-stage")
    step("a recovery settles a dead stage",
         world.recover() == "settled" and not staged() and stored() == "rt-third")
    step("and the next collect says so", says(world.collect(), texts.terminal_drop))
    interrupted = world.stage("rt-interrupted", account=JO)
    stopped = False
    try:
        with world.stop_at(world.cb, "ack"):
            world.recover()
    except ProcessStopped:
        stopped = True
    # The stop came after the verdict was written on the stage and before
    # the ack: that is the decision the restarted process has to finish.
    decided = (stopped and staged() and not acked(interrupted)
               and (world.raw("staged")["verdict"] or {}).get("disposition") == "wrong_account")
    step("a decision interrupted by a stop is finished later",
         decided and says(world.collect(world.restart()), texts.wrong_account)
         and acked(interrupted) and not staged() and stored() == "rt-third")

    # A restart, and a sign-in whose activation fails.
    step("a restarted process brings the sign-in into service",
         world.recover() == "none" and world.auth.in_service
         and world.auth.active_refresh_token == "rt-third")

    def failing():
        raise RuntimeError("runtime not rebuilt")
    world.auth.on_activate = failing
    flow = world.attempt("rt-fourth")
    step("a failed activation is not connected",
         says(world.collect(), texts.activation_failed, status="retry_later")
         and not acked(flow) and world.auth.active_refresh_token != "rt-fourth")
    world.auth.on_activate = None
    step("and connects once the activation works",
         world.recover() == "none" and world.auth.in_service
         and world.auth.active_refresh_token == "rt-fourth")

    # A grant that lacks a permission, and a newer complete one adopted.
    incomplete = world.restart()
    incomplete.activate(world.active("rt-incomplete", scopes=scopes[:-1]))
    world.active("rt-complete")
    step("a newer complete sign-in is adopted",
         bool(incomplete.google_grant()[0]) and incomplete.active_refresh_token == "rt-complete")

    # Another session: its link, its stage, its sign-in, its notice.
    other = world.configure(JO, "client-other")
    their_stage = world.stage("rt-theirs-stage")
    their_link = world.attempt("rt-theirs-link")
    mine = world.configure(operator.subject_email, operator.client_id)
    step("another session's link and stage are left alone",
         says(world.collect(mine), texts.other_session_address)
         and not acked(their_link) and their_link in world.casa.waiting()
         and world.raw("staged")["flow"] == their_stage and stored() == "rt-complete")
    step("and its own session finishes them",
         world.recover(other) == "promoted" and world.collect(other)["promoted"]
         and world.raw("active")["refresh_token"] == "rt-theirs-link"
         and world.raw("active")["owner"]["client"] == "client-other" and acked(their_link))
    step("another session's sign-in is not brought into service",
         world.recover(mine) == "none" and not mine.in_service
         and world.raw("active")["refresh_token"] == "rt-theirs-link")

    # A sign-in Google no longer honours.
    world.google.kill("rt-theirs-link")
    gone = world.configure(JO, "client-other")
    step("a dead sign-in is removed by its own session",
         world.recover(gone) == "none" and world.store.load_active() is None
         and not (world.dir / ACTIVE_NAME).exists())
    try:
        gone.google_grant()
    except RefreshTerminal:
        served = False
    else:
        served = True
    step("and nothing is served without one", not served)

    # The erases.
    mine = world.configure(operator.subject_email, operator.client_id)
    step("a sign-in to erase", world.connect("rt-last")["promoted"] and stored() == "rt-last")
    world.stage("rt-last-stage")
    start(world.auth, world.cb)
    (world.dir / "items.db").write_text("the plugin's own data")
    step("the data-only erase keeps the sign-in",
         world.erase(keep_sign_in=True)["erasure"] == "complete" and stored() == "rt-last"
         and staged() and not (world.dir / "items.db").exists())
    with locks.collect_lock(world.dir), world.patched(erasure, "ERASE_LOCK_WAIT_S", 0.05):
        files = world.files()
        step("an erase that finds the lock held changes nothing",
             world.erase() == {"erasure": "incomplete", "report": texts.erase_busy}
             and world.files() == files)
    remove = erasure._remove

    def refuse_the_sign_in(path):
        if path.name == ACTIVE_NAME:
            raise PermissionError(13, "Permission denied")
        remove(path)
    with world.patched(erasure, "_remove", refuse_the_sign_in):
        result = world.erase()
        step("an erase that cannot delete a file is incomplete",
             result["erasure"] == "incomplete" and ACTIVE_NAME in result["report"]
             and (world.dir / ACTIVE_NAME).exists())
    restarted = world.restart()
    step("nothing from before the erase is used",
         world.recover(restarted) == "none" and not restarted.in_service and stored() is None
         and says(world.collect(), texts.old_sign_in) and world.casa.waiting() == [])
    only_kept = {locks.LOCK_NAME, EPOCH_NAME}
    step("the full erase completes",
         world.erase()["erasure"] == "complete" and set(world.files()) == only_kept)
    step("a sign-in after the erase connects",
         world.connect("rt-after")["promoted"] and stored() == "rt-after")
    step("and is erased again",
         world.erase()["erasure"] == "complete" and set(world.files()) == only_kept)
    assert auth_flow.collect_pass(world.auth, world.cb)["promoted"] is False
    return done
