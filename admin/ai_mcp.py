"""Harbor's tools for an AI chat (phase 18), as an MCP server Claude Code starts in its sandbox (stdio, JSON-RPC).

As the user who started the chat, with its key (HARBOR_AI_TOKEN), through this server's admin (HARBOR_AI_URL), so what
they may not do in Harbor is refused to it too. A site's chat (HARBOR_AI_SITE) has that site's tools alone; Solution
AI, an administrator's, has every site's and all of Harbor's API (harbor_api, harbor_api_routes), as they have.

No package of its own: the server's python3 runs it, beside ai_tool.py (harbor-ai), whose calls it shares.
"""
import contextlib
import io
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_tool  # noqa: E402

PROTOCOL = "2025-06-18"
TEXT_MAX = 30000
SITE = os.environ.get("HARBOR_AI_SITE", "")

SERVER = {"server": {"type": "string", "description": "A member server's name, on a master (harbor_sites names them); none for this server"}}
SITE_ACTIONS = {"publish_both": ("publish", "both"), "publish_main": ("publish", "main"), "publish_environments": ("publish", "environments"),
				"clear_logs": ("clear-logs",), "check_packages": ("check-packages",), "update_packages": ("update-packages",)}


def tool(name, description, properties=None, required=()):
	return {"name": name, "description": description,
			"inputSchema": {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}}


IMPORT = ("uSync imports the settings in the site's uSync folder now (document types, media types, data types, templates, languages), while it runs: "
		  "no restart, nobody is logged out, and it takes seconds. Use it each time those files were changed. What could not be imported is told, by name and why.")
CONTENT = ("the site's content (pages, media, dictionary) worked on as uSync's files while it runs: no restart, nobody is logged out. export writes all of it as it "
		   "is now to a folder it names; change or add files there; import takes in those changed or added since, and no other, and names each item.")
CONTENT_ACTION = {"action": {"type": "string", "enum": ["export", "import"]}}
SITE_TOOLS = [
	tool("harbor_import_settings", "Umbraco: " + IMPORT + " It is for the site or environment this chat is opened on."),
	tool("harbor_content", "Umbraco: " + CONTENT + " It is for the site or environment this chat is opened on.", CONTENT_ACTION, ["action"]),
	tool("harbor_site_task", "Publish, clear the logs of, or check and update the NuGet packages of this site, as its buttons do in Harbor. "
		 "It runs as a task in Harbor's Processes and waits until it is done; its output is returned. publish_both builds the main site "
		 "and publishes it to each environment; publish_main publishes the main site only; publish_environments the environments only.",
		 {"action": {"type": "string", "enum": list(SITE_ACTIONS)}}, ["action"]),
	tool("harbor_service", "Restart, stop or start this site's service (the main site, or an environment by its target or unit), as its card's buttons do.",
		 {"action": {"type": "string", "enum": ["restart", "stop", "start"]}, "target": {"type": "string", "description": "An environment's target (production, staging, ...)"},
		  "unit": {"type": "string", "description": "A service unit of the site's own"}}, ["action"]),
]

SOLUTION_TOOLS = [
	tool("harbor_sites", "Every site Harbor keeps here (and, on a master, on each member server): its kind, versions, environments, bindings and state."),
	tool("harbor_site_task", "Publish, clear the logs of, or check and update the NuGet packages of a site, as its buttons do in Harbor. It runs as a task "
		 "in Harbor's Processes and waits until it is done; its output is returned.",
		 {"site": {"type": "string"}, "action": {"type": "string", "enum": list(SITE_ACTIONS)}, **SERVER}, ["site", "action"]),
	tool("harbor_service", "Restart, stop or start a site's service (the main site, or an environment by its target or unit), as its card's buttons do.",
		 {"site": {"type": "string"}, "action": {"type": "string", "enum": ["restart", "stop", "start"]},
		  "target": {"type": "string", "description": "An environment's target (production, staging, ...)"}, "unit": {"type": "string"}, **SERVER}, ["site", "action"]),
	tool("harbor_import_settings", "Umbraco: " + IMPORT,
		 {"site": {"type": "string"}, "environment": {"type": "string", "description": "main (when left out), or an environment's target"}, **SERVER}, ["site"]),
	tool("harbor_content", "Umbraco: " + CONTENT,
		 {"site": {"type": "string"}, **CONTENT_ACTION, "environment": {"type": "string", "description": "main (when left out), or an environment's target"}, **SERVER},
		 ["site", "action"]),
	tool("harbor_create_site", "Make a new site, as New site does: its folder, service, Apache site, binding and (unless https is false) a certificate. "
		 "With no server it is made where they may make sites, as New site does (this server, else the first member that lets them).",
		 {"name": {"type": "string", "description": "The site's name, also its folder (e.g. shop.example.com)"},
		  "type": {"type": "string", "enum": ["html", "python", "csharp", "umbraco"]}, "binding": {"type": "string", "description": "The address it answers on; the name when none"},
		  "https": {"type": "boolean", "default": True}, **SERVER}, ["name", "type"]),
	tool("harbor_run_task", "Run any of Harbor's tasks (what its buttons start, shown in Processes) and wait for it: the task as Harbor's /api/term takes it, "
		 "e.g. {\"kind\": \"bulk\", \"action\": \"check\", \"sites\": [\"a.example.com\"]}. Delete site: {\"kind\": \"delete_site\", \"site\": \"a.example.com\", "
		 "\"scope\": \"all\", \"certificates\": false} (ask first). Every task and its form: GET /api/tasks with harbor_api.",
		 {"task": {"type": "object"}, **SERVER}, ["task"]),
	tool("harbor_api_routes", "Harbor's API: each route's path, methods and what it does. Look here for what Harbor can do (scheduled jobs, DNS, mail, "
		 "users, SQL, backups, ...) before calling it with harbor_api.",
		 {"q": {"type": "string", "description": "Only the routes whose path or description holds this word"}, **SERVER}),
	tool("harbor_api", "Call Harbor's API as the user chatting, with all they may do: what the admin's own page does. Find the route with "
		 "harbor_api_routes first. Answers are JSON. Ask the user before what cannot be undone (deleting, overwriting, publishing to production).",
		 {"method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]}, "path": {"type": "string", "description": "From /api/, e.g. /api/server/crontab"},
		  "body": {"type": "object", "description": "The JSON sent with POST, PUT, PATCH or DELETE"}, **SERVER}, ["method", "path"]),
]


def said(fn, *args):
	"""What one of harbor-ai's functions prints, and whether it went well (it says no by SystemExit)"""
	out = io.StringIO()
	try:
		with contextlib.redirect_stdout(out):
			code = fn(*args)
	except SystemExit as stop:
		return (out.getvalue() + str(stop.code or "")).strip(), True
	return out.getvalue().strip(), bool(code)


def text(value):
	value = value if isinstance(value, str) else json.dumps(value, indent=1, ensure_ascii=False)
	return value if len(value) <= TEXT_MAX else value[:TEXT_MAX] + f"\n… cut at {TEXT_MAX} characters"


def call_tool(name, args):
	server = str(args.get("server") or "") if not SITE else ""
	site = SITE or str(args.get("site") or "")
	if name == "harbor_site_task":
		if args.get("action") not in SITE_ACTIONS:
			return "Choose one of: " + ", ".join(SITE_ACTIONS), True
		words = list(SITE_ACTIONS[args["action"]])
		action = ai_tool.SITE_TASKS[words[0]]
		action = action[words[1]] if isinstance(action, dict) else action
		return said(ai_tool.run, json.dumps({"kind": "bulk", "action": action, "sites": [site]}), server)
	if name == "harbor_import_settings":
		return said(ai_tool.import_settings, site, os.environ.get("HARBOR_AI_ENV", "") if SITE else str(args.get("environment") or ""), server)
	if name == "harbor_content":
		return said(ai_tool.content, str(args.get("action") or ""), site, os.environ.get("HARBOR_AI_ENV", "") if SITE else str(args.get("environment") or ""), server)
	if name == "harbor_service":
		argv = [str(args.get("action") or "")]
		for key in ("target", "unit"):
			if args.get(key):
				argv += ["--" + key, str(args[key])]
		if not SITE:
			argv += ["--site", site, *(["--server", server] if server else [])]
		if argv[0] not in ("restart", "stop", "start"):
			return "Restart, stop or start.", True
		return said(ai_tool.service, argv)
	if SITE:
		return f"{name} is not a tool of this site's AI.", True
	if name == "harbor_sites":
		return said(ai_tool.sites)
	if name == "harbor_create_site":
		argv = ["create-site", str(args.get("name") or ""), "--type", str(args.get("type") or "")]
		if args.get("binding"):
			argv += ["--binding", str(args["binding"])]
		if args.get("https") is False:
			argv.append("--no-https")
		if server:
			argv += ["--server", server]
		return said(ai_tool.create_site, argv)
	if name == "harbor_run_task":
		return said(ai_tool.run, json.dumps(args.get("task") or {}), server)
	if name == "harbor_api_routes":
		query = "?q=" + urllib.parse.quote(str(args["q"])) if args.get("q") else ""
		return said(lambda: print(text(ai_tool.call(ai_tool.via(server, "/api/routes" + query)))))
	if name == "harbor_api":
		path = str(args.get("path") or "")
		method = str(args.get("method") or "GET").upper()
		if not path.startswith("/api/"):
			return "The path starts with /api/.", True
		body = args.get("body") if method != "GET" else None
		if method != "GET" and body is None:
			body = {}
		return said(lambda: print(text(ai_tool.call(ai_tool.via(server, path), body, method))))
	return f"Unknown tool {name}.", True


def answer(message):
	method, ident, params = message.get("method"), message.get("id"), message.get("params") or {}
	if method == "initialize":
		result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL, "capabilities": {"tools": {}},
				  "serverInfo": {"name": "harbor", "version": "1"},
				  "instructions": "Harbor's own actions and API. Use these, never a crontab, systemctl or a script of your own, for what Harbor does: "
								  "they are checked, locked, logged and shown in Harbor as its buttons' are."}
	elif method == "tools/list":
		result = {"tools": SITE_TOOLS if SITE else SOLUTION_TOOLS}
	elif method == "tools/call":
		output, failed = call_tool(str(params.get("name") or ""), params.get("arguments") or {})
		result = {"content": [{"type": "text", "text": text(output) or ("Failed." if failed else "Done.")}], "isError": failed}
	elif method == "ping":
		result = {}
	elif ident is None:
		return None
	else:
		return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"Unknown method {method}"}}
	return {"jsonrpc": "2.0", "id": ident, "result": result}


def main():
	for line in sys.stdin:
		line = line.strip()
		if not line:
			continue
		try:
			message = json.loads(line)
		except ValueError:
			continue
		reply = answer(message) if isinstance(message, dict) else None
		if reply is not None:
			sys.stdout.write(json.dumps(reply) + "\n")
			sys.stdout.flush()


if __name__ == "__main__":
	main()
