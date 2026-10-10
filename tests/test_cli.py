"""Public CLI contract tests.

These tests execute cli.py as a user would, while later workflow tests inject
the network/media adapters so they remain hermetic.
"""
import subprocess
import sys
import os
import inspect
from pathlib import Path

import cli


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
		"--voice", "calm", "--format", "mp3",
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
		("speak", "https://example.com/a", "diarized", "calm", "mp3"),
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
	def __init__(self, entries, failing=()):
		super().__init__()
		self.entries = entries
		self.failing = set(failing)

	def playlist_entries(self, url):
		self.calls.append(("playlist", url))
		return self.entries

	def diarize_url(self, url):
		self.calls.append(("speakers", url))
		if url in self.failing:
			raise RuntimeError(f"boom for {url}")
		return f"diarized {url}"

	def transcribe_url(self, url):
		self.calls.append(("transcribe", url))
		return f"plain {url}"


PLAYLIST = "https://youtube.com/playlist?list=PLx"
ENTRIES = [
	{"url": "https://y/1", "title": "First: intro"},
	{"url": "https://y/2", "title": "Second"},
	{"url": "https://y/3", "title": "Third"},
]


def test_playlist_writes_one_diarized_file_per_video_sequentially(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 0

	assert workflows.calls == [("playlist", PLAYLIST)] + [("speakers", e["url"]) for e in ENTRIES]
	assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".txt") == [
		"1 - First - intro.txt", "2 - Second.txt", "3 - Third.txt",
	]
	assert (tmp_path / "2 - Second.txt").read_text() == "diarized https://y/2\n"
	captured = capsys.readouterr()
	assert captured.out.splitlines() == [str(tmp_path / n) for n in (
		"1 - First - intro.txt", "2 - Second.txt", "3 - Third.txt")]
	assert "[3/3]" in captured.err


def test_playlist_resumes_by_skipping_existing_files(monkeypatch, tmp_path, capsys):
	(tmp_path / "2 - Second.txt").write_text("already done\n")
	workflows = FakePlaylistWorkflows(ENTRIES)
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 0

	assert ("speakers", "https://y/2") not in workflows.calls
	assert (tmp_path / "2 - Second.txt").read_text() == "already done\n"
	assert "skip" in capsys.readouterr().err.lower()


def test_playlist_continues_past_failures_and_reports_them(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES, failing={"https://y/2"})
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path)]) == 1

	assert sorted(p.name for p in tmp_path.iterdir() if p.suffix == ".txt") == ["1 - First - intro.txt", "3 - Third.txt"]
	err = capsys.readouterr().err
	assert "boom for https://y/2" in err
	assert "1 failed" in err


def test_playlist_no_speakers_uses_plain_transcripts(monkeypatch, tmp_path, capsys):
	workflows = FakePlaylistWorkflows(ENTRIES[:1])
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(tmp_path), "--no-speakers"]) == 0

	assert ("transcribe", "https://y/1") in workflows.calls
	assert (tmp_path / "1 - First - intro.txt").read_text() == "plain https://y/1\n"
	capsys.readouterr()


def test_playlist_creates_missing_out_dir_with_spaces(monkeypatch, tmp_path, capsys):
	out = tmp_path / "my transcripts" / "nested"
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES[:1]))

	assert cli.main(["playlist", PLAYLIST, "--out-dir", str(out)]) == 0

	assert (out / "1 - First - intro.txt").is_file()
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
	assert files == sorted(first_files + ["1 - Brand new.txt"])
	capsys.readouterr()


def test_playlist_redoes_a_manifest_entry_whose_file_was_deleted(monkeypatch, tmp_path, capsys):
	monkeypatch.setattr(cli, "_workflows", lambda: FakePlaylistWorkflows(ENTRIES[:1]))
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0
	(tmp_path / "1 - First - intro.txt").unlink()

	workflows = FakePlaylistWorkflows(ENTRIES[:1])
	monkeypatch.setattr(cli, "_workflows", lambda: workflows)
	assert cli.main(["playlist", PLAYLIST, "-o", str(tmp_path)]) == 0

	assert ("speakers", "https://y/1") in workflows.calls
	assert (tmp_path / "1 - First - intro.txt").is_file()
	capsys.readouterr()


def test_playlist_corrupt_manifest_warns_and_falls_back_to_filenames(monkeypatch, tmp_path, capsys):
	(tmp_path / ".reclip-playlist.json").write_text("{not json")
	(tmp_path / "1 - First - intro.txt").write_text("done\n")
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
	assert manifest == {"https://y/1": "1 - First - intro.txt"}
	assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".partial")] == []
	capsys.readouterr()
