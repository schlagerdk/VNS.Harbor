"""AI on a site: Claude Code in the site's folder, each administrator signed in once and their login kept (phase 18)"""
import ast
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

APP = Path(__file__).resolve().parents[2] / "admin/app.py"


def lifted(*names, **namespace):
	tree = ast.parse(APP.read_text())
	nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names
			 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in names]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "ai", "exec"), namespace)
	return namespace


class AiSiteTests(unittest.TestCase):
	def test_the_script_starts_claude_with_the_site_and_keeps_the_login_apart(self):
		script = lifted("AI_SCRIPT")["AI_SCRIPT"]
		with tempfile.TemporaryDirectory() as folder:
			bin_dir = Path(folder) / "bin"
			bin_dir.mkdir()
			fake = bin_dir / "claude"
			fake.write_text('#!/bin/sh\nprintf "%s|" "$SANDBOXED" "$@" > "$CLAUDE_CONFIG_DIR/args"\n')
			fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
			config = Path(folder) / "ai" / "u1"
			env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "CLAUDE_CONFIG_DIR": str(config),
				   "HARBOR_AI_CONTEXT": "The site shop.example.com", "HARBOR_AI_INSTALL": "https://example.invalid/install.sh", "HARBOR_AI_BIN": str(bin_dir)}
			# Its arguments are the sandbox it runs in (systemd-run's, as www-data): here a stand-in that marks it
			sandbox = ["harbor-ai", "env", "SANDBOXED=yes"]
			result = subprocess.run(["/bin/bash", "-c", script, *sandbox], env=env, capture_output=True, text=True, timeout=30)
			self.assertEqual(result.returncode, 0, result.stderr)
			self.assertEqual((config / "args").read_text(), "yes|--append-system-prompt|The site shop.example.com|")
			# Its own folder, for its login alone; told to sign in while it has none
			self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o700)
			self.assertIn("Sign in to Claude once", result.stdout)
			(config / ".credentials.json").write_text("{}x")
			again = subprocess.run(["/bin/bash", "-c", script, *sandbox], env=env, capture_output=True, text=True, timeout=30)
			self.assertNotIn("Sign in", again.stdout)

	def test_it_is_told_the_site_and_how_harbor_works_with_it(self):
		context = lifted("ai_context", "AI_UMBRACO", service_name=lambda unit: unit, AI_RUN_AS="www-data", os=os, harbor_changes_running=lambda cwd: "_publish/")["ai_context"]
		info = {"kind": "umbraco", "umbraco_version": "18.4.0", "environments": [
			{"key": "main", "binding": "test.shop.example.com", "unit": "shop.example.com", "state": "active", "path": "shop.example.com"},
			{"key": "prod", "environment": "Production", "binding": "shop.example.com", "mode": "remote", "host": "prod.example.com"}]}
		said = context("shop.example.com", "/var/www/shop.example.com", info)
		self.assertIn("on the site shop.example.com", said)
		self.assertIn("umbraco, Umbraco 18.4.0", said)
		self.assertIn("- Main site: https://test.shop.example.com/ on this server", said)
		self.assertIn("service shop.example.com.service (active)", said)
		self.assertIn("- Production: https://shop.example.com/ on prod.example.com", said)
		self.assertIn("Publish in Harbor", said)
		# An Umbraco site's document types: made, imported without a restart and usable, by Claude itself. It told the user
		# to import in the backoffice, and then turned the import on in appsettings.json and restarted the site
		self.assertIn("/var/www/shop.example.com/_publish/uSync/<version>/", said)
		self.assertIn("harbor_import_settings", said)
		self.assertIn("never change appsettings.json or restart the site for it", said)
		self.assertNotIn("uSync", context("shop.example.com", "/var/www/shop.example.com", {**info, "kind": "html"}))
		# Nothing of the site known: it still starts
		self.assertIn("Its kind: unknown.", context("shop.example.com", "/var/www/shop.example.com", {}))

	def test_claude_code_said_as_the_chat_shows_it(self):
		"""Its stream-json as linux-01's Claude Code 2.1.345 wrote it: a command, its result, its words, done"""
		names = lifted("ai_events", "ai_tool_detail")
		events = names["ai_events"]
		self.assertEqual(events({"type": "system", "subtype": "init", "session_id": "187fedaf"}), [])
		self.assertEqual(events({"type": "assistant", "message": {"content": [
			{"type": "tool_use", "name": "Bash", "input": {"command": "ls -la", "description": "List files"}},
			{"type": "thinking", "thinking": ""}, {"type": "text", "text": "The folder holds index.html."}]}}),
			[{"kind": "tool", "name": "Bash", "detail": "ls -la"}, {"kind": "text", "text": "The folder holds index.html."}])
		self.assertEqual(events({"type": "user", "message": {"content": [{"type": "tool_result", "is_error": False, "content": "x"}]}}), [])
		self.assertEqual(events({"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True, "content": [{"type": "text", "text": "denied"}]}]}}),
			[{"kind": "tool_error", "text": "denied"}])
		self.assertEqual(events({"type": "result", "subtype": "success", "is_error": False, "result": "ok"}), [{"kind": "done", "error": ""}])

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_a_safety_refusal_is_shown_as_not_run_not_as_a_failure(self):
		"""The bug: a command Claude Code's safety check refused (one it could not read for sure, with no rm in it) showed
		in red with its words about rm -rf /, as if something had failed; it was only not run, and Claude went on"""
		source = (APP.parent / "static/app.js").read_text()
		line = next(line for line in source.splitlines() if line.startswith("const AI_SAFETY_REFUSAL = "))
		start = source.index("function aiEvent(event) {")
		harness = line + "\n" + r"""
const el = (tag, props, ...children) => ({ className: props.className, textContent: props.textContent, text: children.map((child) => child.textContent || "").join("") });
const svgIcon = (name) => ({ icon: name });
const AI_TOOL_ICONS = {};
const aiMarkdown = () => ({});
""" + source[start:source.index("\n}\n", start) + 3] + r"""
const said = "Permission for this command was denied by a built-in Claude Code safety check, not by the user. The check stops removals";
const refused = aiEvent({ kind: "tool_error", text: said });
if (refused.className !== "ai-tool refused" || !refused.text.startsWith("Not run")) throw new Error(JSON.stringify(refused));
const failed = aiEvent({ kind: "tool_error", text: "denied" });
if (failed.className !== "ai-tool error") throw new Error(JSON.stringify(failed));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_the_chat_follows_its_end_while_claude_works(self):
		"""The bug: opened while Claude worked, or a message sent, the chat stopped just short of its end (Claude is
		working… is moved last after the scroll), so it had to be scrolled down to be seen. Scrolled up, it stays"""
		source = (APP.parent / "static/app.js").read_text()
		start = source.index("const aiAtEnd = ")
		end = source.index("\n}\n", source.index("function aiShow(chat, events) {")) + 3
		harness = r"""
let onScroll = null;
const list = { scrollHeight: 400, scrollTop: 0, clientHeight: 300, children: 0,
	append() { this.scrollHeight += 50; }, querySelector: () => null,
	addEventListener(kind, handler) { if (kind === "scroll") onScroll = handler; } };
const $ = () => list;
const aiEvent = () => ({});
let aiChat = { after: 0, follow: true };
// The list kept at its end when it is made lower (1.6.54): its observer, called as the browser would
let resized = null;
class ResizeObserver { constructor(callback) { resized = callback; } observe() {} }
""" + source[start:end] + r"""
aiShow(aiChat, [{ kind: "tool", seq: 1 }]);
if (list.scrollTop !== list.scrollHeight) throw new Error("not at its end: " + list.scrollTop);
// Scrolled up to read: new words do not pull it down
list.scrollTop = 0; onScroll({ currentTarget: list });
aiShow(aiChat, [{ kind: "text", seq: 2 }]);
if (list.scrollTop !== 0) throw new Error("pulled down while read");
// A message sent: followed again
aiShow(aiChat, [{ kind: "user", seq: 3 }]);
if (list.scrollTop !== list.scrollHeight) throw new Error("a sent message not followed");
// Made lower after that (the head's buttons came): still at its end
list.scrollTop = 120; resized();
if (list.scrollTop !== list.scrollHeight) throw new Error("not kept at its end when made lower");
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		draw = source[source.index("function aiDraw(chat) {"):source.index("const ready = chat.installed && chat.signed_in;")]
		self.assertLess(draw.index('"Claude is working…"'), draw.index("aiFollow();"))

	def test_without_a_login_the_window_is_a_sign_in_not_a_chat(self):
		"""The bug: not signed in, the chat was shown with a field that could not be written in, and it was not understood"""
		source = (APP.parent / "static/app.js").read_text()
		start = source.index("const aiSignInElsewhere = ")
		harness = r"""
const assert = require("node:assert/strict");
const nodes = {};
const node = (props = {}) => ({ hidden: false, value: "", children: [], append() {}, querySelector: () => null, focus() {}, ...props,
	names: new Set(), classList: { add() {}, toggle(name, on) { aiDialog.state[name] = on; } }, replaceChildren(...parts) { this.children = parts; } });
const aiDialog = { state: {}, classList: { toggle(name, on) { aiDialog.state[name] = on; } }, open: true };
const $ = (id) => nodes[id] ||= node({ hidden: id === "#ai-picker" });
const el = (tag, props, ...children) => ({ tag, ...props, children });
const tonedButton = (text) => ({ ...node(), textContent: text });
const aiFollow = () => {}, aiDrawHead = () => {}, run = () => {}, svgIcon = () => "";
const aiAddMenu = () => tonedButton("Add…");
const currentUser = { server_me: "web-01", ai_harbor: false };
const actions = () => nodes["#ai-actions"].children.map((item) => item.children[0].textContent);
const chat = { title: "Solution AI: web-01", server: "", top: true, read: false };
""" + source[start:source.index("\n}\n", source.index("function aiDraw(chat) {")) + 3] + r"""
// Not known yet: neither a sign-in nor anything to send
aiDraw(chat);
assert.equal(aiDialog.state.signin, false);
assert.ok(!actions().includes("Sign in…"));
Object.assign(chat, { read: true, installed: true, signed_in: false });
aiDraw(chat);
assert.equal(aiDialog.state.signin, true);
assert.equal(nodes[".ai-compose"].hidden, true);
assert.equal(nodes["#ai-messages"].hidden, true);
assert.equal(nodes["#ai-title"].textContent, "Sign in to Claude");
assert.deepEqual(actions(), ["Close", "Sign in…"]);
// Nothing of their own to sign in to: why, and no button that would fail
currentUser.ai_harbor = true;
aiDraw(chat);
assert.deepEqual(actions(), ["Close"]);
currentUser.ai_harbor = false;
chat.signed_in = true;
aiDraw(chat);
assert.equal(aiDialog.state.signin, false);
assert.equal(nodes[".ai-compose"].hidden, false);
assert.equal(nodes["#ai-messages"].hidden, false);
assert.equal(nodes["#ai-title"].textContent, "Solution AI: web-01");
assert.ok(actions().includes("Send"));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_signed_in_the_window_it_was_started_from_opens_again(self):
		"""The bug: the sign-in is a terminal, not a process, so openTask gave nothing back and the chat never came again"""
		source = (APP.parent / "static/app.js").read_text()
		opened = source.index("async function openTask(")
		removed = source.index("	t.remove = async () => {")
		harness = r"""
const assert = require("node:assert/strict");
let serverContext = "", actionServer = "", taskShown = null, activeTerminal = null;
const terminals = {}, terminalInput = {}, currentUser = {};
const userServerOf = () => "", showDock = () => {}, markProcess = () => {}, showTaskWindow = () => {}, closeTaskWindow = () => {};
const document = { querySelectorAll: () => [], querySelector: () => null }, requestAnimationFrame = () => {}, fitActive = () => {};
const run = (f) => f(), updateSiteActivity = () => {}, updateTerminalState = () => {}, activate = () => {}, terminalTabs = () => [];
const api = async () => ({ id: "one", process: false }), terminalLibraryReady = async () => {};
const term = { dispose() {} }, tab = { remove() {} }, pane = { remove() {} };
function openTerminal(id) {
	const t = terminals[id] = { id, taskWindow: false };
""" + source[removed:source.index("\n\t};\n", removed) + 4] + r"""
}
""" + source[opened:source.index("\n}\n", opened) + 3] + r"""
(async () => {
	for (const [code, times] of [[0, 1], [1, 0], [undefined, 0]]) {
		let again = 0;
		const t = await openTask({ kind: "ai_login" }, { server: "", fixed: true });
		t.afterTask = () => again++;
		t.exitCode = code;
		await t.remove();
		await new Promise((resolve) => setTimeout(resolve, 5));
		assert.equal(again, times, `exit ${code}`);
	}
})().catch((error) => { console.error(error); process.exit(1); });
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_a_chat_goes_on_where_it_was_when_opened_again(self):
		"""Closed and opened again, or the admin restarted: its words, and its session to resume with"""
		import hashlib
		import json
		import threading
		import time
		with tempfile.TemporaryDirectory() as folder:
			names = lifted("AiChat", "ai_chat_file", "AI_CHAT_KEPT", "ai_earlier_dir", "ai_earlier", "ai_chat_title", "AI_EARLIER_KEPT",
						   AI_DIR=folder, os=os, json=json, hashlib=hashlib, threading=threading, time=time, re=__import__("re"))
			chat = names["AiChat"]("u1", "shop.example.com", "/var/www/shop.example.com")
			chat.session = "187fedaf"
			chat.add({"kind": "user", "text": "Hi"}, {"kind": "text", "text": "Hello"}, {"kind": "done", "error": ""})
			path = Path(names["ai_chat_file"]("u1", "shop.example.com", "/var/www/shop.example.com"))
			self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
			again = names["AiChat"]("u1", "shop.example.com", "/var/www/shop.example.com")
			self.assertEqual(again.session, "187fedaf")
			self.assertEqual([(event["seq"], event.get("text")) for event in again.events], [(1, "Hi"), (2, "Hello"), (3, None)])
			# Another folder of the site, another administrator: a chat of its own
			self.assertNotEqual(path, Path(names["ai_chat_file"]("u2", "shop.example.com", "/var/www/shop.example.com")))
			# Cut off in the middle of an answer (Harbor restarted): said when it is read again, not waited on
			again.add({"kind": "user", "text": "And now?"}, {"kind": "tool", "name": "Bash", "detail": "ls"})
			cut = names["AiChat"]("u1", "shop.example.com", "/var/www/shop.example.com")
			self.assertEqual(cut.events[-1]["kind"], "ended")
			self.assertIn("Harbor restarted", cut.events[-1]["error"])
			self.assertEqual(names["AiChat"]("u1", "shop.example.com", "/var/www/shop.example.com").events[-1]["seq"], cut.events[-1]["seq"])
			again = cut
			# New chat: the one before is kept among the earlier chats, by what was first asked, and can be opened again
			again.put_away()
			self.assertFalse(path.exists())
			earlier = names["ai_earlier"]("u1", "shop.example.com", "/var/www/shop.example.com")
			self.assertEqual([(kept["title"], kept["asked"]) for kept in earlier], [("Hi", 2)])
			self.assertTrue(Path(names["ai_earlier_dir"]("u1", "shop.example.com", "/var/www/shop.example.com"), earlier[0]["id"] + ".json").is_file())
			# One where nothing was asked is not kept
			empty = names["AiChat"]("u1", "shop.example.com", "/var/www/shop.example.com")
			empty.add({"kind": "ended", "error": ""})
			empty.put_away()
			self.assertEqual(len(names["ai_earlier"]("u1", "shop.example.com", "/var/www/shop.example.com")), 1)

	def test_claude_runs_as_www_data_and_sees_only_its_site(self):
		"""Never as root: a site's AI holds the site's folder alone, not its scripts (Harbor's passwords), and no key to
		Harbor; Solution AI its own folder and every site's, not the admin site's or their scripts"""
		import types
		# The server's paths as they are there (not a Mac's /var, which is /private/var)
		paths = types.SimpleNamespace(join=os.path.join, dirname=os.path.dirname, basename=os.path.basename, realpath=lambda path: path)
		names = lifted("ai_sandbox", "ai_inside_env", "AI_RUN_AS", "AI_HOME", "AI_BIN", "AI_VERSIONS", "AI_TOOL_IN", "AI_IMAGES_IN", "AI_MCP_IN", os=types.SimpleNamespace(path=types.SimpleNamespace(**vars(paths), isdir=lambda path: not path.endswith(".editorconfig"),
					   lexists=lambda path: path.startswith("/var/www/shop.example.com/")), sep="/",
					   listdir=lambda folder: ["shop.example.com", "admin.example.com", ".editorconfig"]),
					   WEB_ROOT="/var/www", ADMIN_SITE="admin.example.com", AI_DIR="/var/lib/harbor/ai", AI_IMAGES="/var/lib/harbor/ai/.images", AI_TOOL="/opt/harbor/admin/ai_tool.py", AI_MCP="/opt/harbor/admin/ai_mcp.py",
					   SHELL_ETC=("passwd", "resolv.conf"), SHELL_HIDDEN=("/root", "/opt"), ai_claude=lambda: "")
		argv = names["ai_sandbox"]("u1", "shop.example.com", "/var/www/shop.example.com", names["ai_inside_env"]({"HARBOR_AI_SITE": "shop.example.com"}, "sitekey"), unit="harbor-ai-1")
		properties = [argv[index + 1] for index, item in enumerate(argv) if item == "-p"]
		given = [argv[index + 1] for index, item in enumerate(argv) if item == "-E"]
		self.assertIn("--uid=www-data", argv)
		self.assertIn("--unit=harbor-ai-1", argv)
		for wanted in ("NoNewPrivileges=yes", "ProtectSystem=strict", "TemporaryFileSystem=/var:ro", "BindPaths=/var/www/shop.example.com",
					   "BindPaths=/var/lib/harbor/ai/u1:/home/harbor-ai", "InaccessiblePaths=-/var/www/shop.example.com/scripts",
					   "InaccessiblePaths=-/var/www/shop.example.com/.vns-publish", "InaccessiblePaths=-/root"):
			self.assertIn(wanted, properties)
		self.assertFalse([item for item in properties if item.startswith("BindPaths=/var/www/") and "shop.example.com" not in item])
		# Its key is the site's alone (ai_token_allows), with the site named for harbor-ai
		self.assertIn("HARBOR_AI_TOKEN=sitekey", given)
		self.assertIn("HARBOR_AI_SITE=shop.example.com", given)
		top = names["ai_sandbox"]("u1", "", "/var/lib/harbor/ai/u1/workspace", names["ai_inside_env"]({"HARBOR_AI_URL": "http://127.0.0.1:4000"}, "key"))
		self.assertIn("BindReadOnlyPaths=/opt/harbor/admin/ai_tool.py:/home/.harbor-ai-tool/ai_tool.py", top)
		# The user's images, read-only: nothing Claude runs changes them
		self.assertIn("BindReadOnlyPaths=-/var/lib/harbor/ai/.images/u1:/home/.harbor-ai-images", top)
		# Every site's folder to work in, as Files has them: the admin site and each site's scripts and publish settings not
		self.assertIn("BindPaths=/var/www", top)
		for gone in ("/var/www/admin.example.com", "/var/www/shop.example.com/scripts", "/var/www/shop.example.com/.vns-publish"):
			self.assertIn("InaccessiblePaths=-" + gone, top)
		self.assertNotIn("InaccessiblePaths=-/var/www/admin.example.com/scripts", top)
		# A file in /var/www (its .editorconfig) is no site: a path through it stopped the sandbox (226/NAMESPACE)
		self.assertFalse([item for item in top if ".editorconfig" in item])
		self.assertIn("HARBOR_AI_TOKEN=key", top)

	def test_earlier_chats_are_cleared_with_claudes_own_copy(self):
		"""Clear earlier chats: Harbor's copy and Claude Code's conversation of each go, so they take no room"""
		import glob
		import hashlib
		import json
		import re
		import threading
		import time
		with tempfile.TemporaryDirectory() as folder:
			names = lifted("AiChat", "ai_chat_file", "AI_CHAT_KEPT", "ai_earlier_dir", "ai_earlier", "ai_chat_title", "AI_EARLIER_KEPT",
						   "ai_forget_earlier", "ai_forget_session", "AI_SESSION_FOLDERS", "ai_images_prune", "ai_chat_images", "ai_chat_file_images", "AI_IMAGE_RE",
						   "AI_IMAGE_UNSENT_KEPT", AI_DIR=folder, AI_IMAGES=os.path.join(folder, ".images"), os=os, json=json, hashlib=hashlib,
						   threading=threading, time=time, re=re, glob=glob, shutil=shutil, AI_CHATS={}, AI_CHATS_LOCK=threading.Lock())
			chat = names["AiChat"]("u1", "shop.example.com", "/var/www/shop.example.com")
			chat.session = "187fedaf-1111"
			chat.add({"kind": "user", "text": "Hi"}, {"kind": "done", "error": ""})
			chat.put_away()
			session = Path(folder, "u1", "projects", "-var-www-shop-example-com", "187fedaf-1111.jsonl")
			session.parent.mkdir(parents=True)
			session.write_text("{}")
			self.assertEqual(len(names["ai_earlier"]("u1", "shop.example.com", "/var/www/shop.example.com")), 1)
			self.assertEqual(names["ai_forget_earlier"]("u1", "shop.example.com", "/var/www/shop.example.com"), 1)
			self.assertEqual(names["ai_earlier"]("u1", "shop.example.com", "/var/www/shop.example.com"), [])
			self.assertFalse(session.exists())

	def test_one_chat_is_deleted_the_earlier_by_its_id_and_the_one_shown(self):
		"""Delete one earlier chat (the others stay), and Delete this chat: gone with Claude's copy, not kept as earlier,
		and not written back by what Claude still says on its way out"""
		import glob
		import hashlib
		import json
		import re
		import threading
		import time
		with tempfile.TemporaryDirectory() as folder:
			names = lifted("AiChat", "ai_chat_file", "AI_CHAT_KEPT", "ai_earlier_dir", "ai_earlier", "ai_chat_title", "AI_EARLIER_KEPT",
						   "ai_forget_earlier", "ai_forget_session", "AI_SESSION_FOLDERS", "ai_images_prune", "ai_chat_images", "ai_chat_file_images", "AI_IMAGE_RE",
						   "AI_IMAGE_UNSENT_KEPT", AI_DIR=folder, AI_IMAGES=os.path.join(folder, ".images"), os=os, json=json, hashlib=hashlib,
						   threading=threading, time=time, re=re, glob=glob, shutil=shutil, AI_CHATS={}, AI_CHATS_LOCK=threading.Lock())
			where = ("u1", "shop.example.com", "/var/www/shop.example.com")
			for text in ("First", "Second"):
				chat = names["AiChat"](*where)
				chat.add({"kind": "user", "text": text}, {"kind": "done", "error": ""})
				chat.put_away()
				time.sleep(0.01)
			earlier = names["ai_earlier"](*where)
			self.assertEqual(len(earlier), 2)
			first = next(kept for kept in earlier if kept["title"] == "First")
			self.assertEqual(names["ai_forget_earlier"](*where, first["id"]), 1)
			self.assertEqual([kept["title"] for kept in names["ai_earlier"](*where)], ["Second"])
			shown = names["AiChat"](*where)
			shown.session = "2a9bc0de-2222"
			shown.add({"kind": "user", "text": "Third"}, {"kind": "done", "error": ""})
			transcript = Path(folder, "u1", "projects", "-var-www-shop-example-com", "2a9bc0de-2222.jsonl")
			transcript.parent.mkdir(parents=True)
			transcript.write_text("{}")
			self.assertTrue(os.path.isfile(names["ai_chat_file"](*where)))
			shown.forget()
			shown.add({"kind": "text", "text": "late"})
			self.assertFalse(os.path.isfile(names["ai_chat_file"](*where)))
			self.assertFalse(transcript.exists())
			self.assertEqual([kept["title"] for kept in names["ai_earlier"](*where)], ["Second"])

	def test_an_image_is_kept_once_and_the_message_holds_its_name(self):
		"""A pasted or dropped image: kept on the server by its content's hash (the same image once), only images by their
		bytes, and the message and its history hold its name, Claude its path inside the sandbox"""
		import hashlib
		import re
		import secrets
		import time
		png = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
		with tempfile.TemporaryDirectory() as folder:
			aborted = []
			def abort(code, message=""):
				aborted.append(message)
				raise RuntimeError(message)
			names = lifted("ai_images_dir", "ai_image_kind", "ai_image_save", "ai_refs", "ai_refs_text", "AI_IMAGES_IN", "AI_IMAGE_MAX", "AI_IMAGE_UNSENT_KEPT",
						   "AI_IMAGE_RE", "AI_REFS_MAX", "AI_REF_LINES", "ai_images_prune", "ai_chat_images", "ai_chat_file_images",
						   AI_DIR=folder, AI_IMAGES=os.path.join(folder, ".images"), os=os, re=re, glob=__import__("glob"), json=__import__("json"),
						   hashlib=hashlib, secrets=secrets, time=time, ai_uid=lambda: "u1", abort=abort, AI_CHATS={}, AI_CHATS_LOCK=__import__("threading").Lock())
			name = names["ai_image_save"]("u1", png)
			self.assertEqual(name, hashlib.sha256(png).hexdigest() + ".png")
			self.assertEqual(names["ai_image_save"]("u1", png), name)
			self.assertEqual(os.listdir(os.path.join(folder, ".images", "u1")), [name])
			self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, ".images", "u1")).st_mode), 0o755)
			for bad in (b"<svg onload=alert(1)>", b"%PDF-1.7", b""):
				with self.assertRaises(ValueError):
					names["ai_image_save"]("u1", bad)
			self.assertEqual(names["ai_image_kind"](b"RIFF\0\0\0\0WEBPVP8 "), "webp")
			refs = names["ai_refs"]([{"image": name, "label": "Screenshot.png"}])
			self.assertEqual(refs, [{"image": name, "label": "Screenshot.png", "full": "/home/.harbor-ai-images/" + name}])
			self.assertIn(f"/home/.harbor-ai-images/{name} (an image the user added, Screenshot.png: look at it with Read)", names["ai_refs_text"](refs))
			# Only a name of the user's own images: never a path
			for given in ("../../etc/passwd", "a" * 64 + ".png", name.replace(".png", ".svg")):
				with self.assertRaises(RuntimeError):
					names["ai_refs"]([{"image": given}])

	def test_one_add_and_the_lines_only_once_marked_without_moving_anything(self):
		"""Add a file… and Add an image… are one Add… with a menu (a file first, also on a phone). In a file Add
		the lines and Add the whole file stand where Send does, so the path above keeps its room, and Add the lines keeps
		its own room until lines are marked (1.6.55)"""
		source = (APP.parent / "static/app.js").read_text()
		draw = source[source.index("function aiDraw(chat) {"):source.index("function aiDrawHead(chat) {")]
		self.assertIn("aiAddMenu(chat)", draw)
		self.assertNotIn('"Add a file…"', draw)
		menu = source[source.index("function aiAddMenu(chat) {"):source.index("function aiPickerShow(")]
		self.assertIn("moreMenu([file, image])", menu)
		self.assertNotIn("phoneWidth", menu)
		pick = source[source.index("async function aiPickFile(chat, path) {"):]
		pick = pick[:pick.index("\n}\n")]
		self.assertIn("aiPickerShow(aiPickerHead(chat, path), ", pick)
		self.assertIn("aiPickerActions(add, whole);", pick)
		self.assertIn('add.style.visibility = "hidden";', pick)
		self.assertIn('add.style.visibility = from ? "" : "hidden";', pick)
		# Closed, the chat's own buttons come back; and they are not drawn over the picker's while it is open
		close = source[source.index("function aiPickerClose() {"):]
		self.assertIn("if (aiChat) aiDraw(aiChat);", close[:close.index("\n}\n")])
		self.assertIn('if ($("#ai-picker").hidden) {', draw)

	def test_stop_stands_in_place_of_send_while_claude_works(self):
		"""A message is not queued: while Claude works Send was shown disabled beside Stop. Now Stop is in its place, and
		Enter sends nothing then (1.6.56)"""
		source = (APP.parent / "static/app.js").read_text()
		draw = source[source.index("function aiDraw(chat) {"):source.index("function aiDrawHead(chat) {")]
		self.assertIn('const send = chat.busy ? tonedButton("Stop", "stop", "red", () => run(() => aiStop(chat)))', draw)
		self.assertEqual(draw.count('tonedButton("Stop"'), 1)
		self.assertIn("aiDialog.sendButton = ready && !chat.busy ? send : null;", draw)

	def test_lines_of_a_file_are_marked_by_taps_on_a_touch_screen(self):
		"""A phone gets Add a file… too: a tap marks a line, the next tap marks to it (1.6.56)"""
		source = (APP.parent / "static/app.js").read_text()
		pick = source[source.index("async function aiPickFile(chat, path) {"):]
		pick = pick[:pick.index("\n}\n")]
		self.assertIn('const touch = matchMedia("(pointer: coarse)").matches;', pick)
		self.assertIn("if (touch) return choose(+row.dataset.line, from > 0 && from === to);", pick)

	@unittest.skipUnless(__import__("shutil").which("node"), "Needs node")
	def test_images_are_chosen_from_the_computer_also_on_a_phone(self):
		"""Harbor AI in Umbraco could choose images, the chat in Harbor only take them pasted or dropped"""
		source = (APP.parent / "static/app.js").read_text()
		self.assertIn('tonedButton("An image…", "image", "green", () => aiChooseImages(chat))', source)
		choose = source[source.index("const aiImageInput = "):source.index("// Add a file…: the site's folders (Solution AI")]
		script = """
const el = (tag, options) => ({ ...options, click() { this.clicks = (this.clicks || 0) + 1; } });
const run = (fn) => fn(), added = [], aiAddImages = (chat, files) => added.push([chat.site, files.length]);
let aiChat = { site: "a" };
""" + choose + """
aiChooseImages(aiChat);
aiImageInput.files = [1, 2];
aiImageInput.onchange();
// Another chat opened while the images were chosen: not added there
aiChat = { site: "b" };
aiImageInput.onchange();
console.log(JSON.stringify([added, aiImageInput.clicks]));"""
		done = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
		self.assertEqual(__import__("json").loads(done.stdout), [[["a", 2]], 1])

	def test_a_deleted_chats_images_go_with_it(self):
		"""Deleting a chat (the one shown, or earlier ones) deletes the images only it held at once; one another chat
		holds stays, and one never sent stays a day for the message still being written"""
		import glob
		import hashlib
		import json
		import re
		import secrets
		import threading
		import time
		with tempfile.TemporaryDirectory() as folder:
			names = lifted("AiChat", "ai_chat_file", "AI_CHAT_KEPT", "ai_earlier_dir", "ai_earlier", "ai_chat_title", "AI_EARLIER_KEPT",
						   "ai_forget_earlier", "ai_forget_session", "AI_SESSION_FOLDERS", "ai_images_dir", "ai_image_kind", "ai_image_save", "AI_IMAGE_MAX",
						   "AI_IMAGE_UNSENT_KEPT", "AI_IMAGE_RE", "ai_images_prune", "ai_chat_images", "ai_chat_file_images",
						   AI_DIR=folder, AI_IMAGES=os.path.join(folder, ".images"), os=os, json=json, hashlib=hashlib, threading=threading,
						   time=time, re=re, glob=glob, shutil=shutil, secrets=secrets, AI_CHATS={}, AI_CHATS_LOCK=threading.Lock())
			image = lambda n: names["ai_image_save"]("u1", b"\x89PNG\r\n\x1a\n" + bytes([n]) * 8)
			only, shared, unsent, old = image(1), image(2), image(3), image(4)
			stored = Path(folder, ".images", "u1")
			os.utime(stored / old, (time.time() - 2 * 86400,) * 2)
			where = ("u1", "shop.example.com", "/var/www/shop.example.com")
			kept = names["AiChat"]("u1", "blog.example.com", "/var/www/blog.example.com")
			kept.add({"kind": "user", "text": "Here too", "refs": [{"image": shared}]})
			shown = names["AiChat"](*where)
			shown.add({"kind": "user", "text": "Look", "refs": [{"image": only, "label": "a.png"}, {"image": shared}]})
			shown.forget()
			self.assertEqual(sorted(os.listdir(stored)), sorted([shared, unsent]))
			# An earlier chat deleted: its images too
			earlier = names["AiChat"](*where)
			earlier.add({"kind": "user", "text": "Again", "refs": [{"image": unsent}]})
			earlier.put_away()
			self.assertIn(unsent, os.listdir(stored))
			names["ai_forget_earlier"](*where)
			self.assertEqual(os.listdir(stored), [shared])

	def test_the_lines_pointed_at_go_with_the_message(self):
		"""A file the user picked: its marked lines as they are, or the whole file for Claude to read"""
		names = lifted("ai_refs_text")
		text = names["ai_refs_text"]([{"full": "/var/www/shop.example.com/app.js", "path": "shop.example.com/app.js", "from": 3, "to": 4, "excerpt": "function a() {\n}"},
									   {"full": "/var/www/shop.example.com/index.html", "path": "shop.example.com/index.html", "from": 0, "to": 0, "excerpt": ""}])
		self.assertIn("/var/www/shop.example.com/app.js, lines 3-4:\n```\nfunction a() {\n}\n```", text)
		self.assertIn("/var/www/shop.example.com/index.html (the whole file: read it)", text)
		self.assertEqual(names["ai_refs_text"]([]), "")

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_a_list_under_a_line_of_words_is_a_list(self):
		"""**Det har jeg lavet:** and its points under it showed as words with dashes"""
		source = (APP.parent / "static/app.js").read_text()
		markdown = source[source.index("function aiInline("):source.index("function aiEvent(")]
		harness = markdown + r"""
const el = (tag, props = {}, ...children) => ({ tag, text: props.textContent, children, append(...more) { children.push(...more); }, replaceChildren() {}, classList: { add() {}, remove() {} } });
const document = { createTextNode: (text) => ({ tag: "#text", text }) };
let copied = null;
const svgIcon = () => ({ tag: "#text", text: "" }), run = (work) => work(), copyText = async (text) => { copied = text; };
const shape = (node) => typeof node === "string" ? node : node.tag === "#text" ? node.text : node.text !== undefined ? `<${node.tag}>${node.text}` : `<${node.tag}>` + node.children.map(shape).join("");
const box = aiMarkdown("**Det har jeg lavet:**\n- En ny sektion\n- Felter til navn\n\n**Hvor skal de hen?** To muligheder:\n1. En tjeneste\n2. Serveren\n\n```\nls -la\n```");
const got = box.children.map(shape).join("|");
const want = "<p><strong>Det har jeg lavet:|<ul><li>En ny sektion<li>Felter til navn|<p><strong>Hvor skal de hen? To muligheder:|<ol><li>En tjeneste<li>Serveren|<div><pre><code>ls -la<span><button>";
if (got !== want) throw new Error(got);
// Its Copy takes the block's text alone, and says it did
const copy = box.children.at(-1).children[1];
copy.onclick();
if (copied !== "ls -la") throw new Error("copied: " + copied);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_harbor_ai_runs_a_task_as_the_buttons_do_and_waits_for_it(self):
		"""Solution AI: harbor-ai starts Harbor's own task with its key, through a member when named, and prints its end"""
		import http.server
		import json
		import threading
		seen = []
		polls = []

		class Admin(http.server.BaseHTTPRequestHandler):
			def log_message(self, *args):
				pass

			def answer(self, body):
				data = json.dumps(body).encode()
				self.send_response(200)
				self.send_header("Content-Type", "application/json")
				self.send_header("Content-Length", str(len(data)))
				self.end_headers()
				self.wfile.write(data)

			def do_POST(self):
				body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
				seen.append((self.path, self.headers.get("X-Harbor-AI"), body))
				self.answer({"id": "t1", "title": "Multi action: outdated"})

			def do_GET(self):
				if self.path == "/api/me":
					return self.answer({"create_sites": True, "takes_sites": True})
				polls.append(self.path)
				self.answer({"running": len(polls) < 2, "exit": 0, "output": "\x1b[1mUpdated 2 packages\x1b[0m"})

		server = http.server.HTTPServer(("127.0.0.1", 0), Admin)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		try:
			env = {**os.environ, "HARBOR_AI_URL": f"http://127.0.0.1:{server.server_port}", "HARBOR_AI_TOKEN": "key1"}
			tool = APP.parent / "ai_tool.py"
			code = "import ai_tool; ai_tool.WAIT_EVERY = 0; raise SystemExit(ai_tool.main(['run', '{\"kind\":\"bulk\",\"action\":\"outdated\",\"sites\":[\"a.example.com\"]}', '--server', 'test-01']))"
			result = subprocess.run(["python3", "-c", code], cwd=tool.parent, env=env, capture_output=True, text=True, timeout=30)
		finally:
			server.shutdown()
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(seen, [("/api/via/test-01/term", "key1", {"kind": "bulk", "action": "outdated", "sites": ["a.example.com"]})])
		self.assertEqual(polls, ["/api/via/test-01/term/t1/output"] * 2)
		self.assertIn("Updated 2 packages", result.stdout)
		self.assertIn("Exit: 0", result.stdout)
		# A new site, as New site sends it (Solution AI could not make one: there was no command for it)
		seen.clear()
		polls.clear()
		server = http.server.HTTPServer(("127.0.0.1", 0), Admin)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		try:
			env["HARBOR_AI_URL"] = f"http://127.0.0.1:{server.server_port}"
			code = "import ai_tool; ai_tool.WAIT_EVERY = 0; raise SystemExit(ai_tool.main(['create-site', 'new.example.com', '--type', 'html', '--no-https']))"
			result = subprocess.run(["python3", "-c", code], cwd=tool.parent, env=env, capture_output=True, text=True, timeout=30)
		finally:
			server.shutdown()
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(seen, [("/api/term", "key1", {"kind": "create_site", "site": "new.example.com", "type": "html",
													   "binding": "new.example.com", "certificate": "n"})])

	def test_a_new_site_is_made_where_they_may_make_sites_as_new_site_does(self):
		"""Susanne's Solution AI on the master was refused (403): it made the site on the master, where she may not, not on
		prod-01, where she may (New site takes the first member that lets her)"""
		sys.path.insert(0, str(APP.parent))
		import ai_tool
		answers = {"/api/me": {"create_sites": False, "takes_sites": False, "members": ["test-01", "sql-02", "kikayo", "prod-01"],
							   "members_no_web": ["sql-02"], "members_closed": ["kikayo"]},
				   "/api/via/test-01/me": {"create_sites": False}, "/api/via/kikayo/me": {"create_sites": True},
				   "/api/via/sql-02/me": {"create_sites": True}, "/api/via/prod-01/me": {"create_sites": True}}
		asked = []
		old = ai_tool.call
		ai_tool.call = lambda path, *rest: asked.append(path) or answers[path]
		self.addCleanup(setattr, ai_tool, "call", old)
		self.assertEqual(ai_tool.creates_on(ai_tool.call("/api/me")), "prod-01")
		self.assertNotIn("/api/via/kikayo/me", asked)
		self.assertEqual(ai_tool.creates_on({"create_sites": True, "takes_sites": True, "members": ["prod-01"]}), "")
		answers["/api/via/prod-01/me"] = {"create_sites": False}
		with self.assertRaises(SystemExit):
			ai_tool.creates_on(answers["/api/me"])
		# Where it was made, and how its files are reached there: Claude looked for it on the master, whose Files answered
		# "Invalid site file root"
		said = ai_tool.on_member("susanne.example.com", "prod-01")
		self.assertIn("made on prod-01", said)
		self.assertIn("POST /api/site-fs/susanne.example.com/save", said)
		self.assertIn("AI_MEMBER_FILES + AI_TOOL_HELP", APP.read_text())
		# harbor-ai sites lists a user's members too, not only an administrator's on a master
		self.assertEqual(ai_tool.members(answers["/api/me"]), ["test-01", "sql-02", "kikayo", "prod-01"])

	def test_its_key_opens_the_sites_and_tasks_alone(self):
		import re
		paths = lifted("AI_TOKEN_PATHS", re=re, os=os, BASE="")["AI_TOKEN_PATHS"]
		for path in ("/api/sites", "/api/me", "/api/term", "/api/term/abc_1/output", "/api/via/test-01/sites", "/api/via/test-01/term/x/output",
					 "/api/sites/shop.example.com/service", "/api/via/test-01/sites/shop.example.com/service"):
			self.assertTrue(paths.match(path), path)
		for path in ("/api/users", "/api/ai/account", "/api/via/test-01/users", "/api/term/x/../users", "/api/sql/connections", "/api/sites/a/delete"):
			self.assertFalse(paths.match(path), path)

	def test_a_sites_key_publishes_restarts_and_clears_that_site_alone(self):
		"""What a site's AI may ask of Harbor: its own site's tasks and service, never another site's or the list of sites;
		Harbor's own checks then decide as for the user's own buttons"""
		import re
		import types
		request = types.SimpleNamespace()
		names = lifted("ai_token_allows", "AI_SITE_ACTIONS", re=re, request=request)
		def allows(path, method="POST", body=None):
			request.path, request.method = path, method
			request.get_json = lambda silent=True: body or {}
			return names["ai_token_allows"]("shop.example.com")
		self.assertTrue(allows("/api/term", body={"kind": "bulk", "action": "both", "sites": ["shop.example.com"]}))
		self.assertTrue(allows("/api/term", body={"kind": "bulk", "action": "clear_logs_all", "sites": ["shop.example.com"]}))
		self.assertTrue(allows("/api/sites/shop.example.com/service"))
		self.assertTrue(allows("/api/term/abc_1/output", "GET"))
		self.assertFalse(allows("/api/term", body={"kind": "bulk", "action": "both", "sites": ["shop.example.com", "other.example.com"]}))
		self.assertFalse(allows("/api/term", body={"kind": "bulk", "action": "both", "sites": ["other.example.com"]}))
		self.assertFalse(allows("/api/term", body={"kind": "delete_site", "site": "shop.example.com"}))
		self.assertFalse(allows("/api/term", body={"kind": "bulk", "action": "sync_data", "sites": ["shop.example.com"]}))
		self.assertFalse(allows("/api/sites/other.example.com/service"))
		# uSync's import, where the chat works alone: a staging site's chat never imports on the main site
		self.assertTrue(allows("/api/term", body={"kind": "usync_import", "site": "shop.example.com", "environment": "main"}))
		self.assertFalse(allows("/api/term", body={"kind": "usync_import", "site": "shop.example.com", "environment": "staging"}))
		self.assertFalse(allows("/api/term", body={"kind": "usync_import", "site": "other.example.com", "environment": "main"}))
		self.assertTrue(names["ai_token_allows"]("shop.example.com", "staging") is False)
		self.assertFalse(allows("/api/sites", "GET"))
		self.assertFalse(allows("/api/via/test-01/term", body={"kind": "bulk", "action": "both", "sites": ["shop.example.com"]}))

	def test_its_memory_says_how_harbor_works_and_keeps_its_own_notes(self):
		"""Claude's CLAUDE.md: Harbor's part written when the login is made or used, brought up to date, and what Claude
		or the user wrote beside it kept"""
		names = lifted("ai_write_memory", "AI_MEMORY", "AI_MEMORY_START", "AI_MEMORY_END", os=os)
		with tempfile.TemporaryDirectory() as folder:
			names["ai_write_memory"](folder)
			path = Path(folder, "CLAUDE.md")
			text = path.read_text()
			self.assertIn("harbor-ai publish", text)
			self.assertIn("never systemctl", text)
			path.write_text(text.replace(names["AI_MEMORY_START"], "Old notes above\n" + names["AI_MEMORY_START"]).replace("# VNS Harbor", "# Old Harbor") + "\nThe customer likes blue.\n")
			names["ai_write_memory"](folder)
			again = path.read_text()
			self.assertIn("# VNS Harbor", again)
			self.assertNotIn("# Old Harbor", again)
			self.assertIn("Old notes above", again)
			self.assertIn("The customer likes blue.", again)
			self.assertEqual(again.count(names["AI_MEMORY_START"]), 1)

	def test_ai_is_given_site_by_site_with_terminal_and_solution_ai_to_whom_it_is_given(self):
		"""AI on a site is the site's own action, and gives Terminal (and with it Files): it works in the folder as the
		user does there. Solution AI is given, not had by a role: to an administrator over every site, to a user over
		their sites with AI, as them"""
		import sys
		sys.path.insert(0, str(APP.parents[1] / "lib"))
		import access
		self.assertEqual(access.site_actions(["ai"]), sorted({"ai", "terminal", "files", "packages", "appsettings", "packages_view", "changes"}))
		self.assertNotIn("ai", access.site_actions(["terminal"]))
		# A user: as given, and kept when not sent (the old Site AI switch goes)
		self.assertTrue(access.clean({"username": "anna", "role": "user", "ai_solution": True})["ai_solution"])
		kept = access.clean({"username": "anna", "role": "user"}, existing={"username": "anna", "role": "user", "ai_solution": True, "ai_site": True})
		self.assertTrue(kept["ai_solution"])
		self.assertNotIn("ai_site", kept)
		self.assertTrue(access.ai_solution({"role": "user", "ai_solution": True}))
		self.assertFalse(access.ai_solution({"role": "user"}))
		# An administrator: as given, kept when not sent, and gone when made a user
		self.assertFalse(access.clean({"username": "bo", "role": "admin"})["ai_solution"])
		given = access.clean({"username": "bo", "role": "admin", "ai_solution": True})
		self.assertTrue(given["ai_solution"])
		self.assertTrue(access.ai_solution(given))
		self.assertTrue(access.clean({"username": "bo", "role": "admin"}, existing=given)["ai_solution"])
		self.assertFalse(access.clean({"username": "bo", "role": "user", "ai_solution": False}, existing=given)["ai_solution"])
		self.assertFalse(access.ai_solution({"role": "admin"}))
		# The owner always
		self.assertTrue(access.ai_solution(access.root_user({"user": "owner"})))
		user = {"web": True, "ai_solution": True, "sites": {"shop.example.com": {"envs": ["main"], "actions": ["logs"]}}}
		self.assertNotIn("ai", access.site_access(user, "shop.example.com")["actions"])
		# A site they create is theirs with AI on it
		made = {"web": True, "create_sites": True}
		access.grant_site(made, "new.example.com")
		self.assertIn("ai", access.site_access(made, "new.example.com")["actions"])
		# Harbor asks it, not the role: the header's AI, Solution AI's chat and terminal, and what its key may call
		source = APP.read_text()
		self.assertIn("ai_solution=access.ai_solution(user),", source)
		self.assertIn("if not access.ai_solution(me()):", source)
		self.assertIn("    if access.ai_solution(user):\n        return path.startswith(\"/api/\")", source)
		self.assertIn("{% if not ai_solution %} hidden{% endif %}", (APP.parent / "templates" / "index.html").read_text())

	def test_no_site_is_kept_without_the_web_server(self):
		"""Web Server turned off: the sites given go with it, so none comes back ticked, unseen, when it is turned on"""
		import sys
		sys.path.insert(0, str(APP.parents[1] / "lib"))
		import access
		given = {"envs": ["main"], "new_envs": True, "actions": ["service"]}
		saved = access.clean({"username": "anna", "role": "user", "web": False, "sites": {"shop.example.com": given}},
							 sites={"shop.example.com": ["main"]})
		self.assertEqual(saved["sites"], {})
		kept = access.clean({"username": "anna", "role": "user"}, existing={"username": "anna", "role": "user", "web": False, "sites": {"shop.example.com": given}},
							sites={"shop.example.com": ["main"]})
		self.assertEqual(kept["sites"], {})

	def test_a_users_ai_is_theirs_where_they_have_it(self):
		"""AI is no administrator's task alone any more: a user's runs where they have AI, its chats and Profile's AI
		asked of that, and a folder of a site they have no AI on is refused"""
		source = APP.read_text()
		start = source.index("ADMIN_TASKS = {")
		tasks = ast.literal_eval(source[start + len("ADMIN_TASKS = "):source.index("}", start) + 1])
		self.assertNotIn("ai", tasks)
		self.assertNotIn("ai_login", tasks)
		for route in ("def api_ai_chat():", "def api_ai_image():", "def api_ai_chats():", "def api_ai_account():"):
			body = source[source.index(route):source.index(route) + 900]
			self.assertIn("require_ai()", body)
			self.assertNotIn("require_admin()", body.split("data =")[0].split("uid =")[0])
		self.assertIn('folders, hidden = shell_folders(me(), "ai", site)', source)
		# Solution AI's list of Harbor's API: a user's too (it said "Only an administrator" before it could look up how
		# to delete a site the user may delete); each route itself still checks what they may
		routes = source[source.index("def api_routes():"):source.index("def api_routes():") + 700]
		self.assertNotIn("require_admin()", routes)
		self.assertIn("access.ai_solution(me())", routes)
		# Use on every server (the token) stays an administrator's
		self.assertIn('if data.get("token") is True:\n            require_admin()', source)

	def test_every_task_solution_ai_is_told_of_is_one_harbor_runs(self):
		"""Delete site (and Issue certificate, Change bindings, ...) were not told to Claude: it would not guess their form.
		GET /api/tasks lists them, each a kind Harbor's tasks run, a user's without an administrator's alone"""
		source = APP.read_text()
		forms = lifted("TASK_FORMS")["TASK_FORMS"]
		builder = source[source.index("def build_command(data):"):source.index("def multi_sync_task(")]
		kinds = {item["kind"] for item in forms}
		self.assertTrue({"delete_site", "change_binding", "prod_action", "sync_env", "copy_site"} <= kinds)
		for item in forms:
			self.assertIn(f'kind == "{item["kind"]}"', builder)
			if item["form"]:
				self.assertEqual(item["form"]["kind"], item["kind"])
		route = source[source.index("def api_tasks():"):source.index("def api_tasks():") + 600]
		self.assertIn('item["kind"] not in ADMIN_TASKS', route)
		self.assertIn("access.ai_solution(me())", route)
		self.assertIn("GET /api/tasks", lifted("AI_TOOL_HELP")["AI_TOOL_HELP"])

	def test_a_users_folders_are_those_they_have_ai_on(self):
		import sys
		sys.path.insert(0, str(APP.parents[1] / "lib"))
		import access
		paths = os.path
		names = lifted("shell_folders", WEB_ROOT="/var/www", access=access, os=os,
					   local_environment_folders=lambda root: {"staging": root + "/staging"} if root.endswith("shop.example.com") else {})
		user = {"web": True, "sites": {"shop.example.com": {"envs": ["main"], "actions": ["ai"]}, "other.example.com": {"envs": ["main"], "actions": ["terminal"]}}}
		real = paths.realpath
		with unittest.mock.patch("os.path.isdir", return_value=True), unittest.mock.patch("os.path.realpath", side_effect=lambda path: path):
			folders, hidden = names["shell_folders"](user, "ai")
			self.assertEqual(folders, ["/var/www/shop.example.com"])
			# An environment they were not given, in the main site's folder: unseen
			self.assertEqual(hidden, ["/var/www/shop.example.com/staging"])
			self.assertEqual(names["shell_folders"](user, "ai", "other.example.com"), ([], []))
			# Their Terminal as before
			self.assertEqual(names["shell_folders"](user)[0], ["/var/www/other.example.com", "/var/www/shop.example.com"])
		self.assertIs(paths.realpath, real)

	def test_a_users_claude_runs_as_their_own_linux_user_with_their_sites_alone(self):
		import types
		paths = types.SimpleNamespace(join=os.path.join, dirname=os.path.dirname, basename=os.path.basename, realpath=lambda path: path,
									  isdir=lambda path: True, lexists=lambda path: path.endswith("/scripts"))
		user = {"id": "u_anna", "role": "user"}
		names = lifted("ai_sandbox", "ai_inside_env", "AI_RUN_AS", "AI_HOME", "AI_BIN", "AI_VERSIONS", "AI_TOOL_IN", "AI_IMAGES_IN", "AI_MCP_IN",
					   os=types.SimpleNamespace(path=paths, sep="/", listdir=lambda folder: []),
					   access=types.SimpleNamespace(is_admin=lambda who: who.get("role") == "admin"), ai_owner=lambda uid: "anna",
					   shell_folders=lambda who, action, only="": (["/var/www/shop.example.com"] if action == "ai" else [], []),
					   WEB_ROOT="/var/www", ADMIN_SITE="admin.example.com", AI_DIR="/var/lib/harbor/ai", AI_IMAGES="/var/lib/harbor/ai/.images",
					   AI_TOOL="/opt/harbor/admin/ai_tool.py", AI_MCP="/opt/harbor/admin/ai_mcp.py", SHELL_ETC=("passwd",), SHELL_HIDDEN=("/root",), ai_claude=lambda: "")
		inside = names["ai_inside_env"]({"HARBOR_AI_URL": "http://127.0.0.1:4000"}, "key", run_as="anna")
		top = names["ai_sandbox"]("u_anna", "", "/var/lib/harbor/ai/u_anna/workspace", inside, user=user)
		properties = [top[index + 1] for index, item in enumerate(top) if item == "-p"]
		self.assertIn("--uid=anna", top)
		self.assertIn("USER=anna", top)
		self.assertNotIn("--uid=www-data", top)
		# Their sites with AI alone, never all of /var/www, nor a site's scripts
		self.assertIn("BindPaths=/var/www/shop.example.com", properties)
		self.assertNotIn("BindPaths=/var/www", properties)
		self.assertIn("InaccessiblePaths=-/var/www/shop.example.com/scripts", properties)
		# Signing in: their login folder alone, nothing of a site
		login = names["ai_sandbox"]("u_anna", "", "", inside, pty=True, user=user)
		login_properties = [login[index + 1] for index, item in enumerate(login) if item == "-p"]
		self.assertFalse([item for item in login_properties if item.startswith("BindPaths=/var/www")])
		self.assertIn("WorkingDirectory=/home/harbor-ai", login_properties)
		self.assertIn("--uid=anna", login)


class AiMcpTests(unittest.TestCase):
	"""Harbor's tools as an MCP server Claude starts in its sandbox: a site's AI its site's tools alone, Solution AI
	every site's and Harbor's API, and Claude's own scheduling off (a Solution AI once made a job only in its session)"""

	def talk(self, *messages, site=""):
		env = {**os.environ, "HARBOR_AI_URL": "http://127.0.0.1:9", "HARBOR_AI_TOKEN": "t", "HARBOR_AI_SITE": site}
		lines = "".join(__import__("json").dumps(message) + "\n" for message in messages)
		done = subprocess.run(["python3", str(APP.parent / "ai_mcp.py")], input=lines, env=env, capture_output=True, text=True, timeout=30)
		return [__import__("json").loads(line) for line in done.stdout.splitlines()]

	def test_it_answers_the_protocol_and_each_ai_its_own_tools(self):
		said = self.talk({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
						 {"jsonrpc": "2.0", "method": "notifications/initialized"},
						 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
						 {"jsonrpc": "2.0", "id": 3, "method": "nothing"})
		self.assertEqual([message["id"] for message in said], [1, 2, 3])
		self.assertEqual(said[0]["result"]["serverInfo"]["name"], "harbor")
		self.assertIn("tools", said[0]["result"]["capabilities"])
		solution = {tool["name"] for tool in said[1]["result"]["tools"]}
		self.assertTrue({"harbor_sites", "harbor_create_site", "harbor_run_task", "harbor_api_routes", "harbor_api"} <= solution)
		self.assertEqual(said[2]["error"]["code"], -32601)
		site = self.talk({"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
						 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "harbor_api", "arguments": {"method": "GET", "path": "/api/me"}}},
						 site="shop.example.com")
		self.assertEqual({tool["name"] for tool in site[0]["result"]["tools"]}, {"harbor_site_task", "harbor_service", "harbor_import_settings", "harbor_content"})
		self.assertTrue(site[1]["result"]["isError"])

	def test_the_import_is_of_the_environment_the_chat_is_on(self):
		sys.path.insert(0, str(APP.parent))
		import ai_tool
		from unittest import mock
		with mock.patch.object(ai_tool, "run", return_value=0) as run, mock.patch.dict(os.environ, {"HARBOR_AI_SITE": "shop.example.com", "HARBOR_AI_ENV": "staging"}):
			self.assertEqual(ai_tool.main(["import-settings"]), 0)
		self.assertEqual(__import__("json").loads(run.call_args[0][0]), {"kind": "usync_import", "site": "shop.example.com", "environment": "staging"})

	def test_content_is_made_as_files_and_never_by_a_restart_or_code_in_a_template(self):
		"""The import took types alone: to make a page the chat restarted the site, and then ran code from a template"""
		sys.path.insert(0, str(APP.parent))
		import ai_tool
		from unittest import mock
		with mock.patch.object(ai_tool, "run", return_value=0) as run, mock.patch.dict(os.environ, {"HARBOR_AI_SITE": "shop.example.com", "HARBOR_AI_ENV": "staging"}):
			for action in ("export", "import"):
				self.assertEqual(ai_tool.main([action + "-content"]), 0)
				self.assertEqual(__import__("json").loads(run.call_args[0][0]),
								 {"kind": "usync_import", "site": "shop.example.com", "environment": "staging", "content": action})
		said = lifted("AI_UMBRACO")["AI_UMBRACO"].format(running="/srv/shop")
		self.assertIn("/srv/shop/umbraco/Data/TEMP/VNS.Harbor/content/", said)
		self.assertIn("harbor_content", said)
		self.assertIn("Never put code in a template", said)

	def test_harbor_api_calls_harbors_api_alone(self):
		said = self.talk({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "harbor_api", "arguments": {"method": "GET", "path": "/etc/passwd"}}},
						 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "harbor_api", "arguments": {"method": "GET", "path": "/api/me"}}})
		self.assertEqual(said[0]["result"]["content"][0]["text"], "The path starts with /api/.")
		# No Harbor here: said as a failure, not a crash of the server
		self.assertTrue(said[1]["result"]["isError"])
		self.assertIn("Harbor did not answer", said[1]["result"]["content"][0]["text"])

	def test_the_chat_starts_claude_with_harbors_tools_and_without_its_own_scheduling(self):
		source = APP.read_text()
		start = source[source.index("    def start(self, env):"):source.index("    def read(self, process):")]
		self.assertIn('"--mcp-config", mcp, "--strict-mcp-config", "--allowedTools", "mcp__harbor", "--disallowedTools", ",".join(AI_TOOLS_OFF)', start)
		self.assertIn("f\"BindReadOnlyPaths={AI_MCP}:{AI_MCP_IN}\"", source)
		off = lifted("AI_TOOLS_OFF")["AI_TOOLS_OFF"]
		self.assertTrue({"CronCreate", "CronDelete", "CronList", "RemoteTrigger", "ScheduleWakeup"} <= set(off))
		# Its key in a file of its own (0600, root's folder around it), never on its command line
		self.assertIn("os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600", start)
		self.assertNotIn("HARBOR_AI_TOKEN=", start)


class AiUsageTests(unittest.TestCase):
	def test_profile_is_told_the_plans_limits_as_used(self):
		"""Profile's AI shows the session's and the week's use, as Claude Code's /usage does: asked with the login's token
		(not when it has run out: Harbor never renews it), kept a minute"""
		import io
		import json
		import time
		import types
		asked = []

		def urlopen(request, timeout=None):
			asked.append(request)
			return io.BytesIO(json.dumps({"five_hour": {"utilization": 11.6, "resets_at": "2026-12-11T23:00:00+00:00"},
										  "seven_day": {"utilization": 20.6, "resets_at": "2026-12-12T15:00:00+00:00"}, "seven_day_opus": None}).encode())
		names = lifted("ai_usage", "AI_USAGE_URL", "AI_USAGE_KEPT", "AI_USAGE", "AI_USAGE_LIMITS", os=os, json=json, time=time,
					   urllib=types.SimpleNamespace(request=types.SimpleNamespace(Request=lambda url, headers=None: (url, headers), urlopen=urlopen)))
		with tempfile.TemporaryDirectory() as folder:
			login = Path(folder, ".credentials.json")
			login.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok", "expiresAt": (time.time() - 10) * 1000}}))
			self.assertEqual(names["ai_usage"](folder), [])
			self.assertEqual(asked, [])
			login.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok", "expiresAt": (time.time() + 3600) * 1000}}))
			found = names["ai_usage"](folder)
			self.assertEqual([(limit["label"], limit["percent"]) for limit in found], [("Session (5 hours)", 12), ("Week (7 days)", 21)])
			self.assertEqual(asked[0][1]["Authorization"], "Bearer tok")
			names["ai_usage"](folder)
			self.assertEqual(len(asked), 1)
			# A token sent from another server: not asked at all (Anthropic says 429 to it), its use is seen there
			Path(folder, ".harbor-from").write_text("linux-01\n")
			names["AI_USAGE"].clear()
			self.assertEqual(names["ai_usage"](folder), [])
			self.assertEqual(len(asked), 1)

	def test_a_run_out_token_is_renewed_by_claude_code_before_its_use_is_asked(self):
		"""The bug: Profile on the server with the login showed no use once its token (8 hours) had run out, as it does
		when Claude is not used for a while. Claude Code renews it (its /usage), never Harbor; one that fails waits"""
		import json
		import time
		import types
		ran, handed = [], []
		with tempfile.TemporaryDirectory() as folder:
			login = Path(folder, ".credentials.json")

			def write(expires):
				login.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok", "refreshToken": "ref", "expiresAt": expires * 1000}}))

			def run(command, **kwargs):
				ran.append((command, kwargs["env"]["CLAUDE_CONFIG_DIR"]))
				if renews:
					write(time.time() + 8 * 3600)
			names = lifted("ai_login_expired", "ai_renew", "AI_RENEW_WAIT", "AI_RENEWED", "AI_USAGE", os=os, json=json, time=time,
						   subprocess=types.SimpleNamespace(run=run, SubprocessError=Exception), ai_hand_over=handed.append)
			env = {"CLAUDE_CONFIG_DIR": folder, "PATH": "/usr/bin"}
			write(time.time() + 3600)
			names["ai_renew"]("/claude", env)
			self.assertEqual(ran, [])
			write(time.time() - 3600)
			renews = True
			names["ai_renew"]("/claude", env)
			self.assertEqual(ran, [(["/claude", "-p", "/usage"], folder)])
			self.assertEqual(handed, [os.path.basename(folder)])
			self.assertFalse(names["ai_login_expired"](folder))
			# One that could not be renewed is not tried again at once
			write(time.time() - 3600)
			renews = False
			names["ai_renew"]("/claude", env)
			names["ai_renew"]("/claude", env)
			self.assertEqual(len(ran), 2)


	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_profile_lists_claude_on_every_member_also_one_closed_to_new_sites_or_without_a_web_server(self):
		"""The bug: a member that keeps its sites but takes no new ones, or has no Web Server (a SQL Server), was left out of
		Profile, AI, though its sites and the server itself are still worked on with Claude"""
		source = (APP.parent / "static/app.js").read_text()
		line = next(line for line in source.splitlines() if line.startswith("const aiServers = "))
		harness = line + r"""
let serverContext = "";
const currentUser = { master: true, members_no_web: ["sql"], members_closed: ["kept"], takes_sites: true };
const joinedMembers = () => ["test", "kept", "sql"];
const takesNoSites = (server) => [...currentUser.members_no_web, ...currentUser.members_closed].includes(server);
const got = JSON.stringify(aiServers());
if (got !== JSON.stringify(["", "test", "kept", "sql"])) throw new Error(got);
// On a site of a member: still every server, the master's own login first, not that member's alone
serverContext = "test";
const onSite = JSON.stringify(aiServers());
if (onSite !== got) throw new Error(onSite);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


class AiSpreadTests(unittest.TestCase):
	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_profile_names_the_master_and_tells_servers_without_harbor_apart(self):
		"""The bugs: on a site of prod-01 the master's card was called prod-01 (the member's own name, as /me there says it),
		and the token's line repeated every server that stands in the list under it"""
		source = (APP.parent / "static/app.js").read_text()
		start = source.index("function aiSpreadState(sent) {")
		harness = r"""
const el = (tag, props, ...children) => ({ className: props.className, text: children.filter((child) => typeof child === "string").join("") });
const svgIcon = () => ({});
const formatDate = () => "now";
""" + source[start:source.index("\n}\n", start) + 3] + r"""
const said = aiSpreadState({ at: 1, servers: [{ server: "mail", ok: true }, { server: "prod-01", ok: true }, { server: "test-01", ok: true }] }).text;
if (said !== "Sent to 3 servers · now") throw new Error(said);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		# This server's own name kept while the page is on a member, and the master's card called by it
		me = source[source.index('	if (url === "/api/me") {'):source.index("function memberAnswer(")]
		self.assertIn("mine.server_home = mine.server_me;", me)
		self.assertIn("server_home: mine.server_me,", me)
		self.assertIn('const where = server || currentUser.server_home || currentUser.server_me || "this server";', source)

	def test_the_token_is_written_as_the_login_on_every_server_and_taken_off_again(self):
		"""Use on every server…: Claude's year-long token written as the same administrator's login on each Linux server in
		Servers (root's folder around it, www-data's file, where it came from noted); Sign out here takes off only those"""
		import re
		import shlex
		import socket
		names = lifted("ai_spread_command", "AI_TOKEN_RE", os=os, re=re, shlex=shlex, socket=socket, AI_DIR="/var/lib/harbor/ai", AI_INSTALL="https://claude.ai/install.sh")
		put = names["ai_spread_command"]("root", True)
		script = shlex.split(put)[2]
		self.assertEqual(shlex.split(put)[:2], ["sh", "-c"])
		self.assertIn("umask 077", script)
		# Claude Code installed first where it is not, and not under umask 077 (www-data runs it)
		self.assertLess(script.index("curl -fsSL"), script.index("umask 077"))
		self.assertIn("if [ ! -x /root/.local/bin/claude ]", script)
		self.assertIn("chmod 700 /var/lib/harbor/ai", script)
		self.assertIn("cat > $d/.credentials.json.new && mv -f $d/.credentials.json.new $d/.credentials.json", script)
		self.assertIn("> $d/.harbor-from", script)
		off = shlex.split(names["ai_spread_command"]("root", False))[2]
		self.assertIn("if [ -f $d/.harbor-from ]; then rm -f $d/.credentials.json $d/.harbor-from; fi", off)
		self.assertTrue(names["AI_TOKEN_RE"].fullmatch("sk-ant-oat01-" + "a" * 90))
		self.assertFalse(names["AI_TOKEN_RE"].fullmatch("sk-ant-oat01-abc; rm -rf /"))
		source = APP.read_text()
		route = source[source.index("def api_ai_spread():"):source.index('@app.route("/api/ai/account"')]
		self.assertIn("require_admin()", route)
		self.assertIn("0o600", source[source.index("def ai_spread_keep("):source.index("def ai_plan(")])
		# Pasted as the terminal broke it over lines: taken whole
		self.assertIn('re.sub(r"\\s+", "",', route)
		self.assertIn('AI_SPREAD_DIR = "/etc/harbor/secrets/ai"', source)
		# Sign out here: the copies go too
		self.assertIn("gone = ai_spread(ai_uid(), None)", source)
		self.assertIn('= token ]; then', names.get("AI_SCRIPT", "") or source)


	def test_the_token_claude_shows_is_taken_from_the_terminal(self):
		"""Use on every server… opened a terminal, and the field the token was to be pasted in never came (a terminal is a
		tab of the dock, not a task's window): Harbor takes the token from what claude setup-token showed instead, also
		where a narrow terminal broke it over lines, and sends it when it ends well"""
		import re
		names = lifted("ai_token_in", "AI_TOKEN_RE", re=re)
		token = "sk-ant-oat01-" + "Ab1_-" * 19
		shown = f" ✔ Long-lived authentication token created\n\n Your OAuth token (valid for 1 year):\n\n {token}\n\n Store this token securely.\n"
		self.assertEqual(names["ai_token_in"](shown), token)
		broken = shown.replace(token, token[:60] + "\n " + token[60:])
		self.assertEqual(names["ai_token_in"](broken), token)
		self.assertEqual(names["ai_token_in"]("Pastecodehereifprompted\n>"), "")
		self.assertEqual(names["ai_token_in"](" sk-ant-oat01-short\n\n Store this token"), "")
		source = APP.read_text()
		self.assertIn('session_obj.after = lambda status, s=session_obj, uid=ai_uid(): ai_token_taken(s, uid) if status == 0 else None', source)
		script = lifted("AI_SCRIPT")["AI_SCRIPT"]
		self.assertIn('"$claude_bin" setup-token || exit $?', script)
		self.assertNotIn("exec \"$claude_bin\" setup-token", script)


class HarborClaudeTests(unittest.TestCase):
	"""Harbor's Claude: an administrator's AI on the token sent with Use on every server, through Harbor, which never puts
	the token where Claude (or they) could read it"""
	def test_given_to_an_administrator_or_a_user_never_the_owner(self):
		import sys
		sys.path.insert(0, str(APP.parents[1] / "lib"))
		import access
		self.assertTrue(access.ai_harbor({"id": "u_1", "role": "admin", "ai_harbor": True}))
		self.assertFalse(access.ai_harbor({"id": "u_1", "role": "admin"}))
		self.assertTrue(access.ai_harbor({"id": "u_1", "role": "user", "ai_harbor": True}))
		self.assertFalse(access.ai_harbor({"id": access.ROOT, "role": "admin", "ai_harbor": True}))
		self.assertTrue(access.clean({"username": "ann", "role": "admin", "ai_harbor": True})["ai_harbor"])
		self.assertTrue(access.clean({"username": "bo", "role": "user", "ai_harbor": True})["ai_harbor"])

	def test_the_token_is_the_one_sent_kept_here_or_its_copy_there(self):
		import glob
		import json
		import re
		token, other = "sk-ant-oat01-" + "a" * 40, "sk-ant-oat01-" + "b" * 40
		with tempfile.TemporaryDirectory() as folder:
			spread, ai = Path(folder) / "secrets", Path(folder) / "ai"
			spread.mkdir()
			(ai / "u_2").mkdir(parents=True)
			names = lifted("ai_harbor_token", AI_TOKEN_RE=re.compile(r"sk-ant-oat01-[A-Za-z0-9_-]{20,400}"), AI_SPREAD_DIR=str(spread),
						   AI_DIR=str(ai), glob=glob, json=json, os=os)
			self.assertEqual(names["ai_harbor_token"](), "")
			# A server it was sent to: the copy written as a login there
			(ai / "u_2" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": other}}))
			(ai / "u_2" / ".harbor-from").write_text("master\n")
			self.assertEqual(names["ai_harbor_token"](), other)
			# The server it was made on: the one kept there, before any login
			(spread / "u_1.token").write_text(token + "\n")
			self.assertEqual(names["ai_harbor_token"](), token)

	def test_claude_is_sent_to_harbor_with_its_chats_key_not_the_token(self):
		names = lifted("ai_inside_env", AI_HOME="/home/harbor-ai", AI_RUN_AS="www-data", AI_CLAUDE_PREFIX="/api/ai/claude/")
		env = {"HARBOR_AI_URL": "http://127.0.0.1:5000", "HARBOR_AI_SITE": ""}
		inside = names["ai_inside_env"](env, "chat-key", True)
		self.assertEqual(inside["ANTHROPIC_BASE_URL"], "http://127.0.0.1:5000/api/ai/claude")
		self.assertEqual(inside["ANTHROPIC_AUTH_TOKEN"], "chat-key")
		self.assertFalse(any("sk-ant" in value for value in inside.values()))
		self.assertNotIn("ANTHROPIC_BASE_URL", names["ai_inside_env"](env, "chat-key"))

	def test_the_api_alone_is_passed_on_with_harbors_token(self):
		import re
		import ssl
		from unittest import mock
		from flask import Flask, Response, abort, g, jsonify, request
		flask_app = Flask("test")
		token = "sk-ant-oat01-" + "c" * 40

		class Fake:
			app = None

			def route(self, *args, **kwargs):
				return lambda function: function
		sent = {}

		class Answer:
			status = 200

			def getheaders(self):
				return [("Content-Type", "text/event-stream"), ("request-id", "r1"), ("Set-Cookie", "x")]

			def read1(self, size):
				return sent.pop("chunk", b"")

		class Connection:
			def __init__(self, host, **kwargs):
				sent["host"] = host

			def request(self, method, path, body=None, headers=None):
				sent.update(method=method, path=path, body=body, headers=headers, chunk=b"data: ok\n\n")

			def getresponse(self):
				return Answer()

			def close(self):
				pass
		names = lifted("api_ai_claude", "AI_CLAUDE_PREFIX", "AI_CLAUDE_HOST", "AI_CLAUDE_BETA", "AI_CLAUDE_DROP", "AI_CLAUDE_BACK",
					   app=Fake(), g=g, request=request, jsonify=jsonify, Response=Response, abort=abort, re=re, ssl=ssl, ai_harbor_token=lambda: token)
		with mock.patch("http.client.HTTPSConnection", Connection):
			with flask_app.test_request_context("/api/ai/claude/v1/messages?beta=true", method="POST", data=b"{}",
												headers={"Authorization": "Bearer chat-key", "anthropic-beta": "claude-code-20250219", "X-Forwarded-For": "1.2.3.4"}):
				g.ai_claude = True
				answer = names["api_ai_claude"]("v1/messages")
				self.assertEqual(answer.status_code, 200)
				self.assertEqual(b"".join(answer.response), b"data: ok\n\n")
				self.assertNotIn("Set-Cookie", answer.headers)
				headers = {key.lower(): value for key, value in sent["headers"].items()}
				self.assertEqual(sent["host"], "api.anthropic.com")
				self.assertEqual(sent["path"], "/v1/messages?beta=true")
				self.assertEqual(headers["authorization"], f"Bearer {token}")
				self.assertEqual(headers["anthropic-beta"], "claude-code-20250219,oauth-2025-04-20")
				self.assertNotIn("x-forwarded-for", headers)
				# Nothing of the account: the API alone
				self.assertEqual(names["api_ai_claude"]("api/oauth/usage")[1], 404)
				# Not let in by protect (no chat's key on Harbor's Claude): nothing passed on
				g.ai_claude = False
				with self.assertRaises(Exception):
					names["api_ai_claude"]("v1/messages")


if __name__ == "__main__":
	unittest.main()
