"""Every sentence the library gives the agent or the user, rendered for the
example configuration and compared with `golden/texts.json`.

A wording change updates the golden file in the same change, so the new
sentence is read where it is reviewed. Names (product, tool, environment
variable, Google's server) are filled when the texts are built; the only
placeholders left are the ones filled at the moment a text is used, listed in
RUNTIME below.
"""
import dataclasses
import json
import string
from pathlib import Path

from casa_google_signin.config import Texts
from casa_google_signin.testing.example import EXAMPLE_CONFIG

GOLDEN = Path(__file__).with_name("golden") / "texts.json"

# The placeholders each text keeps for the moment it is used.
RUNTIME = {
    "mcp_dead": {"detail"},
    "mcp_client": {"detail"},
    "mcp_refresh_later": {"detail"},
    "mcp_no_answer": {"detail"},
    "mcp_unavailable": {"status"},
    "mcp_tool_refused": {"tool", "status", "detail"},
}


def _placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def test_every_text_matches_the_golden_file():
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert dataclasses.asdict(EXAMPLE_CONFIG.texts) == golden


def test_no_text_is_empty_or_keeps_an_unfilled_name():
    for field in dataclasses.fields(Texts):
        text = getattr(EXAMPLE_CONFIG.texts, field.name)
        assert text.strip(), field.name
        assert _placeholders(text) == RUNTIME.get(field.name, set()), field.name
        filled = text.format(**{name: "X" for name in RUNTIME.get(field.name, ())})
        assert "{" not in filled and "}" not in filled, field.name
