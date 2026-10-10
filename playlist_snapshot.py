"""Weekly YouTube playlist snapshot: yt-dlp fetch and file I/O around the
pure diff in playlist_archive. Reads the signed-in Library through browser
cookies, writes one titles file per playlist, an index, the dated snapshot
and ID ledger under .archive/, and a dated Gone Missing report."""

import json
import os
import shutil
import subprocess
import time

import playlist_archive as pa

FEED_URL = "https://www.youtube.com/feed/playlists"
ARCHIVE_DIR = ".archive"
REPORT_DIR = "Gone Missing"
INDEX_FILE = "_index.tsv"
DEFAULT_DELAY_SECONDS = 3
FETCH_TIMEOUT_SECONDS = 600


def _last_line(text):
	lines = (text or "").strip().splitlines()
	return lines[-1] if lines else "yt-dlp failed"


def _yt_json(run, browser, url):
	cmd = ["yt-dlp", "--no-warnings", "--flat-playlist", "-J",
	       "--cookies-from-browser", browser, url]
	result = run(cmd, capture_output=True, text=True, timeout=FETCH_TIMEOUT_SECONDS)
	if result.returncode != 0:
		raise RuntimeError(_last_line(result.stderr))
	return json.loads(result.stdout)


def fetch_library(browser, today, run, sleep, delay, log):
	"""Snapshot dict of every Library playlist; per-playlist failures are
	listed in 'failed' instead of aborting. The Library listing itself
	failing raises, because nothing could be compared."""
	feed = _yt_json(run, browser, FEED_URL)
	playlists, failed, names = {}, [], {}
	listing = [e for e in feed.get("entries") or [] if e.get("id")]
	for i, item in enumerate(listing, 1):
		pid, title = item["id"], item.get("title") or item["id"]
		names[pid] = title
		url = item.get("url") or f"https://www.youtube.com/playlist?list={pid}"
		if i > 1:
			sleep(delay)
		try:
			data = _yt_json(run, browser, url)
		except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
			failed.append(pid)
			log(f"[{i}/{len(listing)}] {title}: FAILED: {e}")
			continue
		entries = [
			{"id": e["id"], "title": e.get("title"), "channel": e.get("channel") or e.get("uploader") or ""}
			for e in data.get("entries") or [] if e and e.get("id")
		]
		playlists[pid] = {"title": title, "url": url, "entries": entries}
		log(f"[{i}/{len(listing)}] {title}: {pa.count_noun(len(entries), 'video')}")
	return {"date": today, "playlists": playlists, "failed": failed}, names


def _write_atomic(path, text):
	os.makedirs(os.path.dirname(path), exist_ok=True)
	partial = path + ".partial"
	with open(partial, "w", encoding="utf-8") as fh:
		fh.write(text)
	os.replace(partial, path)


def _read_json(path, default):
	try:
		with open(path, encoding="utf-8") as fh:
			return json.load(fh)
	except (OSError, ValueError):
		return default


def _previous_snapshot(snap_dir, today):
	"""Latest snapshot dated before today (a same-day rerun replaces today's)."""
	try:
		dates = sorted(f[:-5] for f in os.listdir(snap_dir) if f.endswith(".json") and f[:-5] < today)
	except OSError:
		return None
	return _read_json(os.path.join(snap_dir, dates[-1] + ".json"), None) if dates else None


def _index_files(path):
	"""Previous index as {filename: playlist_id}."""
	out = {}
	try:
		with open(path, encoding="utf-8") as fh:
			rows = fh.read().splitlines()[1:]
	except OSError:
		return out
	for row in rows:
		cols = row.split("\t")
		if len(cols) == 3:
			out[cols[0]] = cols[2].rsplit("list=", 1)[-1]
	return out


def trash_path(path):
	"""Move a file to ~/.Trash under a unique name (recoverable, never rm)."""
	trash = os.path.expanduser("~/.Trash")
	base = os.path.basename(path)
	dest = os.path.join(trash, base)
	if os.path.exists(dest):
		dest = os.path.join(trash, f"{base}.{int(time.time())}")
	shutil.move(path, dest)


def snapshot(out_dir, browser, today, run=subprocess.run, sleep=time.sleep,
             trash=trash_path, log=print, delay=DEFAULT_DELAY_SECONDS):
	"""Fetch the Library, diff against the last snapshot, and write the
	titles files, index, report, snapshot and ledger. Returns a summary."""
	fetched, names = fetch_library(browser, today, run, sleep, delay, log)
	archive = os.path.join(out_dir, ARCHIVE_DIR)
	snap_dir = os.path.join(archive, "snapshots")
	prev = _previous_snapshot(snap_dir, today)
	curr = pa.carry_forward(prev, fetched)
	gone = pa.find_gone(prev, curr)
	known = pa.update_known(_read_json(os.path.join(archive, "known.json"), {}), curr)

	filenames = pa.playlist_filenames(curr)
	index_path = os.path.join(out_dir, INDEX_FILE)
	previous_files = _index_files(index_path)
	vanished_ids = pa.vanished_playlists(prev, curr)
	vanished_files = {pid: name for name, pid in previous_files.items() if pid in vanished_ids}
	# only a renamed playlist's old file is stale; a vanished playlist keeps its titles
	stale = {name for name, pid in previous_files.items()
	         if pid in filenames and filenames[pid] != name}
	index = ["file\tvideos\turl"]
	for pid in vanished_ids:
		if pid in vanished_files:
			index.append(f"{vanished_files[pid]}\t{len(prev['playlists'][pid]['entries'])}\t{prev['playlists'][pid]['url']}")
	for pid, playlist in curr["playlists"].items():
		_write_atomic(os.path.join(out_dir, filenames[pid]), pa.render_titles(playlist["entries"], known))
		index.append(f"{filenames[pid]}\t{len(playlist['entries'])}\t{playlist['url']}")
	_write_atomic(index_path, "\n".join(index) + "\n")
	for name in sorted(stale):
		path = os.path.join(out_dir, name)
		if os.path.isfile(path):
			trash(path)

	failed_names = [names.get(pid, pid) for pid in curr["failed"]]
	report_path = os.path.join(out_dir, REPORT_DIR, f"{today}.md")
	vanished = [(prev["playlists"][pid]["title"], vanished_files.get(pid, "?")) for pid in vanished_ids]
	_write_atomic(report_path, pa.render_report(
		today, prev and prev["date"], gone, failed_names, vanished))
	_write_atomic(os.path.join(snap_dir, f"{today}.json"), json.dumps(curr, ensure_ascii=False))
	_write_atomic(os.path.join(archive, "known.json"), json.dumps(known, ensure_ascii=False))
	return {"gone": len(gone), "failed": failed_names, "report": report_path,
	        "playlists": len(curr["playlists"])}
