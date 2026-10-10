#!/usr/bin/env python3
"""ReClip command-line interface for the web application's media workflows."""

import argparse
import json
import os
import platform
import re
import sys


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
MAX_TITLE_BYTES = 200
_FILENAME_DROP = re.compile(r'[?*<>]')
_FILENAME_DASH = re.compile(r'[/\\|]')
_FILENAME_SPACE = re.compile(r'[\x00-\x1f\x7f\s]+')
_FILENAME_EDGES = " .-"


def safe_filename(title):
	"""Turn a video title into a portable filename stem (macOS/Linux/Windows):
	drops or substitutes reserved characters, collapses whitespace, and
	truncates on a UTF-8 code-point boundary."""
	name = (title or "").replace(":", " - ").replace('"', "'")
	name = _FILENAME_DASH.sub("-", _FILENAME_DROP.sub("", name))
	name = _FILENAME_SPACE.sub(" ", name).strip(_FILENAME_EDGES)
	name = name.encode("utf-8")[:MAX_TITLE_BYTES].decode("utf-8", "ignore").strip(_FILENAME_EDGES)
	return name or "untitled"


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


def _load_manifest(path):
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
		print(f"Warning: ignoring unreadable playlist manifest {path}: {e}", file=sys.stderr)
		return {}


def _done_path(out_dir, manifest, url, default_name):
	"""Where this video's finished transcript already lives, or None. Keyed on
	URL first so playlist reorders/inserts/retitles don't cause redo or dupes."""
	recorded = manifest.get(url)
	if recorded and os.path.exists(os.path.join(out_dir, recorded)):
		return os.path.join(out_dir, recorded)
	default_path = os.path.join(out_dir, default_name)
	return default_path if os.path.exists(default_path) else None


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
	total = len(entries)
	failures = []
	for index, entry in enumerate(entries, 1):
		url = entry["url"]
		name = playlist_filename(index, total, entry.get("title"))
		label = f"[{index}/{total}] {entry.get('title') or url}"
		done = _done_path(args.out_dir, manifest, url, name)
		if done:
			print(f"{label}: skip (done: {os.path.basename(done)})", file=sys.stderr)
			if manifest.get(url) != os.path.basename(done):
				manifest[url] = os.path.basename(done)
				_write_text_atomic(manifest_path, json.dumps(manifest, indent=1, ensure_ascii=False))
			continue
		print(f"{label}: transcribing", file=sys.stderr)
		path = os.path.join(args.out_dir, name)
		try:
			_write_text_atomic(path, transcribe(url))
		except KeyboardInterrupt:
			raise
		except Exception as e:
			failures.append((index, url, e))
			print(f"{label}: FAILED: {e}", file=sys.stderr)
			continue
		manifest[url] = name
		_write_text_atomic(manifest_path, json.dumps(manifest, indent=1, ensure_ascii=False))
		print(path)
	done_count = total - len(failures)
	print(f"Playlist: {done_count}/{total} written or already present, {len(failures)} failed", file=sys.stderr)
	for index, url, e in failures:
		print(f"  #{index} {url}: {e}", file=sys.stderr)
	if failures:
		print("Rerun the same command to retry failures; finished videos are skipped.", file=sys.stderr)
	return 1 if failures else 0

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
	print(f"Used:      {stats['used_mb']} MB / {stats['max_mb']} MB")
	print(f"Entries:   {stats['entry_count']}")
	return 0


def cmd_config(_args):
	"""Show configured endpoint and model names without revealing API keys."""
	cfg = _workflows().cfg
	for name in ("cache_dir", "cache_max_mb", "stt_url", "stt_model", "summarize_url",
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
		help="Plain transcripts instead of diarized speaker-labelled ones")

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
	p_speak.add_argument("--format", choices=("wav", "mp3"), default="wav")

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
