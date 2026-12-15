"""harbor-ai: Harbor's own actions for an AI chat (phase 18), as the administrator who started it.

The chat's process has its key (HARBOR_AI_TOKEN) and where this server's admin answers (HARBOR_AI_URL). It lists the
sites and runs Harbor's tasks through the admin's own API, so they are checked, locked and logged as the buttons' are,
and show in Harbor's Processes.

On a site (its chat's, HARBOR_AI_SITE):
	harbor-ai publish [both|main|environments]
	harbor-ai clear-logs
	harbor-ai check-packages | update-packages
	harbor-ai import-settings
	harbor-ai export-content | import-content
	harbor-ai restart|stop|start [--unit UNIT | --target TARGET]

Over every site (Solution AI):
	harbor-ai sites
	harbor-ai create-site NAME --type html|python|csharp|umbraco [--binding NAME] [--no-https] [--server NAME]
	harbor-ai run '<task as JSON>' [--server NAME]
	harbor-ai restart|stop|start --site NAME [--unit UNIT | --target TARGET] [--server NAME]

Each acts as the user chatting, with their rights in Harbor: what they may not do is refused.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

WAIT_EVERY = 2
WAIT_AT_MOST = 3 * 60 * 60


def call(path, body=None, method=None):
	url = os.environ.get("HARBOR_AI_URL", "http://127.0.0.1:5000").rstrip("/") + path
	data = json.dumps(body).encode() if body is not None else None
	request = urllib.request.Request(url, data=data, method=method or ("POST" if body is not None else "GET"),
                                     headers={"X-Harbor-AI": os.environ.get("HARBOR_AI_TOKEN", ""), "Content-Type": "application/json"})
	try:
		with urllib.request.urlopen(request, timeout=120) as answer:
			return json.loads(answer.read() or b"{}")
	except urllib.error.HTTPError as error:
		try:
			said = json.loads(error.read() or b"{}").get("error")
		except ValueError:
			said = ""
		raise SystemExit(f"Harbor said no ({error.code}): {said or error.reason}") from None
	except (urllib.error.URLError, OSError) as error:
		raise SystemExit(f"Harbor did not answer: {error}") from None


def via(server, path):
	"""A member's admin, through this one (a master's): /api/via/<server>/..."""
	return f"/api/via/{server}/{path[len('/api/'):]}" if server else path


def describe_site(site):
	versions = [site.get("kind") or "?"]
	if site.get("umbraco_version"):
		versions.append(f"Umbraco {site['umbraco_version']}")
	if site.get("dotnet"):
		versions.append(f".NET {site['dotnet']}")
	if site.get("locked"):
		versions.append("LOCKED")
	if site.get("package_updates"):
		versions.append(f"{len(site['package_updates'])} package updates known")
	lines = [f"{site['name']} ({', '.join(versions)})"]
	for env in site.get("environments") or []:
		name = "main" if env.get("key") == "main" else env.get("environment") or env.get("target") or "environment"
		where = env.get("host") or "here"
		lines.append(f"    {name}: {env.get('binding') or '-'} on {where} [{env.get('state') or 'static'}]")
	return "\n".join(lines)


def members(me):
	"""The members the one chatting reaches through this server: an administrator's on a master, a user's those they have
	access on"""
	return [name for name in me.get("members") or [] if isinstance(name, str)]


def creates_on(me):
	"""Where a new site is made when no server is named, as New site makes it: this server when it takes new sites and
	they may make them here, else the first member where they may (on a user's own rights there). "" for this server"""
	if me.get("create_sites") and me.get("takes_sites", True):
		return ""
	shut = set(me.get("members_no_web") or []) | set(me.get("members_closed") or [])
	for name in members(me):
		if name in shut:
			continue
		try:
			there = call(via(name, "/api/me"))
		except SystemExit:
			continue
		if there.get("create_sites"):
			return name
	raise SystemExit("Harbor said no: they may not make sites on this server or any of its members.")


def sites():
	me = call("/api/me")
	servers = [""] + members(me)
	for server in servers:
		found = call(via(server, "/api/sites")).get("sites") or []
		listed = [site for site in found if not site.get("admin") and not site.get("managed_by")]
		print(f"== {server or 'this server'} ({len(listed)} sites){'  use --server ' + server if server else ''}")
		for site in listed:
			print(describe_site(site))


def run(task, server):
	try:
		payload = json.loads(task)
	except ValueError:
		raise SystemExit("The task is not JSON: give it as harbor-ai run '{\"kind\":...}'") from None
	if not isinstance(payload, dict) or not payload.get("kind"):
		raise SystemExit("A task is a JSON object with its kind.")
	started = call(via(server, "/api/term"), payload)
	sid = started.get("id")
	print(f"Started: {started.get('title') or payload['kind']}{' on ' + server if server else ''}", flush=True)
	waited = 0
	while waited < WAIT_AT_MOST:
		said = call(via(server, f"/api/term/{sid}/output"))
		if not said.get("running"):
			print(said.get("output", "").strip()[-8000:])
			print(f"\nExit: {said.get('exit')}")
			return 0 if said.get("exit") == 0 else 1
		time.sleep(WAIT_EVERY)
		waited += WAIT_EVERY
	print("Still running after three hours: see it in Harbor's Processes.")
	return 1


SITE_TASKS = {"publish": {"both": "both", "main": "local", "environments": "prod"}, "clear-logs": "clear_logs_all",
              "check-packages": "check", "update-packages": "outdated"}


def option(argv, name):
	"""--name VALUE in the arguments, or "" """
	if name in argv:
		at = argv.index(name)
		return argv[at + 1] if at + 1 < len(argv) else ""
	return ""


def site_task(argv):
	"""A task on the chat's own site: publish, clear logs, packages"""
	site = os.environ.get("HARBOR_AI_SITE", "")
	if not site:
		raise SystemExit("This is Solution AI: give the task with harbor-ai run, and the site in it.")
	if argv[0] == "publish":
		which = argv[1] if len(argv) > 1 and not argv[1].startswith("--") else "both"
		if which not in SITE_TASKS["publish"]:
			raise SystemExit("Publish both, main or environments.")
		action = SITE_TASKS["publish"][which]
	else:
		action = SITE_TASKS[argv[0]]
	return run(json.dumps({"kind": "bulk", "action": action, "sites": [site]}), "")


def import_settings(site, environment="main", server=""):
	"""uSync imports what is in the site's uSync folder now (document types, data types, templates), while it runs"""
	return run(json.dumps({"kind": "usync_import", "site": site, "environment": environment or "main"}), server)


def content(action, site, environment="main", server=""):
	"""The site's content (pages, media, dictionary) exported to files as it is now, or the files changed since imported, while it runs"""
	if action not in ("export", "import"):
		raise SystemExit("Export or import.")
	return run(json.dumps({"kind": "usync_import", "site": site, "environment": environment or "main", "content": action}), server)


def service(argv):
	"""Restart, stop or start the main site or an environment, as its card's buttons do"""
	site = os.environ.get("HARBOR_AI_SITE", "") or option(argv, "--site")
	if not site:
		raise SystemExit("Name the site: --site NAME.")
	target = option(argv, "--target")
	body = {"action": argv[0], **({"scope": "prod", "target": target} if target else {"scope": "local", "unit": option(argv, "--unit") or site})}
	call(via(option(argv, "--server"), f"/api/sites/{site}/service"), body)
	print(f"{argv[0].capitalize()}: done ({target or option(argv, '--unit') or site})")
	return 0


SITE_TYPES = {"html": {"type": "html"}, "python": {"type": "python"}, "csharp": {"type": "csharp", "template": ""},
			  "umbraco": {"type": "csharp", "template": "umbraco"}}


def create_site(argv):
	"""A new site, as New site makes it: its name, its kind, its binding (the name when none is given) and HTTPS (a
	certificate, unless --no-https)"""
	if os.environ.get("HARBOR_AI_SITE"):
		raise SystemExit("A site's AI cannot make sites: ask in Solution AI.")
	name = argv[1] if len(argv) > 1 and not argv[1].startswith("--") else ""
	kind = option(argv, "--type")
	if not name or kind not in SITE_TYPES:
		raise SystemExit("Give the name and the type: harbor-ai create-site NAME --type html|python|csharp|umbraco")
	task = {"kind": "create_site", "site": name, **SITE_TYPES[kind], "binding": option(argv, "--binding") or name,
			"certificate": "n" if "--no-https" in argv else "y"}
	server = option(argv, "--server") or creates_on(call("/api/me"))
	code = run(json.dumps(task), server)
	if code == 0 and server:
		print(on_member(name, server))
	return code


def on_member(name, server):
	"""Where a site made on a member is, and how its files are reached: it is not in the chat's folder, and this server's
	own Files do not have it (they answered "Invalid site file root")"""
	return (f"\n{name} is made on {server}, not on this server: it is not in your folder. Work on its files with harbor_api "
			f"and server {server}: GET /api/site-fs/{name}/list?path=<folder in it>, GET /api/site-fs/{name}/read?path=<file>, "
			f"POST /api/site-fs/{name}/save {{\"path\": \"<file>\", \"content\": \"...\"}} (a new file or folder: POST "
			f"/api/site-fs/{name}/newfile or mkdir {{\"path\": \"<folder>\", \"name\": \"<name>\"}}). Its tasks (publish, restart) "
			f"with server {server} too.")


def main(argv):
	if argv and argv[0] == "create-site":
		return create_site(argv)
	if argv and argv[0] in SITE_TASKS:
		return site_task(argv)
	if argv and argv[0] in ("restart", "stop", "start"):
		return service(argv)
	if argv and argv[0] == "import-settings":
		site = os.environ.get("HARBOR_AI_SITE", "")
		if not site:
			raise SystemExit("This is Solution AI: harbor-ai run '{\"kind\":\"usync_import\",\"site\":\"NAME\",\"environment\":\"main\"}'")
		return import_settings(site, os.environ.get("HARBOR_AI_ENV", ""))
	if argv and argv[0] in ("export-content", "import-content"):
		site = os.environ.get("HARBOR_AI_SITE", "")
		if not site:
			raise SystemExit("This is Solution AI: harbor-ai run '{\"kind\":\"usync_import\",\"site\":\"NAME\",\"environment\":\"main\",\"content\":\"export|import\"}'")
		return content(argv[0].split("-")[0], site, os.environ.get("HARBOR_AI_ENV", ""))
	if len(argv) >= 1 and argv[0] == "sites":
		sites()
		return 0
	if len(argv) >= 2 and argv[0] == "run":
		server = ""
		if "--server" in argv:
			at = argv.index("--server")
			server = argv[at + 1] if at + 1 < len(argv) else ""
		return run(argv[1], server)
	print(__doc__.strip())
	return 2


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
