"""Deterministic filesystem work for loading the workspace, including on macOS."""
from collections import Counter
import json
import os
from pathlib import Path

import pytest


# @big_o {"function":"test_cache_work.test_workspace_scan","id":"workspace_scan","n":"fixture entries","work":"directory visits","model":"O(n)"}
@pytest.mark.parametrize("local", [False, True])
def test_workspace_scan(client, tmp_cache, monkeypatch, local):
    """Each tree has one root and exactly two directories per entry."""
    reads = Counter()
    for name in ("listdir", "scandir"):
        original = getattr(os, name)

        def count(path=".", *args, original=original, **kwargs):
            if isinstance(path, (str, Path)) and Path(path).is_relative_to(tmp_cache):
                reads[Path(path)] += 1
            return original(path, *args, **kwargs)

        monkeypatch.setattr(os, name, count)
    expected = {tmp_cache}
    size = 0
    previous = 0
    for n in (8, 16, 32, 64):
        for i in range(previous, n):
            entry = tmp_cache / f"{i:064x}"
            gallery = entry / "media"
            gallery.mkdir(parents=True)
            expected.update((entry, gallery))
            meta = json.dumps({"title": str(i), "last_accessed": i, "url": f"https://fixture.invalid/{i}"})
            (entry / "meta.json").write_text(meta)
            (entry / "audio.opus").write_bytes(b"x" * 8192)
            (gallery / "one.png").write_bytes(b"y" * 2048)
            size += len(meta) + 10240
        reads.clear()
        response = client.get("/api/cache/entries?workspace=1", environ_overrides={
            "REMOTE_ADDR": "127.0.0.1" if local else "192.0.2.1"
        })
        data = response.get_json()
        assert [e["title"] for e in data["entries"]] == [str(i) for i in reversed(range(n))]
        assert all(e["audio_format"] == "opus" and e["media_files"] == ["one.png"] for e in data["entries"])
        # Check each directory, so an extra pass cannot hide behind linear growth.
        assert reads == Counter(expected)
        assert sum(reads.values()) - 1 == 2 * n
        assert data["stats"]["used_mb"] == round(size / 1048576, 2)
        assert data["stats"]["disk_free_mb"] > 0
        if local:
            assert data["config"]["cache"]["entry_count"] == n
            assert data["config"]["cache"]["location"] == str(tmp_cache)
        else:
            assert data["config"] is None
            assert set(data["stats"]) == {"used_mb", "disk_free_mb"}
        previous = n


def test_workspace_reports_current_files_without_stale_totals(client, tmp_cache):
    root = tmp_cache / ("a" * 64)
    root.mkdir()
    (tmp_cache / "extra").write_bytes(b"x" * 16384)
    (root / "meta.json").write_text("{")
    media = root / "media"
    deep = media / "extra"
    deep.mkdir(parents=True)
    (deep / "part").write_bytes(b"x" * 65536)
    for i in range(105):
        (media / str(i)).touch()
    for size in (1024, 65536):
        (root / "video.webm").write_bytes(b"z" * size)
        data = client.get("/api/cache/entries?workspace=1").get_json()
        [entry] = data["entries"]
        assert entry["size_mb"] == round((size + 65537) / 1048576, 3)
        assert entry["media_count"] == 105 and len(entry["media_files"]) == 100
        assert data["stats"]["used_mb"] == round((size + 65537 + 16384) / 1048576, 2)
        assert data["entries"] == client.get("/api/cache/entries").get_json()["entries"]
        assert data["stats"]["used_mb"] == client.get("/api/cache/stats").get_json()["used_mb"]
