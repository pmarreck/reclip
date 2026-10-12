"""Editable per-run prompts: token templates that rebuild today's prompts
byte for byte, and substitution that leaves everything else alone."""
import actions
import prompt_templates as pt
import speakers


def test_fill_replaces_only_known_tokens():
	template = 'Into {language}: {"Speaker 1": {"name": ...}} {unknown} {input}'
	assert pt.fill(template, {"language": "Spanish", "input": "hola"}) == \
		'Into Spanish: {"Speaker 1": {"name": ...}} {unknown} hola'


def test_fill_does_not_rescan_inserted_text():
	assert pt.fill("{input} {language}", {"input": "{language}", "language": "French"}) == "{language} French"


def test_unknown_tokens_classifies_a_set_of_templates():
	known = {"input", "language"}
	cases = {
		"plain text": [],
		"{input} and {language}": [],
		"{inptu} typo": ["inptu"],
		'json {"a": 1} and {} braces': [],
		"{Language} is case-sensitive, {x1} too": ["Language", "x1"],
		"{input} {input} {oops} {oops}": ["oops"],
	}
	assert {t: pt.unknown_tokens(t, known) for t in cases} == cases


def _action(action_id):
	return {a.id: a for a in actions._builtin_actions()}[action_id]


def test_action_defaults_rebuild_the_engine_prompt_for_both_source_variants():
	translate = _action("translate")
	template = pt.action_template(translate)
	assert template["user"] == "{input}"
	for diarized in (False, True):
		values = pt.action_values(translate, {"language": "Spanish"}, "SOURCE", diarized)
		expected = translate.system_prompt.replace("{language}", "Spanish")
		if diarized:
			expected += pt.DIARIZED_NOTE
		assert pt.fill(template["system"], values) == expected
		assert pt.fill(template["user"], values) == "SOURCE"


def test_naming_defaults_rebuild_build_naming_prompt():
	for meta in ({"title": "T", "uploader": "U", "description": "D"}, {"title": "T"}, {}):
		template = pt.naming_template()
		values = pt.naming_values("Speaker 1: hi", meta)
		assert (pt.fill(template["system"], values), pt.fill(template["user"], values)) == \
			speakers.build_naming_prompt("Speaker 1: hi", meta)


def test_token_legend_lists_every_value_the_template_can_use():
	translate = _action("translate")
	names = [name for name, _ in pt.token_legend("translate", translate)]
	assert names == ["input", "speaker_note", "language"]
	names = [name for name, _ in pt.token_legend(pt.SPEAKERS_KEY, None)]
	assert names == ["transcript", "metadata", "title", "uploader", "description"]
	assert set(names) == set(pt.naming_values("x", {}))
