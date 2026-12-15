"""Restart… on OS updates: a server that asks to be restarted after an update is restarted from Harbor, as the mail
server was, and the page waits for its next boot (1.0.231)"""
import ast
from pathlib import Path
import re
import subprocess
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "admin/app.py"
JS = ROOT / "admin/static/app.js"


class FakeApp:
	logger = types.SimpleNamespace(exception=lambda *args: None)

	def route(self, *args, **kwargs):
		return lambda function: function


class ServerRestartTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.boot = Path(folder.name) / "boot_id"
		self.boot.write_text("first-boot\n")
		self.ran, self.audited = [], []
		self.request = types.SimpleNamespace(method="POST")
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("boot_id", "api_health_reboot")]

		def run(command, **kwargs):
			self.ran.append(command)
			return subprocess.CompletedProcess(command, 0)
		self.namespace = {"app": FakeApp(), "require_admin": lambda: None, "jsonify": lambda **data: data, "request": self.request,
						  "subprocess": types.SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError),
						  "audit": self.audited.append, "error": lambda text, status=400: ({"error": text}, status), "BOOT_ID": str(self.boot)}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "restart", "exec"), self.namespace)

	def test_the_restart_is_put_off_a_moment_and_said_with_the_boot_it_leaves(self):
		self.assertEqual(self.namespace["api_health_reboot"](), {"boot": "first-boot"})
		self.assertEqual(self.ran, [["systemd-run", "--on-active=5", "systemctl", "reboot"]], "the answer reaches the page before it goes")
		self.assertEqual(self.audited, ["Rebooted the server"])

	def test_the_page_learns_the_boot_it_is_in_without_restarting(self):
		self.request.method = "GET"
		self.boot.write_text("next-boot\n")
		self.assertEqual(self.namespace["api_health_reboot"](), {"boot": "next-boot"})
		self.assertEqual(self.ran, [])

	def test_os_updates_has_restart_where_a_restart_is_asked_for(self):
		"""Only the mail server had Restart…: a Harbor server's OS updates said Restart needed and offered nothing"""
		source = JS.read_text()
		card = source[source.index("function healthUpdatesCard("):source.index("const OS_UPDATE_RESTARTS")]
		self.assertRegex(card, re.escape('...(updates.reboot ? [tonedButton("Reboot…", "restart", "orange", restartServer)] : [])'))
		self.assertIn('api("/api/health/reboot", { json: {} })', source)

	def test_a_member_rebooted_from_its_section_is_rebooted_by_the_server_whose_page_it_is(self):
		"""Reboot… on a member's hardware row on the master's Health ran on the member (its section's server), which knows
		no server by its own name: No server min-test"""
		source = JS.read_text()
		listed = source[source.index("async function restartListedServer("):source.index("async function restartServer(")]
		self.assertIn('runServers({ action: "reboot", name: item.name }, { server: serverContext, fixed: true })', listed)
		self.assertIn("async function runServers(payload, where = {}) {\n\tconst t = await openTask({ kind: \"servers\", ...payload }, where);", source)
		# The server picked at the top reboots itself
		self.assertIn("server && server !== serverContext ? restartListedServer({ name: server }) : restartServer()", source)

	def test_health_is_read_again_after_a_reboot_from_it(self):
		"""Hotplug after a reboot stayed on Health after the reboot had taken it in"""
		source = JS.read_text()
		self.assertIn('else if (payload.action === "reboot" && serverTabOpen("health")) await openHealth();', source)


	def test_rebooting_the_mail_server_says_what_its_reboot_does_and_offers_no_addresses(self):
		"""Reboot mail? said its sites, SQL Server and admin go away, which it has none of, and Safari offered e-mail
		addresses in the field to type its name in, as the text by it says mail"""
		source = JS.read_text()
		listed = source[source.index("async function restartListedServer(item) {"):source.index("async function restartServer() {")]
		self.assertIn("mail waits at its senders", listed)
		self.assertIn("item.mailcow", listed)
		page = (ROOT / "admin/templates/index.html").read_text()
		field = re.search(r'<input id="prompt-input"[^>]*>', page)[0]
		self.assertIn('name="prompt-search"', field)
		self.assertIn('autocomplete="off"', field)


	def test_no_error_is_shown_while_the_page_waits_for_the_server(self):
		"""Safari's Load failed came up over Switching over: what is asked in the background fails while the server is away"""
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index("function waitingForServer() {")
		words = source[start:source.index('	const container = $("#toasts");', start)]
		harness = """
	return "shown"; }
const overlay = { open: true, failed: false, classList: { contains: () => overlay.failed } };
const $ = () => overlay;
console.warn = () => {};
const check = (is, want) => { if (is !== want) throw new Error(`${is} is not ${want}`); };
check(toast("Load failed", "error"), undefined);
check(toast("It is back"), "shown");
overlay.failed = true;
check(toast("Load failed", "error"), "shown");
overlay.failed = false;
overlay.open = false;
check(toast("Load failed", "error"), "shown");
"""
		result = subprocess.run(["node", "-e", words + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_a_member_restarting_does_not_hold_the_page_on_loading(self):
		"""With a member restarting, the master's page stood on Loading… until its connection gave up: each member is
		waited for a while at most, its sites shown when it answers again"""
		source = JS.read_text()
		wait = source[source.index("const MEMBER_WAIT = "):source.index("// A user given access on a master's members sees one Harbor:")]
		harness = wait.replace("const MEMBER_WAIT = 8000;", "const MEMBER_WAIT = 50;") + """
const never = new Promise(() => {});
memberAnswer(never, "test-01").then(() => process.exit(2), (error) => {
	if (!/test-01 does not answer/.test(error.message)) process.exit(3);
	memberAnswer(Promise.resolve({ sites: [1] }), "prod-01").then((found) => process.exit(found.sites.length === 1 ? 0 : 4));
});
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=30)
		self.assertEqual(result.returncode, 0, result.stderr)
		load = source[source.index("async function loadSites() {"):source.index("// A master's members and their sites (phase 13)")]
		self.assertIn("memberAnswer(api(`/api/via/${encodeURIComponent(name)}/sites`), name)", load)
		self.assertIn("memberAnswer(api(viaPath(server, \"/api/keep-alive/log\")), server)", load)
		self.assertIn("setTimeout(() => run(loadSites), 20000)", load)
		# A member that hosts no sites (sql-02) is not asked for them, nor said not to answer in the list
		self.assertIn("const siteMembers = userMembers.filter((name) => !(currentUser.members_no_web || []).includes(name));", load)
		self.assertIn("const reads = siteMembers.map(", load)
		# The list drawn with this server's sites before the members have answered, each member's group filled as it does
		self.assertLess(load.index("sitesFirstShown?.()"), load.index("await Promise.all([...reads, ...memberChecks])"))
		self.assertIn(".then(show)", load)
		start = source[source.index("const shown = new Promise((resolve) => { sitesFirstShown = resolve; });"):]
		self.assertIn("await Promise.race([loading, shown])", start[:400])
		# A member's group spins while it is read, and says when it does not answer
		render = source[source.index("function renderSites() {"):source.index("// A Windows server's sites, listed where they are")]
		self.assertIn('"Reading its sites…"', render)
		self.assertIn("does not answer: it may be restarting", render)
		# Usage, Convert DB, Export Site and Changes: every member's section at once, each with its own small ring in its
		# head, folded and counted as a server's group on the overview
		members = source[source.index("async function openOnMembers("):source.index("async function apiCall(")]
		self.assertIn('loadingState(same ? "Reading again…" : "Reading its sites…", "span")', members)
		self.assertIn("serverFold(`${list.id}:${name}`", members)
		# A server shown once it has something, not shown and then taken away (linux-02 in Convert DB): hidden at first
		# unless it had something when last read, shown when it answers with something or with an error
		self.assertIn("if (!same) sections.forEach((section, index) => { section.hidden = !had.has(members[index]); });", members)
		self.assertIn('if (part.dataset.count !== "0") sections[index].hidden = false;', members)
		self.assertIn("membersShown.set(list.id, new Set(members.filter((name, index) => !empty[index])));", members)
		# Usage on Harbor Master has the master's own sites too, as Convert DB, Export Site and Changes (linux-01 was not
		# there); its own part is not taken for the whole page (no master's sections in it again)
		usage = source[source.index("async function openUsageSettings("):]
		usage = usage[:usage.index("\n}\n")]
		self.assertIn("await openUsageSettings(fresh, name, into); }, true);", usage)
		# Its servers' heads counted as the other parts' (Usage had none)
		self.assertIn("list.dataset.sites = JSON.stringify(all.sites.map((item) => item.name));", usage)
		# A server with databases alone (sql-02) says how many by its name, not nothing
		self.assertIn("list.dataset.databases = String(all.connections.reduce((sum, connection) => sum + connection.databases.length, 0));", usage)
		self.assertIn('countOf(databases, "database")', members)
		self.assertIn('const own = !server && !list.classList.contains("member-pane-list");', usage)
		self.assertIn("if (own && masterSettings()) {", usage)
		import re
		self.assertEqual(re.findall(r"!server\b", usage.replace("const own = !server &&", "")), [])
		self.assertIn("serverSiteCount(sites)", members)
		self.assertIn('list.replaceChildren(...list.querySelectorAll(":scope > .member-keep"), ...sections);', members[:members.index("await Promise.all")])
		# Changes' history card there at once (as last read, or waiting), above the sites, not after them, and kept while
		# they are read again
		changes = source[source.index("async function openChangesSettings("):]
		changes = changes[:changes.index("\n}\n")]
		self.assertIn("readHistoryCard(list, servers)", changes)
		self.assertIn("const history = section ? null : readHistoryCard(list, [server]);", changes)
		self.assertLess(changes.index("readHistoryCard(list, [server])"), changes.index('api(viaPath(server, "/api/history-sites"))'))
		place = source[source.index("function placeHistoryCard("):]
		place = place[:place.index("\n}\n")]
		self.assertIn("histories ? historyCard(histories, servers) : historyWaiting()", place)
		self.assertIn('card.classList.add("history-all", "member-keep");', place)


if __name__ == "__main__":
	unittest.main()
