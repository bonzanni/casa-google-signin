"""Google sign-in for Casa's Google plugins, carried by each plugin as a copy
of one tagged release (see the repository's README)."""
from pathlib import Path

__version__ = (Path(__file__).with_name("VERSION")).read_text(encoding="utf-8").strip()
