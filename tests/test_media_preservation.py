"""Native codec preservation and cached-download contracts."""
import json
import hashlib
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("codec,extension", [
    ("aac", "m4a"), ("opus", "webm"), ("vorbis", "ogg"), ("mp3", "mp3"),
])
def test_audio_extraction_never_selects_a_lossy_encoder(
        codec, extension, tmp_path, monkeypatch):
    import app

    calls = []
    source = tmp_path / f"source.{extension}"
    source.write_bytes(b"source packets")
    monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)

    def run(cmd, **kwargs):
        calls.append(cmd)
        Path(cmd[-2]).write_bytes(source.read_bytes())
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(app.subprocess, "run", run)
    result = app._extract_audio_track(str(source), str(tmp_path / "audio.m4a"), codec)
    assert result.endswith(f".{extension}")
    assert all(cmd[cmd.index("-c:a") + 1] == "copy" for cmd in calls)
    assert source.read_bytes() == b"source packets"


@pytest.mark.parametrize("extension", ["m4a", "webm", "ogg", "opus", "mp3", "flac"])
def test_cached_audio_download_returns_the_existing_native_file(
        extension, tmp_cache, monkeypatch):
    import app

    url = f"https://example.com/{extension}"
    source = app.cache.entry_path(url, f"audio.{extension}")
    Path(source).write_bytes(b"original audio")
    app.jobs["native"] = {"status": "downloading", "url": url, "title": "Original"}
    monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **kw: pytest.fail("must serve cache"))

    app.run_download("native", url, "audio", None)

    assert app.jobs["native"]["status"] == "done"
    assert app.jobs["native"]["file"] == source
    assert app.jobs["native"]["filename"] == f"Original.{extension}"
    assert Path(source).read_bytes() == b"original audio"


def test_cached_video_and_audio_formats_are_classified_as_a_set(tmp_path):
    from cache import Cache

    cache = Cache(str(tmp_path))
    cases = {
        "audio.webm": (True, False, "webm", None),
        "audio.ogg": (True, False, "ogg", None),
        "audio.opus": (True, False, "opus", None),
        "video.webm": (False, True, None, "webm"),
        "video.mkv": (False, True, None, "mkv"),
        "video.mov": (False, True, None, "mov"),
        "audio.partial.webm": (False, False, None, None),
        "video.webm.part": (False, False, None, None),
        "audio_stt.m4a": (False, False, None, None),
    }
    for filename in cases:
        cache.write_text(f"https://example.com/{filename}", filename, "media",
                         meta={"url": f"https://example.com/{filename}"})
    actual = {
        entry["url"].rsplit("/", 1)[1]: (
            entry["has_audio"], entry["has_video"],
            entry.get("audio_format"), entry.get("video_format"),
        ) for entry in cache.list_entries()
    }
    assert actual == cases


def test_video_download_does_not_force_mp4(tmp_cache, monkeypatch):
    import app

    url = "https://example.com/native-webm"
    calls = []
    app.jobs["webmjob"] = {"status": "downloading", "url": url}
    monkeypatch.setattr(app, "_extract_audio_track", lambda *args: None)

    def run(cmd, **kwargs):
        calls.append(cmd)
        template = cmd[cmd.index("-o") + 1]
        Path(template.replace("%(ext)s", "webm")).write_bytes(b"original video")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(app.subprocess, "run", run)
    app.run_download("webmjob", url, "video", None)
    assert app.jobs["webmjob"]["status"] == "done"
    assert "--merge-output-format" not in calls[0]
    assert app.cache.has_file(url, "video.webm")


@pytest.mark.parametrize("extension", ["webm", "mkv", "mov", "mp4"])
def test_video_download_never_publishes_an_unmerged_stream(extension, tmp_cache, monkeypatch):
    import app

    url = "https://example.com/adaptive-webm"
    app.jobs["adaptive"] = {"status": "downloading", "url": url}
    monkeypatch.setattr(app, "_extract_audio_track", lambda *args: None)

    def run(cmd, **kwargs):
        template = cmd[cmd.index("-o") + 1]
        Path(template.replace("%(ext)s", "f137.mp4")).write_bytes(b"video-only fragment")
        Path(template.replace("%(ext)s", "f251.webm")).write_bytes(b"audio-only fragment")
        Path(template.replace("%(ext)s", "webm.part")).write_bytes(b"incomplete")
        Path(template.replace("%(ext)s", extension)).write_bytes(b"merged original packets")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(app.subprocess, "run", run)
    app.run_download("adaptive", url, "video", None)
    assert app.jobs["adaptive"]["filename"] == f"adaptive.{extension}"
    assert Path(app.jobs["adaptive"]["file"]).read_bytes() == b"merged original packets"


def test_speech_format_request_cannot_trigger_an_encoder(monkeypatch):
    import app

    monkeypatch.setattr(app, "_run_media_job_sync", lambda *a: pytest.fail("must reject conversion"))
    with pytest.raises(RuntimeError, match="original.*wav"):
        app.speak_url("https://example.com/speech", output_format="mp3")


def test_native_audio_outranks_legacy_derivatives(tmp_cache, monkeypatch):
    import app
    url = "https://example.com/prefer-native"
    for name in ("audio.webm", "audio-192k.mp3"):
        app.cache.write_text(url, name, "audio")
    monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)
    assert app._cached_audio_path(url).endswith("/audio.webm")


def test_speech_download_defaults_to_original_wav(client, tmp_cache, monkeypatch):
    import app

    url = "https://example.com/speech"
    app.cache.write_text(url, "summary.txt", "hello")
    monkeypatch.setattr(app, "_resolve_voice_reference", lambda u: ("", ""))
    filename = app._tts_cache_filename("hello", "")
    app.cache.write_text(url, filename, "original WAV bytes")
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **kw: pytest.fail("must not encode"))
    response = client.post("/api/speak/download", json={"url": url})
    assert response.status_code == 200
    assert response.mimetype == "audio/wav"
    assert response.data == b"original WAV bytes"
    assert "summary.wav" in response.headers["Content-Disposition"]


def test_completed_download_exposes_actual_format(client, tmp_cache, monkeypatch):
    import app

    url = "https://example.com/ogg"
    app.cache.write_text(url, "audio.ogg", "native")
    monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)
    app.jobs["ogglabel"] = {"status": "downloading", "url": url}
    app.run_download("ogglabel", url, "audio", None)
    assert client.get("/api/status/ogglabel").get_json()["media_format"] == "ogg"


@pytest.mark.parametrize("encoder,extension", [
    ("aac", "m4a"), ("libopus", "webm"), ("libvorbis", "ogg"), ("libmp3lame", "mp3"),
])
def test_real_extraction_preserves_every_encoded_packet(encoder, extension, tmp_path):
    import app

    source = tmp_path / f"source.{extension}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=0.25", "-c:a", encoder, str(source)],
                   check=True, capture_output=True)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    output = app._extract_audio_track(str(source), str(tmp_path / "audio.m4a"),
                                      {"aac": "aac", "libopus": "opus",
                                       "libvorbis": "vorbis", "libmp3lame": "mp3"}[encoder])

    def packet_hashes(path):
        result = subprocess.run([
            "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_packets",
            "-show_entries", "packet=data_hash", "-show_data_hash", "sha256", "-of", "json", str(path),
        ], check=True, capture_output=True, text=True)
        return [packet["data_hash"] for packet in json.loads(result.stdout)["packets"]]

    assert packet_hashes(source) == packet_hashes(output)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
