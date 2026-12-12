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
  service.
- `casa_google_signin.testing`: `FakeGoogleAccounts` (google-auth's refresh,
  the token endpoint and userinfo, answered by refresh token and OAuth
  client), `FakeCasa` (the real callback client over a temporary spool, and
  a broker stand-in), the `signin_world` and `make_signin_world` fixtures,
  and `every_sign_in_path`, one run through each way a sign-in can go.
- The format is a contract from this version on: `tests/golden/v4-0.1.0/`
  holds data directories as 0.1.0's writers left them
  (`tools/make_golden.py`, run once), and `tests/test_signin_contract.py`
  reads them, lists every shape of every key the writers can produce, and
  holds the writers to exactly those.
