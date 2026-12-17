"""Upload limits must not create another lossy generation or lose timestamps."""
from pathlib import Path
import json
import subprocess

import pytest


def test_small_audio_is_uploaded_unchanged(tmp_path):
    from transcription_chunks import transcribe_preserving_audio
    source = tmp_path / "original.webm"
    source.write_bytes(b"original packets")
    seen = []
    result = transcribe_preserving_audio(
        str(source), lambda path: seen.append(path) or {"text": "whole"},
        max_bytes=100,
    )
    assert seen == [str(source)]
    assert result == {"text": "whole"}
    assert source.read_bytes() == b"original packets"


def test_oversized_audio_uses_lossless_chunks_and_offsets_words(tmp_path):
    from transcription_chunks import AudioChunk, transcribe_preserving_audio
    source = tmp_path / "original.webm"
    source.write_bytes(b"original packets" * 10)
    seen = []

    def split(path, directory, seconds):
        assert path == str(source)
        chunks = []
        for index in range(2):
            part = Path(directory) / f"{index}.webm"
            part.write_bytes(b"packets")
            chunks.append(AudioChunk(str(part), index * 10, (index + 1) * 10))
        return chunks

    def transcribe(path):
        seen.append(Path(path).suffix)
        return {"text": "hello", "language": "en", "duration": 10,
                "segments": [{"start": 1, "end": 2, "text": "hello",
                              "words": [{"start": 1.1, "end": 1.9, "word": "hello"}]}]}

    result = transcribe_preserving_audio(str(source), transcribe, max_bytes=10, splitter=split)
    assert seen == [".webm", ".webm"]
    assert result["text"] == "hello hello"
    assert result["duration"] == 20
    assert [s["start"] for s in result["segments"]] == [1, 11]
    assert [s["words"][0]["end"] for s in result["segments"]] == [1.9, 11.9]
    assert source.read_bytes() == b"original packets" * 10


def test_variable_bitrate_chunks_are_split_smaller_before_upload(tmp_path):
    from transcription_chunks import AudioChunk, transcribe_preserving_audio
    source = tmp_path / "original.m4a"
    source.write_bytes(b"a" * 20)
    durations = []

    def split(path, directory, seconds):
        durations.append(seconds)
        part = Path(directory) / "part.m4a"
        part.write_bytes(b"x" * (11 if len(durations) == 1 else 5))
        return [AudioChunk(str(part), 0, 10)]

    transcribe_preserving_audio(str(source), lambda p: {"text": "ok"},
                               max_bytes=10, splitter=split)
    assert durations == [600, 300]


def test_unsplittable_chunk_is_an_error_instead_of_a_lossy_fallback(tmp_path):
    from transcription_chunks import AudioChunk, transcribe_preserving_audio
    source = tmp_path / "original.m4a"
    source.write_bytes(b"original" * 3)

    def split(path, directory, seconds):
        part = Path(directory) / "part.m4a"
        part.write_bytes(b"x" * 11)
        return [AudioChunk(str(part), 0, 1)]

    with pytest.raises(RuntimeError, match="without re-encoding"):
        transcribe_preserving_audio(str(source), lambda p: pytest.fail("oversized upload"),
                                   max_bytes=10, splitter=split, chunk_seconds=1)
    assert source.read_bytes() == b"original" * 3


@pytest.mark.parametrize("encoder,extension", [("aac", "m4a"), ("libopus", "webm")])
def test_real_chunking_preserves_all_packets_and_timeline(encoder, extension, tmp_path):
    from transcription_chunks import transcribe_preserving_audio

    source = tmp_path / f"original.{extension}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=2.5", "-c:a", encoder, str(source)],
                   check=True, capture_output=True)
    original = source.read_bytes()

    def packet_hashes(path):
        result = subprocess.run([
            "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_packets",
            "-show_entries", "packet=data_hash", "-show_data_hash", "sha256", "-of", "json", str(path),
        ], check=True, capture_output=True, text=True)
        return [packet["data_hash"] for packet in json.loads(result.stdout)["packets"]]

    uploaded_packets = []

    def transcribe(path):
        uploaded_packets.extend(packet_hashes(path))
        return {"text": "chunk", "segments": [{"start": 0, "end": 0.5, "text": "chunk"}]}

    result = transcribe_preserving_audio(str(source), transcribe,
                                       max_bytes=len(original) * 3 // 4, chunk_seconds=1)
    assert uploaded_packets == packet_hashes(source)
    assert len(result["segments"]) == 3
    assert result["segments"][1]["start"] == pytest.approx(1, abs=0.04)
    assert source.read_bytes() == original


def test_splitter_error_does_not_upload_or_replace_source(tmp_path):
    from transcription_chunks import transcribe_preserving_audio
    source = tmp_path / "original.ogg"
    source.write_bytes(b"original" * 3)

    def fail_split(*args):
        raise RuntimeError("container rejected")

    with pytest.raises(RuntimeError, match="container rejected"):
        transcribe_preserving_audio(str(source), lambda p: pytest.fail("must not upload"),
                                   max_bytes=10, splitter=fail_split)
    assert source.read_bytes() == b"original" * 3
