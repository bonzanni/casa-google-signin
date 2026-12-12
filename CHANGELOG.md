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
