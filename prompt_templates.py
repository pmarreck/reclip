"""Editable per-run prompts: pure core.

Every LLM call reclip makes for a video (registry actions such as summarize
and translate, plus diarization's speaker-naming pass) is described as a
{system, user} template whose built-in insertions are {tokens}. Filling the
default template reproduces the prompt the code always sent, so an unedited
template changes nothing. Only known token names are replaced, in one pass,
because prompts may contain literal JSON braces. No I/O here.
"""

import re

import speakers

SPEAKERS_KEY = "speakers"
DIARIZED_NOTE = (
	"\nThe input contains speaker labels. Preserve attribution for important "
	"claims and disagreements; do not merge different speakers' positions."
)
_TOKEN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NAMING_META_KEYS = ("title", "uploader", "description")


def fill(template, values):
	"""Template with each {name} in values replaced; other braces untouched,
	and inserted text is never scanned again (a transcript containing
	'{language}' stays as written)."""
	return _TOKEN.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def unknown_tokens(template, known):
	"""Distinct {name} tokens in the template that nothing will fill, in order
	of first appearance, so the UI can warn about typos before running."""
	out = []
	for name in _TOKEN.findall(template):
		if name not in known and name not in out:
			out.append(name)
	return out


def action_template(action):
	"""Default {system, user} template for a registry action."""
	return {"system": action.system_prompt + "{speaker_note}", "user": "{input}"}


def action_values(action, params, source_text, diarized):
	"""Token values for one action run: its input text, the speaker-label note
	(empty for plain transcripts) and the action's parameters."""
	values = {"input": source_text, "speaker_note": DIARIZED_NOTE if diarized else ""}
	values.update({p.name: str((params or {}).get(p.name, "")) for p in action.params})
	return values


def naming_template():
	"""Default {system, user} template for diarization's speaker naming."""
	return {"system": speakers.NAMING_SYSTEM_PROMPT,
	        "user": "Video metadata:\n{metadata}\n\nDiarized transcript:\n{transcript}"}


def naming_values(diarized_text, metadata):
	"""Token values for speaker naming; {metadata} is the block the default
	prompt always sent, the single fields are there for custom wording."""
	meta = metadata or {}
	lines = [f"{key}: {meta[key]}" for key in _NAMING_META_KEYS if meta.get(key)]
	values = {"transcript": diarized_text, "metadata": "\n".join(lines) or "(none)"}
	values.update({key: str(meta.get(key) or "") for key in _NAMING_META_KEYS})
	return values


def token_legend(key, action):
	"""[(token, meaning)] shown beside the prompt editor."""
	if key == SPEAKERS_KEY:
		return [
			("transcript", "the speaker-labelled transcript"),
			("metadata", "title, uploader and description lines (or '(none)')"),
			("title", "video title"),
			("uploader", "channel or uploader"),
			("description", "video description"),
		]
	legend = [
		("input", "the text this action works on (transcript or upstream output)"),
		("speaker_note", "attribution instruction, present only for speaker-labelled input"),
	]
	return legend + [(p.name, p.label or p.name) for p in action.params]
