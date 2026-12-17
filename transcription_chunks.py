"""Respect speech-server upload limits without another lossy audio generation."""
import csv
from dataclasses import dataclass
from pathlib import Path
import subprocess
import shutil
import tempfile


@dataclass(frozen=True)
class AudioChunk:
    path: str
    start: float
    end: float


def split_audio(path, directory, seconds):
    """Stream-copy packet-aligned segments; FFmpeg's CSV retains source offsets."""
    directory = Path(directory)
    manifest = directory / "chunks.csv"
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-vn",
         "-c:a", "copy", "-f", "segment", "-segment_time", str(seconds),
         "-reset_timestamps", "1", "-segment_list", str(manifest),
         "-segment_list_type", "csv", str(directory / ("part-%05d" + Path(path).suffix))],
        capture_output=True, text=True, timeout=600,
    )
    if result.returncode:
        raise RuntimeError(f"Cannot split audio without re-encoding: {result.stderr.strip()}")
    with manifest.open(newline="") as stream:
        return [AudioChunk(str(directory / Path(name).name), float(start), float(end))
                for name, start, end in csv.reader(stream)]


def _offset_segment(segment, offset):
    shifted = dict(segment)
    for key in ("start", "end"):
        if key in shifted:
            shifted[key] += offset
    if "words" in shifted:
        shifted["words"] = [_offset_segment(word, offset) for word in shifted["words"]]
    return shifted


def transcribe_preserving_audio(path, transcribe, *, max_bytes, splitter=None, chunk_seconds=600):
    """Split oversized uploads losslessly and merge transcript/word timestamps.

    Check real chunk sizes before uploading: variable bitrate makes estimates unsafe.
    """
    if Path(path).stat().st_size <= max_bytes:
        return transcribe(path)
    splitter = splitter or split_audio
    seconds = max(1, chunk_seconds)
    with tempfile.TemporaryDirectory(prefix="reclip-stt-") as temporary:
        while True:
            directory = Path(temporary) / str(seconds)
            directory.mkdir()
            chunks = splitter(path, str(directory), seconds)
            if not chunks or any(Path(chunk.path).stat().st_size == 0 for chunk in chunks):
                raise RuntimeError("Cannot split audio without re-encoding: no readable chunks")
            if all(Path(chunk.path).stat().st_size <= max_bytes for chunk in chunks):
                break
            if seconds == 1:
                raise RuntimeError("Cannot fit audio within the upload limit without re-encoding")
            shutil.rmtree(directory)
            seconds = max(1, seconds // 2)
        results = [(chunk, transcribe(chunk.path)) for chunk in chunks]
    segments_available = all(result.get("segments") is not None for _, result in results)
    return {
        "text": " ".join(result.get("text", "").strip() for _, result in results).strip(),
        "language": results[0][1].get("language"),
        "duration": max(chunk.end for chunk, _ in results),
        "segments": [_offset_segment(segment, chunk.start)
                     for chunk, result in results for segment in result.get("segments", [])]
                    if segments_available else None,
    }
