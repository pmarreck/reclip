"""Regression contracts for the browser-side interaction template."""
from html.parser import HTMLParser
import os
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jinja2 import FileSystemLoader


TEMPLATE_PATH = Path(__file__).parents[1] / "templates" / "index.html"


def render_after_upgrade(client):
    """Keep one Flask worker warm across a checkout update, as launchd does."""
    app = client.application
    with (
        TemporaryDirectory() as checkout,
        patch.object(app, "jinja_loader", FileSystemLoader(checkout)),
        patch.object(app, "jinja_env", app.create_jinja_environment()),
    ):
        index = Path(checkout) / "index.html"
        index.write_text('<script src="/static/retired.js"></script>')
        stamp = index.stat().st_mtime_ns
        assert b"retired.js" in client.get("/").data
        previous = client.get("/api/version").get_json()["version"]
        with patch.object(app, "root_path", checkout):
            static = Path(checkout) / "static"
            static.mkdir()
            (static / "retired.js").write_text("/* old client */")
            assert client.get("/static/retired.js").status_code == 200

        # Two revisions can have the same mtime on a coarse filesystem.
        index.write_bytes(TEMPLATE_PATH.read_bytes())
        os.utime(index, ns=(stamp, stamp))
        assert client.get("/static/retired.js").status_code == 404
        response = client.get("/")
        assert response.status_code == 200
        assert b"retired.js" not in response.data, "Flask served the pre-update page"
        assert client.get("/api/version").get_json()["version"] != previous
        return response


def test_rendered_browser_javascript_parses(client):
    class Scripts(HTMLParser):
        def __init__(self):
            super().__init__()
            self.in_script = False
            self.parts = []

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                self.in_script = True

        def handle_endtag(self, tag):
            if tag == "script":
                self.in_script = False

        def handle_data(self, data):
            if self.in_script:
                self.parts.append(data)

    scripts = Scripts()
    response = client.get("/")
    assert response.status_code == 200
    scripts.feed(response.get_data(as_text=True))
    assert scripts.parts
    result = subprocess.run(["node", "--check"], input="\n".join(scripts.parts),
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_optimized_workspace_served_by_flask(client):
    """Exercise the release URLs. Elm and Chromium cover the interactions."""
    assert_workspace_assets(client, client.get("/"))


def test_workspace_after_checkout_update(client):
    assert_workspace_assets(client, render_after_upgrade(client))


def test_previous_worker_can_still_render_updated_template(client):
    # A checkout update may reach the template before the server restarts.
    from flask import render_template

    with client.application.test_request_context("/"):
        html = render_template("index.html")
        assert 'flags:""' in html and 'src="/static/Main.js' in html


def test_iphone_home_screen(client):
    html = client.get("/").get_data(as_text=True)
    assert 'rel="manifest" href="/static/app.webmanifest"' in html
    assert 'name="apple-mobile-web-app-capable" content="yes"' in html
    assert 'name="apple-mobile-web-app-title" content="ReClip+"' in html
    assert 'rel="apple-touch-icon" href="/static/icon-180.png"' in html
    manifest = client.get("/static/app.webmanifest")
    assert manifest.mimetype == "application/manifest+json"
    data = manifest.get_json()
    assert data["name"] == data["short_name"] == "ReClip+"
    assert data["id"] == data["start_url"] == data["scope"] == "/"
    assert data["display"] == "standalone"
    assert {icon["sizes"] for icon in data["icons"]} >= {"192x192", "512x512"}
    for size in (180, 192, 512):
        path = f"/static/icon-{size}.png"
        if size != 180:
            assert {"src": path, "sizes": f"{size}x{size}", "type": "image/png"} in data["icons"]
        icon = client.get(path)
        assert icon.mimetype == "image/png"
        assert struct.unpack(">II", icon.data[16:24]) == (size, size)


def test_update_check_tracks_served_code(client, tmp_path, monkeypatch):
    remote = {"REMOTE_ADDR": "192.0.2.1"}

    def version():
        response = client.get("/api/version", environ_overrides=remote)
        assert response.status_code == 200 and response.cache_control.no_store
        assert list(response.get_json()) == ["version"]
        return response.get_json()["version"]

    original = version()
    page = client.get("/")
    assert page.cache_control.no_store
    assert f'flags:"{original}"' in page.get_data(as_text=True)
    static = tmp_path / "static"
    shutil.copytree(client.application.static_folder, static, copy_function=shutil.copyfile)
    monkeypatch.setattr(client.application, "_static_folder", str(static))
    assert version() == original
    for filename in ("Main.js", "device.js", "app.webmanifest"):
        previous = version()
        path = static / filename
        stamp = path.stat().st_mtime_ns
        path.write_bytes(path.read_bytes() + b" ")
        os.utime(path, ns=(stamp, stamp))
        assert version() != previous
        assert f'flags:"{version()}"' in client.get("/").get_data(as_text=True)


def assert_workspace_assets(client, response):
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="reclip"' in html
    assert "bin/reclip --help" in html
    assert "Elm.Main.init" in html
    assert "onclick=" not in html
    assert "new EventSource(" not in html
    version = client.get("/api/version").get_json()["version"]
    for name in ("Main.js", "device.js"):
        path = f"/static/{name}?v={version}"
        assert f'src="{path}"' in html
        asset = client.get(path)
        assert asset.status_code == 200
        assert asset.data == (TEMPLATE_PATH.parents[1] / "static" / name).read_bytes()
        assert b"new EventSource(" not in asset.data
        result = subprocess.run(["node", "--check"], input=asset.data,
                                capture_output=True, timeout=10)
        assert result.returncode == 0, result.stderr
