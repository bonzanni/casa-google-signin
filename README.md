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

A plugin's server builds one `SignIn` from its configuration. At run time it
uses that object, the configuration classes and errors the package names, and
the few imports listed under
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
| `google_mcp()` | inside `on_activate` | The client for Google's MCP server. It asks for the grant in service at each call. |

Three read-only properties say what the object was built with:

| Property | What it is |
|---|---|
| `account` | The configured address (`<PREFIX>_USER_EMAIL`) as the library compares it with every stored sign-in: stripped and lower-cased. `None` until `startup()` has read the settings. |
| `data_dir` | The data directory, as the server gave it. |
| `plugin_root` | The plugin's own directory, as the server gave it. Casa lists the plugin's callback route under it. |

None of them is a token, the client secret or the credentials, and the
object offers no property that is. `config` is the `PluginConfig` it was
built from.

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
| `signin.auth.credentials` | The google-auth credentials of the grant in service, for a plugin that drives a Google client library in process (built into its client in `on_activate`). | Read inside `on_activate` only. The object holds the refresh token and the client secret: it is passed to the client library and nowhere else. It is never logged, returned, stored or put in an environment. It is an attribute of `signin.auth`, not of `SignIn`. |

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
git checkout v0.1.0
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
