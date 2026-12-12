# Changelog

## 0.1.0 (unreleased)

- The vendoring tool (`tools/vendor.py`), the manifest and the plugin-side
  test that checks a vendored copy.
- `durable`, `locks`, `errors`, `casa_broker` and `casa_callback`, moved from
  the Google Calendar plugin; `casa_callback` takes the product name as an
  argument.
- `casa_google_signin.testing`: the `no_network` fixture every test runs
  under.
- `config`: `PluginConfig`, `ToolNames`, `McpConfig` and the texts of Google's
  MCP server (`Texts`), rendered for the example configuration in
  `tests/golden/texts.json`.
- `google_mcp`: the client for Google's hosted MCP server, moved from the
  Google Calendar plugin and parameterised by `PluginConfig`; one wording for
  every plugin.
- `records`: the on-disk format, schema 4 (link meta 2). Every record names
  the sign-in epoch it was made in and the session that made it. A record
  with a key missing, a wrong type or a value the format excludes is not a
  record; no earlier format is read. The writers refuse to write what their
  reader would not read back.
- `token_store`: the active record, the stage, the sign-in epoch and the
  queued notices. One function (`is_current`) judges every kind of record by
  its epoch. A file that is there and cannot be read is never treated as an
  absent one, the notice file included, and a `sign_in_epoch` that holds
  anything but an integer of 0 or more cannot be read. A stage needs the mint
  time of its link. A notice holds only in its own epoch, and one that
  announces a completed sign-in only while that sign-in is the stored one.
- `config`: `PluginConfig` is complete (`slug`, `identity`, `erase`, and the
  derived link kind, environment names and log prefix); `EraseConfig` holds
  what a plugin adds to an erase; `Texts` holds every sentence of the
  sign-in, the setup, the collect and the erase.
- `auth`: one session's sign-in. `read_env` strips and lower-cases the
  configured address before it checks anything. A session refreshes,
  activates, adopts and removes only the records it owns (same OAuth client,
  same configured address); a stored sign-in is removed only after its own
  session's refresh answered that the grant is dead. A process is in service
  only once its activation hook returned, and keeps the sign-in epoch it was
  activated in. No path calls Google's revoke endpoint.
- `userinfo`: the verified address of a grant, from Google's OpenID userinfo.
- `auth_flow`: `start`, `reconcile_stage`, `recover` and `collect_pass`. A
  collect pass leaves another session's link, stage, sign-in and notice
  alone; never exchanges a link Casa has no mint time for; discards a link
  older than the stored sign-in; acks a link from before an erase, also one
  nobody used yet. Its answer is decided once, at the end of the pass and
  under the lock: it says "connected" only for the sign-in that is stored
  and in service at that moment.
- `erasure`: the full and the data-only erase, with a plugin's `EraseConfig`
  hooks. "Nothing held" only for a data directory that does not exist; one
  that cannot be inspected is an incomplete erase. The full erase raises the
  sign-in epoch before it deletes anything and takes the process out of
  service. An erase takes the sign-in lock first, waited for with nothing
  else held; under it the plugin's `outer_context`, tried once and never
  waited for (work that is running: nothing was erased, and the lock is let
  go at once); then the epoch; then the plugin's `walk_context`. The
  plugin's work is never left waiting for its own lock behind an erase that
  is still waiting for the sign-in lock. The README says what a plugin keeps
  to so that none of these waits is for another: the outer context answers
  at once; the walk lock is an innermost one, which nobody waits under; and
  what the library runs for the plugin under its locks (`on_activate`,
  `on_leave`, `before_delete`, `identity`) waits for nothing that another
  process or call has to do first (a lock, a process ending, a reply), an
  innermost lock aside.
- `casa_google_signin.testing`: `FakeGoogleAccounts` (google-auth's refresh,
  the token endpoint and userinfo, answered by refresh token and OAuth
  client), `FakeCasa` (the real callback client over a temporary spool, and
  a broker stand-in), the `signin_world` and `make_signin_world` fixtures,
  and `every_sign_in_path`, one run through each way a sign-in can go.
- `service`: `Service`, the sign-in decisions a tool makes. `check()` runs
  before every call that needs the sign-in: a process in service compares
  the stored sign-in epoch with the one it was activated in, fails the call
  when the epoch cannot be read, leaves service when the stored sign-in is
  gone or another session's, and moves in place, under the lock, to a
  replacement its own session made. `require()` is the gate before a
  product tool and names another session's sign-in before any other reason.
  `probe()` asks Google once without the lock and never about another
  session's record; `settle()` answers, under the lock and comparing the
  whole record, whether a record read earlier is still the stored one.
- `Service.setup()`: the setup tool's answer. It decides from the stored
  sign-in without the lock and asks Google once without it. A link is made
  only under the lock, after the stored sign-in and the stage were read
  there again; if any stored key changed, the decision starts over from what
  was read, twice at most, and a finished sign-in found waiting there is
  answered as waiting, with no link. The link is handed to Casa after the
  lock is released. Another session's sign-in is named before anything else
  and never asked about. The statuses are `already_connected`,
  `permissions_update_needed`, `reauthorization_needed`, `retry_later`,
  `configuration_error`, `unavailable` and `link_not_handed_over`; the
  answer never holds the link's URL.
- `SignIn`, the one object a plugin's server holds: `startup()` (the data
  directory and the settings, nothing else), `require()`, `setup()`,
  `collect()`, `erase()` and `google_mcp()`, with the `on_activate` and
  `on_leave` hooks. The package names it together with the configuration
  classes and the errors a plugin catches.
- `SignIn.serving(ctx)`, the seventh call: a server's tool wrapper enters it
  around every call, so a link handed to Casa names the call being served.
- `SignIn.account`, `SignIn.data_dir` and `SignIn.plugin_root`: what the
  object was built with, read-only; `account` is the configured address as
  the library compares it.
- `casa_google_signin.testing` names what a plugin's tests use:
  `collect_lock`, `Owner`, `state_hash`, `AUTH_SLOT`, `EPOCH_NAME`,
  `SIGN_IN_FILES`, `LOCK_NAME`, `notice_key`, `FakeGoogleAccounts` and
  `FakeCasa`; the two lock waits
  stay in their modules (`service.RECOVERY_WAIT_S`,
  `erasure.ERASE_LOCK_WAIT_S`), where a test patches them.
  `casa_callback.REASONS` is public. `world.user_signs_in(...)` is the user
  using the newest link handed to Casa, and the stand-in broker records the
  call being served at each hand-over (`call_ids`).
- An `on_leave` hook that raises is logged by the exception's type alone (its
  text may hold anything the plugin put there) and stops nothing: the call
  that left service goes on to recover, and a full erase deletes and reports,
  also when the line cannot be written.
- An `on_activate` hook that raises follows the same rule: the activation
  raises `ActivationHookFailed`, whose text is "the on_activate hook raised
  <type>" and which carries nothing of the hook's exception, so setup's
  `unavailable`, the collect's message and the recovery's log line name the
  type alone. A failure of the library's own part of an activation keeps
  its text.
- The data-only erase's report says the plugin's own data is deleted ("whatever
  else the plugin stored is deleted"), true for a plugin with data of its own
  and for one without.
- The README lists what a server may import besides `SignIn`
  (`casa_broker.deposit_file`, `DepositFailed`, `call_id`, `serving`;
  `durable.durable_write`; `userinfo.account_email`; and
  `signin.auth.credentials` inside `on_activate` only), each with its
  precaution, and a test holds the list and the names to each other.
- An activation whose `on_activate` raised runs `on_leave` (through the same
  guarded path as every leave), so a plugin drops what its hook built before
  it failed. The stored sign-in is kept, and the next call tries again. A
  hook interrupted by what is not an Exception leaves the same way, and the
  interrupt goes through unchanged.
- `casa_google_signin.testing`: `world.interleave(point, run)` runs another
  session's whole operation when the code under test reaches a named point
  (a store read, the lock attempt, a write, a call to Google or Casa), and
  `world.suspended(operation, at=point)` holds an operation there with
  everything it holds; no thread sleeps. A block counts only what the
  operation it is opened around does, never what the other session does at
  the point, and fails unless the other operation ran, also when an exception
  leaves it first (chained to that exception). A block is entered once.
  `world.service()` and `world.call()` are a session's `Service` and one
  product call through it.
- `casa_google_signin.testing`: every session of the world is a `SignIn`
  (`world.signin()`), `make_signin_world` takes a plugin's `on_activate` and
  `on_leave` for the session its server holds (another session runs only
  the hooks it was started with), a link handed to Casa reaches the
  stand-in broker and is a point `world.interleave` names (`"deposit"`),
  and `every_sign_in_path` goes through the setup tool in each of its
  answers.
- The format is a contract from this version on: `tests/golden/v4-0.1.0/`
  holds data directories as 0.1.0's writers left them
  (`tools/make_golden.py`, run before the release; the set is fixed from
  0.1.0 on), and `tests/test_signin_contract.py`
  reads them, lists every shape of every key the writers can produce, and
  holds the writers to exactly those.
