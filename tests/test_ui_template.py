"""Regression contracts for the browser-side interaction template."""
from pathlib import Path
from html.parser import HTMLParser
import subprocess


TEMPLATE_PATH = Path(__file__).parents[1] / "templates" / "index.html"


def test_rendered_browser_javascript_parses(client):
    class Scripts(HTMLParser):
        def __init__(self):
            super().__init__()
            self.in_script = False
            self.parts = []

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                self.in_script = True

        def handle_endtag(self, tag):
            if tag == "script":
                self.in_script = False

        def handle_data(self, data):
            if self.in_script:
                self.parts.append(data)

    scripts = Scripts()
    response = client.get("/")
    assert response.status_code == 200
    scripts.feed(response.get_data(as_text=True))
    assert scripts.parts
    result = subprocess.run(["node", "--check"], input="\n".join(scripts.parts),
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_download_buttons_use_native_labels_and_never_request_mp3():
    template = TEMPLATE_PATH.read_text()
    assert "filename='media_formats.js'" in template
    assert "mediaFormatLabel(opState.audioFormat)" in template
    assert "c.cacheEntry?.[`${cardFormat(c)}_format`]" in template
    assert "format: 'original'" in template
    assert "'mp3')\">MP3</button>" not in template


def test_jobs_use_short_status_requests_instead_of_per_job_streams():
	template = TEMPLATE_PATH.read_text()
	assert "new EventSource(" not in template
	assert "filename='job_status.js'" in template
	assert template.count("watchJob(") == 3


def _copy_text_source(template):
	start = template.index("    async function copyText(idx, opKey) {")
	end = template.index("\n    function _opToSource", start)
	return template[start:end]


def _action_source(template):
	start = template.index("    async function runAction(idx, actionId, params, prompt) {")
	end = template.index("\n    async function speakersCard", start)
	return template[start:end]


def _op_to_source(template):
	start = template.index("    function _opToSource(opKey, op) {")
	end = template.index("\n    async function listenText", start)
	return template[start:end]


def _friendly_error_source(template):
	start = template.index("    function friendlyError(err) {")
	end = template.index("\n    document.getElementById('urls')", start)
	return template[start:end]


def _card_format_source(template):
	start = template.index("    function cardFormat(c) {")
	end = template.index("\n    function renderCard", start)
	return template[start:end]


def _download_card_source(template):
	start = template.index("    async function dlCard(idx) {")
	end = template.index("\n    function pollCard", start)
	return template[start:end]


def test_copy_action_has_clipboard_fallback_for_firefox():
	template = TEMPLATE_PATH.read_text()
	assert "async function copyToClipboard(text)" in template
	assert "navigator.clipboard && window.isSecureContext" in template
	assert "document.execCommand('copy')" in template


def test_copy_action_targets_its_rendered_button():
    template = TEMPLATE_PATH.read_text()
    copy_source = _copy_text_source(template)
    assert 'class="card-dl-btn done copy-btn"' in template
    assert 'data-op="${op}"' in template
    assert "btn.dataset.op === opKey" in copy_source
    assert ".op-result-toggle" not in copy_source


def test_diarize_button_explains_its_extra_speaker_pass():
	template = TEMPLATE_PATH.read_text()
	assert 'onclick="speakersCard(${idx})" title="Do an extra pass to identify individual speakers when there are more than 1.">Diarize</button>' in template


def test_media_type_toggle_uses_intent_labels():
	template = TEMPLATE_PATH.read_text()
	assert 'data-format="video" onclick="setFormat(this)">Video</button>' in template
	assert 'data-format="audio" onclick="setFormat(this)">Audio</button>' in template


def test_audio_only_cached_card_keeps_audio_format_after_reload():
	template = TEMPLATE_PATH.read_text()
	source = _card_format_source(template)
	assert "if (ce.has_audio && !ce.has_video) return 'audio';" in source
	assert "if (ce.has_video && !ce.has_audio) return 'video';" in source
	assert "format: cardFormat(c)" in _download_card_source(template)


def test_diarize_operation_uses_its_user_facing_label():
	template = TEMPLATE_PATH.read_text()
	assert "const builtinOpLabels = { speakers: 'Diarize' };" in template
	assert "builtinOpLabels[op] || op.replace(/_/g, ' ')" in template


def test_gallery_auth_error_survives_generic_403_mapping_and_truncation():
	source = _friendly_error_source(TEMPLATE_PATH.read_text())
	auth_marker = source.index("Gallery authentication required:")
	assert auth_marker < source.index("HTTP Error 403")
	assert "err.split('\\n')[0]" in source


def test_cached_action_keeps_its_server_resolved_source_filename():
	template = TEMPLATE_PATH.read_text()
	assert "filename: data.filename" in _action_source(template)
	assert "if (op?.filename?.endsWith('.txt')) return op.filename.slice(0, -4);" in _op_to_source(template)


def test_diarized_action_outputs_are_visibly_labeled():
	template = TEMPLATE_PATH.read_text()
	assert "const sourceLabel = opState.filename?.includes('-diarized') ? ' (diarized)' : '';" in template
	assert "${label}${sourceLabel}" in template


def _source_between(template, start_marker, end_marker):
	start = template.index(start_marker)
	return template[start:template.index(end_marker, start)]


def test_each_prompt_driven_button_has_a_prompt_editor_toggle():
	template = TEMPLATE_PATH.read_text()
	buttons = _source_between(template, "    function actionButtonsHtml(idx) {", "\n    function toggleActionParams")
	assert "togglePromptEditor(${idx}, '${esc(def.id)}')" in buttons
	assert "onclick=\"togglePromptEditor(${idx}, 'speakers')\"" in template


def test_prompt_editor_loads_and_resets_the_per_video_template():
	template = TEMPLATE_PATH.read_text()
	toggle = _source_between(template, "    async function togglePromptEditor(idx, key) {", "\n    }\n")
	assert "fetch(`/api/prompt?url=${encodeURIComponent(c.url)}&key=${encodeURIComponent(key)}`)" in toggle
	reset = _source_between(template, "    async function resetPromptEditor(idx) {", "\n    }\n")
	assert "method: 'DELETE'" in reset
	assert "Reset to default" in template
	assert "this video only" in template


def test_edited_prompt_is_sent_with_the_run_request():
	template = TEMPLATE_PATH.read_text()
	assert "async function runAction(idx, actionId, params, prompt) {" in template
	assert "body: JSON.stringify({ url: c.url, params: params, ...(prompt ? { prompt } : {}) })" in _action_source(template)
	speakers = _source_between(template, "    async function speakersCard(idx, prompt) {", "\n    function pollOp")
	assert "...(prompt ? { prompt } : {})" in speakers
	run = _source_between(template, "    function runPromptEditor(idx) {", "\n    }\n")
	assert "speakersCard(idx, prompt)" in run
	assert "runAction(idx, ed.key, params, prompt)" in run


def test_cache_bar_shows_total_size_and_free_disk():
	template = TEMPLATE_PATH.read_text()
	bar = _source_between(template, "    function renderClearAllBar(count, stats) {", "\n    }\n")
	assert "fmtSize(stats.used_mb)" in bar and "fmtSize(stats.disk_free_mb)" in bar
	assert "renderClearAllBar(entries.length, stats)" in template
	assert "max_mb" not in template


def test_purge_control_sends_days_and_never_mentions_eviction():
	template = TEMPLATE_PATH.read_text()
	purge = _source_between(template, "    async function purgeOldCache() {", "\n    }\n")
	assert "fetch('/api/cache/purge'" in purge
	assert "JSON.stringify({ older_than_days: days })" in purge
	assert "PURGE_UNIT_DAYS" in purge
	assert "const PURGE_UNIT_DAYS = { days: 1, weeks: 7, months: 30 };" in template
	assert "LRU eviction" not in template
