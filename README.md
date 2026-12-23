# casa-google-signin

The Google sign-in code shared by Casa's Google plugins (Gmail, Google Calendar
and Google Drive). It holds the OAuth flow through Casa's authorization
callback, the on-disk sign-in store, the setup tool's decision, the erase, and
the per-call check that decides whether a stored sign-in may serve a tool
call.

It is not installed from a package index. Each plugin carries a copy of one
tagged release, so a plugin's behaviour changes only when that plugin
releases.

## What a plugin uses

A plugin's server builds one `SignIn` from its configuration and reaches the
sign-in through its eight calls. At run time it uses that object, the
configuration classes and errors the package names, and the few imports
listed under
[What a server may import besides `SignIn`](#what-a-server-may-import-besides-signin);
nothing else of the library.

```python
from casa_google_signin import McpConfig, PluginConfig, SignIn, ToolNames

CONFIG = PluginConfig(
    product="Example",              # the noun in every sentence
    slug="example",                 # names the plugin's links at Casa
    env_prefix="EXAMPLE",           # EXAMPLE_CLIENT_ID, EXAMPLE_CLIENT_SECRET, EXAMPLE_USER_EMAIL
    scopes=("openid", "https://www.googleapis.com/auth/userinfo.email", ...),
    identity=account_of,            # credentials -> the address Google verifies for them
    tools=ToolNames(setup="setup_example", collect="example_auth_collect",
                    erase="erase_example", erase_data="erase_example_data"),
    mcp=McpConfig(...),             # Google's MCP server for the product
)

signin = SignIn(CONFIG, data_dir=DATA_DIR, plugin_root=PLUGIN_ROOT,
                on_activate=build_runtime, on_leave=drop_runtime)

signin.startup()                    # once, when the server starts

async def call(ctx: Context, **kwargs):   # the server's wrapper around every tool
    with signin.serving(ctx):
        return await tool(**kwargs)
```

| Call | Where the plugin makes it | What it does |
|---|---|---|
| `startup()` | when the server starts | Makes the data directory and reads the three settings from the environment; a missing one ends the process. It reads no sign-in file, takes no lock and asks neither Google nor Casa, so listing the tools never waits on a sign-in. |
| `serving(ctx)` | around every tool call, in the server's tool wrapper | `with signin.serving(ctx):`, `ctx` being the `mcp` server's Context for the call. While the block runs, a link `setup()` hands to Casa carries the id of the call being served, so Casa posts it under the call that asked for it. A server that leaves it out still works, but every link reaches Casa with no call named. |
| `require()` | first line of every product tool | Returns when the call can be served. Otherwise raises `NotConnected` with the sentence for the agent: what is wrong and which tool to run. |
| `setup()` | the setup tool | Answers with a sign-in link handed to Casa, or with why none is needed or can be made now. |
| `collect()` | the collect tool | Connects a sign-in the user completed. Answers `status`, `messages` and `promoted`. |
| `erase(keep_sign_in=...)` | the two erase tools | Deletes the plugin's data; with `keep_sign_in=False` also ends the sign-in. `before_delete` is the plugin's own last step before anything is deleted. Answers `erasure` (`complete` or `incomplete`) and `report`. |
| `google_mcp()` | inside `on_activate` | The client for Google's MCP server. It asks for the grant in service at each call. See [A call to Google's MCP server](#a-call-to-googles-mcp-server). |
| `access_token()` | in a product tool, just before a transfer the plugin sends itself | Runs the same check as `require()`, then returns the access token of the grant in service as an `AccessToken`, refreshed when it has expired. `access_token(refresh=True)` asks Google for a new one: for one use, after Google answered 401 to the token. See [The access token](#the-access-token). |

Three read-only properties say what the object was built with:

| Property | What it is |
|---|---|
| `account` | The configured address (`<PREFIX>_USER_EMAIL`) as the library compares it with every stored sign-in: stripped and lower-cased. `None` until `startup()` has read the settings. |
| `data_dir` | The data directory, as the server gave it. |
| `plugin_root` | The plugin's own directory, as the server gave it. Casa lists the plugin's callback route under it. |

None of them is a token, the client secret or the credentials, and the
object offers no property that is. `config` is the `PluginConfig` it was
built from. The one token the object hands out is the access token, through
`access_token()`; nothing hands out the refresh token or the client secret.

`on_activate` runs each time a sign-in comes into service, with the grant in
place: the plugin builds there what it derives from the grant. If it raises,
the process is not in service, nothing is reported as connected, and
`on_leave` runs, so the plugin drops whatever the hook built before it
failed; the stored sign-in is kept, and the next call tries again. It must
not call Google. `on_leave` runs each time the process stops serving, because
the sign-in was erased, replaced by another session's, or is gone: the plugin
drops there what it built. If it raises, the call or the erase that left
service goes on. Both can run under the sign-in lock, so neither waits for
what another process has to do first: see "The erase and a plugin's own
locks".

Both hooks follow one rule: what a hook raises is named by its type, never by
its text, in everything the agent is answered and everything logged. The text
is whatever the plugin put there, a token included. An activation whose hook
raised answers as one that could not be finished, naming "the on_activate
hook raised KeyError" where it gives a reason (setup's `unavailable`, the
collect's message, the log line of the recovery); a product call that adopts
a newer grant raises `ActivationHookFailed` with that text. A failure of the
library's own part of an activation keeps its own text.

Several servers of one plugin share a data directory, one per Casa session.
Each serves only a sign-in made by a session with its own address and OAuth
client, and each checks at every call that the sign-in it serves is still the
stored one. No path calls Google's revoke endpoint: the plugins share one
Google Cloud project, and a revoke there ends every plugin's sign-in.

### What a server may import besides `SignIn`

A few things a server needs are not calls of `SignIn`. These are supported,
each with its precaution, and nothing else outside the package's own names
is:

| Name | What it is for | Precaution |
|---|---|---|
| `casa_google_signin.casa_broker.deposit_file` | Handing Casa a file of the plugin's own (a file staged in Casa's plugin outbox), which Casa sends to the user's chat. | Call it inside `SignIn.serving`, so the file goes under the call that asked for it. It raises `DepositFailed`. |
| `casa_google_signin.casa_broker.DepositFailed` | What a refused or failed hand-over raises, for `deposit_file` (and setup's own link). | Its `code` is Casa's error code or one of the library's fixed labels, never text Casa or the transport wrote, so it may be shown to the agent. |
| `casa_google_signin.casa_broker.call_id` | The id of the tool call being served, or `None`. | Known only inside `SignIn.serving`; `None` anywhere else. |
| `casa_google_signin.casa_broker.serving` | The context manager `SignIn.serving` returns. | Use `SignIn.serving`: it is the same thing, reached through the object the server holds. |
| `casa_google_signin.durable.durable_write` | Writing a file of the plugin's own as the sign-in's files are written: JSON, created 0600, fsynced, published by rename, the directory fsynced. | It takes no lock: a file that two processes write needs the plugin's own lock around it. Never for the sign-in's own files, which are the library's. |
| `casa_google_signin.userinfo.account_email` | `PluginConfig.identity` for a plugin whose scopes include `openid` and `userinfo.email`: the address Google verified for the grant. | Passed as the identity and called by the library only. It asks Google, which `on_activate` must not. |
| `casa_google_signin.AccessToken` | The type of what `SignIn.access_token()` returns, for an annotation, and `AccessToken.PLACEHOLDER`, the text that stands where the value was. | A server takes its tokens from `SignIn.access_token()` and builds none itself. What the caller owes the object is under [The access token](#the-access-token). |
| `signin.auth.credentials` | The google-auth credentials of the grant in service, for a plugin that drives a Google client library in process (built into its client in `on_activate`). | Read inside `on_activate` only. The object holds the refresh token and the client secret: it is passed to the client library and nowhere else. It is never logged, returned, stored or put in an environment. It is an attribute of `signin.auth`, not of `SignIn`. |

### The access token

A plugin that sends bytes to Google itself (a download, an upload) needs the
access token in its own hands. `signin.access_token()` returns it as an
`AccessToken`:

```python
token = signin.access_token()             # NotConnected, GoogleSignInNeeded, GoogleUnavailable
try:
    answer = send(url, headers={"Authorization": "Bearer " + token.reveal()})
except TransferFailed as exc:
    raise ToolError(token.scrub(str(exc))) from None
```

The call first runs the check every product tool starts with (`NotConnected`,
with the same sentences as `require()`), then takes the token as a call to
Google's MCP server does: refreshed when it has expired, and a grant that
lacks a configured scope refused before Google is asked (`GoogleSignInNeeded`;
`GoogleUnavailable` when a refresh settled nothing, as in the table below).

The object keeps the value out of a text made by accident. `str`, `repr` and
`format` give `<Google access token>`; pickling and copying raise `TypeError`;
the value is no attribute of the object; two tokens are equal only when they
are the same object. `reveal()` returns the value. `scrub(text)` returns a
`str` or `bytes` with every occurrence of the value replaced by the
placeholder, and raises `TypeError` for anything else, a subclass of either
included.

It is a guard against accidents, not a boundary: `reveal()` is public, and
after it the value is the caller's to look after. The caller's part:

- One token per transfer, taken just before it is used. Not one per session
  and not one per batch.
- `reveal()` in one place, where the request is built. The value goes into
  no other variable that outlives the request.
- Never stored, never put in an environment variable, never returned to the
  model, in a tool's answer or in an error.
- Every text that comes back from whatever was given the token (a response
  body, an error message, the output of a process) passes `scrub` before it
  is truncated, parsed, logged, raised or returned. Before truncation, because
  half a token is no longer replaced.
- A command line that carries the token never reaches a text.
  `subprocess.CalledProcessError` and `subprocess.TimeoutExpired` print the
  whole command: catch them and raise something that does not.
- The token stays valid for up to an hour whatever happens to the sign-in
  meanwhile: an erase does not end a transfer that already has one. A plugin
  that wants no erase to run over a transfer holds a lock of its own around
  each transfer and gives it to the erase as `EraseConfig.outer_context`: an
  erase that finds a transfer running erases nothing and says so.

### A call to Google's MCP server

`google = signin.google_mcp()`, then `await google.call(tool, arguments,
confirm="none")`. A call returns Google's result or raises one of the errors
the package names:

| Error | When |
|---|---|
| `ConfirmationRequired` | Google asked for a confirmation this call may not answer. `choices` lists what Google offered. |
| `GoogleSignInNeeded` | The grant is dead, its OAuth client was refused, it lacks a configured scope, or Google refused the token twice. |
| `GoogleQuotaExceeded` | Google's MCP server answered 429, or an error naming `RESOURCE_EXHAUSTED`. The text carries Google's own words when it gave any (`Texts.mcp_quota_said`): they name the limit, per minute or per day, and nothing else in the answer does. |
| `GoogleUnavailable` | Google's MCP server did not answer, answered 5xx or gave a reading tool an answer nobody could read; or a refresh of the token settled nothing: the token endpoint gave no answer, was busy or failing (429, 5xx), or gave an answer that names no error. |
| `GoogleWriteUnconfirmed` | A tool of `McpConfig.maybe_done_tools` got an answer that does not say whether the change was made. The text is `McpConfig.unconfirmed_text`. |
| `GoogleToolError` | Google refused the call, or the tool answered with an error. |

A call is judged by the last answer Google gave to it. For a tool of
`maybe_done_tools`, every 2xx answer that neither is a result nor says the
request was not run is `GoogleWriteUnconfirmed`: an unreadable body, a
`result` that is no object, an unknown `resultType`, an internal or
server-defined JSON-RPC error, an answer that holds an `error` beside a
`result` that is not a completed one (a completed result is the outcome,
whatever stands beside it). The answers that say "not run" are an input-required result and
the JSON-RPC errors for a request that never reached the tool (parse error,
invalid request, method not found, invalid params, and the protocol's own
pre-dispatch refusals).

Two options of `McpConfig` are for a plugin that needs them; left out, a
call behaves as described above:

| Option | Default | What it changes |
|---|---|---|
| `unanswered_write_is_unconfirmed` | `False` | With `True`, a tool of `maybe_done_tools` whose call got no answer at all, or a 5xx, raises `GoogleWriteUnconfirmed` instead of `GoogleUnavailable` with `check_suffix`. Not when the request never left this machine (no connection to Google could be made, directly or through a proxy), and not when the body of the 5xx says the request was not run (as above): those stay `GoogleUnavailable`. |
| `confirm_modes` | `frozenset({"once", "always"})` | The `confirm` modes a call may use beside `"none"`. A call with a mode left out is a `ValueError` before the grant is asked for a token and before anything is sent. `frozenset()` is a plugin that never answers a confirmation. |

### What the library's texts promise

Two things hold for every error the library raises:

- **The MCP client's error texts never carry the bearer of the call.** Google,
  or the MCP SDK, can quote the access token a call was made with. Wherever
  such a text goes into an exception, that exact value is replaced by
  `<Google access token>`: the text of a tool's error result, what the SDK
  raised (in the "did not answer" sentence and in the detail of a refusal),
  and each choice of `ConfirmationRequired`. The value replaced is the one
  the call was made with, whoever supplied the grant.
- **No library error carries another exception.** Where the library turns a
  failure of google-auth, of the HTTP client, of the file system or of the
  plugin's `identity` into one of its own errors, that error has no
  `__cause__` and its context is suppressed, so a rendered traceback prints
  the library's error alone. What is worth keeping of the failure is in the
  error's own text. Of a failure of the plugin's `identity` that is its type
  and nothing else ("the identity check failed (RefreshError)"): the text
  of what an identity call raised can be a client library's, with the token
  endpoint's answer in it.

Not promised:

- That any other text is free of secrets. Google's descriptions of a
  token-endpoint error and the text of a transport failure are quoted as
  they come. So is whatever a plugin's own callbacks return or raise where
  the library quotes it, a file path, and a notice kept for a later call.
- A successful result of a call to Google's MCP server: it is returned as
  Google gave it.
- What google-auth and the MCP SDK log themselves. Do not enable DEBUG for
  them in production. The SDK logs an answer it cannot parse, with the error
  that quotes it, at ERROR.
- Reporters that render local variables, or the objects of the dependencies,
  instead of the exception's text.
- Anything after `AccessToken.reveal()`.

### What `setup()` answers

`auth_url` is always present: Casa's reference to the link when one was
handed over, otherwise `None`. It is never the URL itself. `instructions` is
the sentence for the agent. A link that was made also carries `redirect_uri`.

| `status` | Meaning | Link |
|---|---|---|
| (absent) | Nothing is stored. | yes |
| `already_connected` | The stored sign-in works and has every permission. `account` names it. | no |
| `permissions_update_needed` | The sign-in lacks a permission the plugin needs, or Google refused the refresh for its scopes. `missing_permissions` lists what the recorded grant lacks. | yes |
| `reauthorization_needed` | Google says the sign-in is dead, or the stored sign-in belongs to another session. | yes |
| `retry_later` | Nothing can be decided now: another process holds the sign-in lock, the check of the stored sign-in failed, a finished sign-in is waiting to be collected, Google cannot be reached or gave an answer that settles nothing, or the stored sign-in kept changing. | no |
| `configuration_error` | Google refused the OAuth client or the request, not the sign-in. A new sign-in would fail the same way. | no |
| `unavailable` | Casa's callback route is closed, or the working sign-in could not be brought into service. | no |
| `link_not_handed_over` | A link was made and Casa did not take it. | made, not delivered |

Setup makes a link only under the sign-in lock, after reading the stored
sign-in there once more, so it never makes one over a sign-in another process
completed while it decided. The link is handed to Casa after the lock is
released.

### Configuration

- `PluginConfig`: the product, its scopes, how to learn whose grant it is, the
  names of the four sign-in tools, and Google's MCP server. Every sentence the
  library says comes from `PluginConfig.texts`, built for the product by
  default.
- `EraseConfig` (`PluginConfig.erase`): what a plugin adds to an erase: file
  names to keep, work that an erase must not interrupt, a lock to hold while
  the files are deleted, a sentence for the report. See "The erase and a
  plugin's own locks".
- The settings are read from the environment at `startup()`:
  `<PREFIX>_CLIENT_ID`, `<PREFIX>_CLIENT_SECRET` and `<PREFIX>_USER_EMAIL`.

### The erase and a plugin's own locks

A plugin that stores nothing but the sign-in passes no `EraseConfig`. One with
data of its own names what an erase has to respect:

| Field | What it is |
|---|---|
| `extra_keep` | Names in the data directory that no erase deletes: the plugin's own lock files. |
| `outer_context` | Work that an erase must not interrupt (a send, say). A context manager made for the data directory that tries the plugin's own lock once and yields whether it got it. |
| `outer_busy_text` | What is running, as it fits after "Nothing was erased: ". |
| `walk_context` | A context manager held while the files are deleted: the plugin's lock on its own files. |
| `report_note` | A sentence added to the report of an erase. |

An erase takes its locks in one order, and lets them go in the reverse order:

1. The sign-in lock, waited for up to 5 seconds, with nothing else held. If
   a sign-in step of another session still holds it then, nothing was erased.
2. Under it, `outer_context`, tried once and never waited for. If the work
   is running, nothing was erased: no epoch is raised, the sign-in lock is
   let go at once, and the process goes on serving.
3. The full erase raises the sign-in epoch and takes the process out of
   service (`on_leave`).
4. `walk_context`, waited for; then `before_delete`; then the files are
   deleted.

While the erase waits at step 1 it holds nothing of the plugin's. The
plugin's work starts and ends during that wait as if no erase had begun, and
the erase finds it at step 2. Work is never left waiting for its lock behind
an erase that has not raised the epoch yet, to run once the erase has
answered "complete".

What the plugin keeps to, so that an erase, a sign-in step and the plugin's
work never wait for each other:

- `outer_context` answers at once: one attempt at the plugin's lock, never a
  wait, and no call to `require`, `setup`, `collect` or `erase`. The erase
  holds the sign-in lock while it asks.
- The lock `walk_context` takes is an innermost lock: whoever holds it, in
  any process, waits for nothing while holding it, no other lock and no call
  to `require`, `setup`, `collect` or `erase`. The erase holds the sign-in
  lock and `outer_context` while it waits for this one.
- What the library runs for the plugin under its locks waits for nothing
  that another process, or another call in this one, has to do first: not a
  lock (one attempt, and on without it if it is not free), not a process
  ending, not a reply from one. That is `on_activate` and `on_leave` (both
  can run under the sign-in lock, `on_leave` in an erase inside
  `outer_context` too), `before_delete` (inside all three) and
  `PluginConfig.identity` (under the sign-in lock; it asks Google, whose
  answer waits for nothing of the plugin's). None of them calls `require`,
  `setup`, `collect` or `erase`.

  Which lock it is makes no difference, nor whether the plugin holds it
  while it calls the sign-in. A writer that takes a lock of its own after
  `require()` has returned, and then waits for the lock `outer_context`
  tries, is enough: an `on_leave` that waited for the writer's lock would
  wait for the writer, and the writer for the erase that runs that
  `on_leave`.

  The one exception is an innermost lock, as the walk lock is: nobody who
  holds it waits, so a wait for it ends. `before_delete` already runs inside
  `walk_context`, and asks for that lock again only if the plugin's lock
  lets its holder take it twice.

With these, every wait goes one way. The plugin's work waits for its own
locks, and for the sign-in lock when it calls the sign-in. Whoever holds the
sign-in lock waits for nothing of the plugin's but an innermost lock, and
under an innermost lock nobody waits. The erase takes the plugin's own lock out of that order,
and for that reason only tries it. So the plugin's work may hold its own
lock while it calls `require()`.

### Testing a plugin

`casa_google_signin.testing` is test support and is never imported by a
running server. A plugin's `conftest.py` takes the fixtures and builds the
world for its own configuration:

```python
from casa_google_signin.testing.fixtures import *  # noqa: F401,F403

@pytest.fixture
def world(make_signin_world):
    return make_signin_world(CONFIG, on_activate=..., on_leave=...)
```

- `no_network` runs under every test: no connection leaves the machine, and a
  request to a revoke endpoint fails the test.
- The world is the real sign-in code on a temporary data directory, with
  stand-ins for Google's account side (`world.google`) and for Casa
  (`world.casa`). Every session is a `SignIn`: `world.signin()` is what the
  plugin's server holds, `world.restart()` and `world.configure(address)`
  start another session on the same directory.
- The hooks given to `make_signin_world` run for that first session only,
  the one the server holds. Another session is another process and runs
  none of them. A test that restarts the server passes them again:
  `world.restart(on_activate=..., on_leave=...)`.
- `world.interleave(point, run)` runs another session's whole operation when
  the code under test reaches a named point (a store read, the lock attempt,
  a write, a call to Google or Casa), so the order of two processes' steps is
  stated by the test. No thread sleeps.
- `world.user_signs_in(token, account=..., scopes=...)` is the user opening
  the newest link `setup()` handed to Casa and Google sending them back
  with a code for `token`, granted by `account` (left out: the configured
  address) with `scopes` (left out: every configured scope); an empty
  address or no scopes, when given, are what Google is told. It returns the
  flow, Casa's name for the result; `collect()` then connects it. It fails
  when no link was handed over or Casa no longer waits on the newest one.
- `world.casa.broker` stands in for Casa's broker: `deposits` lists each
  link handed over as `(slot, url, label, caption)`, and `call_ids` the id
  of the tool call being served at each of them (`None` when none was), so
  a plugin checks that its tool wrapper enters `SignIn.serving`. Set
  `refuse` to a code and it refuses the next deposits.
- `every_sign_in_path(world)` (`casa_google_signin.testing.scenario`) is one
  run through each way a sign-in can go, the setup tool's answers included,
  for a check that must hold on all of them.
- `world.leak_guard` knows every refresh token and access token
  `world.google` issued. `world.leak_guard.check(thing, ...)` fails when one
  of them is in a text, in an exception (what it says, its arguments, its
  public attributes that are texts or containers, its cause, its context
  unless suppressed, the members of a group), in a container or in the
  `repr` of any other object. See "The leak guard".

#### The leak guard

A plugin runs its whole suite under the guard with one fixture in its
`conftest.py`:

```python
@pytest.fixture(autouse=True)
def no_leaks(leak_guard):
    yield
```

While a test uses `leak_guard`:

- every log record that reaches the root logger is read as it is emitted:
  its message, its arguments, the fields a caller added, the exception it
  was logged with. A record holding a remembered value fails the test at
  teardown; nothing is raised where the record is logged.
- the stdout and stderr pytest captured for the test are read, phase by
  phase. Output holding a remembered value fails the phase that printed it.
- a test marked `xfail` is not excused. A remembered value it printed or
  logged is reported as a failure, not as the expected one, and the run
  ends with a status that is not 0. Without one, an expected failure, an
  unexpected pass and a skip are reported as pytest has them.
- `leak_guard.remember(value)` adds a value the test made up itself (the
  token of a grant it built, a secret in a stubbed answer), and
  `leak_guard.check(...)` looks into what the test hands it. `leak_guard`
  and `world.leak_guard` are the same object. A stand-in for Google that a
  test builds itself takes it as `FakeGoogleAccounts(leak_guard=...)`.

What the guard does not see:

- output the test read itself (`capsys`, `capfd`): pytest reports none of
  it. The test passes the text it read to `check`.
- an exception the test caught (`pytest.raises`). The test passes it to
  `check`.
- an attribute of an exception that is neither a text nor a container (the
  request or the response an HTTP error carries). The test passes that
  object to `check`, which reads it through its `repr`.
- a logger that does not propagate to the root and has a handler of its own.
- warnings.
- anything when pytest runs with capture off (`-s`), as far as output goes.

It looks for exact values, so it knows nothing of a token it was not told
about, and nothing of a token cut in half. A traceback is read for what each
exception says, not for its source lines: those quote the test's own code.

#### Names a plugin's tests use

What a plugin's tests read or arrange situations with has one public
place each:

| Name | Where | Use |
|---|---|---|
| `collect_lock(data_dir, wait=0.0)` | `casa_google_signin.testing` | The sign-in lock, held by a test to stand for another process holding it: `with collect_lock(world.dir) as held:`. |
| `Owner(address, client)` | `casa_google_signin.testing` | The owner key a record names, for a sign-in made by another session (`world.active(owner=...)`). |
| `state_hash(state)` | `casa_google_signin.testing` | Casa's name for a flow: the SHA-256 of the state its link carries. |
| `EPOCH_NAME`, `LOCK_NAME` | `casa_google_signin.testing` | The names of the sign-in epoch file and the sign-in lock file in the data directory, for a test that looks for them. |
| `SIGN_IN_FILES` | `casa_google_signin.testing` | The names of the sign-in files a data-only erase keeps (the stored sign-in, the stage, the notices); it also keeps the epoch and the lock file. |
| `notice_key(flow, disposition)` | `casa_google_signin.testing` | The key a queued notice is filed under, for a test that arranges or reads one. |
| `FakeGoogleAccounts`, `FakeCasa` | `casa_google_signin.testing` | The stand-ins for Google's account side and for Casa, for a test that builds them itself (two sessions with fresh server modules) rather than through the world. |
| `LeakGuard` | `casa_google_signin.testing` | The class of `leak_guard` and `world.leak_guard`, for a test that wants a guard apart from the test's own (one that remembers a value the test prints on purpose). |
| `AUTH_SLOT` | `casa_google_signin.testing` | The key of `setup()`'s link and the slot it is handed to Casa in, `"auth_url"`, for a test that compares the plugin's manifest with it. |
| `REASONS` | `casa_google_signin.casa_callback` | The reasons Casa may keep the callback route closed, as the unavailable sentence lists them, for a plugin's README test. |
| `RECOVERY_WAIT_S` | `casa_google_signin.service` | How long a call waits for another process's sign-in work (20 s). Patched there. |
| `ERASE_LOCK_WAIT_S` | `casa_google_signin.erasure` | How long an erase waits for the sign-in lock (5 s). Patched there. |

The two waits are read each time they are used, so a test shortens them in
their own module, `monkeypatch.setattr(casa_google_signin.service,
"RECOVERY_WAIT_S", 0.05)`. They are not re-exported: patching a copy would
change nothing, and nothing would say so.

## Layout

- `src/casa_google_signin/`: the package. A plugin carries it as
  `server/casa_google_signin/`.
- `tests/`: the library's tests. A plugin carries them as `tests/signin/` and
  runs them against its own `server/vendor/`.
- `src/casa_google_signin/SHA256SUMS`: the manifest of every file a plugin
  carries, written by `tools/vendor.py manifest`.
- `tools/vendor.py`: writes the manifest, copies a release into a plugin, and
  checks a plugin's copy.
- `tests/golden/v4-0.1.0/`: data directories exactly as version 0.1.0 wrote
  them. `tests/test_signin_contract.py` reads them with every later version,
  so a sign-in stored by 0.1.0 stays a sign-in. The set was written by
  `tools/make_golden.py` before any release and is fixed from 0.1.0 on: it is
  never edited or written again. A change of the on-disk format is a
  decision, and gets a new directory beside it.

## How a plugin takes a release

From a clean checkout of this repository at the release tag:

```bash
git checkout v0.2.0
python tools/vendor.py copy /path/to/plugin
```

`copy` refuses unless the checkout is clean and `HEAD` is exactly the tag
`v<VERSION>`. It replaces `server/casa_google_signin/` and `tests/signin/` in
the plugin and then runs `check`. Nothing else in the plugin is touched. The
plugin's `server/vendor/` must hold the versions listed in
`src/casa_google_signin/REQUIRES`.

Never edit the copied files in a plugin. The plugin's tests
(`tests/signin/test_signin_vendored.py`) catch an edited file, and the plugin's
CI clones this repository at the tag and runs `tools/vendor.py check .`, which
also catches a file edited together with its manifest line.

## Releasing

Change `src/casa_google_signin/VERSION`, run `python tools/vendor.py manifest`,
add a `CHANGELOG.md` entry, and merge. When the merge passes CI, the release
job creates the annotated tag `v<VERSION>` if it does not exist yet and the
file `RELEASED` is present at the top of the repository. Until a version is
ready, `RELEASED` stays absent and nothing is tagged.

## Tests

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests tools -q
```

## License

MIT, see `LICENSE`.
