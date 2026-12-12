# Changelog

## 0.1.0 (unreleased)

- The vendoring tool (`tools/vendor.py`), the manifest and the plugin-side
  test that checks a vendored copy.
- `durable`, `locks`, `errors`, `casa_broker` and `casa_callback`, moved from
  the Google Calendar plugin; `casa_callback` takes the product name as an
  argument.
- `casa_google_signin.testing`: the `no_network` fixture every test runs
  under.
