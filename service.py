"""Install/uninstall ReClip+ as a user-level system service.

macOS: launchd user agent in ~/Library/LaunchAgents/
Linux: systemd user unit in ~/.config/systemd/user/
"""
import os
import re
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape as xml_escape


SERVICE_LABEL = "com.reclip.server"
LINUX_UNIT_NAME = "reclip.service"

# Only these env vars get baked into the service file.
# PATH is included so the service can find ffmpeg and yt-dlp from nix store.
# ORT_DYLIB_PATH lets diarization's cpu/cuda modes dlopen ONNX Runtime
# (RECLIP_SPEAKRS_LIB itself is covered by the RECLIP_ prefix).
ENV_ALLOWLIST_PREFIXES = ("RECLIP_",)
ENV_ALLOWLIST_EXACT = ("PATH", "HOME", "LANG", "LC_ALL", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "ORT_DYLIB_PATH", "HOST")


def detect_platform():
	if sys.platform == "darwin":
		return "darwin"
	if sys.platform.startswith("linux"):
		return "linux"
	return "unsupported"


def is_running_as_service():
	"""True when this process was spawned by launchd/systemd via the unit
	we generate. Used so the UI can show 'Restart server' (under a supervisor
	that will respawn) vs 'Stop server' (foreground, manual relaunch needed).
	The marker env var is set unconditionally in _captured_env() so it
	always appears in the service file we render.
	"""
	return os.environ.get("RECLIP_RUNNING_AS_SERVICE") == "1"


def _captured_env():
	"""Snapshot relevant env vars from the current process for the service."""
	env = {}
	for k, v in os.environ.items():
		if k in ENV_ALLOWLIST_EXACT or any(k.startswith(p) for p in ENV_ALLOWLIST_PREFIXES):
			env[k] = v
	# NOTE: do NOT inject HOST here. app.py lets the HOST env var override
	# config.ini's RECLIP_HOST, so baking a loopback default silently pinned
	# the service to 127.0.0.1 regardless of configuration. The loopback
	# safety default already lives in config.py. An explicit HOST present in
	# the install shell is still captured below (intentional override).
	# Marker so the spawned process can tell it's running under a supervisor.
	env["RECLIP_RUNNING_AS_SERVICE"] = "1"
	return env


RUNTIME_LINK_NAME = ".service-runtime"
STORE_PREFIX = "/nix/store/"
# Env vars that name a store dylib; the runtime package links each into lib/.
RUNTIME_LIB_VARS = ("RECLIP_SPEAKRS_LIB", "ORT_DYLIB_PATH")


def build_service_runtime(project_dir, out_link):
	"""Realize the flake's `runtime` package (python env, ffmpeg, yt-dlp,
	gallery-dl, diarization dylibs) at `out_link`. `nix build --out-link`
	registers an indirect GC root, so the service's interpreter and tools
	survive `nix-collect-garbage` while source stays live in the checkout."""
	result = subprocess.run(
		["nix", "build", f"{project_dir}#runtime", "--out-link", out_link],
		capture_output=True, text=True, timeout=1800,
	)
	if result.returncode != 0:
		raise RuntimeError(f"nix build of service runtime failed: {result.stderr.strip().splitlines()[-1:]}")


def _service_env(env, runtime_dir):
	"""Rewrite a captured env so the service file names no GC-able store path:
	PATH becomes runtime bin + existing non-store dirs (order kept), and
	known dylib vars are redirected to the runtime's lib/ links."""
	out = dict(env)
	kept = [d for d in env.get("PATH", "").split(":")
		if d and not d.startswith(STORE_PREFIX) and os.path.isdir(d)]
	out["PATH"] = ":".join([os.path.join(runtime_dir, "bin")] + kept)
	for var in RUNTIME_LIB_VARS:
		if out.get(var, "").startswith(STORE_PREFIX):
			out[var] = os.path.join(runtime_dir, "lib", os.path.basename(out[var]))
	return out


def _plist_xml_escape(s):
	"""Escape a string for safe inclusion in plist XML."""
	return xml_escape(s, {'"': "&quot;", "'": "&apos;"})


def _systemd_escape(s):
	r"""Escape a value for a systemd Environment= line.

	Systemd uses shell-like parsing: wrap in double quotes and escape " and \ inside.
	"""
	return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_plist(python_path, app_py, project_dir, env, log_dir):
	"""Generate macOS launchd plist content."""
	env_items = "".join(
		f"        <key>{_plist_xml_escape(k)}</key><string>{_plist_xml_escape(v)}</string>\n"
		for k, v in sorted(env.items())
	)
	return (
		'<?xml version="1.0" encoding="UTF-8"?>\n'
		'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
		'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
		'<plist version="1.0">\n'
		'<dict>\n'
		f'    <key>Label</key><string>{SERVICE_LABEL}</string>\n'
		'    <key>ProgramArguments</key>\n'
		'    <array>\n'
		f'        <string>{_plist_xml_escape(python_path)}</string>\n'
		f'        <string>{_plist_xml_escape(app_py)}</string>\n'
		'    </array>\n'
		f'    <key>WorkingDirectory</key><string>{_plist_xml_escape(project_dir)}</string>\n'
		'    <key>EnvironmentVariables</key>\n'
		'    <dict>\n'
		f'{env_items}'
		'    </dict>\n'
		'    <key>RunAtLoad</key><true/>\n'
		'    <key>KeepAlive</key><true/>\n'
		'    <key>ProcessType</key><string>Background</string>\n'
		f'    <key>StandardOutPath</key><string>{_plist_xml_escape(os.path.join(log_dir, "reclip.log"))}</string>\n'
		f'    <key>StandardErrorPath</key><string>{_plist_xml_escape(os.path.join(log_dir, "reclip.err.log"))}</string>\n'
		'</dict>\n'
		'</plist>\n'
	)


SNAPSHOT_LABEL = "com.reclip.playlist-snapshot"
SNAPSHOT_WEEKDAY = 0  # launchd: 0 = Sunday
SNAPSHOT_HOUR = 3


def build_weekly_plist(label, program_args, env, weekday, hour, minute, log_path, working_dir):
	"""launchd plist for a calendar-scheduled job (no KeepAlive/RunAtLoad).
	launchd runs a missed StartCalendarInterval at the next wake."""
	args = "".join(f"        <string>{_plist_xml_escape(a)}</string>\n" for a in program_args)
	env_items = "".join(
		f"        <key>{_plist_xml_escape(k)}</key><string>{_plist_xml_escape(v)}</string>\n"
		for k, v in sorted(env.items())
	)
	return (
		'<?xml version="1.0" encoding="UTF-8"?>\n'
		'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
		'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
		'<plist version="1.0">\n'
		'<dict>\n'
		f'    <key>Label</key><string>{_plist_xml_escape(label)}</string>\n'
		'    <key>ProgramArguments</key>\n'
		'    <array>\n'
		f'{args}'
		'    </array>\n'
		f'    <key>WorkingDirectory</key><string>{_plist_xml_escape(working_dir)}</string>\n'
		'    <key>EnvironmentVariables</key>\n'
		'    <dict>\n'
		f'{env_items}'
		'    </dict>\n'
		'    <key>StartCalendarInterval</key>\n'
		'    <dict>\n'
		f'        <key>Weekday</key><integer>{int(weekday)}</integer>\n'
		f'        <key>Hour</key><integer>{int(hour)}</integer>\n'
		f'        <key>Minute</key><integer>{int(minute)}</integer>\n'
		'    </dict>\n'
		'    <key>ProcessType</key><string>Background</string>\n'
		f'    <key>StandardOutPath</key><string>{_plist_xml_escape(log_path)}</string>\n'
		f'    <key>StandardErrorPath</key><string>{_plist_xml_escape(log_path)}</string>\n'
		'</dict>\n'
		'</plist>\n'
	)


def install_weekly_snapshot(project_dir, agents_dir=None, log_dir=None, home=None,
                            runtime_builder=build_service_runtime, run=subprocess.run, uid=None):
	"""Install the Sunday 03:00 `reclip playlists snapshot` LaunchAgent, run
	by the GC-rooted service runtime so a nix GC can't break it. Returns the
	plist path."""
	home = home or os.path.expanduser("~")
	agents_dir = agents_dir or os.path.join(home, "Library", "LaunchAgents")
	log_dir = log_dir or os.path.join(home, "Library", "Logs")
	uid = os.getuid() if uid is None else uid
	runtime_dir = os.path.join(project_dir, RUNTIME_LINK_NAME)
	runtime_builder(project_dir, runtime_dir)
	runtime_bin = os.path.join(runtime_dir, "bin")
	content = build_weekly_plist(
		SNAPSHOT_LABEL,
		[os.path.join(runtime_bin, "python"), os.path.join(project_dir, "cli.py"), "playlists", "snapshot"],
		{"PATH": f"{runtime_bin}:/usr/bin:/bin", "HOME": home},
		weekday=SNAPSHOT_WEEKDAY, hour=SNAPSHOT_HOUR, minute=0,
		log_path=os.path.join(log_dir, "reclip-playlist-snapshot.log"), working_dir=project_dir,
	)
	os.makedirs(agents_dir, exist_ok=True)
	os.makedirs(log_dir, exist_ok=True)
	path = os.path.join(agents_dir, f"{SNAPSHOT_LABEL}.plist")
	with open(path, "w", encoding="utf-8") as fh:
		fh.write(content)
	run(["launchctl", "bootout", f"gui/{uid}/{SNAPSHOT_LABEL}"], capture_output=True, text=True, timeout=30)
	run(["launchctl", "bootstrap", f"gui/{uid}", path], capture_output=True, text=True, check=True, timeout=30)
	return path


def build_systemd_unit(python_path, app_py, project_dir, env):
	"""Generate systemd user unit file content."""
	env_lines = "\n".join(
		f"Environment={k}={_systemd_escape(v)}" for k, v in sorted(env.items())
	)
	return (
		"[Unit]\n"
		"Description=ReClip+ self-hosted media downloader and AI assistant\n"
		"After=network.target\n"
		"\n"
		"[Service]\n"
		"Type=simple\n"
		f"WorkingDirectory={project_dir}\n"
		f"ExecStart={python_path} {app_py}\n"
		f"{env_lines}\n"
		"Restart=on-failure\n"
		"RestartSec=5\n"
		"StandardOutput=journal\n"
		"StandardError=journal\n"
		"\n"
		"[Install]\n"
		"WantedBy=default.target\n"
	)


class ServiceManager:
	"""Install/uninstall ReClip+ as a user-level service on macOS or Linux."""

	def __init__(self, project_dir=None, python_path=None, env=None, runtime_builder=build_service_runtime):
		self.platform = detect_platform()
		self.project_dir = project_dir or os.path.dirname(os.path.abspath(__file__))
		self.runtime_dir = os.path.join(self.project_dir, RUNTIME_LINK_NAME)
		self.runtime_builder = runtime_builder
		# Live source, GC-rooted interpreter: never sys.executable, which is a
		# raw store path when installed from the devshell.
		self.python_path = python_path or os.path.join(self.runtime_dir, "bin", "python")
		self.app_py = os.path.join(self.project_dir, "app.py")
		self.env = env if env is not None else _captured_env()

		if self.platform == "darwin":
			self.service_path = os.path.expanduser(
				f"~/Library/LaunchAgents/{SERVICE_LABEL}.plist"
			)
			self.log_dir = os.path.expanduser("~/Library/Logs/reclip")
		elif self.platform == "linux":
			xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
			self.service_path = os.path.join(xdg, "systemd", "user", LINUX_UNIT_NAME)
			self.log_dir = None  # systemd journals
		else:
			self.service_path = None
			self.log_dir = None

	def supported(self):
		return self.platform in ("darwin", "linux")

	def _render(self):
		env = _service_env(self.env, self.runtime_dir)
		if self.platform == "darwin":
			os.makedirs(self.log_dir, exist_ok=True)
			return build_plist(
				self.python_path, self.app_py, self.project_dir, env, self.log_dir
			)
		if self.platform == "linux":
			return build_systemd_unit(
				self.python_path, self.app_py, self.project_dir, env
			)
		raise RuntimeError(f"Unsupported platform: {self.platform}")

	def status(self):
		"""Return dict: platform, supported, installed, running, service_path,
		is_running_as_service."""
		info = {
			"platform": self.platform,
			"supported": self.supported(),
			"installed": False,
			"running": False,
			"service_path": self.service_path,
			"is_running_as_service": is_running_as_service(),
		}
		if not self.supported() or not self.service_path:
			return info

		info["installed"] = os.path.isfile(self.service_path)

		if self.platform == "darwin":
			try:
				result = subprocess.run(
					["launchctl", "list"], capture_output=True, text=True, timeout=10
				)
				info["running"] = SERVICE_LABEL in result.stdout
			except (subprocess.TimeoutExpired, FileNotFoundError):
				pass
		elif self.platform == "linux":
			try:
				result = subprocess.run(
					["systemctl", "--user", "is-active", LINUX_UNIT_NAME],
					capture_output=True, text=True, timeout=10,
				)
				info["running"] = result.stdout.strip() == "active"
			except (subprocess.TimeoutExpired, FileNotFoundError):
				pass

		return info

	def install(self):
		"""Write service file and start the service. Idempotent (replaces existing)."""
		if not self.supported():
			raise RuntimeError(f"Service management not supported on {self.platform}")

		# Realize the runtime first: a failed nix build must not take down the
		# currently installed service.
		self.runtime_builder(self.project_dir, self.runtime_dir)

		# Stop existing first so we don't have two processes fighting for the port
		if os.path.isfile(self.service_path):
			try:
				self.uninstall()
			except Exception:
				pass

		content = self._render()
		os.makedirs(os.path.dirname(self.service_path), exist_ok=True)
		with open(self.service_path, "w", encoding="utf-8") as f:
			f.write(content)

		if self.platform == "darwin":
			# Use bootstrap which is the modern replacement for load
			uid = os.getuid()
			subprocess.run(
				["launchctl", "bootstrap", f"gui/{uid}", self.service_path],
				capture_output=True, text=True, check=True, timeout=30,
			)
		elif self.platform == "linux":
			subprocess.run(
				["systemctl", "--user", "daemon-reload"],
				capture_output=True, text=True, timeout=10,
			)
			subprocess.run(
				["systemctl", "--user", "enable", "--now", LINUX_UNIT_NAME],
				capture_output=True, text=True, check=True, timeout=30,
			)

	def uninstall(self):
		"""Stop service and remove service file. Idempotent."""
		if not self.supported():
			return

		if self.platform == "darwin":
			uid = os.getuid()
			subprocess.run(
				["launchctl", "bootout", f"gui/{uid}/{SERVICE_LABEL}"],
				capture_output=True, text=True, timeout=30,
			)
		elif self.platform == "linux":
			subprocess.run(
				["systemctl", "--user", "disable", "--now", LINUX_UNIT_NAME],
				capture_output=True, text=True, timeout=30,
			)
			subprocess.run(
				["systemctl", "--user", "daemon-reload"],
				capture_output=True, text=True, timeout=10,
			)

		if self.service_path and os.path.isfile(self.service_path):
			os.remove(self.service_path)
