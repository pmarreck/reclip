"""Pure core of the queryable transcript corpus: LLM profile prompt/parse,
Markdown-with-frontmatter rendering, experiencer filenames, retelling links."""
import json

import transcript_profile as tp

DIARIZED = (
	"=== Video Metadata ===\n"
	"Title: We Live In A Simulation! NDE from Chronic Illness |  Bri Lafferty\n"
	"Channel: IANDS\n"
	"Upload Date: 20240221\n"
	"Duration: 34:33\n"
	"URL: https://www.youtube.com/watch?v=iG9pS7gtik0\n"
	"=== Transcript ===\n"
	"\n"
	"Betty: Hello, family, and welcome back.\n"
	"Bri Lafferty: Thank you so much, Betty.\n"
	"[00:01] not a speaker: line\n"
)


def test_split_transcript_reads_the_metadata_header():
	header, body = tp.split_transcript(DIARIZED)
	assert header == {
		"title": "We Live In A Simulation! NDE from Chronic Illness |  Bri Lafferty",
		"channel": "IANDS",
		"upload_date": "2024-02-21",
		"duration": "34:33",
		"url": "https://www.youtube.com/watch?v=iG9pS7gtik0",
	}
	assert body.startswith("Betty: Hello")


def test_split_transcript_without_header_keeps_everything_as_body():
	assert tp.split_transcript("just text\n") == ({}, "just text\n")


def test_profile_prompt_carries_description_and_fixed_vocabulary():
	system, user = tp.build_profile_prompt("Betty: hi", {"title": "T", "uploader": "C", "description": "Bri Lafferty, author"})
	for slug in tp.GREYSON:
		assert slug in system
	assert "description: Bri Lafferty, author" in user
	assert user.endswith("Betty: hi")


def test_parse_profile_normalizes_and_drops_off_vocabulary_values():
	reply = "Sure!\n```json\n" + json.dumps({
		"experiencers": [" Bri Lafferty ", "Bri Lafferty", ""],
		"other_speakers": [{"name": "Betty", "role": "host"}, {"name": "", "role": "x"}, "Narrator"],
		"kind": "Interview",
		"nde_year": "2017",
		"cause": " chronic illness ",
		"greyson": ["out-of-body", "Life Review", "telepathy"],
		"tags": ["Binary Code", "binary-code", " simulation!", ""],
		"topics": ["reality as a simulation", ""],
		"summary": "  Two sentences.  ",
	}) + "\n```"

	assert tp.parse_profile_response(reply) == {
		"experiencers": ["Bri Lafferty"],
		"other_speakers": ["Betty (host)", "Narrator"],
		"kind": "interview",
		"nde_year": 2017,
		"cause": "chronic illness",
		"greyson": ["out-of-body", "life-review"],
		"tags": ["binary-code", "simulation"],
		"topics": ["reality as a simulation"],
		"summary": "Two sentences.",
	}


def test_parse_profile_defaults_for_missing_or_bad_fields():
	got = tp.parse_profile_response('{"kind": "podcast", "nde_year": 1066, "greyson": "peace"}')
	assert got == {
		"experiencers": [], "other_speakers": [], "kind": "other", "nde_year": None,
		"cause": None, "greyson": [], "tags": [], "topics": [], "summary": "",
	}


def test_parse_profile_rejects_replies_without_json():
	import pytest
	with pytest.raises(ValueError):
		tp.parse_profile_response("I cannot help with that.")


PROFILE = {
	"experiencers": ["Bri Lafferty"], "other_speakers": ["Betty (host)"], "kind": "interview",
	"nde_year": 2017, "cause": "chronic illness", "greyson": ["out-of-body"],
	"tags": ["simulation"], "topics": ["reality as a simulation"], "summary": "She died.\nShe returned.",
}


def test_markdown_has_single_line_frontmatter_title_and_bold_speakers():
	header, body = tp.split_transcript(DIARIZED)
	md = tp.render_markdown(header, PROFILE, body, position=39, retellings=["039 - Other [Bri Lafferty].md"])

	front, rest = md.split("\n---\n", 1)
	assert front.splitlines()[0] == "---"
	assert 'experiencers: ["Bri Lafferty"]' in front
	assert 'summary: "She died.\\nShe returned."' in front
	assert "playlist_position: 39" in front
	assert rest.startswith("\n# We Live In A Simulation! NDE from Chronic Illness |  Bri Lafferty\n\n")
	assert "**Betty:** Hello, family" in rest
	assert "[00:01] not a speaker: line" in rest
	assert tp.parse_frontmatter(md)["retellings"] == ["039 - Other [Bri Lafferty].md"]


def test_frontmatter_round_trips_and_updates_in_place():
	header, body = tp.split_transcript(DIARIZED)
	md = tp.render_markdown(header, PROFILE, body)
	meta = tp.parse_frontmatter(md)
	assert meta["url"] == "https://www.youtube.com/watch?v=iG9pS7gtik0"
	assert meta["greyson"] == ["out-of-body"]
	assert "playlist_position" not in meta

	updated = tp.with_frontmatter(md, {"retellings": ["x.md"]})
	assert tp.parse_frontmatter(updated)["retellings"] == ["x.md"]
	assert updated.split("\n---\n", 1)[1] == md.split("\n---\n", 1)[1]


def test_parse_frontmatter_of_plain_text_is_empty():
	assert tp.parse_frontmatter("Title: x\n") == {}


def test_corpus_filename_brackets_experiencers_and_keeps_them_when_truncating():
	assert tp.corpus_filename(39, 134, "A: B", ["Bri Lafferty"]) == "039 - A - B [Bri Lafferty].md"
	assert tp.corpus_filename(7, 9, "Talk", []) == "7 - Talk.md"
	assert tp.corpus_filename(1, 9, "T", ["A", "B/C"]) == "1 - T [A, B-C].md"
	long = tp.corpus_filename(1, 9, "x" * 400, ["Jeffery Olsen"])
	assert long.endswith(" [Jeffery Olsen].md")
	assert len(long.encode()) <= 255


def test_retellings_group_by_normalized_name_over_a_corpus():
	files = {
		"005.md": ["Jeff Olsen"],
		"125.md": ["Jeffery Olsen", "jeff olsen"],
		"074.md": ["Nancy Rynes"],
		"106.md": ["nancy  rynes"],
		"010.md": ["Dr. Eben Alexander"],
		"011.md": ["Eben Alexander"],
		"001.md": [],
	}

	assert tp.link_retellings(files) == {
		"005.md": ["125.md"],
		"125.md": ["005.md"],
		"074.md": ["106.md"],
		"106.md": ["074.md"],
		"010.md": ["011.md"],
		"011.md": ["010.md"],
		"001.md": [],
	}


def test_canonical_names_applies_aliases_insensitively_and_dedupes():
	aliases = {"Jeffery Olsen": "Jeff Olsen", "Dr. Brianna Lafferty": "Bri Lafferty"}
	names = ["jeffery  olsen", "Jeff Olsen", "Brianna Lafferty", "Ann"]

	assert tp.canonical_names(names, aliases) == ["Jeff Olsen", "Bri Lafferty", "Ann"]
	assert tp.canonical_names(names, {}) == names
