"""Run the browser poller's behavioral tests as part of the complete suite."""
import subprocess
from pathlib import Path


def test_browser_job_status_contracts():
    root = Path(__file__).parents[1]
    result = subprocess.run(
        ["node", "--test", "tests/job_status.test.cjs"], cwd=root,
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
