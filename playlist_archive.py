"""Weekly YouTube playlist snapshots and the "Gone Missing" report: pure core.

YouTube keeps a deleted or privated video's ID in a playlist but replaces its
title with a placeholder, so the title is lost unless it was recorded earlier.
Snapshots are keyed on video ID; diffing consecutive snapshots finds videos
that went missing, with their last-known titles for a replacement search.
No I/O here: callers fetch, read and write.
"""

from urllib.parse import quote_plus

from filenames import safe_filename

PLACEHOLDER_STATUS = {
	"[Deleted video]": "deleted",
	"[Private video]": "private",
	"[Unavailable video]": "unavailable",
}
DROPPED = "dropped"


def placeholder_status(title):
	"""'deleted'/'private'/'unavailable' for YouTube's stand-in titles, None for a real title."""
	if not title:
		return "unavailable"
	return PLACEHOLDER_STATUS.get(title.strip())


def update_known(known, snapshot):
	"""Ledger of video ID -> last real title/channel seen; returns a new dict."""
	out = {vid: dict(rec) for vid, rec in known.items()}
	date = snapshot["date"]
	for playlist in snapshot["playlists"].values():
		for e in playlist["entries"]:
			if placeholder_status(e.get("title")):
				continue
			rec = out.get(e["id"], {"first_seen": date})
			out[e["id"]] = {
				"title": e["title"],
				"channel": e.get("channel") or "",
				"first_seen": rec.get("first_seen", date),
				"last_seen": date,
			}
	return out


def carry_forward(prev, fetched):
	"""Keep last snapshot's entries for playlists whose fetch failed this time,
	so a transient error never reads as every video being dropped."""
	merged = {"date": fetched["date"], "playlists": dict(fetched["playlists"]),
	          "failed": list(fetched.get("failed", []))}
	if prev:
		for pid in merged["failed"]:
			if pid in prev["playlists"] and pid not in merged["playlists"]:
				merged["playlists"][pid] = prev["playlists"][pid]
	return merged


def find_gone(prev, curr):
	"""Videos that had a real title in `prev` and are now a placeholder or
	absent from the same playlist. Playlists that failed to refresh or no
	longer exist are skipped. Ordered by playlist (current order), then by
	position in the previous snapshot."""
	if not prev:
		return []
	failed = set(curr.get("failed", []))
	gone = []
	for pid, playlist in curr["playlists"].items():
		before = prev["playlists"].get(pid)
		if before is None or pid in failed:
			continue
		now = {e["id"]: e for e in playlist["entries"]}
		for e in before["entries"]:
			if placeholder_status(e.get("title")):
				continue
			if e["id"] in now:
				status = placeholder_status(now[e["id"]].get("title"))
				if not status:
					continue
			else:
				status = DROPPED
			gone.append({
				"playlist_id": pid, "playlist": playlist["title"], "id": e["id"],
				"title": e["title"], "channel": e.get("channel") or "", "status": status,
			})
	return gone


def vanished_playlists(prev, curr):
	"""IDs of playlists in `prev` that are absent now (deleted, or a saved
	playlist whose owner removed it), excluding ones that merely failed."""
	if not prev:
		return []
	failed = set(curr.get("failed", []))
	return [pid for pid in prev["playlists"] if pid not in curr["playlists"] and pid not in failed]


def render_titles(entries, known):
	"""One title per line; placeholders note the last-known title when recorded."""
	lines = []
	for e in entries:
		title = e.get("title") or "[Unavailable video]"
		rec = known.get(e["id"]) if placeholder_status(e.get("title")) else None
		if rec:
			was = rec["title"] + (f" · {rec['channel']}" if rec.get("channel") else "")
			title = f"{title} (was: {was})"
		lines.append(title)
	return "".join(line + "\n" for line in lines)


def playlist_filenames(snapshot):
	"""Playlist ID -> '<name>.txt', unique case-insensitively (APFS treats
	'Watch later' and 'Watch Later' as one file); later duplicates get the ID."""
	names, used = {}, set()
	for pid, playlist in snapshot["playlists"].items():
		base = safe_filename(playlist["title"])
		if base.lower() in used:
			base = f"{base} ({pid})"
		used.add(base.lower())
		names[pid] = base + ".txt"
	return names


def _search_link(title):
	return f"[search](https://www.youtube.com/results?search_query={quote_plus(title)})"


def count_noun(n, noun):
	"""'1 video' / '2 videos'."""
	return f"{n} {noun}" + ("" if n == 1 else "s")


def _grouped(items):
	out = {}
	for item in items:
		out.setdefault(item["playlist"], []).append(item)
	return out


def render_report(date, prev_date, gone, failed, vanished=()):
	"""Markdown report: deleted/private videos, ones dropped from a playlist,
	whole playlists that disappeared (name, kept file), and fetch failures."""
	lines = [f"# Gone Missing: {date}", ""]
	if prev_date is None:
		lines.append("Baseline snapshot recorded. Next week's report lists videos that go missing after today.")
	elif not gone and not vanished:
		lines.append(f"Compared with the {prev_date} snapshot: Nothing went missing.")
	else:
		count = len({g["playlist_id"] for g in gone})
		summary = f"{count_noun(len(gone), 'video')} from {count_noun(count, 'playlist')}" if gone else "no videos"
		if vanished:
			summary += f", and {count_noun(len(vanished), 'playlist')} disappeared"
		lines.append(f"Compared with the {prev_date} snapshot: {summary}.")
	unavailable = [g for g in gone if g["status"] != DROPPED]
	dropped = [g for g in gone if g["status"] == DROPPED]
	if unavailable:
		lines += ["", "## Deleted, private or unavailable"]
		for playlist, items in _grouped(unavailable).items():
			lines += ["", f"### {playlist}"]
			for g in items:
				parts = [f"**{g['title']}**"] + ([g["channel"]] if g["channel"] else []) + [g["status"], _search_link(g["title"])]
				lines.append("- " + " · ".join(parts))
	if dropped:
		lines += ["", "## Dropped from a playlist (by you, or by YouTube)"]
		for playlist, items in _grouped(dropped).items():
			lines += ["", f"### {playlist}"]
			for g in items:
				parts = [f"**{g['title']}**"] + ([g["channel"]] if g["channel"] else []) + [_search_link(g["title"])]
				lines.append("- " + " · ".join(parts))
	if vanished:
		lines += ["", "## Playlists no longer in your Library", ""]
		lines += [f"- {name} (kept: {filename})" for name, filename in vanished]
	if failed:
		lines += ["", "## Not refreshed this week", ""]
		lines += [f"- {name}" for name in failed]
	return "\n".join(lines) + "\n"
