"""The configuration a plugin builds: its shape checks, what is derived from
it, and the texts it gets when it names none."""
import dataclasses
import string

import pytest

from casa_google_signin.config import McpConfig, PluginConfig, Texts, ToolNames
from casa_google_signin.testing.example import EXAMPLE_CONFIG, EXAMPLE_MCP, EXAMPLE_TOOLS


def _config(**changes):
    return dataclasses.replace(EXAMPLE_CONFIG, **{"texts": None, **changes})


def test_the_texts_default_to_the_library_wording_for_the_product():
    config = _config()
    assert config.texts == Texts.defaults("Example", EXAMPLE_TOOLS, "EXAMPLE", "Example Items")
    assert "setup_example" in config.texts.mcp_permissions


def test_a_plugin_may_replace_one_text():
    texts = dataclasses.replace(EXAMPLE_CONFIG.texts, mcp_quota="Example is busy.")
    assert _config(texts=texts).texts.mcp_quota == "Example is busy."


@pytest.mark.parametrize("changes", [
    {"scopes": ()},
    {"scopes": ("openid", "openid")},
    {"scopes": ["openid"]},
    {"env_prefix": "example"},
    {"env_prefix": "1EXAMPLE"},
    {"env_prefix": ""},
    {"product": ""},
    {"product": 3},
    {"scopes": ("openid", "")},
    {"texts": {"mcp_quota": "x"}},
    {"tools": "setup_example"},
    {"mcp": "https://mcp.example.com/mcp/v1"},
], ids=lambda c: next(iter(c)) + "=" + repr(next(iter(c.values()))))
def test_a_misshapen_configuration_is_refused(changes):
    with pytest.raises((TypeError, ValueError)):
        _config(**changes)


@pytest.mark.parametrize("value", ["", " ", None])
def test_a_text_a_plugin_replaces_must_still_say_something(value):
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(EXAMPLE_CONFIG.texts, mcp_quota=value)


@pytest.mark.parametrize("changes", [
    {"url": ""},
    {"server_name": ""},
    {"maybe_done_tools": {"create_item"}},
    {"maybe_done_tools": frozenset({""})},
    {"check_suffix": ""},
    {"unconfirmed_text": " "},
], ids=lambda c: next(iter(c)))
def test_a_misshapen_mcp_configuration_is_refused(changes):
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(EXAMPLE_MCP, **changes)


def test_missing_scopes_lists_what_the_grant_lacks_in_configured_order():
    scopes = EXAMPLE_CONFIG.scopes
    assert EXAMPLE_CONFIG.missing_scopes(scopes) == []
    assert EXAMPLE_CONFIG.missing_scopes(tuple(reversed(scopes))) == []
    assert EXAMPLE_CONFIG.missing_scopes(scopes[:1]) == list(scopes[1:])
    # A grant that recorded no scopes lacks all of them.
    assert EXAMPLE_CONFIG.missing_scopes(()) == list(scopes)


def test_a_brace_in_a_name_does_not_break_a_text():
    """Texts are filled twice: names when they are built, details such as
    Google's error when they are used. A name with a brace survives both."""
    config = _config(product="Ex{ample}")
    assert config.texts.mcp_dead.format(detail="x").startswith("The Ex{ample} sign-in")
    assert config.texts.mcp_permissions.startswith("Ex{ample} needs a permission")


def _placeholders(texts):
    """The names each text leaves to fill when it is used."""
    return {f.name: {n for _, n, _, _ in string.Formatter().parse(getattr(texts, f.name))
                     if n is not None}
            for f in dataclasses.fields(Texts)}


def _rendered(texts, placeholders):
    """Each text as the caller reads it: a text with placeholders is filled,
    every other text is given as it stands."""
    return {field: getattr(texts, field).format(**{n: "X" for n in names})
            if names else getattr(texts, field)
            for field, names in placeholders.items()}


def test_every_text_reads_a_braced_name_as_written():
    """Whether a text is formatted again when it is used or not, a name with
    braces reaches the reader exactly as the plugin wrote it."""
    names = {"PRODUCT": "Ex{ample}", "SERVER": "It{ems}", "SETUP_TOOL": "set{up}"}

    def config(product, server, setup):
        return _config(product=product,
                       tools=dataclasses.replace(EXAMPLE_TOOLS, setup=setup),
                       mcp=dataclasses.replace(EXAMPLE_MCP, server_name=server))
    plain_texts = config("PRODUCT", "SERVER", "SETUP_TOOL").texts
    placeholders = _placeholders(plain_texts)
    plain = _rendered(plain_texts, placeholders)
    braced = _rendered(config(*names.values()).texts, placeholders)
    for field, text in plain.items():
        for marker, name in names.items():
            text = text.replace(marker, name)
        assert braced[field] == text, field


def test_the_configuration_is_frozen():
    for value in (EXAMPLE_CONFIG, EXAMPLE_MCP, EXAMPLE_TOOLS, EXAMPLE_CONFIG.texts):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, dataclasses.fields(value)[0].name, None)


def test_tool_names_are_plain_names():
    with pytest.raises(ValueError):
        dataclasses.replace(EXAMPLE_TOOLS, setup="")
    assert isinstance(EXAMPLE_TOOLS, ToolNames) and isinstance(EXAMPLE_MCP, McpConfig)
    assert isinstance(EXAMPLE_CONFIG, PluginConfig)
