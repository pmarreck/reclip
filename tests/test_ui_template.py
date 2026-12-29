"""Regression contracts for the browser-side interaction template."""
from html.parser import HTMLParser
import os
from pathlib import Path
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
        with patch.object(app, "root_path", checkout):
            static = Path(checkout) / "static"
            static.mkdir()
            (static / "retired.js").write_text("/* old client */")
            assert b"retired.js" in client.get("/").data
            assert client.get("/static/retired.js").status_code == 200

        # Two revisions can have the same mtime on a coarse filesystem.
        index.write_bytes(TEMPLATE_PATH.read_bytes())
        os.utime(index, ns=(stamp, stamp))
        assert client.get("/static/retired.js").status_code == 404
        response = client.get("/")
        assert response.status_code == 200
        assert b"retired.js" not in response.data, "Flask served the pre-update page"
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


def assert_workspace_assets(client, response):
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="reclip"' in html
    assert "bin/reclip --help" in html
    assert "Elm.Main.init" in html
    assert "onclick=" not in html
    assert "new EventSource(" not in html
    for name in ("Main.js", "device.js"):
        path = f"/static/{name}"
        assert f'src="{path}"' in html
        asset = client.get(path)
        assert asset.status_code == 200
        assert asset.data == (TEMPLATE_PATH.parents[1] / "static" / name).read_bytes()
        assert b"new EventSource(" not in asset.data
        result = subprocess.run(["node", "--check"], input=asset.data,
                                capture_output=True, timeout=10)
        assert result.returncode == 0, result.stderr
