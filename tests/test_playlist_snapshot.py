"""I/O orchestration for weekly playlist snapshots, with yt-dlp faked."""
import json

import pytest

import playlist_snapshot as ps


FEED = "https://www.youtube.com/feed/playlists"


class FakeYtDlp:
	def __init__(self, library, failing=()):
		"""library: {playlist_id: (title, [(id, title, channel), ...])}"""
		self.library = library
		self.failing = set(failing)
		self.calls = []

	def __call__(self, cmd, **kwargs):
		self.calls.append(cmd)
		url = cmd[-1]

		class R:
			returncode = 0
			stdout = ""
			stderr = ""
		if url == FEED:
			R.stdout = json.dumps({"entries": [
				{"id": pid, "title": t, "url": f"https://www.youtube.com/playlist?list={pid}"}
				for pid, (t, _) in self.library.items()]})
			return R
		pid = url.split("list=")[1]
		if pid in self.failing:
			R.returncode = 1
			R.stderr = "ERROR: [youtube:tab] x: YouTube said: This playlist type is unviewable."
			return R
		R.stdout = json.dumps({"id": pid, "entries": [
			{"id": v, "title": t, "channel": c} for v, t, c in self.library[pid][1]]})
		return R


def run(tmp_path, ytdlp, date, trashed=None):
	trashed = trashed if trashed is not None else []
	return ps.snapshot(
		str(tmp_path), browser="firefox:/p", today=date, run=ytdlp,
		sleep=lambda s: None, trash=trashed.append, log=lambda msg: None,
	)


def test_first_run_writes_titles_index_snapshot_and_baseline_report(tmp_path):
	yt = FakeYtDlp({"WL": ("Watch later", [("a", "Alpha", "A"), ("b", "Bravo", "B")])})

	result = run(tmp_path, yt, "2026-10-11")

	assert (tmp_path / "Watch later.txt").read_text() == "Alpha\nBravo\n"
	assert (tmp_path / "_index.tsv").read_text() == (
		"file\tvideos\turl\nWatch later.txt\t2\thttps://www.youtube.com/playlist?list=WL\n")
	assert "Baseline" in (tmp_path / "Gone Missing" / "2026-10-11.md").read_text()
	assert (tmp_path / ".archive" / "snapshots" / "2026-10-11.json").is_file()
	assert json.loads((tmp_path / ".archive" / "known.json").read_text())["a"]["title"] == "Alpha"
	assert result["gone"] == 0
	assert all("--cookies-from-browser" in c and "firefox:/p" in c for c in yt.calls)


def test_week_two_reports_deleted_video_and_trashes_renamed_playlist_file(tmp_path):
	run(tmp_path, FakeYtDlp({"P1": ("Old name", [("a", "Alpha", "A"), ("b", "Bravo", "B")])}), "2026-10-11")
	trashed = []

	result = run(tmp_path, FakeYtDlp({"P1": ("New name", [("a", "Alpha", "A"), ("b", "[Deleted video]", None)])}),
		"2026-10-18", trashed)

	report = (tmp_path / "Gone Missing" / "2026-10-18.md").read_text()
	assert "**Bravo** · B · deleted" in report
	assert (tmp_path / "New name.txt").read_text() == "Alpha\n[Deleted video] (was: Bravo · B)\n"
	assert trashed == [str(tmp_path / "Old name.txt")]
	assert result["gone"] == 1


def test_failed_playlist_is_carried_forward_not_reported(tmp_path):
	library = {"P1": ("Keep", [("a", "Alpha", "A")]), "P2": ("Flaky", [("b", "Bravo", "B")])}
	run(tmp_path, FakeYtDlp(library), "2026-10-11")

	result = run(tmp_path, FakeYtDlp(library, failing={"P2"}), "2026-10-18")

	report = (tmp_path / "Gone Missing" / "2026-10-18.md").read_text()
	assert "Nothing went missing" in report
	assert "## Not refreshed this week" in report and "- Flaky" in report
	assert (tmp_path / "Flaky.txt").read_text() == "Bravo\n"
	snap = json.loads((tmp_path / ".archive" / "snapshots" / "2026-10-18.json").read_text())
	assert snap["playlists"]["P2"]["entries"][0]["title"] == "Bravo"
	assert result["failed"] == ["Flaky"]


def test_same_day_rerun_compares_with_the_previous_day_not_itself(tmp_path):
	run(tmp_path, FakeYtDlp({"P1": ("L", [("a", "Alpha", "A")])}), "2026-10-11")
	deleted = FakeYtDlp({"P1": ("L", [("a", "[Deleted video]", None)])})
	run(tmp_path, deleted, "2026-10-18")

	result = run(tmp_path, deleted, "2026-10-18")

	assert result["gone"] == 1


def test_library_listing_failure_raises_and_writes_nothing(tmp_path):
	def broken(cmd, **kwargs):
		class R:
			returncode = 1
			stdout = ""
			stderr = "ERROR: could not find firefox cookies database"
		return R

	with pytest.raises(RuntimeError, match="cookies database"):
		run(tmp_path, broken, "2026-10-11")
	assert list(tmp_path.iterdir()) == []


def test_vanished_playlist_keeps_its_file_and_is_reported(tmp_path):
	run(tmp_path, FakeYtDlp({"P1": ("Mine", [("a", "Alpha", "A")]),
		"P9": ("Saved from someone", [("z", "Zulu", "Z")])}), "2026-10-11")
	trashed = []

	run(tmp_path, FakeYtDlp({"P1": ("Mine", [("a", "Alpha", "A")])}), "2026-10-18", trashed)

	assert trashed == []
	assert (tmp_path / "Saved from someone.txt").read_text() == "Zulu\n"
	report = (tmp_path / "Gone Missing" / "2026-10-18.md").read_text()
	assert "## Playlists no longer in your Library" in report
	assert "- Saved from someone (kept: Saved from someone.txt)" in report
	assert "Nothing went missing" not in report
