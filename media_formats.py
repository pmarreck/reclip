"""Native container choices and complete cache filenames, without re-encoding."""
from pathlib import Path


AUDIO_EXTENSIONS = ("m4a", "webm", "ogg", "opus", "flac", "wav", "aac", "mka", "aiff", "caf", "mp3")
VIDEO_EXTENSIONS = ("mp4", "webm", "mkv", "mov", "m4v", "avi", "ts", "mpeg", "mpg", "flv", "3gp", "ogv", "wmv")
# Historical derivatives remain available, but native cache candidates take priority.
AUDIO_CACHE_FILENAMES = tuple(f"audio.{ext}" for ext in AUDIO_EXTENSIONS) + ("audio-192k.mp3",)
VIDEO_CACHE_FILENAMES = tuple(f"video.{ext}" for ext in VIDEO_EXTENSIONS)


def audio_container(codec, source_path):
    """Choose a stream-copy container while retaining native Opus/WebM or Ogg."""
    codec = str(codec or "").lower()
    source_ext = Path(source_path).suffix.lower().lstrip(".")
    if codec.startswith(("aac", "mp4a")) or codec == "alac":
        return "m4a"
    if codec == "opus":
        return source_ext if source_ext in ("webm", "ogg", "opus") else "opus"
    if codec == "vorbis":
        return "webm" if source_ext == "webm" else "ogg"
    if codec in ("mp3", "flac"):
        return codec
    if codec.startswith("pcm_"):
        return source_ext if source_ext in ("wav", "aiff", "caf") else "wav"
    if source_ext in AUDIO_EXTENSIONS:
        return source_ext
    return "m4a" if source_ext in ("mp4", "m4v", "mov") else "mka"


# @big_o {"function":"media_formats.cached_format","id":"cached_container","n":"cached filenames in a set","work":"fixed candidate probes","model":"O(1)","basis":"expected"}
def cached_format(files, kind):
    """Identify complete artifacts, excluding partials and STT-only derivatives."""
    candidates = AUDIO_CACHE_FILENAMES if kind == "audio" else VIDEO_CACHE_FILENAMES
    for name in candidates:
        if name in files:
            return name.rsplit(".", 1)[1]
    return None
