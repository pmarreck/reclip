#!/usr/bin/env python3
"""ReClip command-line interface for the web application's media workflows."""

import argparse
import json
import os
import platform
import sys
import time


def _workflows():
	"""Load web workflow adapters only for commands that need configured services."""
	import app
	return app


def _format_duration(seconds):
	if not seconds:
		return "Unknown"
	seconds = int(seconds)
	hours, remainder = divmod(seconds, 3600)
	minutes, secs = divmod(remainder, 60)
	if hours:
		return f"{hours}:{minutes:02d}:{secs:02d}"
	return f"{minutes}:{secs:02d}"


def _parse_params(raw_params):
	"""Turn repeatable NAME=VALUE flags into the action registry's parameter map."""
	params = {}
	for raw in raw_params:
		name, separator, value = raw.partition("=")
		if not separator or not name:
			raise ValueError("--param must be NAME=VALUE")
		if name in params:
			raise ValueError(f"--param was provided more than once: {name}")
		params[name] = value
	return params


# Room for "NNN - " and ".txt" under the common 255-byte filename limit.
from filenames import MAX_TITLE_BYTES, safe_filename  # noqa: F401  (re-exported)
import transcript_profile


def playlist_filename(index, total, title):
	"""Number files by playlist position, zero-padded so they sort in order."""
	return f"{index:0{len(str(total))}d} - {safe_filename(title)}.txt"


def _write_text_atomic(path, text):
	"""Write via a sibling temp file + rename so an interrupted run never
	leaves a partial file that a resumed run would mistake for done."""
	tmp = f"{path}.partial"
	with open(tmp, "w", encoding="utf-8") as fh:
		fh.write(text if text.endswith("\n") else text + "\n")
	os.replace(tmp, path)


PLAYLIST_MANIFEST = ".reclip-playlist.json"
# {"Variant Spelling": "Canonical Name"} kept by hand in the playlist folder.
CORPUS_ALIASES = ".experiencers.json"
# Pause between attempted videos; ~68 back-to-back downloads tripped YouTube's
# "confirm you're not a bot" check on 2026-10-10.
PLAYLIST_DEFAULT_DELAY_SECONDS = 30
# Consecutive bot checks before the run stops instead of hammering a flagged IP.
PLAYLIST_BOT_CHECK_LIMIT = 3
_sleep = time.sleep

_BOT_CHECK_PATTERNS = ("confirm you're not a bot", "confirm you\u2019re not a bot")
# Permanent removals only; "try again later" and age gates stay retryable.
_UNAVAILABLE_PATTERNS = (
	"account associated with this video has been terminated",
	"has been removed by the uploader",
	"no longer available due to a copyright claim",
	"private video",
)


def classify_playlist_failure(message):
	"""Triage a per-video error for the playlist loop: 'bot_check' (YouTube
	rate-limit gate, feeds the circuit breaker), 'unavailable' (permanently
	gone, remembered in the manifest), or 'retry' (anything else)."""
	text = (message or "").lower()
	if any(p in text for p in _BOT_CHECK_PATTERNS):
		return "bot_check"
	if any(p in text for p in _UNAVAILABLE_PATTERNS):
		return "unavailable"
	return "retry"


def _load_manifest(path, what="playlist manifest"):
	"""Video URL -> output filename from earlier runs; empty (with a warning)
	if missing or unreadable, so resume falls back to filename matching."""
	if not os.path.exists(path):
		return {}
	try:
		with open(path, encoding="utf-8") as fh:
			data = json.load(fh)
		if not isinstance(data, dict):
			raise ValueError("not an object")
		return data
	except (OSError, ValueError) as e:
		print(f"Warning: ignoring unreadable {what} {path}: {e}", file=sys.stderr)
		return {}


def _done_path(out_dir, manifest, url, *default_names):
	"""Where this video's finished transcript already lives, or None. Keyed on
	URL first so playlist reorders/inserts/retitles don't cause redo or dupes;
	then the default names, current format first and legacy .txt after."""
	recorded = manifest.get(url)
	if isinstance(recorded, str) and recorded and os.path.exists(os.path.join(out_dir, recorded)):
		return os.path.join(out_dir, recorded)
	for name in default_names:
		path = os.path.join(out_dir, name)
		if os.path.exists(path):
			return path
	return None


def _trash(path):
	import playlist_snapshot
	playlist_snapshot.trash_path(path)


def _needs_profile(path):
	"""Legacy .txt transcripts and Markdown whose LLM profile failed get
	(re)profiled; finished Markdown is left alone."""
	if not path.endswith(".md"):
		return True
	with open(path, encoding="utf-8") as fh:
		return "profile_error" in transcript_profile.parse_frontmatter(fh.read())


def _corpus_document(workflows, url, text, index, total, title, log, aliases=None):
	"""(filename, Markdown) for one transcript: frontmatter from the LLM
	profile, or header-only frontmatter plus profile_error when it fails."""
	header, body = transcript_profile.split_transcript(text)
	header.setdefault("title", title or url)
	header.setdefault("url", url)
	error = None
	try:
		profile = workflows.profile_url(url, text)
	except Exception as e:
		profile, error = transcript_profile.parse_profile_response("{}"), str(e)
		log(f"profile failed (kept transcript; rerun to retry): {error}")
	profile = dict(profile, experiencers=transcript_profile.canonical_names(
		profile["experiencers"], aliases or {}))
	md = transcript_profile.render_markdown(header, profile, body, position=index)
	if error:
		md = transcript_profile.with_frontmatter(md, {"profile_error": error})
	return transcript_profile.corpus_filename(index, total, title or url, profile["experiencers"]), md


def _link_corpus_retellings(out_dir, aliases=None):
	"""Rewrite each Markdown transcript's 'retellings' to the other files in
	the folder that share an experiencer, first mapping its experiencers to
	their canonical spellings from the alias file."""
	docs = {}
	for name in sorted(os.listdir(out_dir)):
		if name.endswith(".md") and not name.startswith("."):
			with open(os.path.join(out_dir, name), encoding="utf-8") as fh:
				docs[name] = fh.read()
	people = {}
	for name, md in docs.items():
		meta = transcript_profile.parse_frontmatter(md)
		if "experiencers" in meta:
			people[name] = transcript_profile.canonical_names(meta["experiencers"], aliases or {})
	for name, others in transcript_profile.link_retellings(people).items():
		meta = transcript_profile.parse_frontmatter(docs[name])
		updates = {"experiencers": people[name], "retellings": others}
		if any(meta.get(k) != v for k, v in updates.items()):
			_write_text_atomic(os.path.join(out_dir, name),
				transcript_profile.with_frontmatter(docs[name], updates))


def cmd_info(args):
	"""Fetch video metadata without downloading the media."""
	info = _workflows().info_url(args.url)
	duration = info.get("duration", 0) or 0
	print(f"Title:    {info.get('title', 'N/A')}")
	print(f"Uploader: {info.get('uploader', 'N/A')}")
	print(f"Duration: {_format_duration(duration)} ({duration}s)")
	heights = sorted({fmt["height"] for fmt in info.get("formats", []) if fmt.get("height")}, reverse=True)
	if heights:
		print(f"Quality:  {', '.join(f'{height}p' for height in heights)}")
	print()
	return 0


def cmd_download(args):
	"""Download through the web workflow, including its YouTube audio fallback."""
	result = _workflows().download_url(args.url, args.format, args.format_id)
	print(result["file"])
	return 0


def cmd_transcribe(args):
	"""Print the cached-or-new timestamped transcript."""
	print(_workflows().transcribe_url(args.url))
	return 0


def cmd_speakers(args):
	"""Print the opt-in diarized transcript with speaker labels."""
	print(_workflows().diarize_url(args.url))
	return 0


def cmd_playlist(args):
	"""Transcribe every video in a playlist, one at a time, into numbered
	per-title files. Resumable: a manifest maps each video URL to its file, so
	reruns skip finished videos even after the playlist changes; a failed
	video is reported and the run continues."""
	workflows = _workflows()
	entries = workflows.playlist_entries(args.url)
	if not entries:
		print("Error: no videos found in playlist", file=sys.stderr)
		return 1
	transcribe = workflows.transcribe_url if args.no_speakers else workflows.diarize_url
	os.makedirs(args.out_dir, exist_ok=True)
	manifest_path = os.path.join(args.out_dir, PLAYLIST_MANIFEST)
	manifest = _load_manifest(manifest_path)
	aliases = _load_manifest(os.path.join(args.out_dir, CORPUS_ALIASES), "experiencer alias file")
	total = len(entries)
	failures = []
	unavailable = []
	bot_streak = 0
	stopped_at = None
	attempted = False

	def save_manifest():
		_write_text_atomic(manifest_path, json.dumps(manifest, indent=1, ensure_ascii=False))

	for index, entry in enumerate(entries, 1):
		url = entry["url"]
		name = playlist_filename(index, total, entry.get("title"))
		label = f"[{index}/{total}] {entry.get('title') or url}"
		recorded = manifest.get(url)
		if isinstance(recorded, dict) and "unavailable" in recorded:
			print(f"{label}: skip (unavailable: {recorded['unavailable']})", file=sys.stderr)
			unavailable.append((index, url, recorded["unavailable"]))
			continue
		done = _done_path(args.out_dir, manifest, url,
			transcript_profile.corpus_filename(index, total, entry.get("title") or url, []), name)
		if done and not _needs_profile(done):
			print(f"{label}: skip (done: {os.path.basename(done)})", file=sys.stderr)
			if manifest.get(url) != os.path.basename(done):
				manifest[url] = os.path.basename(done)
				save_manifest()
			continue
		log = lambda msg: print(f"{label}: {msg}", file=sys.stderr, flush=True)
		try:
			if done:
				log(f"profiling {os.path.basename(done)}")
				if done.endswith(".md"):
					text = transcribe(url)
				else:
					with open(done, encoding="utf-8") as fh:
						text = fh.read()
			else:
				if attempted and args.delay > 0:
					_sleep(args.delay)
				attempted = True
				log("transcribing")
				text = transcribe(url)
			name_md, md = _corpus_document(workflows, url, text, index, total, entry.get("title"), log, aliases)
		except KeyboardInterrupt:
			raise
		except Exception as e:
			log(f"FAILED: {e}")
			kind = classify_playlist_failure(str(e))
			if kind == "unavailable":
				unavailable.append((index, url, str(e)))
				manifest[url] = {"unavailable": str(e)}
				save_manifest()
				continue
			failures.append((index, url, e))
			bot_streak = bot_streak + 1 if kind == "bot_check" else 0
			if bot_streak >= PLAYLIST_BOT_CHECK_LIMIT:
				stopped_at = index
				break
			continue
		bot_streak = 0
		path = os.path.join(args.out_dir, name_md)
		_write_text_atomic(path, md)
		manifest[url] = name_md
		save_manifest()
		if done and os.path.abspath(done) != os.path.abspath(path):
			_trash(done)
		print(path, flush=True)
	_link_corpus_retellings(args.out_dir, aliases)
	not_reached = total - stopped_at if stopped_at else 0
	done_count = total - len(failures) - len(unavailable) - not_reached
	print(
		f"Playlist: {done_count}/{total} written or already present, "
		f"{len(unavailable)} unavailable, {len(failures)} failed"
		+ (f", {not_reached} not attempted" if not_reached else ""),
		file=sys.stderr,
	)
	for index, url, e in failures:
		print(f"  #{index} {url}: {e}", file=sys.stderr)
	if stopped_at:
		print(
			f"Stopped after {PLAYLIST_BOT_CHECK_LIMIT} consecutive YouTube bot checks "
			f"at #{stopped_at}. Wait a few hours, then rerun the same command "
			"(consider a larger --delay).",
			file=sys.stderr,
		)
	elif failures:
		print("Rerun the same command to retry failures; finished videos are skipped.", file=sys.stderr)
	return 1 if failures else 0

PLAYLIST_SNAPSHOT_DIR = os.path.expanduser("~/Documents/YouTube Playlists")


def _youtube_account_browser():
	from config import load_config
	return load_config()["youtube_account_browser"]


def _today():
	return time.strftime("%Y-%m-%d")


def cmd_playlists_snapshot(args):
	"""Snapshot every Library playlist's titles and write the Gone Missing report."""
	import playlist_snapshot
	browser = args.browser or _youtube_account_browser()
	if not browser:
		print("Error: no browser to read your YouTube Library from. Pass --browser or set "
		      "RECLIP_YOUTUBE_ACCOUNT_BROWSER in config.ini (e.g. firefox:<profile path>).", file=sys.stderr)
		return 1
	log = lambda msg: print(msg, file=sys.stderr, flush=True)
	try:
		result = playlist_snapshot.snapshot(args.out_dir, browser, _today(), log=log, delay=args.delay)
	except Exception as e:
		print(f"Error: could not read your YouTube Library: {e}", file=sys.stderr)
		return 1
	print(f"Snapshot: {result['playlists']} playlists, {result['gone']} videos went missing. "
	      f"Report: {result['report']}", file=sys.stderr)
	if result["failed"]:
		print("Not refreshed: " + ", ".join(result["failed"]), file=sys.stderr)
	return 0


def cmd_playlists_schedule(_args):
	"""Install the weekly (Sunday 03:00) snapshot LaunchAgent."""
	import service
	path = service.install_weekly_snapshot(project_dir=os.path.dirname(os.path.abspath(__file__)))
	print(f"Installed weekly playlist snapshot (Sundays 03:00): {path}", file=sys.stderr)
	return 0


def _action_field(action, name, default=None):
	if isinstance(action, dict):
		return action.get(name, default)
	return getattr(action, name, default)


def cmd_actions(_args):
	"""List configured hot-reloadable actions and their accepted parameters."""
	for action in _workflows().list_actions():
		params = _action_field(action, "params", [])
		param_names = [
			_action_field(param, "name", str(param))
			for param in params
		]
		details = f" [params: {', '.join(param_names)}]" if param_names else ""
		print(
			f"{_action_field(action, 'id')}: "
			f"{_action_field(action, 'name')} "
			f"(source: {_action_field(action, 'source')}){details}"
		)
	return 0


def cmd_action(args):
	"""Run a configured action through the same source-chain resolver as the UI."""
	print(_workflows().action_url(args.url, args.action_id, _parse_params(args.param)))
	return 0


def cmd_summarize(args):
	"""Keep the established summary shortcut as a built-in action invocation."""
	print(_workflows().action_url(args.url, "summarize", {}))
	return 0


def cmd_translate(args):
	"""Keep the established translation shortcut while using the action registry."""
	action_id = "translate" if args.source == "summary" else "translate_transcript"
	print(_workflows().action_url(args.url, action_id, {"language": args.language}))
	return 0


def cmd_speak(args):
	"""Synthesize a cached text artifact using the web TTS workflow."""
	result = _workflows().speak_url(args.url, args.source, args.voice, args.format)
	print(result["file"])
	return 0


def cmd_cache(_args):
	"""Show the shared cache's current usage."""
	stats = _workflows().cache.stats()
	print(f"Location:  {stats['location']}")
	print(f"Used:      {stats['used_mb']} MB (no size limit; {stats['disk_free_mb']} MB free on disk)")
	print(f"Entries:   {stats['entry_count']}")
	return 0


def cmd_config(_args):
	"""Show configured endpoint and model names without revealing API keys."""
	cfg = _workflows().cfg
	for name in ("cache_dir", "stt_url", "stt_model", "summarize_url",
			"summarize_model", "tts_url", "tts_model"):
		print(f"{name}: {cfg[name]}")
	return 0


def build_parser():
	parser = argparse.ArgumentParser(
		description="ReClip CLI - run the web application's media workflows from a shell",
		formatter_class=argparse.RawDescriptionHelpFormatter,
	)
	parser.add_argument(
		"--about", action="version",
		version=f"ReClip CLI 0.1.0 ({platform.system()} {platform.machine()})",
	)
	sub = parser.add_subparsers(dest="command", help="Available commands")

	p_info = sub.add_parser("info", help="Fetch video metadata")
	p_info.add_argument("url", help="Video URL")

	p_download = sub.add_parser("download", help="Download media via the shared web workflow")
	p_download.add_argument("url", help="Video URL")
	p_download.add_argument("--format", choices=("video", "audio"), default="video")
	p_download.add_argument("--format-id", help="Optional yt-dlp format id")

	p_transcribe = sub.add_parser("transcribe", help="Transcribe a video")
	p_transcribe.add_argument("url", help="Video URL")

	p_speakers = sub.add_parser("speakers", help="Diarize a video and label speakers")
	p_speakers.add_argument("url", help="Video URL")

	p_playlist = sub.add_parser(
		"playlist", help="Transcribe every video in a playlist into numbered per-title files")
	p_playlist.add_argument("url", help="Playlist URL")
	p_playlist.add_argument("--out-dir", "-o", default=".", help="Output directory (default: .)")
	p_playlist.add_argument("--no-speakers", action="store_true",
		help="Plain transcripts instead of diarized speaker-labeled ones")
	p_playlist.add_argument("--delay", type=float, default=PLAYLIST_DEFAULT_DELAY_SECONDS,
		metavar="SECONDS",
		help=f"Pause between downloads to avoid YouTube bot checks (default: {PLAYLIST_DEFAULT_DELAY_SECONDS})")

	p_lists = sub.add_parser("playlists", help="Snapshot your YouTube Library's playlist titles")
	lists_sub = p_lists.add_subparsers(dest="playlists_command", required=True)
	p_snap = lists_sub.add_parser("snapshot", help="Write titles per playlist and a Gone Missing report")
	p_snap.add_argument("--out-dir", "-o", default=PLAYLIST_SNAPSHOT_DIR,
		help=f"Output directory (default: {PLAYLIST_SNAPSHOT_DIR})")
	p_snap.add_argument("--browser", default="",
		help="yt-dlp --cookies-from-browser spec (default: RECLIP_YOUTUBE_ACCOUNT_BROWSER)")
	p_snap.add_argument("--delay", type=float, default=3, metavar="SECONDS",
		help="Pause between playlist fetches (default: 3)")
	p_snap.set_defaults(playlists_func=cmd_playlists_snapshot)
	p_sched = lists_sub.add_parser("schedule", help="Run the snapshot every Sunday at 03:00 (launchd)")
	p_sched.set_defaults(playlists_func=cmd_playlists_schedule)

	sub.add_parser("actions", help="List configured LLM actions")
	p_action = sub.add_parser("action", help="Run a configured LLM action")
	p_action.add_argument("url", help="Video URL")
	p_action.add_argument("action_id", help="Action id from `reclip actions`")
	p_action.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")

	p_summarize = sub.add_parser("summarize", help="Summarize a video's transcript")
	p_summarize.add_argument("url", help="Video URL")

	p_translate = sub.add_parser("translate", help="Translate a transcript or summary")
	p_translate.add_argument("url", help="Video URL")
	p_translate.add_argument("language", help="Target language (for example Spanish)")
	p_translate.add_argument("--source", choices=("transcript", "summary"), default="transcript")

	p_speak = sub.add_parser("speak", help="Synthesize a cached result as speech")
	p_speak.add_argument("url", help="Video URL")
	p_speak.add_argument("--source", default="summary", help="Cached source name (default: summary)")
	p_speak.add_argument("--voice", default="", help="Voice override")
	p_speak.add_argument("--format", choices=("original", "wav"), default="wav")

	sub.add_parser("cache", help="Show cache stats")
	sub.add_parser("config", help="Show backend configuration without API keys")
	return parser


def main(argv=None):
	parser = build_parser()
	args = parser.parse_args(argv)
	if not args.command:
		parser.print_help()
		return 1

	commands = {
		"info": cmd_info,
		"download": cmd_download,
		"transcribe": cmd_transcribe,
		"speakers": cmd_speakers,
		"playlist": cmd_playlist,
		"playlists": lambda a: a.playlists_func(a),
		"actions": cmd_actions,
		"action": cmd_action,
		"summarize": cmd_summarize,
		"translate": cmd_translate,
		"speak": cmd_speak,
		"cache": cmd_cache,
		"config": cmd_config,
	}

	try:
		return commands[args.command](args)
	except ValueError as e:
		print(f"Error: {e}", file=sys.stderr)
		return 2
	except KeyboardInterrupt:
		print("\nInterrupted", file=sys.stderr)
		return 130
	except Exception as e:
		print(f"Error: {e}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	sys.exit(main())
