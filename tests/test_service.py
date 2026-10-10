"""Tests for service file generation. Does not actually install."""
import pathlib
import os
import sys
import pytest


class TestPlatformDetection:
	def test_detect_platform_returns_string(self):
		from service import detect_platform
		assert detect_platform() in ("darwin", "linux", "unsupported")


class TestServiceModeDetection:
	"""is_running_as_service() distinguishes a launchd/systemd-spawned process
	from a user-launched foreground `python app.py`. The launchd plist /
	systemd unit sets RECLIP_RUNNING_AS_SERVICE=1; the user's foreground
	shell does not."""

	def test_returns_false_when_env_unset(self, monkeypatch):
		monkeypatch.delenv("RECLIP_RUNNING_AS_SERVICE", raising=False)
		from service import is_running_as_service
		assert is_running_as_service() is False

	def test_returns_true_when_env_set_to_one(self, monkeypatch):
		monkeypatch.setenv("RECLIP_RUNNING_AS_SERVICE", "1")
		from service import is_running_as_service
		assert is_running_as_service() is True

	def test_captured_env_injects_service_marker(self, monkeypatch):
		"""So when the service spawns the child, the child sees the marker."""
		monkeypatch.delenv("RECLIP_RUNNING_AS_SERVICE", raising=False)
		from service import _captured_env
		env = _captured_env()
		assert env.get("RECLIP_RUNNING_AS_SERVICE") == "1"


class TestCapturedEnv:
	def test_captures_reclip_vars(self, monkeypatch):
		monkeypatch.setenv("RECLIP_API_KEY", "sk-test-123")
		monkeypatch.setenv("RECLIP_STT_MODEL", "custom-model")
		from service import _captured_env
		env = _captured_env()
		assert env["RECLIP_API_KEY"] == "sk-test-123"
		assert env["RECLIP_STT_MODEL"] == "custom-model"

	def test_captures_path(self, monkeypatch):
		monkeypatch.setenv("PATH", "/nix/store/foo:/usr/bin")
		from service import _captured_env
		env = _captured_env()
		assert env["PATH"] == "/nix/store/foo:/usr/bin"

	def test_excludes_unrelated_vars(self, monkeypatch):
		monkeypatch.setenv("SOMETHING_UNRELATED", "should-not-leak")
		from service import _captured_env
		env = _captured_env()
		assert "SOMETHING_UNRELATED" not in env

	def test_does_not_inject_host(self, monkeypatch):
		"""Superseded contract: this test used to assert HOST=127.0.0.1 was
		baked in — which silently overrode RECLIP_HOST under launchd (app.py
		gives the HOST env var precedence). See TestHostNotBaked."""
		monkeypatch.delenv("HOST", raising=False)
		from service import _captured_env
		assert "HOST" not in _captured_env()


class TestPlistGeneration:
	def test_plist_contains_label(self):
		from service import build_plist, SERVICE_LABEL
		plist = build_plist(
			python_path="/nix/store/foo/bin/python",
			app_py="/home/u/reclip/app.py",
			project_dir="/home/u/reclip",
			env={"RECLIP_API_KEY": "sk-test"},
			log_dir="/tmp/reclip-logs",
		)
		assert SERVICE_LABEL in plist
		assert "ProgramArguments" in plist
		assert "/nix/store/foo/bin/python" in plist
		assert "/home/u/reclip/app.py" in plist

	def test_plist_includes_env_vars(self):
		from service import build_plist
		plist = build_plist(
			python_path="/bin/python",
			app_py="/app.py",
			project_dir="/",
			env={"RECLIP_API_KEY": "sk-mykey", "PATH": "/usr/bin"},
			log_dir="/tmp",
		)
		assert "<key>RECLIP_API_KEY</key><string>sk-mykey</string>" in plist
		assert "<key>PATH</key><string>/usr/bin</string>" in plist

	def test_plist_escapes_xml_special_chars(self):
		from service import build_plist
		plist = build_plist(
			python_path="/bin/python",
			app_py="/app.py",
			project_dir="/",
			env={"RECLIP_API_KEY": "key<with>&special\"chars'"},
			log_dir="/tmp",
		)
		# Raw special chars must not appear in the value
		assert ">key<with>" not in plist
		# They should be escaped
		assert "&lt;with&gt;" in plist or "&#60;with&#62;" in plist
		assert "&amp;special" in plist

	def test_plist_has_loopback_keep_alive(self):
		from service import build_plist
		plist = build_plist(
			python_path="/bin/python", app_py="/app.py", project_dir="/",
			env={}, log_dir="/tmp",
		)
		assert "<key>KeepAlive</key>" in plist
		assert "<key>RunAtLoad</key>" in plist


class TestSystemdUnitGeneration:
	def test_unit_has_required_sections(self):
		from service import build_systemd_unit
		unit = build_systemd_unit(
			python_path="/nix/store/foo/bin/python",
			app_py="/home/u/reclip/app.py",
			project_dir="/home/u/reclip",
			env={"RECLIP_API_KEY": "sk-test"},
		)
		assert "[Unit]" in unit
		assert "[Service]" in unit
		assert "[Install]" in unit

	def test_unit_execstart(self):
		from service import build_systemd_unit
		unit = build_systemd_unit(
			python_path="/bin/python", app_py="/app.py", project_dir="/",
			env={},
		)
		assert "ExecStart=/bin/python /app.py" in unit
		assert "WorkingDirectory=/" in unit

	def test_unit_environment_lines(self):
		from service import build_systemd_unit
		unit = build_systemd_unit(
			python_path="/bin/python", app_py="/app.py", project_dir="/",
			env={"RECLIP_API_KEY": "sk-test", "PATH": "/usr/bin"},
		)
		assert 'Environment=RECLIP_API_KEY="sk-test"' in unit
		assert 'Environment=PATH="/usr/bin"' in unit

	def test_unit_escapes_quotes_in_values(self):
		from service import build_systemd_unit
		unit = build_systemd_unit(
			python_path="/bin/python", app_py="/app.py", project_dir="/",
			env={"WEIRD": 'has"quote'},
		)
		assert 'Environment=WEIRD="has\\"quote"' in unit

	def test_unit_restart_on_failure(self):
		from service import build_systemd_unit
		unit = build_systemd_unit(
			python_path="/bin/python", app_py="/app.py", project_dir="/",
			env={},
		)
		assert "Restart=on-failure" in unit


class TestServiceManager:
	def test_manager_default_paths_darwin(self, monkeypatch):
		monkeypatch.setattr(sys, "platform", "darwin")
		from service import ServiceManager, SERVICE_LABEL
		mgr = ServiceManager(project_dir="/home/u/reclip", python_path="/bin/python")
		assert mgr.platform == "darwin"
		assert mgr.supported() is True
		assert mgr.service_path.endswith(f"Library/LaunchAgents/{SERVICE_LABEL}.plist")

	def test_manager_default_paths_linux(self, monkeypatch):
		monkeypatch.setattr(sys, "platform", "linux")
		monkeypatch.setenv("XDG_CONFIG_HOME", "/home/u/.config")
		from service import ServiceManager, LINUX_UNIT_NAME
		mgr = ServiceManager(project_dir="/home/u/reclip", python_path="/bin/python")
		assert mgr.platform == "linux"
		assert mgr.supported() is True
		assert mgr.service_path == f"/home/u/.config/systemd/user/{LINUX_UNIT_NAME}"

	def test_manager_unsupported(self, monkeypatch):
		monkeypatch.setattr(sys, "platform", "win32")
		from service import ServiceManager
		mgr = ServiceManager()
		assert mgr.platform == "unsupported"
		assert mgr.supported() is False
		assert mgr.service_path is None

	def test_install_unsupported_raises(self, monkeypatch):
		monkeypatch.setattr(sys, "platform", "win32")
		from service import ServiceManager
		mgr = ServiceManager()
		with pytest.raises(RuntimeError, match="not supported"):
			mgr.install()

	def test_render_darwin_produces_plist(self, monkeypatch, tmp_path):
		monkeypatch.setattr(sys, "platform", "darwin")
		from service import ServiceManager
		mgr = ServiceManager(
			project_dir=str(tmp_path),
			python_path="/bin/python",
			env={"RECLIP_API_KEY": "sk-test"},
		)
		mgr.log_dir = str(tmp_path / "logs")  # avoid writing to ~/Library
		content = mgr._render()
		assert "<?xml version=" in content
		assert "<plist" in content
		assert "sk-test" in content

	def test_render_linux_produces_unit(self, monkeypatch, tmp_path):
		monkeypatch.setattr(sys, "platform", "linux")
		from service import ServiceManager
		mgr = ServiceManager(
			project_dir=str(tmp_path),
			python_path="/bin/python",
			env={"RECLIP_API_KEY": "sk-test"},
		)
		content = mgr._render()
		assert "[Unit]" in content
		assert 'Environment=RECLIP_API_KEY="sk-test"' in content

	def test_status_shape(self, monkeypatch):
		# Don't actually run launchctl/systemctl
		monkeypatch.setattr(sys, "platform", "darwin")
		import subprocess as sp
		def _mock_run(*a, **kw):
			class R:
				stdout = ""
				stderr = ""
				returncode = 0
			return R()
		monkeypatch.setattr(sp, "run", _mock_run)
		from service import ServiceManager
		mgr = ServiceManager(project_dir="/tmp/x", python_path="/bin/python")
		status = mgr.status()
		assert set(status.keys()) == {
			"platform", "supported", "installed", "running",
			"service_path", "is_running_as_service",
		}


class TestOrtDylibPathCaptured:
	def test_ort_dylib_path_in_captured_env(self, monkeypatch):
		"""Diarization's cpu/cuda modes dlopen ONNX Runtime via ORT_DYLIB_PATH;
		the service file must carry it since launchd has no shell env."""
		from service import _captured_env
		monkeypatch.setenv("ORT_DYLIB_PATH", "/nix/store/x/libonnxruntime.dylib")
		env = _captured_env()
		assert env.get("ORT_DYLIB_PATH") == "/nix/store/x/libonnxruntime.dylib"


class TestHostNotBaked:
	def test_captured_env_does_not_inject_host(self, monkeypatch):
		"""Baking HOST=127.0.0.1 into the service file silently overrode
		config.ini's RECLIP_HOST (app.py lets the HOST env var win), pinning
		the service to loopback no matter what the user configured. The
		loopback safety default already lives in config.py — the service must
		not inject its own."""
		monkeypatch.delenv("HOST", raising=False)
		from service import _captured_env
		env = _captured_env()
		assert "HOST" not in env

	def test_explicit_host_env_still_captured(self, monkeypatch):
		"""An ad-hoc HOST override present at install time is intentional."""
		monkeypatch.setenv("HOST", "0.0.0.0")
		from service import _captured_env
		env = _captured_env()
		assert env.get("HOST") == "0.0.0.0"


class TestServicePathHygiene:
	"""The installed service must survive `nix-collect-garbage` and nix updates.

	Installing from a nix devshell used to bake that shell's raw
	`/nix/store/<hash>-...` interpreter, PATH entries and dylib paths into the
	service file, plus PATH dirs that no longer exist (a deleted
	`~/.volta/bin`). GC can delete any store path the service file names,
	which strands the service. The service keeps running live source
	(`<project>/app.py`) but takes its interpreter, tools and dylibs from
	`<project>/.service-runtime`, a GC-rooted `nix build` out-link.
	Classifier over sets: store paths and missing dirs are dropped, real
	directories survive in order (specificity corpus, so dropping everything
	cannot pass).
	"""

	STORE_PYTHON = "/nix/store/9xwcvvm1mkfywqwr7x83d2zi06rf01sv-python3-3.12.13-env/bin/python"
	STORE_DIRS = (
		"/nix/store/acjj5idqmabj4haw3p2by1jy9jjc590b-ffmpeg-9.0-bin/bin",
		"/nix/store/0y55d4qc8fmdhmn3c890m0zbaksprycj-coreutils-9.11/bin",
	)
	STORE_SPEAKRS = "/nix/store/aaaa-speakrs-ffi-0.1/lib/libspeakrs_ffi.dylib"
	STORE_ORT = "/nix/store/bbbb-onnxruntime-1.22/lib/libonnxruntime.dylib"

	def _manager(self, tmp_path, monkeypatch, env, builder=None):
		from service import ServiceManager
		monkeypatch.setattr(sys, "executable", self.STORE_PYTHON)  # installing from a devshell
		proj = tmp_path / "proj"
		(proj / ".service-runtime" / "bin").mkdir(parents=True)
		kwargs = {"runtime_builder": builder} if builder else {}
		mgr = ServiceManager(project_dir=str(proj), env=env, **kwargs)
		mgr.platform = "darwin"
		mgr.log_dir = str(tmp_path / "logs")
		return mgr

	def _render_darwin(self, tmp_path, monkeypatch, env):
		import plistlib
		return plistlib.loads(self._manager(tmp_path, monkeypatch, env)._render().encode())

	def _mixed_path(self, tmp_path):
		keep_a = tmp_path / "stable_a"
		keep_b = tmp_path / "stable_b"
		keep_a.mkdir()
		keep_b.mkdir()
		missing = tmp_path / "gone" / ".volta" / "bin"
		entries = [self.STORE_DIRS[0], str(keep_a), str(missing), self.STORE_DIRS[1], str(keep_b)]
		return ":".join(entries), [str(keep_a), str(keep_b)]

	def _env(self, tmp_path):
		path_value, kept = self._mixed_path(tmp_path)
		return {
			"PATH": path_value,
			"RECLIP_SPEAKRS_LIB": self.STORE_SPEAKRS,
			"ORT_DYLIB_PATH": self.STORE_ORT,
			"RECLIP_API_KEY": "sk-keep",
			"HOME": "/Users/u",
			"RECLIP_RUNNING_AS_SERVICE": "1",
		}, kept

	def test_program_arguments_run_live_source_with_runtime_python(self, tmp_path, monkeypatch):
		env, _ = self._env(tmp_path)
		plist = self._render_darwin(tmp_path, monkeypatch, env)
		runtime = str(tmp_path / "proj" / ".service-runtime")
		assert plist["ProgramArguments"] == [
			f"{runtime}/bin/python", str(tmp_path / "proj" / "app.py"),
		]

	def test_no_env_value_names_the_nix_store(self, tmp_path, monkeypatch):
		env, _ = self._env(tmp_path)
		rendered = self._render_darwin(tmp_path, monkeypatch, env)["EnvironmentVariables"]
		assert {k: v for k, v in rendered.items() if "/nix/store/" in v} == {}

	def test_dylib_vars_point_at_runtime_lib_links(self, tmp_path, monkeypatch):
		env, _ = self._env(tmp_path)
		rendered = self._render_darwin(tmp_path, monkeypatch, env)["EnvironmentVariables"]
		lib = str(tmp_path / "proj" / ".service-runtime" / "lib")
		assert rendered["RECLIP_SPEAKRS_LIB"] == f"{lib}/libspeakrs_ffi.dylib"
		assert rendered["ORT_DYLIB_PATH"] == f"{lib}/libonnxruntime.dylib"

	def test_non_store_values_pass_through_unchanged(self, tmp_path, monkeypatch):
		env, _ = self._env(tmp_path)
		rendered = self._render_darwin(tmp_path, monkeypatch, env)["EnvironmentVariables"]
		for k in ("RECLIP_API_KEY", "HOME", "RECLIP_RUNNING_AS_SERVICE"):
			assert rendered[k] == env[k]

	def test_path_is_runtime_bin_then_real_dirs_in_order(self, tmp_path, monkeypatch):
		env, kept = self._env(tmp_path)
		rendered = self._render_darwin(tmp_path, monkeypatch, env)["EnvironmentVariables"]
		runtime_bin = str(tmp_path / "proj" / ".service-runtime" / "bin")
		assert rendered["PATH"].split(":") == [runtime_bin] + kept

	def test_install_realizes_runtime_before_writing_service_file(self, tmp_path, monkeypatch):
		import subprocess as sp
		events = []
		monkeypatch.setattr(sp, "run", lambda cmd, **kw: events.append(("run", cmd[:2])) or
			type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
		env, _ = self._env(tmp_path)
		mgr = self._manager(tmp_path, monkeypatch, env,
			builder=lambda proj, out: events.append(("build", proj, out)))
		mgr.service_path = str(tmp_path / "agents" / "com.reclip.server.plist")

		mgr.install()

		proj = str(tmp_path / "proj")
		assert events[0] == ("build", proj, f"{proj}/.service-runtime")
		assert ("run", ["launchctl", "bootstrap"]) in events
		assert "/nix/store/" not in pathlib.Path(mgr.service_path).read_text()

	def test_default_builder_gc_roots_the_flake_runtime_via_out_link(self, monkeypatch):
		import subprocess as sp
		from service import build_service_runtime
		calls = []
		monkeypatch.setattr(sp, "run", lambda cmd, **kw: calls.append(cmd) or
			type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
		build_service_runtime("/p/reclip", "/p/reclip/.service-runtime")
		assert calls == [["nix", "build", "/p/reclip#runtime", "--out-link", "/p/reclip/.service-runtime"]]

	def test_default_builder_surfaces_nix_failure(self, monkeypatch):
		import subprocess as sp
		from service import build_service_runtime
		monkeypatch.setattr(sp, "run", lambda cmd, **kw:
			type("R", (), {"returncode": 1, "stdout": "", "stderr": "warning\nerror: flake has no runtime\n"})())
		with pytest.raises(RuntimeError, match="flake has no runtime"):
			build_service_runtime("/p", "/p/.service-runtime")


class TestWeeklyPlaylistSnapshotJob:
	"""Sunday 03:00 launchd job for `reclip playlists snapshot`, run by the
	GC-rooted service runtime (never raw /nix/store paths)."""

	def test_weekly_plist_is_calendar_scheduled_and_not_kept_alive(self):
		import plistlib
		from service import build_weekly_plist
		xml = build_weekly_plist(
			"com.reclip.playlist-snapshot", ["/proj/.service-runtime/bin/python", "/proj/cli.py", "playlists", "snapshot"],
			{"PATH": "/proj/.service-runtime/bin:/usr/bin:/bin", "HOME": "/Users/p & q"},
			weekday=0, hour=3, minute=0, log_path="/logs/snap.log", working_dir="/proj")

		plist = plistlib.loads(xml.encode())

		assert plist["Label"] == "com.reclip.playlist-snapshot"
		assert plist["ProgramArguments"][2:] == ["playlists", "snapshot"]
		assert plist["StartCalendarInterval"] == {"Weekday": 0, "Hour": 3, "Minute": 0}
		assert plist["EnvironmentVariables"]["HOME"] == "/Users/p & q"
		assert plist["StandardOutPath"] == plist["StandardErrorPath"] == "/logs/snap.log"
		assert "KeepAlive" not in plist and not plist.get("RunAtLoad", False)

	def test_install_builds_runtime_writes_plist_and_bootstraps(self, tmp_path):
		import plistlib
		from service import install_weekly_snapshot, SNAPSHOT_LABEL
		built, ran = [], []

		path = install_weekly_snapshot(
			project_dir="/proj", agents_dir=str(tmp_path / "LaunchAgents"), log_dir=str(tmp_path / "Logs"),
			home="/Users/p", runtime_builder=lambda proj, link: built.append((proj, link)),
			run=lambda cmd, **kw: ran.append(cmd), uid=501)

		assert built == [("/proj", "/proj/.service-runtime")]
		plist = plistlib.loads(pathlib.Path(path).read_bytes())
		assert plist["ProgramArguments"] == [
			"/proj/.service-runtime/bin/python", "/proj/cli.py", "playlists", "snapshot"]
		assert plist["EnvironmentVariables"]["PATH"].startswith("/proj/.service-runtime/bin:")
		assert "/nix/store" not in pathlib.Path(path).read_text()
		assert ran == [
			["launchctl", "bootout", f"gui/501/{SNAPSHOT_LABEL}"],
			["launchctl", "bootstrap", "gui/501", path],
		]
