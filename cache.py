import hashlib
import json
import os
import re
import tempfile
import threading
import weakref
from contextlib import contextmanager
import shutil
import time
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
from media_formats import cached_format

TRACKING_PARAMS = {
	"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
	"utm_id", "utm_cid", "smid", "si", "feature", "unlocked_article_code",
	"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "ref_url",
}


def normalize_url(url):
	"""Normalize a URL for stable cache-key computation.

	Lowercases scheme/host, strips known tracking params (UTM, fbclid, smid,
	etc.), sorts remaining query params, and strips a trailing slash from the
	full URL (before fragment) so semantically identical URLs collapse to the
	same string.
	"""
	parsed = urlparse(url.rstrip("/"))
	scheme = parsed.scheme.lower()
	host = parsed.netloc.lower()
	path = parsed.path.rstrip("/")
	params = parse_qs(parsed.query, keep_blank_values=False)
	filtered = {
		k: v for k, v in params.items()
		if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")
	}
	sorted_query = urlencode(sorted(filtered.items()), doseq=True)
	return urlunparse((scheme, host, path, "", sorted_query, ""))


def _thumbnail(meta, has_video):
	"""Recover artwork for old YouTube audio without another metadata lookup."""
	saved = meta.get("thumbnail")
	if saved or has_video:
		return saved or ""
	try:
		url = urlparse(meta.get("url") or "")
		host = url.hostname or ""
	except ValueError:
		return ""
	if host == "youtu.be":
		video_id = url.path.strip("/")
	elif host == "youtube.com" or host.endswith(".youtube.com"):
		video_id = parse_qs(url.query).get("v", [""])[0]
		if url.path.startswith(("/shorts/", "/live/", "/embed/")):
			video_id = url.path.split("/")[2]
	else:
		return ""
	if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
		return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
	return ""


def cache_key(url):
	"""Return a 64-char SHA-256 hex digest of the normalized URL.

	Used as the directory name for each cache entry so the filesystem layout
	is URL-independent and collision-resistant.
	"""
	normalized = normalize_url(url)
	return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@contextmanager
def _atomic_output(path):
	"""Publish complete cache artifacts by replacing a unique sibling staging file."""
	fd, staged = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".reclip-")
	os.close(fd)
	try:
		yield staged
		os.replace(staged, path)
	finally:
		if os.path.exists(staged):
			os.remove(staged)


class Cache:
	"""Filesystem cache keyed by normalized URL hash.

	Stores arbitrary named files under per-URL subdirectories and maintains
	a meta.json with last_accessed timestamps. It never deletes on its own:
	meta.json also holds user data (per-video prompt edits), so removal is
	always the user's call (delete, clear, or purge_older_than).
	"""

	def __init__(self, cache_dir):
		self.cache_dir = cache_dir
		self._metadata_lock = threading.RLock()
		self._work_locks = weakref.WeakValueDictionary()
		os.makedirs(cache_dir, exist_ok=True)

	def work_lock(self, url):
		"""Serialize overlapping work for one normalized URL, allowing other videos.

		Reentrant locks let actions call transcription and audio acquisition while
		holding the same lock. Idle entries disappear instead of accumulating.
		"""
		key = cache_key(url)
		with self._metadata_lock:
			lock = self._work_locks.get(key)
			if lock is None:
				lock = threading.RLock()
				self._work_locks[key] = lock
			return lock

	def _entry_dir(self, url):
		"""Return (and create) the directory for the given URL's cache entry."""
		key = cache_key(url)
		d = os.path.join(self.cache_dir, key)
		os.makedirs(d, exist_ok=True)
		return d

	def entry_path(self, url, filename):
		"""Return the full filesystem path for a named file within a URL's cache entry."""
		return os.path.join(self._entry_dir(url), filename)

	def has_file(self, url, filename):
		"""Return True if the named file exists in the cache entry for url."""
		return os.path.isfile(self.entry_path(url, filename))

	def read_text(self, url, filename):
		"""Read a cached text file; returns None if absent. Updates last_accessed."""
		path = self.entry_path(url, filename)
		if not os.path.isfile(path):
			return None
		self._touch_access(url)
		with open(path, "r", encoding="utf-8") as f:
			return f.read()

	def write_text(self, url, filename, content, meta=None):
		"""Write text content to the cache entry for url."""
		path = self.entry_path(url, filename)
		with _atomic_output(path) as staged:
			with open(staged, "w", encoding="utf-8") as f:
				f.write(content)
		if meta:
			self._write_meta(url, meta)
		self._touch_access(url)

	def write_file(self, url, filename, src_path):
		"""Copy a file into the cache entry directory."""
		dst = self.entry_path(url, filename)
		with _atomic_output(dst) as staged:
			shutil.copy2(src_path, staged)
		self._touch_access(url)

	def read_meta(self, url):
		"""Read the meta.json for a cache entry; returns {} if absent."""
		path = self.entry_path(url, "meta.json")
		if not os.path.isfile(path):
			return {}
		with open(path, "r", encoding="utf-8") as f:
			return json.load(f)

	def _write_meta(self, url, meta):
		"""Merge provided metadata dict into meta.json, setting last_accessed."""
		with self._metadata_lock:
			path = self.entry_path(url, "meta.json")
			existing = self.read_meta(url)
			existing.update(meta)
			existing["last_accessed"] = time.time()
			with _atomic_output(path) as staged:
				with open(staged, "w", encoding="utf-8") as f:
					json.dump(existing, f)

	def _touch_access(self, url):
		"""Update last_accessed in meta.json without altering other fields."""
		self._write_meta(url, {})

	def _dir_size_bytes(self, path):
		return sum(os.path.getsize(os.path.join(d, f)) for d, _, files in os.walk(path) for f in files)

	def _entry_last_used(self, entry_dir):
		"""(last_accessed, pinned) from meta.json; an entry without readable
		meta (half-written) falls back to its directory mtime."""
		try:
			with open(os.path.join(entry_dir, "meta.json"), "r", encoding="utf-8") as f:
				meta = json.load(f)
			return float(meta.get("last_accessed") or os.path.getmtime(entry_dir)), bool(meta.get("pinned"))
		except (OSError, ValueError, TypeError):
			return os.path.getmtime(entry_dir), False

	def purge_older_than(self, seconds, now=None):
		"""Delete unpinned entries not used for `seconds` (by last_accessed);
		the user-chosen replacement for automatic LRU eviction. Returns
		{removed, freed_mb}."""
		cutoff = (time.time() if now is None else now) - seconds
		removed, freed = 0, 0
		for name in os.listdir(self.cache_dir):
			entry_dir = os.path.join(self.cache_dir, name)
			if not os.path.isdir(entry_dir):
				continue
			last_used, pinned = self._entry_last_used(entry_dir)
			if pinned or last_used >= cutoff:
				continue
			freed += self._dir_size_bytes(entry_dir)
			shutil.rmtree(entry_dir)
			removed += 1
		return {"removed": removed, "freed_mb": round(freed / (1024 * 1024), 2)}

	# @big_o {"function":"Cache.stats","id":"cache_stats","n":"paths","work":"directory items","model":"O(n)"}
	def stats(self):
		"""Count storage without decoding entry metadata."""
		return self.snapshot(details=False)[1]

	def _is_safe_hash(self, h):
		"""Validate a hash is exactly the SHA-256 hex format we generate.

		Defense against path traversal: only accept 64 lowercase hex chars
		so '..', '/', '\\', or absolute paths are rejected before disk ops.
		"""
		if not isinstance(h, str) or len(h) != 64:
			return False
		return all(c in "0123456789abcdef" for c in h.lower())

	# @big_o {"function":"Cache.list_entries","id":"history","n":"cache paths and metadata bytes","work":"path visits and ordering comparisons","model":"O(n log n)"}
	def list_entries(self):
		"""Return the full history contract used by API and CLI consumers."""
		if not os.path.isdir(self.cache_dir):
			return []
		return self.snapshot()[0]

	# @big_o {"function":"Cache.snapshot","id":"workspace_snapshot","n":"cache paths and metadata bytes","work":"directory items and ordering comparisons","model":"O(n log n)"}
	def snapshot(self, details=True):
		"""Read each directory once per request. Sum bytes before rounding for display."""
		results = []
		total = count = 0
		if os.path.isdir(self.cache_dir):
			with os.scandir(self.cache_dir) as root:
				for entry in root:
					try:
						if not entry.is_dir(follow_symlinks=False):
							total += entry.stat(follow_symlinks=False).st_size
							continue
						size, files, media = self._inventory(entry.path, details)
					except OSError:
						# A concurrent purge can remove an entry during enumeration.
						continue
					total += size
					count += 1
					if details:
						results.append(self._summary(entry, size, files, media))
		results.sort(key=lambda e: e["last_accessed"], reverse=True)
		return results, {
			"location": self.cache_dir,
			"used_mb": round(total / (1024 * 1024), 2),
			"disk_free_mb": round(shutil.disk_usage(self.cache_dir).free / (1024 * 1024), 2),
			"entry_count": count,
		}

	@staticmethod
	# @big_o {"function":"Cache._inventory","id":"inventory","n":"paths in entry","work":"directory items","model":"O(n)"}
	def _inventory(root, details):
		size = 0
		files, media = set(), []
		pending = [(root, False)]
		while pending:
			path, gallery = pending.pop()
			try:
				with os.scandir(path) as items:
					for item in items:
						try:
							if item.is_dir(follow_symlinks=False):
								pending.append((item.path, path == root and item.name == "media"))
								continue
							size += item.stat(follow_symlinks=False).st_size
							if details and item.is_file(follow_symlinks=False):
								if path == root:
									files.add(item.name)
								elif gallery:
									media.append(item.name)
						except OSError:
							continue
			except OSError:
				if path == root:
					raise
		return size, files, media

	@staticmethod
	# @big_o {"function":"Cache._summary","id":"history_entry","n":"filenames and metadata bytes","work":"metadata and ordering comparisons","model":"O(n log n)"}
	def _summary(entry, size_bytes, files, media_files):
		meta = {}
		if "meta.json" in files:
			try:
				with open(os.path.join(entry.path, "meta.json"), encoding="utf-8") as f:
					value = json.load(f)
					if isinstance(value, dict):
						meta = value
			except (OSError, ValueError):
				pass
		has_translation = any(f.startswith(("translation-", "summary-")) for f in files)
		translations = sorted(f for f in files if f.startswith("translation-") and f.endswith(".txt"))
		media_files.sort()
		has_media = bool(media_files)
		first_media = media_files[0] if media_files else ""
		video_format = cached_format(files, "video")
		audio_format = cached_format(files, "audio")
		return {
			"entry_hash": entry.name,
			"url": meta.get("url", ""),
			"title": meta.get("title", ""),
			"uploader": meta.get("uploader", ""),
			"upload_date": meta.get("upload_date", ""),
			"duration": meta.get("duration", 0),
			"thumbnail": _thumbnail(meta, video_format is not None),
			"kind": meta.get("kind", "video"),
			"item_count": meta.get("item_count", 0),
			"last_accessed": meta.get("last_accessed", 0),
			"pinned": bool(meta.get("pinned", False)),
			"size_mb": round(size_bytes / (1024 * 1024), 3),
			"has_audio": audio_format is not None,
			"has_video": video_format is not None,
			"audio_format": audio_format,
			"video_format": video_format,
			"has_transcript": "transcript.txt" in files,
			"has_summary": "summary.txt" in files,
			"has_translation": has_translation,
			"translations": translations,
			"has_counterargue": "counterargue.txt" in files,
			"has_tts": "tts.mp3" in files or "tts.wav" in files,
			"has_media": has_media,
			"first_media": first_media,
			"media_count": len(media_files),
			"media_files": media_files[:100],  # capped to keep payload small
		}

	def delete_entry_by_hash(self, entry_hash):
		"""Remove a single cache entry directory. Returns True on success,
		False on bad input or missing dir. Path-traversal-safe."""
		if not self._is_safe_hash(entry_hash):
			return False
		entry_dir = os.path.join(self.cache_dir, entry_hash)
		if not os.path.isdir(entry_dir):
			return False
		shutil.rmtree(entry_dir)
		return True

	def clear_all(self, keep_pinned=False):
		"""Remove every cache entry (or every unpinned one). Returns count."""
		removed = 0
		if not os.path.isdir(self.cache_dir):
			return 0
		for name in os.listdir(self.cache_dir):
			entry_dir = os.path.join(self.cache_dir, name)
			if not os.path.isdir(entry_dir):
				continue
			if keep_pinned:
				meta_path = os.path.join(entry_dir, "meta.json")
				if os.path.isfile(meta_path):
					try:
						with open(meta_path, "r", encoding="utf-8") as f:
							if json.load(f).get("pinned"):
								continue
					except (OSError, json.JSONDecodeError):
						pass
			shutil.rmtree(entry_dir)
			removed += 1
		return removed

	def set_pinned(self, url, pinned):
		"""Toggle the pinned flag on a cache entry; creates meta.json if
		the entry doesn't exist yet. Pinned entries survive Clear (keep pinned)
		and age purges."""
		path = self.entry_path(url, "meta.json")
		meta = {"url": url}
		if os.path.isfile(path):
			try:
				with open(path, "r", encoding="utf-8") as f:
					meta = json.load(f)
			except (OSError, json.JSONDecodeError):
				pass
		meta["pinned"] = bool(pinned)
		meta.setdefault("last_accessed", time.time())
		with open(path, "w", encoding="utf-8") as f:
			json.dump(meta, f)
