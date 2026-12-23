# Changelog

## 0.4.0

Nothing on disk changes. One text changes and one is new.

What changes for a plugin that takes this release without changing its own
code:

- A request-limit refusal (`GoogleQuotaExceeded`) carries Google's own
  words when it gave any: the message of the JSON-RPC error, the text of
  the error result that names `RESOURCE_EXHAUSTED`, or the text of the
  error result a 429 carries. The bearer is replaced in them, as in every
  text. The new `Texts.mcp_quota_said` holds the sentence, with
  `{detail}` for the words. Measured on 2026-12-23 against Google's Drive
  server, with a Cloud project's 5,000 requests of the day used up: an HTTP
  429 with no `Retry-After` header, whose body is an error result that
  reads "Quota exceeded for quota metric 'Daily Free Requests' and limit
  'Requests per day' of service 'drivemcp.googleapis.com' for consumer
  'project_number:...'". 0.3.0 dropped the words, so nothing told the limit
  of a minute from the limit of a day.
- `Texts.mcp_quota`, now the sentence for a refusal without words (an
  empty body, or one that is no JSON-RPC answer), and the new sentence both
  say how the two limits differ: one per minute lifts
  within a minute, one per day at midnight Pacific Time, and no try before
  then can work. "Try again later." is gone from it. A plugin whose tests
  hold the old sentence, or build a `GoogleQuotaExceeded` from
  `texts.mcp_quota` to stand for Google's refusal, changes those tests.
- Which answers are a request-limit refusal is unchanged, and so is the
  rule that the call is made once.

## 0.3.0

Nothing on disk changes, and no text changes.

What changes for a plugin that takes this release without changing its own
code (Google Calendar, Gmail):

- A `tools/call` answer is a completed result only when it is an HTTP 200
  that holds a `result` and no `error`, and that result has the `content`
  list every tool result carries (it may be empty), an `isError` that is
  absent or a boolean, and a `resultType` that is absent or `complete`.
  What a result must hold beyond that is the plugin's to judge. 0.2.0 took
  any 2xx `result` object for done: `result: {}`, a `content` that is no
  list, a result beside an `error` (a `null` one included), a 202 or a 201
  with a result. An `isError` that is no boolean (`"false"`) was an error
  result, though the SDK reads it as success. Now a writing tool
  (one of `McpConfig.maybe_done_tools`) raises `GoogleWriteUnconfirmed` for
  each of them, and any other tool `GoogleUnavailable` (its answer could
  not be read).
- A result only the SDK read is no longer the outcome of a writing tool: it
  raises `GoogleWriteUnconfirmed`, with `unanswered_write_is_unconfirmed` or
  without, where 0.2.0 returned the result, or raised what its error result
  said. Nothing on record confirms the write. For any other tool the SDK's
  result is the outcome only when the client's response record could not
  read a 200, as in 0.2.0; a 201 the SDK read is `GoogleUnavailable`.
- The answer on a GET that resumes a call's stream is the call's answer on
  record. When the stream of a `tools/call` POST ends without an answer
  after an event with an id, the SDK resumes it with a GET that names that
  event and takes the answer there; the response record now reads it the
  same way, when the GET is a 2xx event stream (the only one the SDK
  reads): a completed result needs a 200 on both the POST and the GET. A
  write whose completed result came on such a GET is now settled by the
  record, also when the SDK's listing of the tools or its validation of
  the result fails afterwards. 0.2.0 kept only the POST and had such a
  write's result only from the SDK, which a failure there took away. A GET that resumes the stream of
  another request (the `tools/list` that validates a result) is not the
  call's answer. No other GET is read.
- The response record reads an event stream with the reader the SDK's
  transport runs on it, `httpx2.EventSource`: the body is decoded in the
  response's charset with replacement, split into events as httpx2 splits
  it (the event the stream ends on included), and an event over the SDK's
  size limit fails it. Then the SDK's rule picks the answer: an event whose
  type is not `message`, or that carries no data, is passed over, and so is
  a request or a notification; the first response or error is the answer
  (the response hook reads the whole body before the SDK does, but nothing
  after the first answer counts); an event the SDK cannot take as a JSON-RPC message (`data: alive` in an
  event of type `message`) makes the answer unreadable, as it ends the
  SDK's reading with a parse error. 0.2.0 read the data of every event as
  JSON, so a heartbeat of another type before the result made the whole
  answer unreadable; it decoded strictly as UTF-8, and it took the last
  answer of the stream.
- A reading tool whose 2xx answer is neither a completed result nor a
  JSON-RPC error alone, and does not say the request was not run, raises
  `GoogleUnavailable` ("could not be read"), where 0.2.0 raised
  `GoogleToolError` ("refused … (HTTP 200)"): `result: 5`, `null`, an
  unknown `resultType`.
- Redirects are never followed. 0.2.0 let the SDK's transport post the call
  again after a 307 or 308 to the endpoint's own origin, or to its https
  upgrade on the same host and the default ports. The client's httpx2
  `max_redirects` is now 0, which stops every such follow. A redirect is
  then the last answer of its call, judged by the ordinary rules on its
  status and body: quota, a request that says it was not run, a refusal
  with its detail (for a body that says nothing, what the SDK said, which
  names the location), and for a writing tool, otherwise,
  `GoogleWriteUnconfirmed`. A 301, 302 or 303 with no body to a writing
  tool was `GoogleToolError` and is now `GoogleWriteUnconfirmed`: a 303
  says the POST was processed.
- A call is posted again in one attempt only where Google asked for it.
  The SDK posted a call again on its own after a header-mismatch error
  (-32020), also one answered to the `tools/list` that validates a
  completed result: a write already done was made a second time within one
  `GoogleMcp.call`. The request hook now refuses, before it is sent, any
  `tools/call` POST but the attempt's first, one that follows an
  input-required result (the answer to a prompt, or the state Google asked
  to have posted back), and one that carries an answer the elicitation
  callback just gave. The attempt is judged by the answers before it, and
  the refusal is quoted in no text. A header-mismatch error answered to the
  call itself is now a refusal, where the SDK's second POST decided. The
  401 retry is a new attempt, as before.
- An input-required result that asks for nothing (it carries only the
  state to post back, or no input requests) no longer says the request was
  not run: Google may have made the change and be finishing it. A writing
  tool whose last answer is such a result (the SDK gives up after ten
  rounds) raises `GoogleWriteUnconfirmed`, where 0.2.0 raised
  `GoogleToolError`; any other tool raises `GoogleUnavailable`. One that
  carries input requests nobody can answer is a refusal, as before.
- Once Google answers a writing tool's call with such a result, only a
  completed result that is no error result settles the call; anything
  else that answers the state posted back raises `GoogleWriteUnconfirmed`.
  0.2.0 judged the last answer alone: a 429, a quota error or an error
  result naming `RESOURCE_EXHAUSTED` after it was `GoogleQuotaExceeded`, a
  refusal of the state or another error result `GoogleToolError`, and a
  401 made the whole call again with a fresh token, which made the write a
  second time. A prompt nobody can answer after it, which 0.2.0 reported
  as `ConfirmationRequired` (a confirmation needed, nothing done), is
  `GoogleWriteUnconfirmed` too.
- A JSON-RPC error is a quota refusal only when no `result` stands beside
  it and its `data.status` is exactly `RESOURCE_EXHAUSTED`; a 429 still is,
  and so is an error result whose text names it. 0.2.0 matched the word
  anywhere in the error, so an internal error whose `data` echoed the
  request (a subject line, say) after a write ran read as quota, and a
  retry could repeat the write. Such an answer is now
  `GoogleWriteUnconfirmed` for a writing tool and `GoogleToolError` with
  the error's message for any other.

## 0.2.0

Nothing on disk changes: a data directory written by 0.1.0 is read as it is,
and `tests/golden/` is untouched.

What changes for a plugin that takes this release without changing its own
code (Google Calendar, Gmail):

- A writing tool (one of `McpConfig.maybe_done_tools`) whose last answer is
  a 2xx that settles nothing raises `GoogleWriteUnconfirmed`, where 0.1.0
  raised `GoogleToolError` ("refused (HTTP 200)"): a `result` that is no
  object, a result with an unknown `resultType`, an internal or
  server-defined JSON-RPC error, an answer that holds an `error` beside a
  `result` that is not a completed one (a completed result is still the
  outcome). None of them says whether Google made the change. A 2xx that
  says the request was not run stays a refusal: an input-required result,
  and the JSON-RPC errors parse error, invalid request, method not found,
  invalid params, header mismatch, missing required client capability and
  unsupported protocol version. A reading tool is answered as before.
- A call is judged by its last `tools/call` answer also when an earlier one
  was a confirmation prompt the client's response record could not read and
  the SDK answered. 0.1.0 reported such a call as unconfirmed whatever came
  next; now a 401 that follows is refreshed and retried once, a 429 is
  `GoogleQuotaExceeded`, a 5xx or no answer is `GoogleUnavailable` with the
  sentence saying what to check, and a refusal is a refusal.
- An event stream whose lines end in a bare carriage return is read, as the
  SDK reads it. 0.1.0's response record took such an answer for unreadable.
- No library error carries another exception. Every place that turns a
  failure of google-auth, of a transport, of the plugin's `identity` or of
  the file system into a library error raises it `from None`: `__cause__` is
  `None` and the context is suppressed. google-auth's refresh error can hold
  the token endpoint's whole answer, tokens included, and a rendered
  traceback printed it. Code that read `__cause__` of `RefreshRetryable`,
  `RefreshTerminal`, `RefreshConfigError`, `RefreshScopeError`, the three
  `Exchange*` errors, `SignInUnreadable`, `GoogleSignInNeeded` or
  `GoogleUnavailable` finds `None`.
- Three texts change with it. A usable answer of the token endpoint that
  google-auth refused to take ends "could not be taken as a refreshed grant
  (RefreshError)", naming the type of google-auth's error. A failure of
  `PluginConfig.identity` that is not one of the library's refresh errors is
  "the identity check failed (<type>)": the type of what the callback
  raised and never its text, which 0.1.0 quoted. An identity call made
  through google-auth can raise that library's refresh error, whose text
  holds the token endpoint's answer, tokens included. A failure of userinfo
  that has no text is named by its type instead of an empty text. Every
  other text of a refresh or an exchange is as it was.
- The MCP client's error texts never carry the bearer of the call. Where
  Google or the SDK quoted the access token the call was made with, the
  exact value is replaced by `<Google access token>`: in the text of a
  tool's error result, in what the SDK raised (the "did not answer" sentence
  and the detail of a refusal) and in each of `ConfirmationRequired.choices`.
  A result is returned as Google gave it.

New, for a plugin that asks for it (Google Drive):

- `SignIn.access_token(refresh=False)`, the eighth call: the access token of
  the grant in service, for a transfer the plugin sends itself. It runs the
  check `require()` runs, then takes the token as a call to Google's MCP
  server does. It returns an `AccessToken`, which the package names: the
  value comes out through `reveal()`; `str`, `repr` and `format` give
  `AccessToken.PLACEHOLDER`; pickling and copying raise `TypeError`;
  `scrub(text)` replaces the value in a `str` or `bytes`. The README says
  what the caller owes it. No accessor is added for the refresh token or the
  client secret.
- `McpConfig.unanswered_write_is_unconfirmed` (default `False`): with `True`,
  a writing tool whose call got no answer, or a 5xx, raises
  `GoogleWriteUnconfirmed` instead of `GoogleUnavailable`, unless the
  request never left this machine (httpx2's connect error, connect timeout,
  pool timeout or proxy error for that request) or the body of the 5xx
  says the request was not run.
- `McpConfig.confirm_modes` (default both modes): the `confirm` modes
  `GoogleMcp.call` accepts beside `"none"`. A mode left out is a
  `ValueError` raised before the grant is asked for a token and before
  anything is sent.
- `casa_google_signin.testing`: `LeakGuard`, `world.leak_guard` and the
  `leak_guard` fixture. The guard knows every token the world's Google
  issued and fails a test when one is in a log record that reaches the root
  logger, in the output pytest captured, or in what the test hands to
  `check`. A test marked `xfail` fails on it like any other.
  `FakeGoogleAccounts` takes the guard it registers with
  (`leak_guard=`). The library's own tests run under it; a plugin opts in
  with one autouse fixture. `from casa_google_signin.testing.fixtures import
  *` now also brings one pytest hook (`pytest_runtest_makereport`), which
  does nothing for a test that does not use the fixture.
- The README says what the library's texts promise and what they do not,
  and lists the eight calls; a test holds that list and the list of
  supported imports (which gains `AccessToken`) to the code.

## 0.1.0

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
