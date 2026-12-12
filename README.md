# casa-google-signin

The Google sign-in code shared by Casa's Google plugins (Gmail, Google Calendar
and Google Drive). It holds the OAuth flow through Casa's authorization
callback, the on-disk sign-in store, the erase, and the per-call check that
decides whether a stored sign-in may serve a tool call.

It is not installed from a package index. Each plugin carries a copy of one
tagged release, so a plugin's behaviour changes only when that plugin
releases.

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
  so a sign-in stored by 0.1.0 stays a sign-in. The set was written once by
  `tools/make_golden.py` and is never edited or written again; a change of
  the on-disk format is a decision, and gets a new directory beside it.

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
