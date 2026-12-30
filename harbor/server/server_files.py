"""A server in Servers' own files, from the header's Files on this server: one operation, JSON on stdin and the answer
on stdout, as the Files of an environment answer. A Linux server's whole file system from / over SSH (as root, with
Harbor's key: lib/remote_files.py), a Windows server's share over SMB (lib/windows_files.py).

  harbor servers files NAME < operation.json
"""
import json
import shlex
import sys
from pathlib import Path

from harbor.core.system import Stop

LIB = Path(__file__).resolve().parents[2] / "lib"


def answer_error(system, message):
	print(json.dumps({"error": message}), flush=True)
	raise Stop("", 1)


def files(system, name, operation=None):
	"""One file operation on the server named: its answer printed, as JSON"""
	from harbor.server import servers
	entry = servers.servers(system).get(name)
	if not entry:
		answer_error(system, f"No server {name} in Servers.")
	operation = sys.stdin.read() if operation is None else operation
	if entry.get("kind") == "windows":
		from harbor.environments.actions import WINDOWS_FILES
		from harbor.server.windows_sites import open_share
		try:
			share = open_share(system, name)
		except Stop as error:
			answer_error(system, str(error) or "Could not open the Windows share")
		result = system.run("python3", str(WINDOWS_FILES), share.target, env=share.env, input=operation, check=False, capture=True)
	else:
		if not entry.get("host"):
			answer_error(system, f"{name} has no address in Servers.")
		from harbor.core.names import standalone
		entry = {**entry, "port": int(entry.get("port") or 22), "user": entry.get("user") or "root"}
		# A SQLite file opened there is worked in by lib/sqlite_editor.py, any other operation by lib/remote_files.py
		try:
			sqlite = json.loads(operation).get("action") == "sqlite"
		except (ValueError, AttributeError):
			sqlite = False
		code = standalone((LIB / ("sqlite_editor.py" if sqlite else "remote_files.py")).read_text()).rstrip("\n")
		result = servers.remote(system, entry, f"env SERVER_ROOT=1 python3 -c {shlex.quote(code)}", input=operation, check=False, capture=True)
	if result.stdout.strip():
		print(result.stdout.strip())
	else:
		# Nothing said on stdout (no SSH, no python3 there): the last line of what went wrong
		said = (result.stderr or "").strip().splitlines()
		print(json.dumps({"error": said[-1] if said else f"{name} did not answer"}), flush=True)
	if not result.ok:
		raise Stop("", result.returncode or 1)
