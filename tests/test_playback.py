"""Playback reads only complete, local video artifacts, including Safari's initial probe."""
from pathlib import Path

import pytest

import app
from cache import cache_key


URL = "https://fixture.invalid/clip"
ENDPOINT = f"/api/cache/entry/{cache_key(URL)}/video"


@pytest.mark.parametrize("ext,mime", [("mp4", "video/mp4"), ("webm", "video/webm")])
def test_seekable_video(client, tmp_cache, ext, mime):
    Path(app.cache.entry_path(URL, f"video.{ext}")).write_bytes(b"0123456789")
    app.cache._write_meta(URL, {"url": URL, "pinned": True})
    before = app.cache.read_meta(URL)
    with client.head(ENDPOINT) as head:
        assert head.content_length == 10 and head.mimetype == mime
        assert head.headers["Content-Disposition"].startswith("inline")
        assert head.cache_control.private
    for span, body in [("0-1", b"01"), ("5-7", b"567"), ("8-", b"89")]:
        with client.get(ENDPOINT, headers={"Range": "bytes=" + span}) as response:
            assert response.status_code == 206
            assert response.headers["Accept-Ranges"] == "bytes"
            resolved = "8-9" if span == "8-" else span
            assert response.headers["Content-Range"] == f"bytes {resolved}/10"
            assert response.data == body
    assert client.get(ENDPOINT, headers={"Range": "bytes=50-"}).status_code == 416
    assert app.cache.read_meta(URL) == before


def test_playback_excludes_missing_audio_partials_and_links(client, tmp_cache, tmp_path):
    assert client.get("/api/cache/entry/bad/video").status_code == 404
    assert client.get(ENDPOINT).status_code == 404
    for name in ("audio.webm", "video.mp4.part"):
        Path(app.cache.entry_path(URL, name)).write_bytes(b"unavailable")
    assert client.get(ENDPOINT).status_code == 404
    other = tmp_path / "video.mp4"
    other.write_bytes(b"outside")
    Path(app.cache.entry_path(URL, "video.mp4")).symlink_to(other)
    assert client.get(ENDPOINT).status_code == 404
    key = cache_key(URL + "/other")
    (tmp_cache / key).symlink_to(tmp_path, target_is_directory=True)
    assert client.get(f"/api/cache/entry/{key}/video").status_code == 404
