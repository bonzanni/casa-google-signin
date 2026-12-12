"""The synthetic configuration the library's own tests run against.

No plugin's configuration is ever imported by the library or its tests;
every name here is made up.
"""
from __future__ import annotations

from ..config import McpConfig, PluginConfig, ToolNames

EXAMPLE_TOOLS = ToolNames(
    setup="setup_example",
    collect="example_auth_collect",
    erase="erase_example",
    erase_data="erase_example_data",
)

EXAMPLE_MCP = McpConfig(
    url="https://mcp.example.com/mcp/v1",
    server_name="Example Items",
    maybe_done_tools=frozenset({"create_item", "delete_item"}),
    check_suffix="Nothing confirms whether the change was made: read the item before trying again.",
    unconfirmed_text=("Google may have made the change, but its answer could not be read; "
                      "read the item before trying again."),
)

EXAMPLE_CONFIG = PluginConfig(
    product="Example",
    env_prefix="EXAMPLE",
    scopes=(
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/example",
    ),
    tools=EXAMPLE_TOOLS,
    mcp=EXAMPLE_MCP,
)
