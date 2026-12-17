"""Public CLI contract tests.

These tests execute cli.py as a user would, while later workflow tests inject
the network/media adapters so they remain hermetic.
"""
import subprocess
import sys
import os
import inspect
from pathlib import Path

import pytest

import cli
import transcript_profile


ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args):
	return subprocess.run(
		[sys.executable, "cli.py", *args],
		cwd=ROOT,
		capture_output=True,
		text=True,
	)


def test_help_lists_every_web_media_workflow():
	result = run_cli("--help")

	assert result.returncode == 0
	for command in (
		"download", "transcribe", "speakers", "actions", "action", "speak",
		"summarize", "translate",
	):
		assert command in result.stdout


def test_path_entrypoint_exposes_cli_from_outside_the_checkout():
	entrypoint = ROOT / "bin" / "reclip"

	assert entrypoint.is_file()
	assert os.access(entrypoint, os.X_OK)
	result = subprocess.run(
		[str(entrypoint), "--help"],
		cwd=ROOT.parent,
		capture_output=True,
		text=True,
	)

	assert result.returncode == 0
	assert "ReClip CLI" in result.stdout


class FakeWorkflows:
	def __init__(self):
		self.calls = []

	def info_url(self, url):
		self.calls.append(("info", url))
		return {
			"title": "Example video",
			"uploader": "Example channel",
			"duration": 90,
			"formats": [{"height": 1080}, {"height": 720}],
		}

	def download_url(self, url, format_choice, format_id=None):
		self.calls.append(("download", url, format_choice, format_id))
		return {"file": "/cache/media.mp3", "filename": "media.mp3"}

	def transcribe_url(self, url):
		self.calls.append(("transcribe", url))
		return "Transcript"

	def diarize_url(self, url):
		self.calls.append(("speakers", url))
		return "Speaker 1: Hello"

	def list_actions(self):
		self.calls.append(("actions",))
		return [{"id": "custom", "name": "Custom", "source": "diarized", "params": ["style"]}]

	def action_url(self, url, action_id, params):
		self.calls.append(("action", url, action_id, params))
		return "Action output"

	def speak_url(self, url, source, voice_override="", output_format="wav"):
		self.calls.append(("speak", url, source, voice_override, output_format))
		return {"file": f"/cache/{source}.{output_format}", "filename": f"{source}.{output_format}"}


def test_media_commands_delegate_to_shared_web_workflows(monkeypatch, capsys):
	workflows = FakeWorkflows()
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["info", "https://example.com/a"]) == 0
	assert cli.main([
		"download", "https://example.com/a", "--format", "audio", "--format-id", "140",
	]) == 0
	assert cli.main(["transcribe", "https://example.com/a"]) == 0
	assert cli.main(["speakers", "https://example.com/a"]) == 0
	assert cli.main(["actions"]) == 0
	assert cli.main(["action", "https://example.com/a", "custom", "--param", "style=brief"]) == 0
	assert cli.main(["summarize", "https://example.com/a"]) == 0
	assert cli.main(["translate", "https://example.com/a", "Spanish"]) == 0
	assert cli.main([
		"translate", "https://example.com/a", "French", "--source", "summary",
	]) == 0
	assert cli.main([
		"speak", "https://example.com/a", "--source", "diarized",
		"--voice", "calm", "--format", "original",
	]) == 0

	assert workflows.calls == [
		("info", "https://example.com/a"),
		("download", "https://example.com/a", "audio", "140"),
		("transcribe", "https://example.com/a"),
		("speakers", "https://example.com/a"),
		("actions",),
		("action", "https://example.com/a", "custom", {"style": "brief"}),
		("action", "https://example.com/a", "summarize", {}),
		("action", "https://example.com/a", "translate_transcript", {"language": "Spanish"}),
		("action", "https://example.com/a", "translate", {"language": "French"}),
		("speak", "https://example.com/a", "diarized", "calm", "original"),
	]
	assert "subprocess.run" not in inspect.getsource(cli.cmd_info)
	assert "Transcript" in capsys.readouterr().out


def test_action_rejects_malformed_parameter(monkeypatch, capsys):
	monkeypatch.setattr(cli, "_workflows", FakeWorkflows)

	assert cli.main(["action", "https://example.com/a", "custom", "--param", "style"]) == 2
	assert "NAME=VALUE" in capsys.readouterr().err


class TestSafeFilename:
	"""Title -> filename classifier, checked over a corpus rather than one example."""
	FORBIDDEN = set('/\\:*?"<>|') | {chr(c) for c in range(32)} | {"\x7f"}

	CORPUS = [
		("Plain Title", "Plain Title"),
		("AC/DC: Live at River Plate", "AC-DC - Live at River Plate"),
		('What is "truth"? <Part 1|2>', "What is 'truth' Part 1-2"),
		("  padded   with\tspaces\n", "padded with spaces"),
		("...hidden dotfile", "hidden dotfile"),
		("trailing dots...", "trailing dots"),
		("Ünïcödé — 日本語 🎵", "Ünïcödé — 日本語 🎵"),
		("", "untitled"),
		("///", "untitled"),
		(None, "untitled"),
	]

	def test_corpus_maps_to_expected_names(self):
		got = [(title, cli.safe_filename(title)) for title, _ in self.CORPUS]
		assert got == self.CORPUS

	def test_every_output_is_portable_bounded_and_nonempty(self):
		titles = [t for t, _ in self.CORPUS] + ["x" * 400, "日" * 200, "a/" * 150 + "🎵" * 30]
		for title in titles:
			name = cli.safe_filename(title)
			assert name, title
			assert not (set(name) & self.FORBIDDEN), (title, name)
			assert not name.startswith((".", " ")) and not name.endswith((".", " ")), name
			assert len(name.encode("utf-8")) <= cli.MAX_TITLE_BYTES, (title, len(name.encode()))
			name.encode("utf-8").decode("utf-8")  # never split a code point


def test_playlist_filenames_are_zero_padded_in_playlist_order():
	assert cli.playlist_filename(1, 9, "A") == "1 - A.txt"
	assert cli.playlist_filename(7, 100, "B/C") == "007 - B-C.txt"
	assert cli.playlist_filename(100, 100, "") == "100 - untitled.txt"


class FakePlaylistWorkflows(FakeWorkflows):
	def __init__(self, entries, failing=(), profiles=None):
		super().__init__()
		self.entries = entries
		# url -> error message; a plain set of urls gets a generic message
		self.failing = failing if isinstance(failing, dict) else {u: f"boom for {u}" for u in failing}
		# url -> profile dict, or an Exception to raise; default: no experiencers
		self.profiles = profiles or {}

	def profile_url(self, url, text):
		self.calls.append(("profile", url))
		profile = self.profiles.get(url, {})
		if isinstance(profile, Exception):
			raise profile
		return dict(transcript_profile.parse_profile_response("{}"), **profile)

	def playlist_entries(self, url):
		self.calls.append(("playlist", url))
		return self.entries

	def diarize_url(self, url):
		self.calls.append(("speakers", url))
		if url in self.failing:
			raise RuntimeError(self.failing[url])
		return f"diarized {url}"

	def transcribe_url(self, url):
		self.calls.append(("transcribe", url))
		return f"plain {url}"


PLAYLIST = "https://youtube.com/playlist?list=PLx"


@pytest.fixture(autouse=True)
def recorded_sleeps(monkeypatch):
	"""Playlist pacing sleeps between videos; record instead of waiting."""
	sleeps = []
	monkeypatch.setattr(cli, "_sleep", sleeps.append, raising=False)
	return sleeps
ENTRIES = [
	{"url": "https://y/1", "title": "First: intro"},
	{"url": "https://y/2", "title": "Second"},
	{"url": "https://y/3", "title": "Third"},
]


def test_playlist_writes_one_diarized_file_per_video_sequentially(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 0

	assert workflows.calls == [("playlist", PLAYLIST)] + [c for e in ENTRIES for c in (("speakers", e["url"]), ("profile", e["url"]))]
	assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".md") == [
		"1 - First - intro.md", "2 - Second.md", "3 - Third.md",
	]
	assert "diarized https://y/2" in (tmp_path / "2 - Second.md").read_text()
	captured = capsys.readouterr()
	assert captured.out.splitlines() == [str(tmp_path / n) for n in (
		"1 - First - intro.md", "2 - Second.md", "3 - Third.md")]
	assert "[3/3]" in captured.err


def test_playlist_resumes_by_skipping_existing_files(monkeypatch, tmp_path, capsys):
	(tmp_path / "2 - Second.md").write_text("already done\n")
	workflows = FakePlaylistWorkflows(ENTRIES)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 0

	assert ("speakers", "https://y/2") not in workflows.calls
	assert (tmp_path / "2 - Second.md").read_text() == "already done\n"
	assert "skip" in capsys.readouterr().err.lower()


def test_playlist_continues_past_failures_and_reports_them(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES, failing={"https://y/2"})
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 1

	assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".md") == ["1 - First - intro.md", "3 - Third.md"]
	err = capsys.readouterr().err
	assert "boom for https://y/2" in err
	assert "1 failed" in err


def test_playlist_no_speakers_uses_plain_transcripts(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES[:1])
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path), "--no-speakers"]) == 0

	assert ("transcribe", "https://y/1") in workflows.calls
	assert "plain https://y/1" in (tmp_path / "1 - First - intro.md").read_text()
	capsys.readouterr()


def test_playlist_creates_missing_out_dir_with_spaces(monkeypatch, tmp_path, capsys):
	out = tmp_path / "my transcripts" / "nested"
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES[:1]))

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(out)]) == 0

	assert (out / "1 - First - intro.md").is_file()
	capsys.readouterr()


def test_playlist_with_no_entries_is_an_error(monkeypatch, tmp_path, capsys):
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows([]))

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 1
	assert "no videos" in capsys.readouterr().err.lower()


def test_playlist_resume_survives_reorder_insertion_and_retitle(monkeypatch, tmp_path, capsys):
	"""Done-ness is keyed on video URL (manifest), not on the numbered filename,
	which shifts when the playlist changes between runs."""
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES))
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0
	first_files = sorted(p.name for p in tmp_path.iterdir() if not p.name.startswith("."))

	changed = [{"url": "https://y/new", "title": "Brand new"}] + [
		dict(ENTRIES[2], title="Third (remastered)"), ENTRIES[1], ENTRIES[0]]
	workflows = FakePlaylistWorkflows(changed)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert [c for c in workflows.calls if c[0] == "speakers"] == [("speakers", "https://y/new")]
	files = sorted(p.name for p in tmp_path.iterdir() if not p.name.startswith("."))
	assert files == sorted(first_files + ["1 - Brand new.md"])
	capsys.readouterr()


def test_playlist_redoes_a_manifest_entry_whose_file_was_deleted(monkeypatch, tmp_path, capsys):
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES[:1]))
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0
	(tmp_path / "1 - First - intro.md").unlink()

	workflows = FakePlaylistWorkflows(ENTRIES[:1])
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert ("speakers", "https://y/1") in workflows.calls
	assert (tmp_path / "1 - First - intro.md").is_file()
	capsys.readouterr()


def test_playlist_corrupt_manifest_warns_and_falls_back_to_filenames(monkeypatch, tmp_path, capsys):
	(tmp_path / ".reclip-playlist.json").write_text("{not json")
	(tmp_path / "1 - First - intro.md").write_text("done\n")
	workflows = FakePlaylistWorkflows(ENTRIES[:1])
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert ("speakers", "https://y/1") not in workflows.calls
	assert "manifest" in capsys.readouterr().err.lower()


def test_playlist_failure_leaves_no_partial_or_manifest_entry(monkeypatch, tmp_path, capsys):
	monkeypatch.setattr(cli, "_workflows",
		lambda: FakePlaylistWorkflows(ENTRIES[:2], failing={"https://y/2"}))
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 1

	import json
	manifest = json.loads((tmp_path / ".reclip-playlist.json").read_text())
	assert manifest == {"https://y/1": "1 - First - intro.md"}
	assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".partial")] == []
	capsys.readouterr()


BOT_CHECK = "ERROR: [youtube] abc: Sign in to confirm you’re not a bot. Use --cookies-from-browser"
TERMINATED = ("ERROR: [youtube] abc: This video is no longer available because the "
	"YouTube account associated with this video has been terminated.")

FAILURE_CORPUS = {
	BOT_CHECK: "bot_check",
	"ERROR: [youtube] x: Sign in to confirm you're not a bot.": "bot_check",
	TERMINATED: "unavailable",
	"ERROR: [youtube] x: Private video. Sign in if you've been granted access to this video": "unavailable",
	"ERROR: [youtube] x: Video unavailable. This video has been removed by the uploader": "unavailable",
	"ERROR: [youtube] x: Video unavailable. This video is no longer available due to a copyright claim by Foo": "unavailable",
	# transient or fixable: must stay retryable
	"ERROR: [youtube] x: Video unavailable. This content isn't available, try again later.": "retry",
	"ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate for some users.": "retry",
	"No audio streams found in file": "retry",
	"Audio file exceeds maximum allowed size (104857600 bytes)": "retry",
	"HTTP Error 403: Forbidden": "retry",
	"Media download exceeded its 3h safety backstop": "retry",
	"": "retry",
}


def test_playlist_failure_classifier_over_corpus():
	got = {msg: cli.classify_playlist_failure(msg) for msg in FAILURE_CORPUS}
	assert got == FAILURE_CORPUS


def test_playlist_sleeps_between_attempted_videos_but_not_skips(monkeypatch, tmp_path, capsys, recorded_sleeps):
	(tmp_path / "2 - Second.md").write_text("done\n")
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES))

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path), "--delay", "7"]) == 0

	# attempts: #1 and #3; one gap between them, none before the first or after the last
	assert recorded_sleeps == [7.0]
	capsys.readouterr()


def test_playlist_default_delay_is_nonzero(monkeypatch, tmp_path, capsys, recorded_sleeps):
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES[:2]))

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert len(recorded_sleeps) == 1 and recorded_sleeps[0] > 0
	capsys.readouterr()


def test_playlist_stops_after_consecutive_bot_checks(monkeypatch, tmp_path, capsys):
	entries = [{"url": f"https://y/{i}", "title": f"V{i}"} for i in range(1, 7)]
	failing = {f"https://y/{i}": BOT_CHECK for i in (2, 3, 4, 5, 6)}
	workflows = FakePlaylistWorkflows(entries, failing=failing)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 1

	attempted = [c[1] for c in workflows.calls if c[0] == "speakers"]
	assert attempted == ["https://y/1", "https://y/2", "https://y/3", "https://y/4"]
	err = capsys.readouterr().err
	assert "bot check" in err.lower()
	assert "stopped" in err.lower()


def test_playlist_bot_check_streak_resets_on_success(monkeypatch, tmp_path, capsys):
	entries = [{"url": f"https://y/{i}", "title": f"V{i}"} for i in range(1, 6)]
	failing = {f"https://y/{i}": BOT_CHECK for i in (1, 2, 4, 5)}
	workflows = FakePlaylistWorkflows(entries, failing=failing)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 1

	assert len([c for c in workflows.calls if c[0] == "speakers"]) == 5
	capsys.readouterr()


def test_playlist_records_unavailable_videos_and_skips_them_on_rerun(monkeypatch, tmp_path, capsys):
	import json
	workflows = FakePlaylistWorkflows(ENTRIES, failing={"https://y/2": TERMINATED})
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	# only unavailable videos missing: that is not a failure of the run
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0
	err = capsys.readouterr().err
	assert "1 unavailable" in err
	assert "0 failed" in err
	manifest = json.loads((tmp_path / ".reclip-playlist.json").read_text())
	assert manifest["https://y/2"] == {"unavailable": TERMINATED}

	rerun = FakePlaylistWorkflows(ENTRIES)
	monkeypatch.setattr(cli, "_workflows", lambda: rerun)
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0
	assert [c for c in rerun.calls if c[0] == "speakers"] == []
	assert "unavailable" in capsys.readouterr().err


def test_playlist_stop_summary_counts_reached_done_files_only(monkeypatch, tmp_path, capsys):
	entries = [{"url": f"https://y/{i}", "title": f"V{i}"} for i in range(1, 6)]
	(tmp_path / "5 - V5.md").write_text("done\n")
	failing = {f"https://y/{i}": BOT_CHECK for i in (1, 2, 3)}
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(entries, failing=failing))

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 1

	# #4 and #5 were never looked at; #5's existing file isn't verified this run
	assert "0/5 written or already present, 0 unavailable, 3 failed, 2 not attempted" in capsys.readouterr().err


def test_playlist_flushes_each_written_path(monkeypatch, tmp_path):
	"""Redirected stdout is block-buffered; written paths must appear live."""
	import io

	class Recorder(io.StringIO):
		def __init__(self):
			super().__init__()
			self.lines_at_flush = []

		def flush(self):
			self.lines_at_flush.append(self.getvalue().count("\n"))

	out = Recorder()
	monkeypatch.setattr(sys, "stdout", out)
	monkeypatch.setattr(sys, "stderr", io.StringIO())
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES[:2]))

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert 1 in out.lines_at_flush and 2 in out.lines_at_flush


@pytest.fixture(autouse=True)
def trashed(monkeypatch):
	"""Replaced playlist files go to the Trash; record instead of moving."""
	moved = []

	def fake_trash(path):
		moved.append(os.path.basename(path))
		os.remove(path)
	monkeypatch.setattr(cli, "_trash", fake_trash, raising=False)
	return moved


HEADERED = (
	"=== Video Metadata ===\nTitle: Second\nChannel: C\nUpload Date: 20240221\n"
	"Duration: 1:00\nURL: https://y/2\n=== Transcript ===\n\nBri Lafferty: I died.\n"
)


def test_playlist_writes_markdown_with_profile_and_experiencer_filename(monkeypatch, tmp_path, capsys):
	import json
	workflows = FakePlaylistWorkflows(ENTRIES[1:2], profiles={"https://y/2": {
		"experiencers": ["Bri Lafferty"], "greyson": ["out-of-body"], "kind": "interview"}})
	workflows.diarize_url = lambda url: HEADERED
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	name = "1 - Second [Bri Lafferty].md"
	md = (tmp_path / name).read_text()
	meta = transcript_profile.parse_frontmatter(md)
	assert meta["experiencers"] == ["Bri Lafferty"]
	assert meta["greyson"] == ["out-of-body"]
	assert meta["url"] == "https://y/2" and meta["upload_date"] == "2024-02-21"
	assert meta["playlist_position"] == 1
	assert "**Bri Lafferty:** I died." in md
	assert json.loads((tmp_path / ".reclip-playlist.json").read_text()) == {"https://y/2": name}
	capsys.readouterr()


def test_playlist_profile_failure_still_writes_and_is_retried_next_run(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES[:1], profiles={"https://y/1": RuntimeError("llm down")})
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0
	meta = transcript_profile.parse_frontmatter((tmp_path / "1 - First - intro.md").read_text())
	assert meta["profile_error"] == "llm down"
	assert "llm down" in capsys.readouterr().err

	rerun = FakePlaylistWorkflows(ENTRIES[:1], profiles={"https://y/1": {"experiencers": ["Ann"]}})
	monkeypatch.setattr(cli, "_workflows", lambda: rerun)
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert ("profile", "https://y/1") in rerun.calls
	assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".md") == ["1 - First - intro [Ann].md"]
	assert "profile_error" not in transcript_profile.parse_frontmatter(
		(tmp_path / "1 - First - intro [Ann].md").read_text())
	capsys.readouterr()


def test_playlist_upgrades_legacy_txt_transcripts_without_redownloading(monkeypatch, tmp_path, capsys, trashed, recorded_sleeps):
	import json
	(tmp_path / ".reclip-playlist.json").write_text(json.dumps({"https://y/2": "02 - Old title.txt"}))
	(tmp_path / "02 - Old title.txt").write_text(HEADERED)
	(tmp_path / "2 - Third.txt").write_text("legacy without manifest\n")
	workflows = FakePlaylistWorkflows(ENTRIES[1:], profiles={"https://y/2": {"experiencers": ["Bri Lafferty"]}})
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert [c for c in workflows.calls if c[0] == "speakers"] == []
	assert recorded_sleeps == []
	assert sorted(trashed) == ["02 - Old title.txt", "2 - Third.txt"]
	assert "**Bri Lafferty:** I died." in (tmp_path / "1 - Second [Bri Lafferty].md").read_text()
	assert "legacy without manifest" in (tmp_path / "2 - Third.md").read_text()
	assert json.loads((tmp_path / ".reclip-playlist.json").read_text()) == {
		"https://y/2": "1 - Second [Bri Lafferty].md", "https://y/3": "2 - Third.md"}
	capsys.readouterr()


def test_playlist_links_retellings_across_the_folder(monkeypatch, tmp_path, capsys):
	other = transcript_profile.render_markdown(
		{"title": "Elsewhere"}, dict(transcript_profile.parse_profile_response("{}"), experiencers=["Dr. Jeff Olsen"]), "x")
	(tmp_path / "039 - Elsewhere [Jeff Olsen].md").write_text(other)
	workflows = FakePlaylistWorkflows(ENTRIES[:2], profiles={
		"https://y/1": {"experiencers": ["Jeff Olsen"]}, "https://y/2": {"experiencers": ["Ann"]}})
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	read = lambda n: transcript_profile.parse_frontmatter((tmp_path / n).read_text())["retellings"]
	assert read("1 - First - intro [Jeff Olsen].md") == ["039 - Elsewhere [Jeff Olsen].md"]
	assert read("039 - Elsewhere [Jeff Olsen].md") == ["1 - First - intro [Jeff Olsen].md"]
	assert read("2 - Second [Ann].md") == []
	capsys.readouterr()



def test_playlist_applies_experiencer_aliases_to_new_and_existing_files(monkeypatch, tmp_path, capsys):
	import json
	(tmp_path / ".experiencers.json").write_text(json.dumps(
		{"Brianna Lafferty": "Bri Lafferty", "Vinny Tolman": "Vinney Tolman"}))
	old = lambda title, who: transcript_profile.render_markdown(
		{"title": title}, dict(transcript_profile.parse_profile_response("{}"), experiencers=[who]), "x")
	(tmp_path / "039 - Sim [Bri Lafferty].md").write_text(old("Sim", "Bri Lafferty"))
	(tmp_path / "052 - Future [Vinny Tolman].md").write_text(old("Future", "Vinny Tolman"))
	workflows = FakePlaylistWorkflows(ENTRIES[1:2], profiles={"https://y/2": {"experiencers": ["Brianna Lafferty"]}})
	workflows.diarize_url = lambda url: HEADERED
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	meta = lambda n: transcript_profile.parse_frontmatter((tmp_path / n).read_text())
	assert meta("1 - Second [Bri Lafferty].md")["experiencers"] == ["Bri Lafferty"]
	assert meta("1 - Second [Bri Lafferty].md")["retellings"] == ["039 - Sim [Bri Lafferty].md"]
	assert meta("039 - Sim [Bri Lafferty].md")["retellings"] == ["1 - Second [Bri Lafferty].md"]
	assert meta("052 - Future [Vinny Tolman].md")["experiencers"] == ["Vinney Tolman"]
	capsys.readouterr()


class FakeSnapshot:
	def __init__(self, result=None, error=None):
		self.calls = []
		self.result = result or {"gone": 2, "failed": ["Mix - X"], "report": "/r/2026-10-11.md", "playlists": 150}
		self.error = error

	def __call__(self, out_dir, browser, today, **kw):
		self.calls.append((out_dir, browser, today))
		if self.error:
			raise self.error
		return self.result


def _patch_snapshot(monkeypatch, fake, browser=""):
	import playlist_snapshot
	monkeypatch.setattr(playlist_snapshot, "snapshot", fake)
	monkeypatch.setattr(cli, "_youtube_account_browser", lambda: browser)
	monkeypatch.setattr(cli, "_today", lambda: "2026-10-11")


def test_playlists_snapshot_uses_configured_browser_and_documents_dir(monkeypatch, capsys):
	fake = FakeSnapshot()
	_patch_snapshot(monkeypatch, fake, browser="firefox:/nightly")

	assert cli.main(["playlists", "snapshot"]) == 0

	out_dir, browser, today = fake.calls[0]
	assert out_dir == os.path.expanduser("~/Documents/YouTube Playlists")
	assert (browser, today) == ("firefox:/nightly", "2026-10-11")
	err = capsys.readouterr().err
	assert "2 videos went missing" in err and "/r/2026-10-11.md" in err and "Mix - X" in err


def test_playlists_snapshot_flags_override_config_and_accept_spaces(monkeypatch, tmp_path, capsys):
	fake = FakeSnapshot()
	_patch_snapshot(monkeypatch, fake, browser="firefox:/nightly")
	out = tmp_path / "my lists"

	assert cli.main(["playlists", "snapshot", "-o", str(out), "--browser", "chrome"]) == 0

	assert fake.calls[0][:2] == (str(out), "chrome")
	capsys.readouterr()


def test_playlists_snapshot_without_browser_explains_setting(monkeypatch, capsys):
	fake = FakeSnapshot()
	_patch_snapshot(monkeypatch, fake, browser="")

	assert cli.main(["playlists", "snapshot"]) == 1

	assert fake.calls == []
	assert "RECLIP_YOUTUBE_ACCOUNT_BROWSER" in capsys.readouterr().err


def test_playlists_snapshot_listing_failure_exits_1(monkeypatch, capsys):
	_patch_snapshot(monkeypatch, FakeSnapshot(error=RuntimeError("could not find firefox cookies database")), "firefox")

	assert cli.main(["playlists", "snapshot"]) == 1
	assert "cookies database" in capsys.readouterr().err


def test_playlists_schedule_installs_weekly_job(monkeypatch, capsys):
	import service
	calls = []
	monkeypatch.setattr(service, "install_weekly_snapshot", lambda **kw: calls.append(kw) or "/LA/x.plist")

	assert cli.main(["playlists", "schedule"]) == 0

	assert calls and calls[0]["project_dir"] == str(ROOT)
	assert "/LA/x.plist" in capsys.readouterr().err
