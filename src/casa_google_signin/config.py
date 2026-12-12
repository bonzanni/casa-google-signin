"""The configuration each plugin builds once and hands to the library.

Everything product-specific arrives here: names, scopes, Google's MCP server
and the sentences the agent and the user read. The library imports nothing
from a plugin.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, fields

_ENV_PREFIX = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _text(owner: str, name: str, value) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{owner}.{name} must be a non-empty string, not {value!r}")


def _escape(value: str) -> str:
    # For a text filled twice: names here, details (Google's error, an HTTP
    # status) when it is used. A brace in a name must survive the second
    # filling; a text given as it stands gets the name unescaped.
    return value.replace("{", "{{").replace("}", "}}")


@dataclass(frozen=True)
class ToolNames:
    """The plugin's four sign-in tools, as the agent sees them."""
    setup: str
    collect: str
    erase: str
    erase_data: str

    def __post_init__(self):
        for f in fields(self):
            _text("ToolNames", f.name, getattr(self, f.name))


@dataclass(frozen=True)
class McpConfig:
    """Google's hosted MCP server for the product, and what the plugin's
    texts say about a change that may have been made."""
    url: str
    # Google's name for its server, as in "Google's {server_name} server".
    server_name: str
    # Tools whose completed call may have changed something at Google: an
    # answer that cannot be read is then "may have been done", never
    # "nothing happened".
    maybe_done_tools: frozenset[str]
    # One sentence saying what to look at before trying such a tool again;
    # appended, after a space, when Google did not answer one.
    check_suffix: str
    # The whole sentence for a completed call of such a tool whose answer
    # could not be read.
    unconfirmed_text: str

    def __post_init__(self):
        for name in ("url", "server_name", "check_suffix", "unconfirmed_text"):
            _text("McpConfig", name, getattr(self, name))
        if not isinstance(self.maybe_done_tools, frozenset):
            raise TypeError("McpConfig.maybe_done_tools must be a frozenset")
        for tool in self.maybe_done_tools:
            _text("McpConfig", "maybe_done_tools", tool)


@dataclass(frozen=True)
class Texts:
    """Every sentence the library gives the agent or the user. One wording
    for every plugin, built by `defaults`; a plugin may replace a field with
    `dataclasses.replace`. A `{name}` left in a field is filled when the text
    is used (Google's error detail, an HTTP status, a tool name)."""

    # Google's MCP server
    confirmation: str
    mcp_permissions: str
    mcp_refused: str
    mcp_dead: str             # {detail}
    mcp_client: str           # {detail}
    mcp_refresh_later: str    # {detail}
    mcp_quota: str
    mcp_tool_error: str
    mcp_no_answer: str        # {detail}
    mcp_unavailable: str      # {status}
    mcp_unreadable: str
    mcp_tool_refused: str     # {tool} {status} {detail}

    def __post_init__(self):
        for f in fields(self):
            _text("Texts", f.name, getattr(self, f.name))

    @classmethod
    def defaults(cls, product: str, tools: ToolNames, env_prefix: str,
                 server_name: str) -> "Texts":
        server, setup = server_name, tools.setup
        # Only the texts with a {placeholder} are formatted again when used.
        product_, server_, setup_ = _escape(product), _escape(server), _escape(setup)
        env_ = _escape(env_prefix)
        return cls(
            confirmation=(
                "Google asked for a confirmation I cannot give here; nothing was done. "
                f"This is yours to do in {product}."),
            mcp_permissions=(
                f"{product} needs a permission this sign-in does not include yet. "
                f"Run {setup} and follow what it says."),
            mcp_refused=(
                f"Google's {server} service refused the sign-in, even with a fresh token. "
                f"Run {setup}, which checks the stored sign-in. If it says "
                f"{product} is connected, the OAuth client may lack the AI-agent setting, "
                f"or the {server} MCP API may be disabled in its Google Cloud project."),
            mcp_dead=(
                f"The {product_} sign-in is no longer valid ({{detail}}). "
                f"Run {setup_} to sign in again."),
            mcp_client=(
                "Google refused the plugin's OAuth client ({detail}). Check "
                f"{env_}_CLIENT_ID and {env_}_CLIENT_SECRET; the stored sign-in is kept."),
            mcp_refresh_later=(
                f"Could not refresh the {product_} sign-in right now ({{detail}}). "
                "Try again shortly."),
            mcp_quota=f"Google's request limit for {product} was reached. Try again later.",
            mcp_tool_error=f"Google's {server} server reported an error.",
            mcp_no_answer=f"Google's {server_} server did not answer ({{detail}}).",
            mcp_unavailable=f"Google's {server_} server is unavailable (HTTP {{status}}).",
            mcp_unreadable="Google's answer could not be read. Try again.",
            mcp_tool_refused="Google refused {tool} (HTTP {status}): {detail}",
        )


@dataclass(frozen=True)
class PluginConfig:
    product: str               # "Example": the noun in every text
    env_prefix: str            # "EXAMPLE" -> EXAMPLE_CLIENT_ID, EXAMPLE_CLIENT_SECRET, ...
    scopes: tuple[str, ...]    # in the order the plugin asks for them
    tools: ToolNames
    mcp: McpConfig
    texts: Texts | None = None   # None: Texts.defaults for this product

    def __post_init__(self):
        _text("PluginConfig", "product", self.product)
        if not isinstance(self.env_prefix, str) or not _ENV_PREFIX.match(self.env_prefix):
            raise ValueError(f"PluginConfig.env_prefix must match {_ENV_PREFIX.pattern}, "
                             f"not {self.env_prefix!r}")
        if not isinstance(self.scopes, tuple) or not self.scopes:
            raise ValueError("PluginConfig.scopes must be a non-empty tuple")
        for scope in self.scopes:
            _text("PluginConfig", "scopes", scope)
        if len(set(self.scopes)) != len(self.scopes):
            raise ValueError("PluginConfig.scopes lists a scope twice")
        if not isinstance(self.tools, ToolNames):
            raise TypeError("PluginConfig.tools must be a ToolNames")
        if not isinstance(self.mcp, McpConfig):
            raise TypeError("PluginConfig.mcp must be a McpConfig")
        if self.texts is None:
            object.__setattr__(self, "texts", Texts.defaults(
                self.product, self.tools, self.env_prefix, self.mcp.server_name))
        elif not isinstance(self.texts, Texts):
            raise TypeError("PluginConfig.texts must be a Texts or None")

    def missing_scopes(self, granted) -> list[str]:
        """Every configured scope `granted` lacks, in configured order. A
        grant that recorded no scopes lacks all of them."""
        return [scope for scope in self.scopes if scope not in granted]
