"""Pure core of the weekly YouTube playlist snapshot and Gone Missing report."""
import playlist_archive as pa


def entry(vid, title, channel="Chan"):
	return {"id": vid, "title": title, "channel": channel}


def snap(date, playlists, failed=()):
	"""playlists: {playlist_id: (title, [entries])}"""
	return {
		"date": date,
		"playlists": {
			pid: {"title": t, "url": f"https://www.youtube.com/playlist?list={pid}", "entries": es}
			for pid, (t, es) in playlists.items()
		},
		"failed": list(failed),
	}


PLACEHOLDER_CORPUS = {
	"[Deleted video]": "deleted",
	"[Private video]": "private",
	"[Unavailable video]": "unavailable",
	None: "unavailable",
	"": "unavailable",
	# real titles, including ones that merely look bracketed
	"[Official Video] Song": None,
	"Deleted video": None,
	"My [Private video] collection": None,
	"I FAILED My Life Review!": None,
}


def test_placeholder_classifier_over_corpus():
	got = {t: pa.placeholder_status(t) for t in PLACEHOLDER_CORPUS}
	assert got == PLACEHOLDER_CORPUS


def test_known_titles_record_real_titles_only_and_keep_first_seen():
	known = {"a": {"title": "Old A", "channel": "X", "first_seen": "2026-10-01", "last_seen": "2026-10-01"}}
	s = snap("2026-10-11", {"P1": ("One", [entry("a", "New A"), entry("b", "[Deleted video]"), entry("c", "C")])})

	out = pa.update_known(known, s)

	assert out["a"] == {"title": "New A", "channel": "Chan", "first_seen": "2026-10-01", "last_seen": "2026-10-11"}
	assert "b" not in out
	assert out["c"]["first_seen"] == "2026-10-11"
	assert known["a"]["title"] == "Old A", "input must not be mutated"


def test_gone_missing_finds_newly_placeholdered_and_dropped_videos():
	prev = snap("2026-10-04", {
		"P1": ("Comedians", [entry("a", "Alpha"), entry("b", "Bravo"), entry("c", "Charlie"), entry("z", "[Deleted video]")]),
		"P2": ("Music", [entry("m", "Mike")]),
	})
	curr = snap("2026-10-11", {
		"P1": ("Comedians", [entry("a", "Alpha"), entry("b", "[Private video]"), entry("z", "[Deleted video]"), entry("n", "New")]),
		"P2": ("Music", [entry("m", "[Deleted video]")]),
	})

	gone = pa.find_gone(prev, curr)

	assert gone == [
		{"playlist_id": "P1", "playlist": "Comedians", "id": "b", "title": "Bravo", "channel": "Chan", "status": "private"},
		{"playlist_id": "P1", "playlist": "Comedians", "id": "c", "title": "Charlie", "channel": "Chan", "status": "dropped"},
		{"playlist_id": "P2", "playlist": "Music", "id": "m", "title": "Mike", "channel": "Chan", "status": "deleted"},
	]


def test_gone_missing_ignores_failed_and_vanished_playlists():
	prev = snap("2026-10-04", {"P1": ("A", [entry("a", "Alpha")]), "P2": ("B", [entry("b", "Bravo")])})
	curr = snap("2026-10-11", {"P1": ("A", [entry("a", "Alpha")])}, failed=["P2"])

	assert pa.find_gone(prev, curr) == []


def test_gone_missing_without_previous_snapshot_is_empty():
	curr = snap("2026-10-11", {"P1": ("A", [entry("a", "[Deleted video]")])})
	assert pa.find_gone(None, curr) == []


def test_carry_forward_keeps_last_entries_for_failed_playlists():
	prev = snap("2026-10-04", {"P1": ("A", [entry("a", "Alpha")]), "P2": ("B", [entry("b", "Bravo")])})
	fetched = snap("2026-10-11", {"P1": ("A", [entry("a", "Alpha")])}, failed=["P2", "P3"])

	merged = pa.carry_forward(prev, fetched)

	assert merged["playlists"]["P2"] == prev["playlists"]["P2"]
	assert "P3" not in merged["playlists"]
	assert merged["failed"] == ["P2", "P3"]


def test_titles_file_annotates_placeholders_with_last_known_title():
	known = {"b": {"title": "Bravo", "channel": "BChan"}}
	text = pa.render_titles([entry("a", "Alpha"), entry("b", "[Deleted video]"), entry("c", "[Private video]")], known)

	assert text == "Alpha\n[Deleted video] (was: Bravo · BChan)\n[Private video]\n"


def test_playlist_filenames_dedupe_case_insensitively_in_feed_order():
	s = snap("2026-10-11", {
		"WL": ("Watch later", []),
		"PLx": ("Watch Later", []),
		"PLy": ("Rock: the classics", []),
	})

	assert pa.playlist_filenames(s) == {
		"WL": "Watch later.txt",
		"PLx": "Watch Later (PLx).txt",
		"PLy": "Rock - the classics.txt",
	}


def test_report_groups_by_status_and_playlist_with_search_links():
	gone = [
		{"playlist_id": "P1", "playlist": "Comedians", "id": "b", "title": "Bravo & Co", "channel": "Chan", "status": "private"},
		{"playlist_id": "P1", "playlist": "Comedians", "id": "c", "title": "Charlie", "channel": "", "status": "dropped"},
		{"playlist_id": "P2", "playlist": "Music", "id": "m", "title": "Mike", "channel": "MC", "status": "deleted"},
	]

	text = pa.render_report("2026-10-11", "2026-10-04", gone, failed=["Mix - Foo"])

	assert text.startswith("# Gone Missing: 2026-10-11\n")
	assert "Compared with the 2026-10-04 snapshot: 3 videos from 2 playlists." in text
	gone_section, dropped_section = text.split("## Dropped from a playlist")
	assert "### Comedians\n- **Bravo & Co** · Chan · private · [search](https://www.youtube.com/results?search_query=Bravo+%26+Co)" in gone_section
	assert "### Music\n- **Mike** · MC · deleted · [search](https://www.youtube.com/results?search_query=Mike)" in gone_section
	assert "- **Charlie** · [search](https://www.youtube.com/results?search_query=Charlie)" in dropped_section
	assert "Not refreshed this week" in text and "Mix - Foo" in text


def test_report_for_quiet_week_and_baseline():
	assert "Nothing went missing" in pa.render_report("2026-10-11", "2026-10-04", [], failed=[])
	assert "Baseline" in pa.render_report("2026-10-11", None, [], failed=[])


def test_vanished_playlists_are_listed_in_prev_order_excluding_failed():
	prev = snap("2026-10-04", {"P1": ("A", []), "P2": ("B", []), "P3": ("C", [])})
	curr = snap("2026-10-11", {"P1": ("A", [])}, failed=["P3"])

	assert pa.vanished_playlists(prev, curr) == ["P2"]
	assert pa.vanished_playlists(None, curr) == []


def test_report_summary_uses_singular_counts():
	gone = [{"playlist_id": "P1", "playlist": "A", "id": "a", "title": "T", "channel": "", "status": "deleted"}]
	text = pa.render_report("2026-10-18", "2026-10-11", gone, failed=[], vanished=[("B", "B.txt")])
	assert "1 video from 1 playlist, and 1 playlist disappeared." in text
