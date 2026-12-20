"""Regression contracts for the browser-side interaction template."""
from pathlib import Path
from html.parser import HTMLParser
import subprocess


TEMPLATE_PATH = Path(__file__).parents[1] / "templates" / "index.html"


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
    response = client.get("/")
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
