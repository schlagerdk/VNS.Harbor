"""A locked site is said Locked wherever sites are listed, not only on its card: Convert, Export, Usage, Users, Tools,
Needs attention, the members' sites, Remove server and Adopt. There it is a badge that only says it; it is undone only by
a button, Locked with Unlock under the pointer: by the site's title, on an environment's card and in Convert (1.0.194)"""
import json
from pathlib import Path
import re
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"
STYLE = APP_JS.parent / "style.css"


def body(text, start):
	"""A function of app.js, from its start to the line that closes it"""
	at = text.index(start)
	return text[at:text.index("\n}\n", at) + 3]


class LockListedTests(unittest.TestCase):
	def test_the_lock_is_a_badge_found_by_name_and_server(self):
		text = APP_JS.read_text()
		harness = """
const el = (tag, props, ...children) => ({ tag, ...props, children, dataset: {} });
const svgIcon = (name) => "icon:" + name;
const formatDate = () => "01.12.2026";
const envKeyOf = (env) => env.key;
let currentUser = { admin: true };
%s
%s
let allSites = [
	{ name: "a.example.com", locked: { by: "admin" }, env_locks: { test: { by: "admin" } }, environments: [] },
	{ name: "a.example.com", harbor_server: "member", locked: null, env_locks: { test: { by: "admin" } }, environments: [] },
	{ name: "b.example.com", locked: null, env_locks: {}, environments: [] },
];
const marks = (site, env) => listedLockMarks(site, env).map((badge) => [badge.tag, badge.className, badge.children[1]]);
const found = {
	here: marks(listedSite("a.example.com")),
	// The whole site's lock is the one said, not its environment's as well
	hereTest: listedLockMarks(listedSite("a.example.com"), { key: "test" }).length,
	member: marks(listedSite("a.example.com", "member")),
	memberTest: marks(listedSite("a.example.com", "member"), { key: "test" }),
	memberProd: marks(listedSite("a.example.com", "member"), { key: "prod" }),
	open: marks(listedSite("b.example.com")),
	gone: marks(listedSite("c.example.com")),
	unknownServer: listedSite("b.example.com", "other"),
	button: lockToggle(listedSite("a.example.com")),
	action: lockToggle(listedSite("a.example.com"), null, null, { action: true }).className,
};
currentUser = { admin: false };
found.user = lockToggle(listedSite("a.example.com"));
console.log(JSON.stringify(found));
""" % (body(text, "function lockedText("), text[text.index("// Locked, a badge wherever a lock is shown"):text.index("function compactEnvironmentRow(")])
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		found = json.loads(result.stdout)
		# Only said: a badge, never a button that unlocks it
		self.assertEqual(found["here"], [["span", "lock-info", "Locked"]])
		self.assertEqual(found["hereTest"], 1)
		# The same name on a member is that member's site, with its own lock
		self.assertEqual(found["member"], [])
		self.assertEqual(found["memberTest"], [["span", "lock-info", "Locked"]])
		self.assertEqual(found["memberProd"], [])
		self.assertEqual(found["open"], [])
		self.assertEqual(found["gone"], [])
		self.assertIsNone(found["unknownServer"])
		button = found["button"]
		self.assertEqual((button["tag"], button["type"], button["dataset"]["tone"]), ("button", "button", "amber"))
		self.assertIn("by admin", button["title"])
		self.assertEqual([part["children"][1] for part in button["children"]], ["Locked", "Unlock"])
		self.assertIn("lock-toggle", button["className"])
		# In Convert…'s place: as large as it, not small
		self.assertEqual(found["action"], "toned-action lock-toggle as-action")
		# A lock is the administrators'
		self.assertIsNone(found["user"])

	def test_every_list_of_sites_says_it(self):
		text = APP_JS.read_text()
		lists = ("function siteCard(", "function renderSiteAttention(", "async function openExportSettings(", "function siteGrantRow(",
			"function toolUsage(", "function askRemoveServer(", "function renderMemberSites(", "function openAdoptDialog(")
		for start in lists:
			with self.subTest(start):
				self.assertIn("listedLockMarks(", body(text, start))
		usage = body(text, "async function openUsageSettings(")
		self.assertIn("lockBadge(siteOf(item.name))", usage)
		self.assertIn("envLockedMark(siteOf(item.site), env)", usage)

	def test_only_a_button_unlocks_it(self):
		"""A badge never unlocks (1.0.194): only Locked by the site's title, on an environment's card and in Convert"""
		text = APP_JS.read_text()
		callers = [text[:at].count("\n") + 1 for at in (match.start() for match in re.finditer(r"lockToggle\(", text))]
		places = sorted({re.findall(r"\n(?:async )?function (\w+)\(", text[:text.index("\n", sum(len(line) + 1 for line in text.split("\n")[:line - 1]))])[-1] for line in callers})
		self.assertEqual(places, ["envPanel", "lockToggle", "openConvertSettings", "siteLockControl"])
		self.assertIn("const toggle = lockToggle(site, env);", body(text, "function envPanel("))
		# Clicked, it opens no card it stands in
		toggle = body(text, "function lockToggle(")
		self.assertIn("event.preventDefault();", toggle)
		self.assertIn("event.stopPropagation();", toggle)

	def test_locked_says_unlock_under_the_pointer(self):
		css = STYLE.read_text()
		# Both words in one place, the hidden one only hidden: it does not jump under the pointer
		self.assertIn("button.lock-toggle > span { display: inline-flex; grid-area: 1 / 1;", css)
		self.assertIn("button.lock-toggle .lock-open { visibility: hidden; }", css)
		# The padlock stays put: both words start where their column does, not each centred on its own
		self.assertIn("button.lock-toggle { display: inline-grid; grid-template-columns: max-content; justify-content: center; justify-items: start;", css)
		self.assertNotRegex(css, r"button\.lock-toggle[^{]*\.lock-(open|shut)[^{]*\{ display: none")
		self.assertIn("button.lock-toggle:hover:not(:where(:disabled, .disabled, .off)), button.lock-toggle:focus-visible { --tone: var(--green); }", css)
		self.assertNotIn("site-locked-mark", css + APP_JS.read_text())
		# A button looks as Harbor's other toned buttons, never as a badge (a badge only says it, a button does it)
		self.assertNotRegex(css, r"button\.lock-toggle[^{]*\{[^}]*border-radius")

	def test_a_locked_site_is_exported_without_being_deleted(self):
		"""A customer moving away is given theirs while it is locked: Export… stays, its deletion waits until it is unlocked"""
		text = APP_JS.read_text()
		export = body(text, "async function openExportSettings(")
		self.assertIn('[tonedButton("Export…", "download", "purple", () => askExport(site, locked))]', export)
		# Locked is only said there, never undone: a badge
		self.assertIn("listedLockMarks(listedSite(site.site, server))", export)
		self.assertIn("listedLockMarks(listedSite(site.site, server), shown(site, env))", export)
		dialog = body(text, "function askExport(")
		self.assertIn("...(locked ? [el(\"p\"", dialog)
		self.assertIn(": [remove, warning, databases]), ...notes]", dialog)

	def test_convert_says_it_once_in_convert_s_place(self):
		"""Harbor changes nothing of it until it is unlocked: no Convert… or Roll back…. An environment locked alone has
		Locked, a button as large as Convert…, in its place; a whole site locked has it once, by its name, not on each row. Clicked, it unlocks it on its own server and the list is
		drawn again"""
		text = APP_JS.read_text()
		convert = body(text, "async function openConvertSettings(")
		# An environment locked alone: Locked on its row; the whole site: once, by its name, not on every row
		self.assertIn("const lockButton = siteLocked ? null : lockToggle(siteHere, listedEnv(item), redraw, { action: true });", convert)
		self.assertIn("const locked = siteLocked || Boolean(lockButton);", convert)
		self.assertIn("...[lockToggle(listedSite(site, server), null, redraw, { action: true })].filter(Boolean)", convert)
		self.assertIn("...(locked ? [] : item.can_rollback ?", convert)
		# Faded as a locked site's card, all but Locked
		self.assertIn('className: "convert-entry" + (locked ? " is-locked" : "")', convert)
		self.assertIn('className: "convert-group" + (listedSite(site, server)?.locked ? " is-locked" : "")', convert)
		self.assertIn(".convert-entry.is-locked > .convert-row > :not(.lock-toggle, .convert-end)", STYLE.read_text())
		# Faded, not lighter under the pointer
		self.assertNotIn(".convert-entry.is-locked:hover", STYLE.read_text())
		self.assertIn(".convert-group.is-locked > .convert-group-head > :not(.export-site-action)", STYLE.read_text())
		toggle = body(text, "function lockToggle(")
		self.assertIn("env ? toggleEnvLock(site, env, true, server) : toggleSiteLock(site, true, server)", toggle)
		self.assertIn("!currentUser?.admin) return null", toggle)
		for start in ("async function toggleSiteLock(", "async function toggleEnvLock("):
			with self.subTest(start):
				self.assertIn("api(viaPath(server, `/api/sites/", body(text, start))

	def test_a_lock_is_said_once(self):
		"""A locked site's environments say nothing of their own locks on its card and page: the site's says it"""
		text = APP_JS.read_text()
		self.assertEqual(len(re.findall(r"site\.locked \? null : envLockedMark\(site, env\)", text)), 2)
		self.assertIn("if (envLocked && !site.locked) heading.append(envLockedMark(site, env));", text)
		# In the list of environments its badge stands in the column for its status line, not faded with the row around it
		self.assertIn(".env.is-locked > .env-head > :has(.lock-info) > :not(.lock-info)", STYLE.read_text())
		# By the site's title: Lock site, the whole site (an environment has its own Lock); Check below it is not amber
		self.assertIn('tonedButton("Lock site", "lock", "amber", () => toggleSiteLock(site, false))', body(text, "function siteLockControl("))
		# Not on the admin site, Harbor itself
		self.assertIn("if (!currentUser.admin || (site.admin && !locked)) return null;", body(text, "function siteLockControl("))
		self.assertIn('"Check": ["download", "teal"]', text)
		# Lock among an environment's actions, never the main site's (Lock site by the title locks that); a main site
		# locked alone before can still be unlocked there
		self.assertIn("!site.locked && (envLocked || isTarget(env))) {", body(text, "function envPanel("))
		# At the right, before Delete site or Remove environment, set off from it by a thin line
		panel = body(text, "function envPanel(")
		self.assertIn('const end = manage.querySelector(":scope > .push-right, :scope > button.danger");', panel)
		self.assertIn('end.classList.add("group-start");', panel)
		self.assertIn('envLock.classList.add("push-right");', panel)
		self.assertIn(".actions > .push-right + button.group-start { margin-left: 17px; }", STYLE.read_text())
		# On the page an environment's Locked badge only says it; the button among its actions unlocks it
		# Lock site, as Delete site beside it, in amber with a padlock
		self.assertIn('addManage("Lock site", () => toggleEnvLock(site, env, false), "env-lock");', text)
		self.assertIn('"Lock site": ["lock", "amber"]', text)


if __name__ == "__main__":
	unittest.main()
