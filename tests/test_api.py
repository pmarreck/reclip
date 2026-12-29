import json
import os
import time
import pytest
import responses
import subprocess

import actions


@pytest.fixture(autouse=True)
def _stub_audio_checks(request, monkeypatch):
    """Workflow tests fake ffmpeg with placeholder bytes that a real ffprobe
    would reject; treat any non-empty file as audio and upload it unchanged.
    Tests of those checks opt out with the real_* markers."""
    import app
    if not request.node.get_closest_marker("real_audio_probe"):
        monkeypatch.setattr(app, "_audio_file_is_valid",
                            lambda p: os.path.isfile(p) and os.path.getsize(p) > 0)
    if not request.node.get_closest_marker("real_stt_upload"):
        monkeypatch.setattr(app, "transcribe_preserving_audio",
                            lambda path, transcribe, **kw: transcribe(path))


class TestCacheStatsEndpoint:
    def test_cache_stats_returns_info(self, client):
        resp = client.get("/api/cache/stats")
        data = resp.get_json()
        assert resp.status_code == 200
        assert "location" in data
        assert "max_mb" not in data
        assert data["disk_free_mb"] > 0
        assert "used_mb" in data
        assert "entry_count" in data


class TestCachePurgeEndpoint:
    def test_purge_takes_days_and_reports(self, client, tmp_cache, monkeypatch):
        import app
        seen = []
        monkeypatch.setattr(app.cache, "purge_older_than",
                            lambda seconds: seen.append(seconds) or {"removed": 2, "freed_mb": 5.5})
        resp = client.post("/api/cache/purge", json={"older_than_days": 30})
        assert resp.status_code == 200
        assert resp.get_json() == {"ok": True, "removed": 2, "freed_mb": 5.5}
        assert seen == [30 * 86400]

    def test_purge_rejects_bad_ages(self, client, tmp_cache):
        for body in ({}, {"older_than_days": 0}, {"older_than_days": -3},
                     {"older_than_days": "soon"}, {"older_than_days": True}):
            assert client.post("/api/cache/purge", json=body).status_code == 400, body

    def test_config_footer_has_no_cache_limit(self, client, tmp_cache):
        data = client.get("/api/config").get_json()
        assert "max_mb" not in data["cache"]
        assert data["cache"]["disk_free_mb"] > 0


class TestCacheEntriesEndpoints:
    """GET /api/cache/entries — list of cache entries for the recents view.
    DELETE /api/cache/entry/<hash> — purge one.
    POST /api/cache/entry/<hash>/pin — toggle.
    POST /api/cache/clear — wipe all (optionally keep pinned).
    POST /api/cache/entry/<hash>/reveal — open parent dir, loopback-only."""

    def test_entries_lists_most_recent_first(self, client, tmp_cache):
        import app
        app.cache.write_text("https://oldest.com", "transcript.txt", "old",
                             meta={"url": "https://oldest.com", "title": "Oldest"})
        time.sleep(0.01)
        app.cache.write_text("https://newest.com", "transcript.txt", "new",
                             meta={"url": "https://newest.com", "title": "Newest"})
        resp = client.get("/api/cache/entries")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "entries" in data
        titles = [e["title"] for e in data["entries"]]
        assert titles == ["Newest", "Oldest"]

    def test_delete_entry_removes_it(self, client, tmp_cache):
        import app
        from cache import cache_key
        url = "https://to-delete.com"
        app.cache.write_text(url, "transcript.txt", "x", meta={"url": url})
        h = cache_key(url)
        resp = client.delete(f"/api/cache/entry/{h}")
        assert resp.status_code == 200
        assert resp.get_json().get("ok") is True
        # Re-listing returns no entries
        resp2 = client.get("/api/cache/entries")
        assert resp2.get_json()["entries"] == []

    def test_delete_returns_404_for_unknown(self, client, tmp_cache):
        resp = client.delete("/api/cache/entry/" + ("0" * 64))
        assert resp.status_code == 404

    def test_delete_rejects_traversal(self, client, tmp_cache):
        # Flask routing strips '..' but the handler must still reject malformed hashes.
        resp = client.delete("/api/cache/entry/notarealhash")
        assert resp.status_code == 400

    def test_pin_toggles_pinned_flag(self, client, tmp_cache):
        import app
        from cache import cache_key
        url = "https://pin-me.com"
        app.cache.write_text(url, "transcript.txt", "x", meta={"url": url})
        h = cache_key(url)
        resp = client.post(f"/api/cache/entry/{h}/pin",
                           json={"pinned": True})
        assert resp.status_code == 200
        assert app.cache.read_meta(url).get("pinned") is True
        # Toggle off
        resp2 = client.post(f"/api/cache/entry/{h}/pin",
                            json={"pinned": False})
        assert resp2.status_code == 200
        assert app.cache.read_meta(url).get("pinned") is False

    def test_clear_all_wipes_cache(self, client, tmp_cache):
        import app
        app.cache.write_text("https://a.com", "x.txt", "a",
                             meta={"url": "https://a.com"})
        app.cache.write_text("https://b.com", "x.txt", "b",
                             meta={"url": "https://b.com"})
        resp = client.post("/api/cache/clear", json={"keep_pinned": False})
        assert resp.status_code == 200
        assert resp.get_json()["removed"] == 2
        assert app.cache.list_entries() == []

    def test_clear_all_keeps_pinned_when_requested(self, client, tmp_cache):
        import app
        app.cache.write_text("https://pin.com", "x.txt", "p",
                             meta={"url": "https://pin.com"})
        app.cache.set_pinned("https://pin.com", True)
        app.cache.write_text("https://not.com", "x.txt", "n",
                             meta={"url": "https://not.com"})
        resp = client.post("/api/cache/clear", json={"keep_pinned": True})
        assert resp.status_code == 200
        assert resp.get_json()["removed"] == 1
        entries = app.cache.list_entries()
        assert len(entries) == 1
        assert entries[0]["pinned"] is True

    def test_reveal_loopback_gated(self, client, tmp_cache):
        resp = client.post("/api/cache/entry/" + ("0" * 64) + "/reveal",
                           environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert resp.status_code == 403

    def test_reveal_invokes_platform_opener(self, client, tmp_cache, monkeypatch):
        """On macOS uses 'open <dir>'; on Linux uses 'xdg-open <dir>'."""
        import app
        from cache import cache_key
        url = "https://reveal-me.com"
        app.cache.write_text(url, "transcript.txt", "x", meta={"url": url})
        h = cache_key(url)

        calls = []

        def fake_run(cmd, *args, **kwargs):
            calls.append(list(cmd))
            class R:
                returncode = 0
                stdout = ""
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", fake_run)
        resp = client.post(f"/api/cache/entry/{h}/reveal")
        assert resp.status_code == 200
        assert len(calls) == 1
        cmd = calls[0]
        # First arg should be a platform opener, last arg should be the cache entry dir
        assert cmd[0] in ("open", "xdg-open")
        assert h in cmd[-1]

    def test_reveal_returns_404_for_unknown_entry(self, client, tmp_cache):
        resp = client.post("/api/cache/entry/" + ("0" * 64) + "/reveal")
        assert resp.status_code == 404


class TestCheckStatusExtendedFields:
    """Verify check_status now returns type and text fields."""

    def test_status_includes_type_and_text_for_text_job(self, client):
        import app
        job_id = "textjob123"
        app.jobs[job_id] = {
            "status": "done",
            "type": "text",
            "text": "Some transcript text",
        }
        resp = client.get(f"/api/status/{job_id}")
        data = resp.get_json()
        assert resp.status_code == 200
        assert data["type"] == "text"
        assert data["text"] == "Some transcript text"

    def test_status_defaults_type_to_media(self, client):
        import app
        job_id = "mediajob42"
        app.jobs[job_id] = {
            "status": "done",
            "filename": "video.mp4",
        }
        resp = client.get(f"/api/status/{job_id}")
        data = resp.get_json()
        assert resp.status_code == 200
        assert data["type"] == "media"


class TestTranscribeEndpoint:
    def test_media_download_timeout_policy_covers_duration_classes(self):
        import app

        cases = (
            (60, 30 * 60),
            (3600, 3 * 3600),
            (6 * 3600, 18 * 3600),
            (8 * 3600, 18 * 3600),
            (None, 18 * 3600),
            (0, 18 * 3600),
            ("invalid", 18 * 3600),
        )

        assert [
            app._media_download_timeout(duration) for duration, _expected in cases
        ] == [expected for _duration, expected in cases]

    @responses.activate
    def test_transcribe_cached_returns_immediately(self, client, tmp_cache):
        import app
        app.cache.write_text(
            "https://youtube.com/watch?v=cached1",
            "transcript.txt",
            "Cached transcript",
        )
        resp = client.post("/api/transcribe", json={
            "url": "https://youtube.com/watch?v=cached1",
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert data.get("cached") is True
        assert data.get("text") == "Cached transcript"

    def test_transcribe_missing_url_returns_400(self, client):
        resp = client.post("/api/transcribe", json={})
        assert resp.status_code == 400

    def test_ensure_audio_extracts_from_working_video_download(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=transcribefmt"
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)
            if cmd[0] == "yt-dlp":
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                os.makedirs(os.path.dirname(source_path), exist_ok=True)
                with open(source_path, "wb") as f:
                    f.write(b"fake mp4 data")
            elif cmd[0] == "ffmpeg":
                audio_path = cmd[-2]
                with open(audio_path, "wb") as f:
                    f.write(b"fake remuxed audio")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        assert app._ensure_audio(url) == app.cache.entry_path(url, "audio.m4a")
        yt_dlp_cmd = next(
            cmd for cmd in calls if cmd[0] == "yt-dlp" and "--simulate" not in cmd
        )
        ffmpeg_cmd = next(cmd for cmd in calls if cmd[0] == "ffmpeg")
        assert "-x" not in yt_dlp_cmd
        assert "-f" in yt_dlp_cmd
        assert yt_dlp_cmd[yt_dlp_cmd.index("-f") + 1] == app.AUDIO_SOURCE_FORMAT
        assert ["--extractor-args", "youtube:player_client=android"] == yt_dlp_cmd[
            yt_dlp_cmd.index("--extractor-args"):yt_dlp_cmd.index("--extractor-args") + 2
        ]
        assert "--merge-output-format" not in yt_dlp_cmd
        assert ffmpeg_cmd[:2] == ["ffmpeg", "-i"]
        assert ["-c:a", "copy"] == ffmpeg_cmd[
            ffmpeg_cmd.index("-c:a"):ffmpeg_cmd.index("-c:a") + 2
        ]
        assert ffmpeg_cmd[-2] == app.cache.entry_path(url, "audio.partial.m4a")

    def test_ensure_audio_download_deadline_is_three_times_media_duration(
            self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=onehourinterview"
        download_timeouts = []
        monkeypatch.setattr(
            app, "_fetch_and_cache_metadata", lambda _url: {"duration": 3600}
        )

        def mock_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            if cmd[0] == "yt-dlp" and "--simulate" in cmd:
                R.stdout = json.dumps({"acodec": "mp4a.40.2"})
            elif cmd[0] == "yt-dlp":
                download_timeouts.append(kwargs.get("timeout"))
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                with open(source_path, "wb") as f:
                    f.write(b"one-hour source")
            elif cmd[0] == "ffmpeg":
                with open(cmd[-2], "wb") as f:
                    f.write(b"remuxed audio")
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        app._ensure_audio(url)

        assert download_timeouts == [3 * 3600]

    def test_ensure_audio_inspects_codec_metadata_before_transfer(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=codecprobe"
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            if cmd[0] == "yt-dlp" and "--simulate" in cmd:
                R.stdout = json.dumps({
                    "format_id": "18",
                    "ext": "mp4",
                    "vcodec": "avc1.42001E",
                    "acodec": "mp4a.40.2",
                })
            elif cmd[0] == "yt-dlp":
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                os.makedirs(os.path.dirname(source_path), exist_ok=True)
                with open(source_path, "wb") as f:
                    f.write(b"fake mp4 data")
            else:
                with open(cmd[-2], "wb") as f:
                    f.write(b"fake remuxed audio")
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        assert app._ensure_audio(url) == app.cache.entry_path(url, "audio.m4a")
        assert calls[0][0] == "yt-dlp"
        assert "--simulate" in calls[0]
        assert "-j" in calls[0]
        assert calls[1][0] == "yt-dlp"
        assert "--simulate" not in calls[1]

    def test_ensure_audio_preserves_opus_in_webm(self, tmp_cache, monkeypatch):
        import app

        url = "https://example.com/opus-video"
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            if cmd[0] == "yt-dlp" and "--simulate" in cmd:
                R.stdout = json.dumps({
                    "format_id": "webm-low",
                    "ext": "webm",
                    "vcodec": "vp9",
                    "acodec": "opus",
                })
            elif cmd[0] == "yt-dlp":
                source_path = app.cache.entry_path(url, "audio_source.webm")
                os.makedirs(os.path.dirname(source_path), exist_ok=True)
                with open(source_path, "wb") as f:
                    f.write(b"fake webm data")
            else:
                with open(cmd[-2], "wb") as f:
                    f.write(b"copied Opus packets")
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        assert app._ensure_audio(url) == app.cache.entry_path(url, "audio.webm")
        ffmpeg_calls = [cmd for cmd in calls if cmd[0] == "ffmpeg"]
        assert len(ffmpeg_calls) == 1
        assert "copy" in ffmpeg_calls[0]

    def test_ensure_audio_prefers_progressive_source_then_retries_adaptive(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=progressivefirst"
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)
            if cmd[0] == "yt-dlp":
                source_format = cmd[cmd.index("-f") + 1]
                if source_format == "bestvideo+bestaudio/best":
                    source_path = app.cache.entry_path(url, "audio_source.mp4")
                    os.makedirs(os.path.dirname(source_path), exist_ok=True)
                    with open(source_path, "wb") as f:
                        f.write(b"fallback mp4 data")

                    class FakeResult:
                        returncode = 0
                        stdout = ""
                        stderr = ""
                    return FakeResult()

                class FailedResult:
                    returncode = 1
                    stdout = ""
                    stderr = "ERROR: unable to download video data: HTTP Error 403: Forbidden"
                return FailedResult()

            audio_path = cmd[-2]
            with open(audio_path, "wb") as f:
                f.write(b"fake mp3 data")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        assert app._ensure_audio(url) == app.cache.entry_path(url, "audio.m4a")
        probe_calls = [
            cmd for cmd in calls if cmd[0] == "yt-dlp" and "--simulate" in cmd
        ]
        assert [cmd[cmd.index("-f") + 1] for cmd in probe_calls] == [
            "worst[ext=mp4][acodec!=none][vcodec!=none]/worst[acodec!=none][vcodec!=none]",
            "best[ext=mp4][acodec!=none][vcodec!=none]/best[acodec!=none][vcodec!=none]",
            "bestvideo+bestaudio/best",
        ]
        download_calls = [
            cmd for cmd in calls if cmd[0] == "yt-dlp" and "--simulate" not in cmd
        ]
        assert len(download_calls) == 1
        assert download_calls[0][download_calls[0].index("-f") + 1] == "bestvideo+bestaudio/best"

    def test_ensure_audio_tries_matroska_copy_when_native_container_fails(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=copyfallback"
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)
            if cmd[0] == "yt-dlp":
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                os.makedirs(os.path.dirname(source_path), exist_ok=True)
                with open(source_path, "wb") as f:
                    f.write(b"source with incompatible audio codec")
            elif cmd[-2].endswith(".m4a"):
                class CopyFailed:
                    returncode = 1
                    stdout = ""
                    stderr = "codec is not supported in container"
                return CopyFailed()
            else:
                with open(cmd[-2], "wb") as f:
                    f.write(b"copied audio packets")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        assert app._ensure_audio(url) == app.cache.entry_path(url, "audio.mka")
        ffmpeg_calls = [cmd for cmd in calls if cmd[0] == "ffmpeg"]
        assert len(ffmpeg_calls) == 2
        assert "copy" in ffmpeg_calls[0]
        assert "copy" in ffmpeg_calls[1]

    def test_ensure_audio_reuses_legacy_mp3_cache(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=legacycache"
        legacy_path = app.cache.entry_path(url, "audio.mp3")
        with open(legacy_path, "wb") as f:
            f.write(b"legacy audio")

        def valid_probe(cmd, *args, **kwargs):
            assert cmd[0] == "ffprobe"

            class R:
                returncode = 0
                stdout = "mp3\n"
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", valid_probe)

        assert app._ensure_audio(url) == legacy_path

    @pytest.mark.real_audio_probe
    def test_cached_audio_selects_first_valid_artifact_from_mixed_set(
            self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=mixedcache"
        invalid_m4a = app.cache.entry_path(url, "audio.m4a")
        valid_mp3 = app.cache.entry_path(url, "audio.mp3")
        with open(invalid_m4a, "wb") as f:
            f.write(b"truncated m4a")
        with open(valid_mp3, "wb") as f:
            f.write(b"valid legacy mp3")
        probed = []

        def probe_by_path(cmd, *args, **kwargs):
            probed.append(cmd[-1])

            class R:
                returncode = 0 if cmd[-1] == valid_mp3 else 1
                stdout = "mp3\n" if returncode == 0 else ""
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", probe_by_path)

        assert app._ensure_audio(url) == valid_mp3
        assert probed == [invalid_m4a, valid_mp3]

    @pytest.mark.real_audio_probe
    def test_ensure_audio_reacquires_invalid_cached_artifact(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=truncatedcache"
        cached_path = app.cache.entry_path(url, "audio.m4a")
        with open(cached_path, "wb") as f:
            f.write(b"truncated m4a without a moov atom")
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            if cmd[0] == "ffprobe":
                with open(cmd[-1], "rb") as f:
                    complete = f.read() == b"complete replacement audio"
                if complete:
                    R.stdout = "aac\n"
                else:
                    R.returncode = 1
                    R.stderr = "moov atom not found"
            elif cmd[0] == "yt-dlp" and "--simulate" in cmd:
                R.stdout = json.dumps({"acodec": "mp4a.40.2"})
            elif cmd[0] == "yt-dlp":
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                with open(source_path, "wb") as f:
                    f.write(b"complete source")
            elif cmd[0] == "ffmpeg":
                with open(cmd[-2], "wb") as f:
                    f.write(b"complete replacement audio")
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        assert app._ensure_audio(url) == cached_path
        assert any(cmd[0] == "ffprobe" for cmd in calls)
        assert any(cmd[0] == "yt-dlp" and "--simulate" not in cmd for cmd in calls)
        with open(cached_path, "rb") as f:
            assert f.read() == b"complete replacement audio"

    def test_extract_audio_timeout_does_not_publish_partial_artifact(
            self, tmp_cache, monkeypatch):
        import app

        source_path = tmp_cache / "source.mp4"
        preferred_path = tmp_cache / "audio.m4a"
        source_path.write_bytes(b"source")

        def timeout_after_writing(cmd, *args, **kwargs):
            with open(cmd[-2], "wb") as f:
                f.write(b"incomplete audio")
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        monkeypatch.setattr(subprocess, "run", timeout_after_writing)

        with pytest.raises(RuntimeError, match="Audio extraction timed out"):
            app._extract_audio_track(
                str(source_path), str(preferred_path), audio_codec="mp4a.40.2"
            )

        assert not preferred_path.exists()
        assert not list(tmp_cache.glob("audio.partial.*"))

    def test_ensure_audio_discards_stale_partial_source_before_extracting(self, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=staleaudiosource"
        stale_path = app.cache.entry_path(url, "audio_source.f401.mp4")
        with open(stale_path, "wb") as f:
            f.write(b"video-only partial source")
        seen = {}
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            if cmd[0] == "yt-dlp":
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                with open(source_path, "wb") as f:
                    f.write(b"fresh progressive source")
            elif cmd[0] == "ffmpeg":
                seen["source"] = cmd[2]
                with open(cmd[-2], "wb") as f:
                    f.write(b"fresh audio")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        app._ensure_audio(url)

        assert seen["source"] != stale_path
        assert not os.path.exists(stale_path)

    @responses.activate
    def test_transcribe_uncached_returns_job_id(self, client, tmp_cache, monkeypatch):
        # Mock subprocess.run so yt-dlp "downloads" audio
        import app

        def mock_run(cmd, *args, **kwargs):
            # Simulate yt-dlp creating a video source, then ffmpeg extracting MP3.
            if cmd[0] == "yt-dlp":
                url = cmd[-1]
                source_path = app.cache.entry_path(url, "audio_source.mp4")
                os.makedirs(os.path.dirname(source_path), exist_ok=True)
                with open(source_path, "wb") as f:
                    f.write(b"fake mp4 data")
            elif cmd[0] == "ffmpeg":
                audio_path = cmd[-2]
                with open(audio_path, "wb") as f:
                    f.write(b"fake mp3 data")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        # Mock the LLM transcribe call
        responses.add(
            responses.POST,
            "http://localhost:8000/v1/audio/transcriptions",
            json={"text": "Transcribed text", "language": "en", "duration": 60},
            status=200,
        )

        resp = client.post("/api/transcribe", json={
            "url": "https://youtube.com/watch?v=uncached1",
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert "job_id" in data

        # Wait for the background thread to finish
        job_id = data["job_id"]
        for _ in range(50):
            status_resp = client.get(f"/api/status/{job_id}")
            status_data = status_resp.get_json()
            if status_data["status"] != "processing":
                break
            time.sleep(0.05)

        assert status_data["status"] == "done"
        assert status_data["type"] == "text"
        assert "Transcribed text" in status_data["text"]

        # Verify it was cached
        cached = app.cache.read_text(
            "https://youtube.com/watch?v=uncached1",
            "transcript.txt",
        )
        assert "Transcribed text" in cached
        assert "=== Video Metadata ===" in cached


class TestSummarizeAction:
    """Converted from the legacy /api/summarize tests — same behavior through
    the generic /api/action/summarize endpoint."""

    @responses.activate
    def test_summarize_cached_returns_immediately(self, client, tmp_cache):
        import app
        app.cache.write_text(
            "https://youtube.com/watch?v=sumcached",
            "summary.txt",
            "Cached summary",
        )
        resp = client.post("/api/action/summarize", json={
            "url": "https://youtube.com/watch?v=sumcached",
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert data.get("cached") is True
        assert data.get("text") == "Cached summary"

    def test_summarize_missing_url_returns_400(self, client):
        resp = client.post("/api/action/summarize", json={})
        assert resp.status_code == 400

    @responses.activate
    def test_summarize_uncached_returns_job_id(self, client, tmp_cache, monkeypatch):
        import app
        app.cache.write_text(
            "https://youtube.com/watch?v=sumuncached",
            "transcript.txt",
            "This is a long transcript that needs summarizing.",
        )
        responses.add(
            responses.POST,
            "http://localhost:8000/v1/chat/completions",
            json={"choices": [{"message": {"content": "Summary of the transcript."}}]},
            status=200,
        )
        resp = client.post("/api/action/summarize", json={
            "url": "https://youtube.com/watch?v=sumuncached",
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert "job_id" in data
        job_id = data["job_id"]
        for _ in range(50):
            status_data = client.get(f"/api/status/{job_id}").get_json()
            if status_data["status"] != "processing":
                break
            time.sleep(0.05)
        assert status_data["status"] == "done"
        assert status_data["type"] == "text"
        assert "Summary of the transcript." in status_data["text"]


class TestTranslateActions:
    """Converted from the legacy /api/translate tests — transcript-rooted
    translation is now its own registry action (translate_transcript)."""

    @responses.activate
    def test_translate_transcript_cached(self, client, tmp_cache):
        import app
        url = "https://youtube.com/watch?v=trcached"
        app.cache.write_text(url, "translation-spanish.txt", "Cached translation")
        resp = client.post("/api/action/translate_transcript", json={
            "url": url, "params": {"language": "Spanish"},
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert data.get("cached") is True
        assert data.get("text") == "Cached translation"

    def test_translate_missing_url_returns_400(self, client):
        resp = client.post("/api/action/translate_transcript", json={
            "params": {"language": "Spanish"},
        })
        assert resp.status_code == 400

    def test_translate_missing_language_returns_400(self, client):
        resp = client.post("/api/action/translate_transcript", json={
            "url": "https://example.com",
        })
        assert resp.status_code == 400

    @responses.activate
    def test_translate_summary_cached_filename(self, client, tmp_cache):
        import app
        url = "https://youtube.com/watch?v=sumtrcached"
        app.cache.write_text(url, "summary-french.txt", "Cached summary translation")
        resp = client.post("/api/action/translate", json={
            "url": url, "params": {"language": "French"},
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert data.get("cached") is True
        assert data.get("text") == "Cached summary translation"

    @responses.activate
    def test_translate_transcript_uncached_runs_job(self, client, tmp_cache, monkeypatch):
        import app
        url = "https://youtube.com/watch?v=truncached"
        app.cache.write_text(url, "transcript.txt", "English text to translate.")
        responses.add(
            responses.POST,
            "http://localhost:8000/v1/chat/completions",
            json={"choices": [{"message": {"content": "Texto traducido."}}]},
            status=200,
        )
        resp = client.post("/api/action/translate_transcript", json={
            "url": url, "params": {"language": "Spanish"},
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert "job_id" in data
        job_id = data["job_id"]
        for _ in range(50):
            status_data = client.get(f"/api/status/{job_id}").get_json()
            if status_data["status"] != "processing":
                break
            time.sleep(0.05)
        assert status_data["status"] == "done"
        assert app.cache.read_text(url, "translation-spanish.txt") == "Texto traducido."

class TestPlaylistEndpoint:
    def test_playlist_returns_entries(self, client, monkeypatch):
        fake_output = (
            '{"id": "v1", "title": "Video 1", "url": "https://youtube.com/watch?v=v1", "duration": 120}\n'
            '{"id": "v2", "title": "Video 2", "url": "https://youtube.com/watch?v=v2", "duration": 300}\n'
        )

        def mock_run(*args, **kwargs):
            class FakeResult:
                returncode = 0
                stdout = fake_output
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        resp = client.post("/api/playlist", json={
            "url": "https://youtube.com/playlist?list=PLtest",
        })
        data = resp.get_json()
        assert resp.status_code == 200
        assert len(data["entries"]) == 2
        assert data["entries"][0]["title"] == "Video 1"
        assert data["entries"][1]["title"] == "Video 2"
        assert data["entries"][0]["url"] == "https://youtube.com/watch?v=v1"
        assert data["entries"][1]["duration"] == 300
        assert data["urls"] == [
            "https://youtube.com/watch?v=v1",
            "https://youtube.com/watch?v=v2",
        ]

    def test_playlist_missing_url_returns_400(self, client):
        resp = client.post("/api/playlist", json={})
        assert resp.status_code == 400

    def test_playlist_error_returns_400(self, client, monkeypatch):
        def mock_run(*args, **kwargs):
            class FakeResult:
                returncode = 1
                stdout = ""
                stderr = "ERROR: not a playlist\n"
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        resp = client.post("/api/playlist", json={
            "url": "https://youtube.com/watch?v=notaplaylist",
        })
        assert resp.status_code == 400


class TestTextDownload:
    def test_text_download_serves_txt_file(self, client):
        import app
        job_id = "txtdl123"
        app.jobs[job_id] = {
            "status": "done",
            "type": "text",
            "text": "Here is the transcript text.",
            "filename": "transcript.txt",
        }
        resp = client.get(f"/api/text/{job_id}")
        assert resp.status_code == 200
        assert resp.data.decode("utf-8") == "Here is the transcript text."
        assert "text/plain" in resp.content_type

    def test_text_download_job_not_found(self, client):
        resp = client.get("/api/text/nonexistent")
        assert resp.status_code == 404

    def test_text_download_job_not_done(self, client):
        import app
        app.jobs["pending123"] = {
            "status": "processing",
            "type": "text",
        }
        resp = client.get("/api/text/pending123")
        assert resp.status_code == 404


class TestDownloadCaching:
    """Verify that run_download caches files and metadata after a successful download."""

    def _make_mock_run(self, job_id, download_dir, format_choice="video"):
        """Return a mock subprocess.run that creates a fake downloaded file."""
        def mock_run(cmd, *args, **kwargs):
            if cmd[0] == "yt-dlp" and "--simulate" in cmd:
                class FakeProbeResult:
                    returncode = 0
                    stdout = json.dumps({
                        "format_id": "18",
                        "ext": "mp4",
                        "vcodec": "avc1",
                        "acodec": "mp4a.40.2",
                    })
                    stderr = ""
                return FakeProbeResult()

            # If this is an ffmpeg audio extraction call, create a fake audio file
            if cmd[0] == "ffmpeg":
                audio_out = cmd[-2]  # second-to-last arg is the output path
                os.makedirs(os.path.dirname(audio_out), exist_ok=True)
                with open(audio_out, "wb") as f:
                    f.write(b"fake extracted audio")
                class FakeResult:
                    returncode = 0
                    stdout = ""
                    stderr = ""
                return FakeResult()

            # yt-dlp's output template determines the source file name. Audio
            # extraction stages a temporary source with a different template
            # than a user-facing video download, so do not duplicate either
            # template's naming convention in this fixture.
            out_template = cmd[cmd.index("-o") + 1]
            fake_file = out_template.replace("%(ext)s", "mp4")
            with open(fake_file, "wb") as f:
                f.write(b"fake media content")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        return mock_run

    @pytest.mark.parametrize("kind", ["video", "audio"])
    def test_preview_survives_download_and_cache_hit(self, client, tmp_cache, monkeypatch, kind):
        import app

        url = "https://fixture.invalid/watch"
        preview = "https://fixture.invalid/poster.jpg"
        monkeypatch.setattr(app.threading.Thread, "start", lambda worker: worker.run())
        monkeypatch.setattr(subprocess, "run", self._make_mock_run("test", app.DOWNLOAD_DIR))
        request = {"url": url, "title": "Night watch", "format": kind}
        for extra in ({"thumbnail": preview}, {"thumbnail": ""}, {"thumbnail": preview + "?new"}):
            job = client.post("/api/download", json={**request, **extra}).get_json()
            assert app.jobs[job["job_id"]]["status"] == "done"
            [entry] = client.get("/api/cache/entries").get_json()["entries"]
            assert entry["thumbnail"] == (extra["thumbnail"] or preview)
            status = client.get("/api/status/" + job["job_id"]).get_json()
            assert status["video_hash"] == (entry["entry_hash"] if kind == "video" else None)
            with client.get("/api/file/" + job["job_id"]) as saved:
                assert saved.headers["Content-Disposition"].startswith("attachment")

    def test_legacy_video_preview_uses_local_media(self, client, tmp_cache):
        import app
        from cache import cache_key

        url = "https://fixture.invalid/local"
        path = app.cache.entry_path(url, "video.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=blue:s=160x90:d=0.5", "-c:v", "mpeg4", path], check=True)
        app.cache._write_meta(url, {"url": url, "pinned": True})
        before = app.cache.read_meta(url)
        endpoint = f"/api/cache/entry/{cache_key(url)}/preview"
        response = client.get(endpoint)
        assert response.status_code == 200
        assert response.mimetype == "image/jpeg"
        assert response.data.startswith(b"\xff\xd8") and response.data.endswith(b"\xff\xd9")
        assert client.get(endpoint, headers={"If-None-Match": response.headers["ETag"]}).status_code == 304
        assert app.cache.read_meta(url) == before
        assert client.get("/api/cache/entry/bad/preview").status_code == 404

    def test_legacy_audio_recovers_youtube_artwork(self, client, tmp_cache):
        import app

        url = "https://www.youtube.com/watch?v=abc123-X_yZ"
        app.cache.write_text(url, "audio.opus", "fixture", {"url": url})
        [entry] = client.get("/api/cache/entries").get_json()["entries"]
        assert entry["thumbnail"] == "https://i.ytimg.com/vi/abc123-X_yZ/hqdefault.jpg"

    def test_video_download_caches_video_file(self, client, tmp_cache, monkeypatch, tmp_path):
        import app

        url = "https://youtube.com/watch?v=cachevideo1"
        job_id = "cachevid001"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Test Video"}

        monkeypatch.setattr(subprocess, "run", self._make_mock_run(job_id, app.DOWNLOAD_DIR))

        app.run_download(job_id, url, "video", None)

        assert app.jobs[job_id]["status"] == "done"
        assert app.cache.has_file(url, "video.mp4"), "video.mp4 should be cached after video download"

    def test_video_payload_uses_duration_aware_download_deadline(
            self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=longvideo"
        job_id = "longvideo1"
        app.jobs[job_id] = {
            "status": "downloading", "url": url, "title": "Long Video",
        }
        app.cache._write_meta(url, {"url": url, "title": "Long Video", "duration": 3600})
        payload_timeouts = []
        fake_run = self._make_mock_run(job_id, app.DOWNLOAD_DIR)

        def recording_run(cmd, *args, **kwargs):
            if cmd[0] == "yt-dlp" and "--simulate" not in cmd:
                payload_timeouts.append(kwargs.get("timeout"))
            return fake_run(cmd, *args, **kwargs)

        monkeypatch.setattr(subprocess, "run", recording_run)

        app.run_download(job_id, url, "video", None)

        assert app.jobs[job_id]["status"] == "done"
        assert payload_timeouts == [3 * 3600]

    def test_redgifs_video_download_falls_back_when_codecs_are_unknown(
            self, client, tmp_cache, monkeypatch):
        import app

        url = "https://redgifs.com/watch/foolishforkedabyssiniancat"
        job_id = "redgifs001"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "RedGifs"}
        calls = []

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            if cmd[0] == "yt-dlp":
                selector = cmd[cmd.index("-f") + 1]
                if selector.split("/")[-1] != "best":
                    R.returncode = 1
                    R.stderr = "ERROR: Requested format is not available"
                    return R()
                out_template = cmd[cmd.index("-o") + 1]
                with open(out_template.replace("%(ext)s", "mp4"), "wb") as f:
                    f.write(b"redgifs mp4")
            else:
                with open(cmd[-2], "wb") as f:
                    f.write(b"redgifs audio")
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        app.run_download(job_id, url, "video", None)

        assert app.jobs[job_id]["status"] == "done"
        assert calls[0][calls[0].index("-f") + 1].split("/")[-1] == "best"

    def test_selected_combined_video_format_falls_back_before_best(
            self, client, tmp_cache, monkeypatch):
        """A RedGifs `sd` choice already contains audio and needs no merge."""
        import app

        url = "https://redgifs.com/watch/foolishforkedabyssiniancat"
        job_id = "redgifssd01"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "RedGifs SD"}
        calls = []

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            if cmd[0] == "yt-dlp":
                out_template = cmd[cmd.index("-o") + 1]
                with open(out_template.replace("%(ext)s", "mp4"), "wb") as f:
                    f.write(b"redgifs sd mp4")
            else:
                with open(cmd[-2], "wb") as f:
                    f.write(b"redgifs audio")
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        app.run_download(job_id, url, "video", "sd")

        selector = calls[0][calls[0].index("-f") + 1]
        assert app.jobs[job_id]["status"] == "done"
        assert selector == "sd+bestaudio/sd/best"

    def test_video_download_also_extracts_audio(self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=cachevideo2"
        job_id = "cachevid002"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Test Video 2"}

        monkeypatch.setattr(subprocess, "run", self._make_mock_run(job_id, app.DOWNLOAD_DIR))

        app.run_download(job_id, url, "video", None)

        assert app.jobs[job_id]["status"] == "done"
        assert app.cache.has_file(url, "audio.m4a"), "audio.m4a should be remuxed and cached after video download"

    def test_audio_download_caches_audio_file(self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=cacheaudio1"
        job_id = "cacheaud001"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Test Audio"}

        monkeypatch.setattr(subprocess, "run", self._make_mock_run(job_id, app.DOWNLOAD_DIR, format_choice="audio"))

        app.run_download(job_id, url, "audio", None)

        assert app.jobs[job_id]["status"] == "done"
        assert app.cache.has_file(url, "audio.m4a"), "audio.m4a should be cached after audio download"

    def test_audio_download_reuses_cached_source_without_conversion(
            self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=cachedaudio"
        cached_source = app.cache.entry_path(url, "audio.m4a")
        with open(cached_source, "wb") as f:
            f.write(b"cached AAC source")
        job_id = "cachedaud1"
        app.jobs[job_id] = {
            "status": "downloading", "url": url, "title": "Cached Audio",
        }
        calls = []
        monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)
            if cmd[0] == "yt-dlp":
                pytest.fail("a cached audio download must not contact the platform")
            assert cmd[0] == "ffmpeg"
            with open(cmd[-2], "wb") as f:
                f.write(b"192 kbps MP3")

            class R:
                returncode = 0
                stdout = ""
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        app.run_download(job_id, url, "audio", None)

        job = app.jobs[job_id]
        assert job["status"] == "done", job.get("error")
        assert job["filename"] == "Cached Audio.m4a"
        assert job["file"] == cached_source
        assert calls == []
        assert not app.cache.has_file(url, "audio-192k.mp3")

    def test_cached_download_artifacts_are_reused_as_a_set(
            self, client, tmp_cache, monkeypatch):
        import app

        cases = [
            ("https://example.com/video", "video", "video.mp4"),
            ("https://example.com/audio", "audio", "audio-192k.mp3"),
        ]
        monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)
        monkeypatch.setattr(
            subprocess, "run",
            lambda *args, **kwargs: pytest.fail("cache hits must not run subprocesses"),
        )

        for index, (url, format_choice, cache_filename) in enumerate(cases):
            cached_path = app.cache.entry_path(url, cache_filename)
            with open(cached_path, "wb") as f:
                f.write(cache_filename.encode())
            job_id = f"cachehit{index}"
            app.jobs[job_id] = {
                "status": "downloading", "url": url, "title": f"Item {index}",
            }

            app.run_download(job_id, url, format_choice, None)

            assert app.jobs[job_id]["status"] == "done"
            assert app.jobs[job_id]["file"] == cached_path

    def test_audio_download_extracts_from_working_video_download(self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=cacheaudiofmt"
        job_id = "cacheaudfmt"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Test Audio Format"}
        calls = []

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)
            if cmd[0] == "yt-dlp" and "--simulate" in cmd:
                class ProbeResult:
                    returncode = 0
                    stdout = json.dumps({
                        "format_id": "18",
                        "ext": "mp4",
                        "vcodec": "avc1",
                        "acodec": "mp4a.40.2",
                    })
                    stderr = ""
                return ProbeResult()
            elif cmd[0] == "yt-dlp":
                out_template = cmd[cmd.index("-o") + 1]
                fake_file = out_template.replace("%(ext)s", "mp4")
                with open(fake_file, "wb") as f:
                    f.write(b"fake media content")
            elif cmd[0] == "ffmpeg":
                with open(cmd[-2], "wb") as f:
                    f.write(b"fake remuxed audio")

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""
            return FakeResult()

        monkeypatch.setattr(subprocess, "run", mock_run)

        app.run_download(job_id, url, "audio", None)

        yt_dlp_cmd = next(
            cmd for cmd in calls if cmd[0] == "yt-dlp" and "--simulate" not in cmd
        )
        ffmpeg_cmd = next(cmd for cmd in calls if cmd[0] == "ffmpeg")
        assert app.jobs[job_id]["status"] == "done"
        assert "-x" not in yt_dlp_cmd
        assert "-f" in yt_dlp_cmd
        assert yt_dlp_cmd[yt_dlp_cmd.index("-f") + 1] == app.AUDIO_SOURCE_FORMAT
        assert ["--extractor-args", "youtube:player_client=android"] == yt_dlp_cmd[
            yt_dlp_cmd.index("--extractor-args"):yt_dlp_cmd.index("--extractor-args") + 2
        ]
        assert "--merge-output-format" not in yt_dlp_cmd
        assert ffmpeg_cmd[:2] == ["ffmpeg", "-i"]
        assert ["-c:a", "copy"] == ffmpeg_cmd[
            ffmpeg_cmd.index("-c:a"):ffmpeg_cmd.index("-c:a") + 2
        ]
        assert ffmpeg_cmd[-2] == os.path.join(
            app.DOWNLOAD_DIR, f"{job_id}.partial.m4a"
        )

    def test_audio_download_does_not_cache_video(self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=cacheaudio2"
        job_id = "cacheaud002"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Test Audio 2"}

        monkeypatch.setattr(subprocess, "run", self._make_mock_run(job_id, app.DOWNLOAD_DIR, format_choice="audio"))

        app.run_download(job_id, url, "audio", None)

        assert app.jobs[job_id]["status"] == "done"
        assert not app.cache.has_file(url, "video.mp4"), "video.mp4 should NOT be cached for audio-only download"

    def test_video_download_writes_meta_json(self, client, tmp_cache, monkeypatch):
        import app

        url = "https://youtube.com/watch?v=cachemeta1"
        job_id = "cachemeta01"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Meta Test"}

        monkeypatch.setattr(subprocess, "run", self._make_mock_run(job_id, app.DOWNLOAD_DIR))

        app.run_download(job_id, url, "video", None)

        assert app.jobs[job_id]["status"] == "done"
        meta = app.cache.read_meta(url)
        assert meta.get("url") == url, "meta.json should record the URL"
        assert "fetched_at" in meta, "meta.json should record fetched_at timestamp"

    def test_cache_failure_does_not_break_download(self, client, tmp_cache, monkeypatch):
        """Cache errors must be swallowed — the download itself must still succeed."""
        import app

        url = "https://youtube.com/watch?v=cachefail1"
        job_id = "cachefail01"
        app.jobs[job_id] = {"status": "downloading", "url": url, "title": "Fail Test"}

        monkeypatch.setattr(subprocess, "run", self._make_mock_run(job_id, app.DOWNLOAD_DIR))

        # Make write_file raise to simulate cache failure
        def bad_write_file(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(app.cache, "write_file", bad_write_file)

        app.run_download(job_id, url, "video", None)

        assert app.jobs[job_id]["status"] == "done", "Download should succeed even if cache write fails"


class TestIsLoopback:
    def test_loopback_ipv4(self, client):
        """Requests from test client should be considered loopback."""
        # The test client simulates 127.0.0.1
        import app
        assert app._is_loopback is not None  # function exists


class TestConfigFooter:
    def test_config_returns_info_for_loopback(self, client):
        resp = client.get("/api/config")
        data = resp.get_json()
        assert resp.status_code == 200
        assert "cache" in data
        assert "stt_host" in data
        assert "llm_host" in data


class TestSettingsEndpoint:
    def test_get_settings_returns_file_content(self, client):
        resp = client.get("/api/settings")
        data = resp.get_json()
        assert resp.status_code == 200
        assert "content" in data
        assert "path" in data
        assert "RECLIP_STT_URL" in data["content"]

    def test_post_settings_writes_file(self, client):
        new_content = "RECLIP_STT_MODEL=posted-via-api\n"
        resp = client.post("/api/settings", json={"content": new_content})
        data = resp.get_json()
        assert resp.status_code == 200
        assert data.get("ok") is True

        # Verify round-trip
        resp2 = client.get("/api/settings")
        assert "posted-via-api" in resp2.get_json()["content"]

    def test_post_missing_content_returns_error(self, client):
        resp = client.post("/api/settings", json={})
        assert resp.status_code == 400
        assert "content" in resp.get_json().get("error", "").lower()

    def test_loopback_gating(self, client):
        # Simulate non-loopback remote addr
        resp = client.get("/api/settings", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert resp.status_code == 403


class TestTTSTextCleaning:
    def test_strips_double_asterisks(self):
        from app import _clean_text_for_tts
        assert _clean_text_for_tts("This is **bold** text") == "This is bold text"
        assert _clean_text_for_tts("**Heading**") == "Heading"

    def test_converts_leading_bullet_asterisk_to_hyphen(self):
        from app import _clean_text_for_tts
        result = _clean_text_for_tts("* first item\n* second item")
        assert result == "- first item\n- second item"

    def test_converts_indented_bullet_asterisk_to_hyphen(self):
        from app import _clean_text_for_tts
        result = _clean_text_for_tts("    * nested item")
        assert result == "    - nested item"

    def test_preserves_inline_asterisks(self):
        from app import _clean_text_for_tts
        # Single asterisk mid-sentence should be left alone (italic markers
        # are less disruptive to TTS than bullet/bold and could be false
        # positives if stripped indiscriminately).
        result = _clean_text_for_tts("a *b* c")
        assert result == "a *b* c"

    def test_combined(self):
        from app import _clean_text_for_tts
        src = "**Summary**\n\n* first\n* second with **bold** inside"
        out = _clean_text_for_tts(src)
        assert "**" not in out
        assert "- first" in out
        assert "- second with bold inside" in out


class TestTTSPipelineBoundary:
    """Locks in: TTS-fed text is cleaned, but the cached on-disk text is NOT."""

    def test_speak_strips_markdown_only_for_tts_not_cache(self, client, tmp_cache, monkeypatch):
        import app
        from cache import Cache

        url = "https://youtube.com/watch?v=mdtest1"
        c = Cache(str(tmp_cache))
        # Cache a summary that contains markdown the user expects to keep
        markdown_summary = "**Heading**\n\n* first point\n* second **important** point"
        c.write_text(url, "summary.txt", markdown_summary)

        # Capture every call's text+ref so we can assert what TTS actually sees
        captured = []

        def fake_tts(*args, **kwargs):
            captured.append(kwargs.get("text", ""))
            # Return a minimal valid WAV (44-byte RIFF header is enough for the
            # concat path because we only generate one chunk for short text)
            import wave, io
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(b"\x00\x00" * 100)
            return buf.getvalue()

        monkeypatch.setattr(app, "text_to_speech", fake_tts)
        # Don't try to extract a real voice reference — speak with no clone
        monkeypatch.setattr(app, "_resolve_voice_reference", lambda u: ("", ""))

        # Run the worker synchronously so we can assert immediately
        app.jobs["t1"] = {"status": "processing", "type": "media", "url": url}
        app._run_speak("t1", url, "summary", "")

        assert app.jobs["t1"]["status"] == "done", app.jobs["t1"].get("error")

        # The on-disk summary still has markdown — not modified
        cached = c.read_text(url, "summary.txt")
        assert cached == markdown_summary
        assert "**" in cached
        assert "* first point" in cached

        # But what we sent to TTS has no ** and bullets are converted to '-'
        assert captured, "text_to_speech was never called"
        joined = "\n".join(captured)
        assert "**" not in joined
        assert "- first point" in joined
        assert "- second important point" in joined


class TestTTSChunking:
    def test_short_text_single_chunk(self):
        from app import _chunk_text_for_tts
        chunks = _chunk_text_for_tts("Just a short sentence.")
        assert chunks == ["Just a short sentence."]

    def test_strips_metadata_header(self):
        from app import _chunk_text_for_tts
        text = "=== Video Metadata ===\nTitle: Foo\n=== Transcript ===\n\nHello world."
        chunks = _chunk_text_for_tts(text)
        assert len(chunks) == 1
        assert "Metadata" not in chunks[0]
        assert chunks[0] == "Hello world."

    def test_cleans_markdown_before_chunking(self):
        from app import _chunk_text_for_tts
        chunks = _chunk_text_for_tts("**Bold** then * bullet")
        joined = "\n".join(chunks)
        assert "**" not in joined

    def test_long_paragraph_splits_at_sentences(self):
        from app import _chunk_text_for_tts
        sentences = ["This is sentence number {}.".format(i) for i in range(20)]
        text = " ".join(sentences)
        chunks = _chunk_text_for_tts(text, max_chars=80)
        assert len(chunks) > 1
        for c in chunks:
            assert len(c) <= 80


class TestServiceEndpoints:
    def test_status_returns_shape(self, client):
        resp = client.get("/api/service")
        assert resp.status_code == 200
        data = resp.get_json()
        for key in ("platform", "supported", "installed", "running", "service_path"):
            assert key in data

    def test_status_loopback_gated(self, client):
        resp = client.get("/api/service", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert resp.status_code == 403

    def test_install_loopback_gated(self, client):
        resp = client.post("/api/service/install", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert resp.status_code == 403

    def test_uninstall_loopback_gated(self, client):
        resp = client.post("/api/service/uninstall", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert resp.status_code == 403

    def test_status_includes_running_as_service_flag(self, client):
        """UI uses this flag to pick the right button labels."""
        resp = client.get("/api/service")
        data = resp.get_json()
        assert "is_running_as_service" in data
        assert isinstance(data["is_running_as_service"], bool)


class TestServerLog:
    """A minimal stderr logger so long-running ops produce visible feedback
    in the terminal beyond Werkzeug's per-request lines."""

    def test_log_emits_to_stderr_with_tag_and_timestamp(self, capsys):
        import app, re
        app._log("summarize", "started for url=https://example.com")
        captured = capsys.readouterr()
        assert "[summarize]" in captured.err
        assert "started for url=https://example.com" in captured.err
        # HH:MM:SS prefix in brackets
        assert re.search(r"\[\d{2}:\d{2}:\d{2}\]", captured.err)

    def test_log_does_not_pollute_stdout(self, capsys):
        import app
        app._log("test", "stderr only")
        captured = capsys.readouterr()
        assert captured.out == ""

    def test_log_handles_format_args(self, capsys):
        """_log accepts %-style formatting like logging.info."""
        import app
        app._log("transcribe", "duration=%.1fs chars=%d", 12.34, 5678)
        err = capsys.readouterr().err
        assert "duration=12.3s" in err
        assert "chars=5678" in err


class TestRestartEndpoint:
    """POST /api/restart schedules a clean process exit. Loopback-only.
    Under launchd/systemd the supervisor respawns the process. Under
    foreground `python app.py` the server just dies."""

    def test_restart_loopback_gated(self, client):
        resp = client.post("/api/restart", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert resp.status_code == 403

    def test_restart_schedules_exit(self, client, monkeypatch):
        """Endpoint must respond before the exit fires (so the browser sees
        the 202), and the exit must actually be scheduled."""
        import app

        scheduled = []

        def fake_schedule_exit(delay):
            scheduled.append(delay)

        monkeypatch.setattr(app, "_schedule_self_exit", fake_schedule_exit)

        resp = client.post("/api/restart")
        assert resp.status_code == 202, resp.get_json()
        data = resp.get_json()
        assert data.get("ok") is True
        assert "is_running_as_service" in data
        # Exactly one exit was scheduled
        assert len(scheduled) == 1
        # Some non-zero delay so the response can land first
        assert scheduled[0] > 0


class TestImageInfoFlow:
    """When /api/info gets an image-host URL, it should route to gallery-dl
    and return kind=images plus an items list with locally-served URLs.
    """

    def test_info_for_instagram_returns_kind_images(self, client, tmp_cache, monkeypatch):
        """/api/info uses dump_images (metadata-only) and returns CDN URLs
        directly, so the frontend can render them without waiting on a full
        cache download. Cached download happens lazily via /api/download-all."""
        import app
        import media_extractor

        url = "https://www.instagram.com/p/dummytest/"

        def fake_dump_images(target_url, **kwargs):
            return [
                {"filename": "img1.jpg", "url": "https://cdn/img1.jpg", "width": 1080, "height": 1080},
                {"filename": "img2.jpg", "url": "https://cdn/img2.jpg", "width": 1080, "height": 1350},
            ]

        monkeypatch.setattr(media_extractor, "dump_images", fake_dump_images)
        if hasattr(app, "dump_images"):
            monkeypatch.setattr(app, "dump_images", fake_dump_images)

        resp = client.post("/api/info", json={"url": url})
        assert resp.status_code == 200
        data = resp.get_json()
        assert data.get("kind") == "images", data
        items = data.get("items") or []
        assert len(items) == 2
        # Each item should expose a CDN URL the browser can render directly
        for it in items:
            assert it.get("filename")
            assert it.get("url", "").startswith("https://cdn/")

    def test_info_for_youtube_keeps_video_flow(self, client, monkeypatch):
        """Non-image hosts must still go through yt-dlp and not return kind=images."""
        import app

        fake_yt_output = json.dumps({
            "title": "Test Video",
            "thumbnail": "http://x/thumb.jpg",
            "duration": 90,
            "uploader": "Tester",
            "formats": [
                {"format_id": "22", "height": 720, "vcodec": "h264", "tbr": 1000},
            ],
        })

        def mock_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = fake_yt_output
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        resp = client.post("/api/info", json={"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw"})
        assert resp.status_code == 200
        data = resp.get_json()
        # No kind=images escapee
        assert data.get("kind") != "images"
        # And the existing fields are still present
        assert "title" in data
        assert "formats" in data

    def test_info_keeps_dimensioned_mp4_formats_when_codecs_are_unknown(
            self, client, monkeypatch):
        """RedGifs reports codec fields as 'none' despite serving real MP4s."""
        fake_yt_output = json.dumps({
            "title": "RedGifs clip",
            "duration": 12,
            "formats": [
                {
                    "format_id": "sd", "ext": "mp4", "width": 853,
                    "height": 480, "vcodec": "none", "acodec": "none",
                },
                {
                    "format_id": "hd", "ext": "mp4", "width": 1920,
                    "height": 1080, "vcodec": "none", "acodec": "none",
                },
            ],
        })

        def mock_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = fake_yt_output
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)

        resp = client.post("/api/info", json={
            "url": "https://redgifs.com/watch/foolishforkedabyssiniancat",
        })

        assert resp.status_code == 200
        assert resp.get_json()["formats"] == [
            {"id": "hd", "label": "1080p", "height": 1080},
            {"id": "sd", "label": "480p", "height": 480},
        ]

    def test_video_format_classifier_handles_mixed_format_set(self):
        import app

        formats = {
            "unknown_mp4": {
                "ext": "mp4", "height": 480, "vcodec": "none", "acodec": "none",
            },
            "known_webm": {
                "ext": "webm", "height": 720, "vcodec": "vp9", "acodec": "opus",
            },
            "audio_only": {
                "ext": "m4a", "height": None, "vcodec": "none", "acodec": "aac",
            },
            "dimensioned_image": {
                "ext": "jpg", "height": 1080, "vcodec": "none", "acodec": "none",
            },
        }

        classified = {
            name for name, metadata in formats.items()
            if app._format_has_video(metadata)
        }

        assert classified == {"unknown_mp4", "known_webm"}


class TestMediaServe:
    def test_media_serves_cached_file(self, client, tmp_cache):
        import app
        url = "https://www.instagram.com/p/serve1/"
        # Place a file in <entry>/media/foo.jpg
        path = app.cache.entry_path(url, "media/foo.jpg")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"\xff\xd8\xff\xe0xx")
        from cache import cache_key
        h = cache_key(url)
        resp = client.get(f"/media/{h}/foo.jpg")
        assert resp.status_code == 200
        assert resp.data == b"\xff\xd8\xff\xe0xx"
        assert "image/jpeg" in (resp.content_type or "")

    def test_media_404_for_missing(self, client, tmp_cache):
        resp = client.get("/media/deadbeef/nope.jpg")
        assert resp.status_code == 404

    def test_media_blocks_path_traversal(self, client, tmp_cache):
        from cache import cache_key
        url = "https://www.instagram.com/p/trav1/"
        h = cache_key(url)
        resp = client.get(f"/media/{h}/..%2F..%2Fetc%2Fpasswd")
        # Either 404 or 400, but never 200 + /etc/passwd contents
        assert resp.status_code in (400, 404)


class TestDownloadAll:
    def test_download_all_returns_zip(self, client, tmp_cache):
        import app
        url = "https://www.instagram.com/p/zip1/"
        # Stage two media files
        for name in ("a.jpg", "b.jpg"):
            p = app.cache.entry_path(url, f"media/{name}")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b"data-" + name.encode())
        from cache import cache_key
        h = cache_key(url)
        resp = client.get(f"/api/download-all/{h}")
        assert resp.status_code == 200
        ct = resp.content_type or ""
        assert "zip" in ct.lower()
        # Verify the zip actually contains the files
        import io as _io
        import zipfile
        zf = zipfile.ZipFile(_io.BytesIO(resp.data))
        names = sorted(zf.namelist())
        assert "a.jpg" in names
        assert "b.jpg" in names

    def test_download_all_404_for_unknown(self, client, tmp_cache):
        resp = client.get("/api/download-all/deadbeef00")
        assert resp.status_code == 404


class TestTranscriptSegments:
    """_save_transcript must persist per-segment timestamps when the STT
    backend provides them — the diarization merge aligns against these."""

    def test_save_transcript_stores_segments_json(self, tmp_cache, monkeypatch):
        import app
        import json as _json
        monkeypatch.setattr(app, "_fetch_and_cache_metadata",
                            lambda u: {"title": "T", "uploader": "U"})
        url = "https://example.com/seg-test"
        segs = [{"start": 0.0, "end": 1.5, "text": "hello"},
                {"start": 2.0, "end": 4.0, "text": "world"}]
        app._save_transcript(url, "hello world", segments=segs)
        raw = app.cache.read_text(url, "transcript_segments.json")
        assert raw is not None
        assert _json.loads(raw) == segs

    def test_save_transcript_without_segments_writes_no_json(self, tmp_cache, monkeypatch):
        import app
        monkeypatch.setattr(app, "_fetch_and_cache_metadata",
                            lambda u: {"title": "T", "uploader": "U"})
        url = "https://example.com/no-seg-test"
        app._save_transcript(url, "plain text")
        assert app.cache.read_text(url, "transcript_segments.json") is None
        assert app.cache.read_text(url, "transcript.txt") is not None

    def test_save_transcript_paragraphizes_only_the_readable_raw_artifact(self, tmp_cache, monkeypatch):
        import app
        monkeypatch.setattr(app, "_fetch_and_cache_metadata",
                            lambda u: {"title": "T", "uploader": "U"})
        url = "https://example.com/paragraphized"
        first = " ".join(["one"] * 30) + "."
        second = " ".join(["two"] * 30) + "."
        third = " ".join(["three"] * 30) + "."
        segments = [
            {"start": 0.0, "end": 5.0, "text": first},
            {"start": 5.1, "end": 10.0, "text": second},
            {"start": 13.0, "end": 18.0, "text": third},
        ]

        app._save_transcript(url, f"{first} {second} {third}", segments=segments)

        saved = app.cache.read_text(url, "transcript.txt")
        assert f"{second}\n\n{third}" in saved
        assert json.loads(app.cache.read_text(url, "transcript_segments.json")) == segments


class TestDiarizeEndpoint:
    """POST /api/diarize — transcript segments × speakrs turns → named,
    diarized transcript. Diarizer + naming LLM are injected via monkeypatch."""

    URL = "https://example.com/diarize-me"
    SEGMENTS = [
        {"start": 0.0, "end": 4.0, "text": "Hello, I am Alice and this is my show."},
        {"start": 5.0, "end": 9.0, "text": "Thanks Alice, I'm Bob, happy to be here."},
        {"start": 10.0, "end": 13.0, "text": "Let's get started then."},
    ]
    TURNS = {
        "segments": [
            {"start": 0.1, "end": 4.2, "speaker": "SPEAKER_00"},
            {"start": 4.9, "end": 9.3, "speaker": "SPEAKER_01"},
            {"start": 9.8, "end": 13.1, "speaker": "SPEAKER_00"},
        ],
        "speakers": ["SPEAKER_00", "SPEAKER_01"],
    }
    NAMING_RESPONSE = json.dumps({
        "Speaker 1": {"name": "Alice", "confidence": 0.95, "evidence": "self-intro"},
        "Speaker 2": {"name": "Bob", "confidence": 0.9, "evidence": "self-intro"},
    })

    def _seed(self, app, monkeypatch):
        monkeypatch.setattr(app, "_fetch_and_cache_metadata",
                            lambda u: {"title": "Alice Show", "uploader": "alice",
                                       "url": u})
        app.cache.write_text(self.URL, "transcript.txt", "seeded",
                             meta={"url": self.URL, "title": "Alice Show"})
        app.cache.write_text(self.URL, "transcript_segments.json",
                             json.dumps(self.SEGMENTS))
        with open(app.cache.entry_path(self.URL, "audio.mp3"), "wb") as f:
            f.write(b"\x00fakeaudio")
        monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)

    def _poll(self, client, job_id):
        for _ in range(100):
            data = client.get(f"/api/status/{job_id}").get_json()
            if data["status"] != "processing":
                return data
            time.sleep(0.02)
        return data

    def test_no_url_returns_400(self, client, tmp_cache):
        resp = client.post("/api/diarize", json={})
        assert resp.status_code == 400

    def test_cached_short_circuit(self, client, tmp_cache):
        import app
        app.cache.write_text(self.URL, "transcript_diarized.txt", "Alice: cached!")
        resp = client.post("/api/diarize", json={"url": self.URL})
        data = resp.get_json()
        assert data.get("cached") is True
        assert data["text"] == "Alice: cached!"

    def test_full_pipeline_names_speakers(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app, monkeypatch)
        monkeypatch.setattr(app, "diarize_file", lambda path, **kw: self.TURNS)
        monkeypatch.setattr(app, "chat_completion", lambda **kw: self.NAMING_RESPONSE)

        resp = client.post("/api/diarize", json={"url": self.URL})
        job_id = resp.get_json()["job_id"]
        data = self._poll(client, job_id)

        assert data["status"] == "done", data.get("error")
        assert "Alice:" in data["text"]
        assert "Bob:" in data["text"]
        # A-B-A: Alice speaks first and last
        assert data["text"].index("Alice:") < data["text"].index("Bob:")

        cached = app.cache.read_text(self.URL, "transcript_diarized.txt")
        assert cached is not None and "Alice:" in cached
        spk = json.loads(app.cache.read_text(self.URL, "speakers.json"))
        assert spk["names"] == {"SPEAKER_00": "Alice", "SPEAKER_01": "Bob"}
        assert spk["labels"] == {"Speaker 1": "SPEAKER_00", "Speaker 2": "SPEAKER_01"}

    def test_naming_failure_is_nonfatal(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app, monkeypatch)
        monkeypatch.setattr(app, "diarize_file", lambda path, **kw: self.TURNS)

        def boom(**kw):
            raise RuntimeError("LLM unreachable")
        monkeypatch.setattr(app, "chat_completion", boom)

        resp = client.post("/api/diarize", json={"url": self.URL})
        data = self._poll(client, resp.get_json()["job_id"])
        assert data["status"] == "done", data.get("error")
        # Falls back to generic labels
        assert "Speaker 1:" in data["text"]
        spk = json.loads(app.cache.read_text(self.URL, "speakers.json"))
        assert spk["names"] == {}
        assert "LLM unreachable" in (spk.get("naming_error") or "")

    def test_diarizer_error_surfaces(self, client, tmp_cache, monkeypatch):
        import app
        from diarizer import DiarizerError
        self._seed(app, monkeypatch)

        def no_lib(path, **kw):
            raise DiarizerError("set RECLIP_SPEAKRS_LIB to libspeakrs_ffi")
        monkeypatch.setattr(app, "diarize_file", no_lib)

        resp = client.post("/api/diarize", json={"url": self.URL})
        data = self._poll(client, resp.get_json()["job_id"])
        assert data["status"] == "error"
        assert "RECLIP_SPEAKRS_LIB" in data["error"]


class TestSttBiasPrompt:
    """_stt_bias_prompt: when no explicit RECLIP_STT_PROMPT, bias Whisper with
    the video's own metadata so proper nouns (guest names!) transcribe right."""

    def test_explicit_prompt_wins(self):
        import app
        out = app._stt_bias_prompt({"title": "T"}, explicit_prompt="my prompt", enabled=True)
        assert out == "my prompt"

    def test_disabled_returns_empty(self):
        import app
        out = app._stt_bias_prompt({"title": "T"}, explicit_prompt="", enabled=False)
        assert out == ""

    def test_builds_from_metadata(self):
        import app
        meta = {"title": "Interview with Astead Herndon", "uploader": "The Daily",
                "description": "Astead talks to Bailey Winder about data centers."}
        out = app._stt_bias_prompt(meta, explicit_prompt="", enabled=True)
        assert "Astead Herndon" in out
        assert "Bailey Winder" in out

    def test_caps_length(self):
        import app
        meta = {"title": "T", "description": "x" * 5000}
        out = app._stt_bias_prompt(meta, explicit_prompt="", enabled=True)
        assert len(out) <= 600

    def test_empty_metadata_returns_empty(self):
        import app
        assert app._stt_bias_prompt({}, explicit_prompt="", enabled=True) == ""


class TestActionEngine:
    """_run_action_sync: the generic engine behind all LLM actions. Source
    chains resolve recursively (translate → summarize → transcript); params
    interpolate into {placeholders}; outputs land in the legacy filenames so
    the migration is byte-identical."""

    URL = "https://example.com/action-engine"

    def _seed_transcript(self, app):
        app.cache.write_text(self.URL, "transcript.txt", "the transcript",
                             meta={"url": self.URL, "title": "T"})

    def test_summarize_writes_legacy_file(self, tmp_cache, monkeypatch):
        import app
        self._seed_transcript(app)
        calls = []

        def fake_chat(**kw):
            calls.append(kw)
            return "THE SUMMARY"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        out = app._run_action_sync(self.URL, app.actions_registry.get("summarize"), {})
        assert out == "THE SUMMARY"
        assert app.cache.read_text(self.URL, "summary.txt") == "THE SUMMARY"
        assert calls[0]["user_content"] == "the transcript"
        # honors the legacy per-action endpoint config
        assert calls[0]["model"] == app.cfg["summarize_model"]

    def test_translate_chains_summarize(self, tmp_cache, monkeypatch):
        import app
        self._seed_transcript(app)

        def fake_chat(**kw):
            if "Spanish" in kw["system_prompt"]:
                return "EL RESUMEN"
            return "THE SUMMARY"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        out = app._run_action_sync(self.URL, app.actions_registry.get("translate"),
                                   {"language": "Spanish"})
        assert out == "EL RESUMEN"
        # upstream ran and cached
        assert app.cache.read_text(self.URL, "summary.txt") == "THE SUMMARY"
        # legacy translate-of-summary filename
        assert app.cache.read_text(self.URL, "summary-spanish.txt") == "EL RESUMEN"

    def test_translate_reuses_cached_summary(self, tmp_cache, monkeypatch):
        import app
        self._seed_transcript(app)
        app.cache.write_text(self.URL, "summary.txt", "CACHED SUMMARY")
        seen = []

        def fake_chat(**kw):
            seen.append(kw)
            return "OUT"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        app._run_action_sync(self.URL, app.actions_registry.get("translate"),
                             {"language": "French"})
        # only ONE chat call (translate) — summarize was served from cache
        assert len(seen) == 1
        assert seen[0]["user_content"] == "CACHED SUMMARY"

    def test_translate_passes_its_own_backend_setting_hints(self, tmp_cache, monkeypatch):
        import app
        self._seed_transcript(app)
        app.cache.write_text(self.URL, "summary.txt", "CACHED SUMMARY")
        seen = []
        monkeypatch.setattr(app, "chat_completion", lambda **kw: seen.append(kw) or "OUT")

        app._run_action_sync(self.URL, app.actions_registry.get("translate"),
                             {"language": "French"})

        assert seen[0]["model_hint"] == "RECLIP_TRANSLATE_MODEL"
        assert seen[0]["url_hint"] == "RECLIP_TRANSLATE_URL"

    def test_missing_required_param_raises(self, tmp_cache, monkeypatch):
        import app
        self._seed_transcript(app)
        monkeypatch.setattr(app, "chat_completion", lambda **kw: "X")
        with pytest.raises(RuntimeError, match="language"):
            app._run_action_sync(self.URL, app.actions_registry.get("translate"), {})

    def test_custom_action_uses_action_file_and_default_endpoint(self, tmp_cache, monkeypatch):
        import app
        from actions import Action
        self._seed_transcript(app)
        calls = []

        def fake_chat(**kw):
            calls.append(kw)
            return "CUSTOM OUT"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        custom = Action(id="tldr", name="TL;DR", source="transcript",
                        system_prompt="compress hard")
        out = app._run_action_sync(self.URL, custom, {})
        assert out == "CUSTOM OUT"
        assert app.cache.read_text(self.URL, "action-tldr.txt") == "CUSTOM OUT"
        # falls back to the summarize endpoint config for custom actions
        assert calls[0]["model"] == app.cfg["summarize_model"]

    def test_actions_json_prompt_edit_wins_over_config(self, tmp_cache, monkeypatch):
        """Precedence: user-edited actions.json prompt > RECLIP_*_PROMPT config
        > built-in default."""
        import app
        from actions import Action
        self._seed_transcript(app)
        seen = []

        def fake_chat(**kw):
            seen.append(kw)
            return "X"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        edited = Action(id="summarize", name="Summarize", source="transcript",
                        system_prompt="my custom edited prompt")
        app._run_action_sync(self.URL, edited, {})
        assert seen[0]["system_prompt"] == "my custom edited prompt"


class TestDiarizedActionLineage:
    """Shipped text actions prefer an already-cached speaker transcript, but
    keep their raw-transcript outputs as separate cache artifacts."""

    URL = "https://example.com/diarized-action-lineage"

    def _seed(self, app):
        app.cache.write_text(self.URL, "transcript.txt", "raw mixed speech",
                             meta={"url": self.URL, "title": "T"})
        app.cache.write_text(self.URL, "transcript_diarized.txt",
                             "Alice: one claim\n\nBob: a different claim")

    def test_summarize_prefers_diarized_without_overwriting_raw_summary(self, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        app.cache.write_text(self.URL, "summary.txt", "RAW SUMMARY")
        seen = []
        monkeypatch.setattr(app, "chat_completion", lambda **kw: seen.append(kw) or "SPEAKER SUMMARY")

        out = app._run_action_sync(self.URL, app.actions_registry.get("summarize"), {})

        assert out == "SPEAKER SUMMARY"
        assert seen[0]["user_content"] == "Alice: one claim\n\nBob: a different claim"
        assert app.cache.read_text(self.URL, "summary.txt") == "RAW SUMMARY"
        assert app.cache.read_text(self.URL, "summary-diarized.txt") == "SPEAKER SUMMARY"

    def test_translate_summary_builds_and_uses_diarized_summary_variant(self, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        app.cache.write_text(self.URL, "summary.txt", "RAW SUMMARY")
        seen = []

        def fake_chat(**kw):
            seen.append(kw)
            if "German" in kw["system_prompt"]:
                return "DEUTSCHE SPRECHERZUSAMMENFASSUNG"
            return "SPEAKER SUMMARY"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        out = app._run_action_sync(self.URL, app.actions_registry.get("translate"),
                                   {"language": "German"})

        assert out == "DEUTSCHE SPRECHERZUSAMMENFASSUNG"
        assert [call["user_content"] for call in seen] == [
            "Alice: one claim\n\nBob: a different claim", "SPEAKER SUMMARY",
        ]
        assert app.cache.read_text(self.URL, "summary.txt") == "RAW SUMMARY"
        assert app.cache.read_text(self.URL, "summary-diarized.txt") == "SPEAKER SUMMARY"
        assert app.cache.read_text(self.URL, "summary-diarized-german.txt") == "DEUTSCHE SPRECHERZUSAMMENFASSUNG"

    @pytest.mark.parametrize(("action_id", "params", "filename"), [
        ("summarize", {}, "summary-diarized.txt"),
        ("translate_transcript", {"language": "Spanish"}, "translation-diarized-spanish.txt"),
        ("counterargue", {}, "counterargue-diarized.txt"),
    ])
    def test_each_direct_shipped_action_prefers_diarized_transcript(
            self, tmp_cache, monkeypatch, action_id, params, filename):
        import app
        self._seed(app)
        seen = []
        monkeypatch.setattr(app, "chat_completion", lambda **kw: seen.append(kw) or "OUT")

        app._run_action_sync(self.URL, app.actions_registry.get(action_id), params)

        assert seen[0]["user_content"] == "Alice: one claim\n\nBob: a different claim"
        assert app.cache.read_text(self.URL, filename) == "OUT"


class TestActionsAPI:
    """GET /api/actions — registry listing for dynamic UI buttons.
    POST /api/action/<id> — generic job endpoint replacing per-kind routes."""

    URL = "https://example.com/actions-api"

    def test_list_actions(self, client, tmp_cache):
        resp = client.get("/api/actions")
        assert resp.status_code == 200
        data = resp.get_json()
        ids = [a["id"] for a in data["actions"]]
        assert "summarize" in ids and "translate" in ids and "counterargue" in ids
        translate = next(a for a in data["actions"] if a["id"] == "translate")
        assert translate["params"][0]["name"] == "language"
        assert translate["params"][0]["required"] is True
        assert "name" in translate and translate["name"] == "Translate Summary"
        # last_error surfaces config problems to the UI (None when healthy)
        assert "last_error" in data

    def test_run_action_job(self, client, tmp_cache, monkeypatch):
        import app
        app.cache.write_text(self.URL, "transcript.txt", "text",
                             meta={"url": self.URL})
        monkeypatch.setattr(app, "chat_completion", lambda **kw: "SUMMED")

        resp = client.post("/api/action/summarize", json={"url": self.URL})
        job_id = resp.get_json()["job_id"]
        for _ in range(100):
            data = client.get(f"/api/status/{job_id}").get_json()
            if data["status"] != "processing":
                break
            time.sleep(0.02)
        assert data["status"] == "done"
        assert data["text"] == "SUMMED"
        assert app.cache.read_text(self.URL, "summary.txt") == "SUMMED"

    def test_run_action_with_params(self, client, tmp_cache, monkeypatch):
        import app
        app.cache.write_text(self.URL, "transcript.txt", "text", meta={"url": self.URL})
        app.cache.write_text(self.URL, "summary.txt", "the summary")
        seen = []

        def fake_chat(**kw):
            seen.append(kw)
            return "TRANSLATED"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        resp = client.post("/api/action/translate",
                           json={"url": self.URL, "params": {"language": "German"}})
        job_id = resp.get_json()["job_id"]
        for _ in range(100):
            data = client.get(f"/api/status/{job_id}").get_json()
            if data["status"] != "processing":
                break
            time.sleep(0.02)
        assert data["status"] == "done"
        assert "German" in seen[0]["system_prompt"]
        assert app.cache.read_text(self.URL, "summary-german.txt") == "TRANSLATED"

    def test_cached_short_circuit(self, client, tmp_cache):
        import app
        app.cache.write_text(self.URL, "summary.txt", "CACHED")
        resp = client.post("/api/action/summarize", json={"url": self.URL})
        data = resp.get_json()
        assert data.get("cached") is True
        assert data["text"] == "CACHED"

    def test_diarized_cache_variant_wins_over_raw_cached_summary(self, client, tmp_cache):
        import app
        app.cache.write_text(self.URL, "summary.txt", "RAW SUMMARY")
        app.cache.write_text(self.URL, "transcript_diarized.txt", "Alice: context")
        app.cache.write_text(self.URL, "summary-diarized.txt", "SPEAKER SUMMARY")

        resp = client.post("/api/action/summarize", json={"url": self.URL})
        data = resp.get_json()

        assert data == {
            "cached": True,
            "text": "SPEAKER SUMMARY",
            "filename": "summary-diarized.txt",
        }

    def test_unknown_action_404(self, client, tmp_cache):
        resp = client.post("/api/action/nonexistent", json={"url": self.URL})
        assert resp.status_code == 404

    def test_no_url_400(self, client, tmp_cache):
        resp = client.post("/api/action/summarize", json={})
        assert resp.status_code == 400

    def test_missing_required_param_400(self, client, tmp_cache):
        resp = client.post("/api/action/translate", json={"url": self.URL})
        assert resp.status_code == 400
        assert "language" in resp.get_json()["error"]


class TestSpeakSourceFilename:
    """_speak_source_filename: one shared mapping from a speak 'source' token
    to its cache filename (was duplicated in two routes)."""

    def test_builtin_sources(self):
        import app
        assert app._speak_source_filename("transcript") == "transcript.txt"
        assert app._speak_source_filename("summary") == "summary.txt"
        assert app._speak_source_filename("counterargue") == "counterargue.txt"

    def test_diarized_source(self):
        import app
        assert app._speak_source_filename("diarized") == "transcript_diarized.txt"

    def test_diarized_action_variants(self):
        import app
        assert app._speak_source_filename("summary-diarized") == "summary-diarized.txt"
        assert app._speak_source_filename("translation-diarized-french") == "translation-diarized-french.txt"
        assert app._speak_source_filename("counterargue-diarized") == "counterargue-diarized.txt"

    def test_translation_prefixes(self):
        import app
        assert app._speak_source_filename("translation-spanish") == "translation-spanish.txt"
        assert app._speak_source_filename("summary-german") == "summary-german.txt"

    def test_custom_action_outputs(self):
        import app
        assert app._speak_source_filename("action-tldr") == "action-tldr.txt"

    def test_unknown_returns_none(self):
        import app
        assert app._speak_source_filename("etc-passwd") is None
        assert app._speak_source_filename("../sneaky") is None


class TestIndexRoute:
    def test_index_renders(self, client):
        """The UI itself — a missing route decorator once turned / into a 404
        while every API test stayed green. Never again."""
        resp = client.get("/")
        assert resp.status_code == 200
        assert b"<title>" in resp.data


class TestDiarizedActionSource:
    """Actions with source 'diarized' read the speaker-labeled transcript,
    running the diarize pipeline first if it isn't cached."""

    URL = "https://example.com/diarized-source"

    def test_cached_diarized_feeds_action(self, tmp_cache, monkeypatch):
        import app
        from actions import Action
        app.cache.write_text(self.URL, "transcript_diarized.txt",
                             "Alice: hi\nBob: yo", meta={"url": self.URL})
        seen = []

        def fake_chat(**kw):
            seen.append(kw)
            return "ANALYSIS"
        monkeypatch.setattr(app, "chat_completion", fake_chat)

        act = Action(id="who", name="Who", source="diarized", system_prompt="p")
        out = app._run_action_sync(self.URL, act, {})
        assert out == "ANALYSIS"
        assert seen[0]["user_content"] == "Alice: hi\nBob: yo"

    def test_missing_diarized_runs_pipeline(self, tmp_cache, monkeypatch):
        import app
        from actions import Action
        seen = []
        monkeypatch.setattr(app, "_diarize_sync",
                            lambda url: (seen.append(url), "Alice: generated")[1])
        monkeypatch.setattr(app, "chat_completion", lambda **kw: "OUT")

        act = Action(id="who", name="Who", source="diarized", system_prompt="p")
        out = app._run_action_sync(self.URL, act, {})
        assert out == "OUT"
        assert seen == [self.URL]


class TestDiarizeRetranscribes:
    """A pre-segments cache entry (transcript.txt without
    transcript_segments.json) must be RE-transcribed by the diarize pipeline —
    the cached text alone can't be aligned to speaker turns."""

    URL = "https://example.com/old-entry"

    def test_old_entry_gets_retranscribed(self, tmp_cache, monkeypatch):
        import app
        app.cache.write_text(self.URL, "transcript.txt", "old cached text",
                             meta={"url": self.URL})
        monkeypatch.setattr(app, "_fetch_and_cache_metadata",
                            lambda u: {"title": "T", "url": u})
        monkeypatch.setattr(app, "_ensure_audio",
                            lambda u: app.cache.entry_path(u, "audio.mp3"))
        stt_calls = []

        def fake_stt(**kw):
            stt_calls.append(kw)
            return {"text": "fresh text",
                    "segments": [{"start": 0.0, "end": 2.0, "text": "fresh text"}]}
        monkeypatch.setattr(app, "llm_transcribe", fake_stt)
        monkeypatch.setattr(app, "diarize_file", lambda p, **kw: {
            "segments": [{"start": 0.0, "end": 2.0, "speaker": "SPEAKER_00"}],
            "speakers": ["SPEAKER_00"]})
        monkeypatch.setattr(app, "chat_completion", lambda **kw: "{}")

        out = app._diarize_sync(self.URL)
        assert len(stt_calls) == 1, "must re-run STT to obtain segments"
        assert "fresh text" in out


class TestPlaylistEntriesAdapter:
    """playlist_entries is the shared yt-dlp flat-playlist adapter for the route and CLI."""

    def _fake_run(self, monkeypatch, returncode, stdout, stderr=""):
        calls = []

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)

            class FakeResult:
                pass
            r = FakeResult()
            r.returncode, r.stdout, r.stderr = returncode, stdout, stderr
            return r

        monkeypatch.setattr(subprocess, "run", mock_run)
        return calls

    def test_returns_entries_in_order_and_drops_urlless_and_garbage_lines(self, monkeypatch):
        import app
        calls = self._fake_run(monkeypatch, 0,
            '{"title": "A", "url": "https://y/a", "duration": 5}\n'
            'not json\n'
            '{"title": "No url"}\n'
            '{"title": "B", "webpage_url": "https://y/b"}\n')

        entries = app.playlist_entries("https://y/list")

        assert [(e["title"], e["url"]) for e in entries] == [("A", "https://y/a"), ("B", "https://y/b")]
        assert calls[0][:3] == ["yt-dlp", "-j", "--flat-playlist"]

    def test_raises_last_stderr_line_on_failure(self, monkeypatch):
        import app
        self._fake_run(monkeypatch, 1, "", "warning\nERROR: not a playlist\n")
        with pytest.raises(RuntimeError, match="ERROR: not a playlist"):
            app.playlist_entries("https://y/x")


class TestDiarizeUrlCacheFirst:
    def test_returns_cached_diarized_text_without_rerunning_pipeline(self, monkeypatch):
        """Matches the web route: a finished diarization is reused, so a CLI
        playlist resumed after a crash does not redo diarization + naming."""
        import app
        url = "https://example.com/cached-diarized"
        app.cache.write_text(url, "transcript_diarized.txt", "Alice: hi")

        def boom(_url):
            raise AssertionError("pipeline rerun")
        monkeypatch.setattr(app, "_diarize_sync", boom)

        assert app.diarize_url(url) == "Alice: hi"


class TestExtractedAudioMustHaveAStream:
    """2026-10-10: YouTube served a video-only source; the M4A remux 'succeeded'
    with a 257-byte file holding no audio, and STT failed downstream with
    'No audio streams found in file'. Extraction must validate its output."""

    def _fake_ffmpeg(self, monkeypatch, valid_outputs):
        import app
        calls = []

        def mock_run(cmd, *args, **kwargs):
            calls.append(cmd)
            with open(cmd[-2], "wb") as f:
                f.write(b"header only")

            class R:
                returncode = 0
                stdout = ""
                stderr = ""
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)
        monkeypatch.setattr(app, "_audio_file_is_valid",
                            lambda p: any(p.endswith(s) for s in valid_outputs))
        return calls

    def test_streamless_copies_raise_and_publish_nothing(self, tmp_cache, monkeypatch):
        import app
        source = tmp_cache / "source.mp4"
        source.write_bytes(b"video only")
        self._fake_ffmpeg(monkeypatch, valid_outputs=())

        with pytest.raises(RuntimeError, match="no readable audio stream"):
            app._extract_audio_track(str(source), str(tmp_cache / "audio.m4a"), "mp4a.40.2")

        assert sorted(p.name for p in tmp_cache.iterdir()) == ["source.mp4"]

    def test_streamless_copy_tries_matroska_without_reencoding(self, tmp_cache, monkeypatch):
        import app
        source = tmp_cache / "source.mp4"
        source.write_bytes(b"odd container")
        calls = self._fake_ffmpeg(monkeypatch, valid_outputs=(".partial.mka",))

        out = app._extract_audio_track(str(source), str(tmp_cache / "audio.m4a"), "mp4a.40.2")

        assert out == str(tmp_cache / "audio.mka")
        assert all("copy" in command for command in calls)
        assert not (tmp_cache / "audio.m4a").exists()

    def test_valid_copy_is_published_unchanged(self, tmp_cache, monkeypatch):
        import app
        source = tmp_cache / "source.mp4"
        source.write_bytes(b"good")
        calls = self._fake_ffmpeg(monkeypatch, valid_outputs=(".partial.m4a",))

        out = app._extract_audio_track(str(source), str(tmp_cache / "audio.m4a"), "mp4a.40.2")

        assert out == str(tmp_cache / "audio.m4a")
        assert len(calls) == 1


@pytest.mark.real_stt_upload
class TestSttUploadSizeCap:
    """Both transcription entry points share the lossless upload-size adapter.

    Chunk boundaries, size validation and merging are tested in test_transcription_chunks.
    """

    URL = "https://example.com/long-talk"

    def test_small_audio_uses_original_and_passes_upload_cap(self, tmp_cache, monkeypatch):
        import app
        path = app.cache.entry_path(self.URL, "audio.webm")
        with open(path, "wb") as stream:
            stream.write(b"native packets")
        monkeypatch.setattr(app, "_ensure_audio", lambda u: path)
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})
        seen = []
        monkeypatch.setattr(app, "llm_transcribe",
                            lambda **kw: seen.append(kw["audio_path"]) or {"text": "native"})
        assert app._transcribe_audio(self.URL)["text"] == "native"
        assert seen == [path]

    def test_diarize_transcribes_the_upload_path(self, tmp_cache, monkeypatch):
        import app
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {"title": "T"})
        monkeypatch.setattr(app, "_ensure_audio", lambda u: "/big/audio.m4a")
        monkeypatch.setattr(app, "transcribe_preserving_audio",
                            lambda p, transcribe, **kw: transcribe("/chunk/audio.webm"))
        seen = []

        def fake_stt(**kw):
            seen.append(kw["audio_path"])
            return {"text": "t", "segments": [{"start": 0.0, "end": 1.0, "text": "t"}]}
        monkeypatch.setattr(app, "llm_transcribe", fake_stt)
        monkeypatch.setattr(app, "diarize_file", lambda p, **kw: {
            "segments": [{"start": 0.0, "end": 1.0, "speaker": "SPEAKER_00"}],
            "speakers": ["SPEAKER_00"]})
        monkeypatch.setattr(app, "chat_completion", lambda **kw: "{}")

        app._diarize_sync(self.URL)
        assert seen == ["/chunk/audio.webm"]

    def test_plain_transcript_transcribes_the_upload_path(self, tmp_cache, monkeypatch):
        import app
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {"title": "T"})
        monkeypatch.setattr(app, "_ensure_audio", lambda u: "/big/audio.m4a")
        monkeypatch.setattr(app, "transcribe_preserving_audio",
                            lambda p, transcribe, **kw: transcribe("/chunk/audio.webm"))
        seen = []
        monkeypatch.setattr(app, "llm_transcribe",
                            lambda **kw: seen.append(kw["audio_path"]) or {"text": "t"})

        app._ensure_transcript(self.URL + "/plain")
        assert seen == ["/chunk/audio.webm"]


class TestYoutubeStubFallback:
    """2026-10-10: for NQkYeyQo4xo the android client's format 18 claimed
    ~92 MB but delivered 778 KiB with no audio packets, while the default
    client served a complete 32.6 MB M4A. A streamless android result gets
    one retry through the default client."""

    URL = "https://www.youtube.com/watch?v=stubbed"

    @pytest.mark.parametrize("workflow", ["transcription", "audio_download"])
    @pytest.mark.parametrize("failure", ["unavailable_format", "probe_timeout"])
    def test_unavailable_android_formats_retry_default_client(
            self, workflow, failure, tmp_cache, monkeypatch):
        import app

        url = "https://www.youtube.com/watch?v=7_qAsnNL1ig"
        calls = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[0] == "yt-dlp":
                if "youtube:player_client=android" in cmd:
                    if failure == "probe_timeout":
                        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
                    return subprocess.CompletedProcess(
                        cmd, 1, "", "ERROR: Requested format is not available"
                    )
                if "--simulate" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, json.dumps({"acodec": "mp4a.40.2"}), ""
                    )
                output = cmd[cmd.index("-o") + 1].replace("%(ext)s", "m4a")
            else:
                output = cmd[-2]
            with open(output, "wb") as f:
                f.write(b"complete audio")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(subprocess, "run", run)
        if workflow == "transcription":
            assert os.path.isfile(app._ensure_audio(url))
        else:
            app.jobs["formatretry"] = {"status": "downloading", "url": url}
            app.run_download("formatretry", url, "audio", None)
            assert app.jobs["formatretry"]["status"] == "done"

        payloads = [c for c in calls if c[0] == "yt-dlp" and "--simulate" not in c]
        assert len(payloads) == 1
        assert "--extractor-args" not in payloads[0]

    def _mock(self, monkeypatch, default_client_works=True):
        import app
        downloads = []
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})

        def mock_run(cmd, *args, **kwargs):
            class R:
                returncode = 0
                stdout = ""
                stderr = ""
            android = "youtube:player_client=android" in cmd
            if cmd[0] == "yt-dlp" and "--simulate" in cmd:
                R.stdout = json.dumps({"acodec": "mp4a.40.2"})
            elif cmd[0] == "yt-dlp":
                downloads.append(cmd)
                source = app.cache.entry_path(self.URL, "audio_source.mp4")
                payload = b"" if android or not default_client_works else b"real audio"
                with open(source, "wb") as f:
                    f.write(payload or b"stub")
            elif cmd[0] == "ffmpeg":
                with open(cmd[-2], "wb") as f:
                    with open(cmd[cmd.index("-i") + 1], "rb") as src:
                        data = src.read()
                    # placeholder for "has audio packets": empty when the source was a stub
                    f.write(b"" if data == b"stub" else data)
            return R()

        monkeypatch.setattr(subprocess, "run", mock_run)
        return downloads

    def test_streamless_android_download_retries_with_default_client(self, tmp_cache, monkeypatch):
        import app
        downloads = self._mock(monkeypatch)

        path = app._ensure_audio(self.URL)

        assert open(path, "rb").read() == b"real audio"
        assert "youtube:player_client=android" in downloads[0]
        assert "youtube:player_client=android" not in downloads[-1]

    def test_both_clients_streamless_raises_no_audio(self, tmp_cache, monkeypatch):
        import app
        self._mock(monkeypatch, default_client_works=False)

        with pytest.raises(RuntimeError, match="no readable audio stream"):
            app._ensure_audio(self.URL)

    def test_non_youtube_streamless_download_does_not_retry(self, tmp_cache, monkeypatch):
        import app
        self.URL = "https://example.com/clip"
        downloads = self._mock(monkeypatch, default_client_works=False)

        with pytest.raises(RuntimeError, match="no readable audio stream"):
            app._ensure_audio(self.URL)
        assert len(downloads) == 1


class TestTranscriptProfile:
    """profile_url: one LLM call per video that catalogs the account
    (experiencers, Greyson features, tags) for the Markdown corpus."""

    REPLY = '{"experiencers": ["Bri Lafferty"], "kind": "interview", "greyson": ["out-of-body"]}'

    def test_profile_sends_description_parses_and_caches(self, tmp_cache, monkeypatch):
        import app
        url = "https://example.com/profile"
        monkeypatch.setattr(app, "_video_description", lambda u: "Guest: Bri Lafferty")
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {"title": "T", "uploader": "IANDS"})
        sent = []
        monkeypatch.setattr(app, "chat_completion", lambda **kw: sent.append(kw) or self.REPLY)

        first = app.profile_url(url, "Betty: hi")
        second = app.profile_url(url, "Betty: hi")

        assert first["experiencers"] == ["Bri Lafferty"] and first["greyson"] == ["out-of-body"]
        assert second == first
        assert len(sent) == 1
        assert "description: Guest: Bri Lafferty" in sent[0]["user_content"]
        assert "uploader: IANDS" in sent[0]["user_content"]

    def test_unparseable_reply_raises_and_is_not_cached(self, tmp_cache, monkeypatch):
        import app
        url = "https://example.com/profile-bad"
        monkeypatch.setattr(app, "_video_description", lambda u: "")
        monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda u: {})
        monkeypatch.setattr(app, "chat_completion", lambda **kw: "no json here")

        with pytest.raises(ValueError):
            app.profile_url(url, "text")
        assert app.cache.read_text(url, "profile.json") is None

    def test_description_is_fetched_once_and_cached_in_metadata(self, tmp_cache, monkeypatch):
        import app
        url = "https://example.com/describe"
        app.cache._write_meta(url, {"title": "T", "url": url})
        runs = []

        def fake_run(cmd, **kw):
            runs.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"description": "About Bri"}), stderr="")
        monkeypatch.setattr(app.subprocess, "run", fake_run)

        assert app._video_description(url) == "About Bri"
        assert app._video_description(url) == "About Bri"
        assert len(runs) == 1
        assert app.cache.read_meta(url)["title"] == "T"


class TestEditablePrompts:
    """Per-video prompt edits: GET /api/prompt shows the effective {system,
    user} template with token legend; a run may carry an edited template,
    which is kept in the video's cache meta (never as a new default) and
    reused until reset. Cached outputs count only if made by the current
    template."""

    URL = "https://example.com/editable-prompt"
    CUSTOM = {"system": "Be brief.{speaker_note}", "user": "TEXT: {input}"}

    def _seed(self, app):
        app.cache.write_text(self.URL, "transcript.txt", "the transcript",
                             meta={"url": self.URL, "title": "T"})

    def _chat(self, app, monkeypatch, reply="OUT"):
        calls = []

        def fake_chat(**kw):
            calls.append(kw)
            return reply
        monkeypatch.setattr(app, "chat_completion", fake_chat)
        return calls

    def _run(self, client, body, action="summarize"):
        resp = client.post(f"/api/action/{action}", json=dict(body, url=self.URL))
        data = resp.get_json()
        if resp.status_code != 200 or "job_id" not in data:
            return resp.status_code, data
        for _ in range(100):
            status = client.get(f"/api/status/{data['job_id']}").get_json()
            if status["status"] != "processing":
                return 200, dict(status, ran=True)
            time.sleep(0.02)
        return 200, status

    def _get(self, client, key):
        return client.get("/api/prompt", query_string={"url": self.URL, "key": key}).get_json()

    def test_get_returns_default_template_and_legend(self, client, tmp_cache):
        import app
        data = self._get(client, "translate")
        assert data["overridden"] is False
        assert data["template"] == {"system": app.actions_registry.get("translate").system_prompt
                                    + "{speaker_note}", "user": "{input}"}
        assert data["template"] == data["default"]
        assert [t["name"] for t in data["tokens"]] == ["input", "speaker_note", "language"]

    def test_unknown_key_is_404(self, client, tmp_cache):
        resp = client.get("/api/prompt", query_string={"url": self.URL, "key": "nope"})
        assert resp.status_code == 404

    def test_edited_prompt_runs_is_kept_for_the_video_and_not_as_default(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        calls = self._chat(app, monkeypatch)

        status, data = self._run(client, {"prompt": self.CUSTOM})

        assert data["status"] == "done", data
        assert calls[0]["system_prompt"] == "Be brief."
        assert calls[0]["user_content"] == "TEXT: the transcript"
        assert self._get(client, "summarize")["template"] == self.CUSTOM
        assert self._get(client, "summarize")["overridden"] is True
        assert app.actions_registry.get("summarize").system_prompt == actions.DEFAULT_SUMMARIZE_PROMPT
        other = client.get("/api/prompt", query_string={"url": "https://example.com/other", "key": "summarize"})
        assert other.get_json()["overridden"] is False

    def test_edit_bypasses_stale_cache_then_one_click_reuses_it(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        app.cache.write_text(self.URL, "summary.txt", "DEFAULT SUMMARY")
        calls = self._chat(app, monkeypatch, reply="CUSTOM SUMMARY")

        _, data = self._run(client, {"prompt": self.CUSTOM})
        assert data.get("ran") and data["text"] == "CUSTOM SUMMARY"

        _, data = self._run(client, {})
        assert data == {"cached": True, "text": "CUSTOM SUMMARY", "filename": "summary.txt"}
        assert len(calls) == 1

    def test_override_is_used_when_the_engine_runs_without_a_prompt(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        calls = self._chat(app, monkeypatch)
        self._run(client, {"prompt": self.CUSTOM})

        app._run_action_sync(self.URL, app.actions_registry.get("summarize"), {})
        assert calls[-1]["system_prompt"] == "Be brief."

    def test_reset_restores_default_and_invalidates_custom_output(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        calls = self._chat(app, monkeypatch)
        self._run(client, {"prompt": self.CUSTOM})

        resp = client.delete("/api/prompt", json={"url": self.URL, "key": "summarize"})
        assert resp.status_code == 200
        assert self._get(client, "summarize")["overridden"] is False

        _, data = self._run(client, {})
        assert data.get("ran")
        assert calls[-1]["system_prompt"] == actions.DEFAULT_SUMMARIZE_PROMPT

    def test_submitting_the_default_stores_no_override(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        self._chat(app, monkeypatch)
        default = self._get(client, "summarize")["default"]

        self._run(client, {"prompt": default})
        assert self._get(client, "summarize")["overridden"] is False
        assert "summarize" not in app.cache.read_meta(self.URL).get("prompt_overrides", {})

    def test_unknown_tokens_are_rejected_before_running(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        calls = self._chat(app, monkeypatch)

        status, data = self._run(client, {"prompt": {"system": "x {inptu}", "user": "{input} {langauge}"}})
        assert status == 400
        assert "{inptu}" in data["error"] and "{langauge}" in data["error"]
        assert calls == []

    def test_translate_param_token_fills_from_params(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app)
        app.cache.write_text(self.URL, "summary.txt", "the summary")
        calls = self._chat(app, monkeypatch)

        self._run(client, {"params": {"language": "Spanish"},
                           "prompt": {"system": "To {language}.", "user": "{input}"}}, action="translate")
        assert calls[0]["system_prompt"] == "To Spanish."
        assert calls[0]["user_content"] == "the summary"


class TestEditableSpeakerPrompt:
    """The diarize speaker-naming prompt is editable the same way."""

    URL = TestDiarizeEndpoint.URL
    TURNS = TestDiarizeEndpoint.TURNS
    NAMING_RESPONSE = TestDiarizeEndpoint.NAMING_RESPONSE
    SEGMENTS = TestDiarizeEndpoint.SEGMENTS
    _seed = TestDiarizeEndpoint._seed
    _poll = TestDiarizeEndpoint._poll

    def test_get_speakers_template(self, client, tmp_cache):
        import prompt_templates
        data = client.get("/api/prompt", query_string={"url": self.URL, "key": "speakers"}).get_json()
        assert data["template"] == prompt_templates.naming_template()
        assert "transcript" in [t["name"] for t in data["tokens"]]

    def test_edited_naming_prompt_reruns_and_is_kept(self, client, tmp_cache, monkeypatch):
        import app
        self._seed(app, monkeypatch)
        app.cache.write_text(self.URL, "transcript_diarized.txt", "stale")
        monkeypatch.setattr(app, "diarize_file", lambda path, **kw: self.TURNS)
        calls = []
        monkeypatch.setattr(app, "chat_completion",
                            lambda **kw: calls.append(kw) or self.NAMING_RESPONSE)
        prompt = {"system": "Name them. Show is {title}.", "user": "{transcript}"}

        resp = client.post("/api/diarize", json={"url": self.URL, "prompt": prompt})
        data = self._poll(client, resp.get_json()["job_id"])

        assert data["status"] == "done", data.get("error")
        assert calls[0]["system_prompt"] == "Name them. Show is Alice Show."
        assert calls[0]["user_content"].startswith("Speaker 1:")
        again = client.post("/api/diarize", json={"url": self.URL}).get_json()
        assert again["cached"] is True and "Alice:" in again["text"]
        assert app.diarize_url(self.URL) == again["text"]
