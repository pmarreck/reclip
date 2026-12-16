"""Coordinate racing workers with events so regressions need no timing sleeps."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


def test_metadata_readers_never_see_a_half_written_document(tmp_path, monkeypatch):
    import cache as cache_module

    cache = cache_module.Cache(str(tmp_path))
    url = "https://example.com/atomic"
    cache._write_meta(url, {"title": "original"})
    writing = threading.Event()
    release = threading.Event()
    original_dump = json.dump

    def paused_dump(*args, **kwargs):
        writing.set()
        assert release.wait(5)
        return original_dump(*args, **kwargs)

    monkeypatch.setattr(cache_module.json, "dump", paused_dump)
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(cache._write_meta, url, {"uploader": "channel"})
        try:
            assert writing.wait(5)
            visible = json.loads(Path(cache.entry_path(url, "meta.json")).read_text())
            assert visible["title"] == "original"
        finally:
            release.set()
        writer.result(timeout=5)
    assert cache.read_meta(url)["uploader"] == "channel"


@pytest.mark.parametrize("artifact", ["audio", "transcript"])
def test_same_video_requests_reuse_the_first_workers_artifact(
        artifact, tmp_cache, monkeypatch):
    import app

    url = "https://example.com/shared"
    started = threading.Event()
    release = threading.Event()
    second_attempt = threading.Event()
    calls = []
    original_lock = app.cache.work_lock

    def observed_lock(key):
        if threading.current_thread().name.startswith("second"):
            second_attempt.set()
        return original_lock(key)

    monkeypatch.setattr(app.cache, "work_lock", observed_lock)
    monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda _url: {})

    def download(_url, _template, path, **kwargs):
        calls.append(_url)
        started.set()
        assert release.wait(5)
        Path(path).write_bytes(b"complete audio")
        return path

    def transcribe(_url):
        calls.append(_url)
        started.set()
        assert release.wait(5)
        return {"text": "complete transcript"}

    monkeypatch.setattr(app, "_download_audio_from_video_source", download)
    monkeypatch.setattr(app, "_audio_file_is_valid", lambda path: True)
    monkeypatch.setattr(app, "_transcribe_audio", transcribe)
    operation = app._ensure_audio if artifact == "audio" else app._ensure_transcript

    with ThreadPoolExecutor(1, thread_name_prefix="first") as first_pool, \
            ThreadPoolExecutor(1, thread_name_prefix="second") as second_pool:
        first = first_pool.submit(operation, url)
        try:
            assert started.wait(5)
            second = second_pool.submit(operation, url)
            assert second_attempt.wait(5)
        finally:
            release.set()
        assert first.result(timeout=5) == second.result(timeout=5)
    assert calls == [url]


def test_different_videos_can_acquire_audio_concurrently(tmp_cache, monkeypatch):
    import app

    both_downloading = threading.Barrier(2)
    monkeypatch.setattr(app, "_fetch_and_cache_metadata", lambda _url: {})

    def download(_url, _template, path, **kwargs):
        both_downloading.wait(timeout=5)
        Path(path).write_bytes(b"complete audio")
        return path

    monkeypatch.setattr(app, "_download_audio_from_video_source", download)
    urls = ["https://example.com/first", "https://example.com/second"]
    with ThreadPoolExecutor(2) as pool:
        paths = list(pool.map(app._ensure_audio, urls))
    assert len(set(paths)) == 2
    assert [Path(path).read_bytes() for path in paths] == [b"complete audio"] * 2


@pytest.mark.parametrize("operation", ["download", "transcribe", "action", "diarize"])
def test_job_completion_publishes_its_result_before_done(
        operation, tmp_cache, monkeypatch):
    import app

    snapshots = []

    class ObservedJob(dict):
        def __setitem__(self, key, value):
            if key == "status" and value == "done":
                snapshots.append(dict(self))
            super().__setitem__(key, value)

    job = ObservedJob(status="processing")
    app.jobs["publish"] = job
    url = "https://example.com/publish"
    if operation == "download":
        app._complete_download_job(job, "/example/video.mp4")
    elif operation == "transcribe":
        monkeypatch.setattr(app, "_ensure_transcript", lambda _url: "transcript")
        app._run_transcribe("publish", url)
    elif operation == "diarize":
        monkeypatch.setattr(app, "_diarize_sync", lambda _url: "diarized")
        app._run_diarize("publish", url)
    else:
        monkeypatch.setattr(app, "_run_action_sync", lambda *args: "summary")
        app._run_action_job(
            "publish", url, app._action_or_builtin("summarize"), {}, app.RAW_SOURCE
        )
    assert len(snapshots) == 1
    assert snapshots[0].get("filename")
    assert snapshots[0].get("file" if operation == "download" else "text")


def test_two_background_actions_leave_the_http_api_responsive(tmp_cache, monkeypatch):
    import app

    both_started = threading.Barrier(3)
    release = threading.Event()
    workers = []
    thread_type = threading.Thread

    def thread(*args, **kwargs):
        worker = thread_type(*args, **kwargs)
        workers.append(worker)
        return worker

    def action(*args):
        both_started.wait(timeout=5)
        assert release.wait(5)
        return "summary"

    monkeypatch.setattr(app.threading, "Thread", thread)
    monkeypatch.setattr(app, "_run_action_sync", action)
    with app.app.test_client() as client:
        ids = []
        try:
            for url in ["https://example.com/first", "https://example.com/second"]:
                response = client.post("/api/action/summarize", json={"url": url})
                assert response.status_code == 200
                ids.append(response.get_json()["job_id"])
            both_started.wait(timeout=5)
            assert [client.get(f"/api/status/{job}").get_json()["status"] for job in ids] == [
                "processing", "processing",
            ]
            assert client.get("/api/actions").status_code == 200
        finally:
            release.set()
            for worker in workers:
                worker.join(timeout=5)
        assert [app.jobs[job]["text"] for job in ids] == ["summary", "summary"]


@pytest.mark.parametrize("kind", ["text", "media"])
def test_failed_cache_publication_keeps_previous_artifact(kind, tmp_path, monkeypatch):
    import cache as cache_module

    cache = cache_module.Cache(str(tmp_path / "cache"))
    url = "https://example.com/retain"
    cache.write_text(url, "artifact", "original")
    source = tmp_path / "replacement"
    source.write_text("replacement")

    def fail_replace(*args):
        raise OSError("publication failed")

    monkeypatch.setattr(cache_module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="publication failed"):
        if kind == "text":
            cache.write_text(url, "artifact", "replacement")
        else:
            cache.write_file(url, "artifact", str(source))
    target = Path(cache.entry_path(url, "artifact"))
    assert target.read_text() == "original"
    assert not list(target.parent.glob(".reclip-*"))
