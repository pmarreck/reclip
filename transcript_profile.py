"""Queryable transcript corpus: pure core.

Turns a speaker-labelled transcript into Markdown with YAML frontmatter
(experiencers, NDE features, tags, topics, summary) so a folder of accounts
can be filtered, compiled or handed to an AI. NDE features use the 16 items of
the Greyson NDE Scale as a fixed vocabulary, so queries do not depend on how
an LLM happened to phrase a tag. Frontmatter values are written as one-line
JSON, which is valid YAML and parses back exactly. No I/O here.
"""

import json
import re

from filenames import safe_filename

# Greyson NDE Scale (Greyson 1983), one slug per item, grouped as in the scale.
GREYSON = {
	"time-distortion": "time seemed to speed up, slow down or stop",
	"accelerated-thought": "thoughts were unusually fast or clear",
	"life-review": "scenes from their past came back (panoramic life review)",
	"sudden-understanding": "they suddenly seemed to understand everything",
	"peace": "a feeling of peace or pleasantness",
	"joy": "a feeling of joy or bliss",
	"cosmic-unity": "a feeling of harmony or unity with the universe",
	"light": "saw or felt surrounded by a brilliant light",
	"vivid-senses": "senses more vivid than usual",
	"extrasensory-perception": "aware of things going on elsewhere, as if by ESP",
	"precognitive-visions": "scenes from the future came to them",
	"out-of-body": "felt separated from their body",
	"unearthly-realm": "seemed to enter some other, unearthly world",
	"mystical-being": "encountered a mystical being or presence, or heard an unidentifiable voice",
	"deceased-spirits": "saw deceased or religious spirits",
	"border": "came to a border or point of no return",
}
KINDS = ("firsthand", "interview", "narrated", "lecture", "other")
_KIND_DEFAULT = "other"
_MAX_LIST = 12
_NAME_BUDGET_BYTES = 255

PROFILE_SYSTEM_PROMPT = (
	"You catalogue near-death-experience (NDE) accounts for a research archive. "
	"Read the video metadata and transcript and reply with ONE JSON object, no prose:\n"
	"{\n"
	'  "experiencers": [full names of the people describing THEIR OWN near-death or '
	"similar experience; prefer the spelling in the title or description; [] if none],\n"
	'  "other_speakers": [{"name": ..., "role": "host|narrator|researcher|guest"}],\n'
	f'  "kind": one of {", ".join(KINDS)} (firsthand = experiencer speaking alone; '
	"narrated = someone else retells it; lecture = research or commentary),\n"
	'  "nde_year": year of the experience as an integer, or null,\n'
	'  "cause": what caused it in a few words (e.g. "cardiac arrest", "drowning"), or null,\n'
	'  "greyson": the features below that the experiencer clearly describes, by slug only,\n'
	'  "tags": up to 8 short lowercase tags for other notable content (e.g. "hell", '
	'"jesus", "pre-birth-planning", "verified-perception"),\n'
	'  "topics": up to 8 short phrases naming the main topics discussed,\n'
	'  "summary": two or three plain sentences\n'
	"}\n"
	"Greyson NDE Scale features (slug: meaning):\n"
	+ "".join(f"- {slug}: {meaning}\n" for slug, meaning in GREYSON.items())
	+ "Use only facts stated in the transcript or metadata. Never invent names."
)


def build_profile_prompt(transcript, metadata):
	"""(system_prompt, user_content) for the profile chat call; the description
	often carries the experiencer's correctly spelled name."""
	meta_lines = [f"{key}: {metadata[key]}" for key in ("title", "uploader", "description")
	              if (metadata or {}).get(key)]
	user = "Video metadata:\n" + ("\n".join(meta_lines) or "(none)") + "\n\nTranscript:\n" + transcript
	return PROFILE_SYSTEM_PROMPT, user


def _json_object(text):
	fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
	brace = fence.group(1) if fence else (re.search(r"\{.*\}", text, re.DOTALL) or [None])[0]
	if brace is None:
		raise ValueError("no JSON object found in profile response")
	try:
		parsed = json.loads(brace)
	except json.JSONDecodeError as e:
		raise ValueError(f"profile response JSON invalid: {e}")
	if not isinstance(parsed, dict):
		raise ValueError("profile response is not a JSON object")
	return parsed


def _strings(value):
	return [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()] \
		if isinstance(value, list) else []


def _unique(items):
	out = []
	for item in items:
		if item and item not in out:
			out.append(item)
	return out[:_MAX_LIST]


def _slug(text):
	return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _speaker(value):
	if isinstance(value, dict):
		name, role = str(value.get("name") or "").strip(), str(value.get("role") or "").strip()
		return f"{name} ({role})" if name and role else name
	return str(value).strip() if isinstance(value, str) else ""


def parse_profile_response(text):
	"""Validated profile dict from the LLM reply: tolerates fences and prose,
	keeps only Greyson slugs and known kinds, slugifies and dedupes tags.
	Raises ValueError when the reply has no JSON object."""
	raw = _json_object(text)
	kind = str(raw.get("kind") or "").strip().lower()
	try:
		year = int(raw.get("nde_year"))
	except (TypeError, ValueError):
		year = None
	cause = str(raw.get("cause") or "").strip() or None
	return {
		"experiencers": _unique(_strings(raw.get("experiencers"))),
		"other_speakers": _unique([_speaker(v) for v in raw.get("other_speakers") or []
		                           if isinstance(raw.get("other_speakers"), list)]),
		"kind": kind if kind in KINDS else _KIND_DEFAULT,
		"nde_year": year if year and 1900 <= year <= 2100 else None,
		"cause": cause,
		"greyson": _unique([s for s in map(_slug, _strings(raw.get("greyson"))) if s in GREYSON]),
		"tags": _unique([_slug(t) for t in _strings(raw.get("tags"))]),
		"topics": _unique(_strings(raw.get("topics"))),
		"summary": str(raw.get("summary") or "").strip(),
	}


_HEADER_START = "=== Video Metadata ==="
_HEADER_END = "=== Transcript ==="
_HEADER_KEYS = {"Title": "title", "Channel": "channel", "Upload Date": "upload_date",
                "Duration": "duration", "URL": "url"}


def split_transcript(text):
	"""({title, channel, upload_date, duration, url}, body) from reclip's
	'=== Video Metadata ===' block; text without that block is all body."""
	if not text.startswith(_HEADER_START) or _HEADER_END not in text:
		return {}, text
	head, body = text.split(_HEADER_END, 1)
	header = {}
	for line in head.splitlines()[1:]:
		key, sep, value = line.partition(": ")
		if sep and key in _HEADER_KEYS:
			header[_HEADER_KEYS[key]] = value
	date = header.get("upload_date", "")
	if re.fullmatch(r"\d{8}", date):
		header["upload_date"] = f"{date[:4]}-{date[4:6]}-{date[6:]}"
	return header, body.lstrip("\n")


_SPEAKER_LINE = re.compile(r"^([A-Z][\w .'’-]{0,39}): ", re.MULTILINE)


def render_markdown(header, profile, body, position=None, retellings=()):
	"""Frontmatter (header + profile, one JSON value per line) then a title
	heading and the transcript with speaker names in bold."""
	fields = [("title", header.get("title")), *[(k, profile.get(k)) for k in
	          ("experiencers", "other_speakers", "kind")],
	          ("url", header.get("url")), ("channel", header.get("channel")),
	          ("upload_date", header.get("upload_date")), ("duration", header.get("duration"))]
	if position is not None:
		fields.append(("playlist_position", position))
	fields += [(k, profile.get(k)) for k in ("nde_year", "cause", "greyson", "tags", "topics", "summary")]
	fields.append(("retellings", list(retellings)))
	front = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in fields)
	text = _SPEAKER_LINE.sub(r"**\1:** ", body.rstrip("\n"))
	return f"---\n{front}---\n\n# {header.get('title') or 'Untitled'}\n\n{text}\n"


def _split_front(md):
	if not md.startswith("---\n") or "\n---\n" not in md:
		return None, md
	front, rest = md[4:].split("\n---\n", 1)
	return front, rest


def parse_frontmatter(md):
	"""Frontmatter written by render_markdown as a dict; {} for other text."""
	front, _ = _split_front(md)
	out = {}
	for line in (front or "").splitlines():
		key, sep, value = line.partition(": ")
		if sep:
			try:
				out[key] = json.loads(value)
			except json.JSONDecodeError:
				out[key] = value
	return out


def with_frontmatter(md, updates):
	"""Same document with the given frontmatter keys replaced or appended."""
	front, rest = _split_front(md)
	meta = parse_frontmatter(md)
	meta.update(updates)
	lines = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in meta.items())
	return f"---\n{lines}---\n{rest}" if front is not None else md


def corpus_filename(index, total, title, experiencers, ext=".md"):
	"""'NNN - Title [Name, Name].md': the title is shortened first so the
	bracketed names always survive the filesystem's 255-byte limit."""
	prefix = f"{index:0{len(str(total))}d} - "
	names = ", ".join(safe_filename(n) for n in experiencers)
	suffix = f" [{names}]{ext}" if names else ext
	budget = _NAME_BUDGET_BYTES - len(prefix.encode()) - len(suffix.encode())
	stem = safe_filename(title).encode("utf-8")[:max(budget, 1)].decode("utf-8", "ignore").rstrip(" .-")
	return f"{prefix}{stem or 'untitled'}{suffix}"


_HONORIFIC = re.compile(r"^(dr|rev|fr|mr|mrs|ms)\.?\s+")


def _person_key(name):
	return _HONORIFIC.sub("", " ".join(name.casefold().split()))


def canonical_names(names, aliases):
	"""Names with spelling variants mapped to one canonical spelling (the LLM
	writes 'Jeffery Olsen' in one file and 'Jeff Olsen' in another); keys match
	case-, spacing- and honorific-insensitively; duplicates collapse."""
	lookup = {_person_key(variant): canon for variant, canon in aliases.items()}
	return _unique([lookup.get(_person_key(name), name) for name in names])


def link_retellings(files):
	"""{file: [other files sharing an experiencer]} over the whole corpus;
	names match case-, spacing- and honorific-insensitively."""
	by_person = {}
	for name, people in files.items():
		for person in people:
			by_person.setdefault(_person_key(person), []).append(name)
	return {
		name: sorted({other for p in people for other in by_person[_person_key(p)] if other != name})
		for name, people in files.items()
	}
