"""Portable filename rules shared by CLI outputs (playlist transcripts, playlist title snapshots)."""

import re

MAX_TITLE_BYTES = 200
_FILENAME_DROP = re.compile(r'[?*<>]')
_FILENAME_DASH = re.compile(r'[/\\|]')
_FILENAME_SPACE = re.compile(r'[\x00-\x1f\x7f\s]+')
_FILENAME_EDGES = " .-"


def safe_filename(title):
	"""Turn a video title into a portable filename stem (macOS/Linux/Windows):
	drops or substitutes reserved characters, collapses whitespace, and
	truncates on a UTF-8 code-point boundary."""
	name = (title or "").replace(":", " - ").replace('"', "'")
	name = _FILENAME_DASH.sub("-", _FILENAME_DROP.sub("", name))
	name = _FILENAME_SPACE.sub(" ", name).strip(_FILENAME_EDGES)
	name = name.encode("utf-8")[:MAX_TITLE_BYTES].decode("utf-8", "ignore").strip(_FILENAME_EDGES)
	return name or "untitled"
