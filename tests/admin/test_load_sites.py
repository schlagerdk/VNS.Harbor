from pathlib import Path
import subprocess
import unittest


APP = Path(__file__).resolve().parents[2] / "admin"


class LoadSitesTests(unittest.TestCase):
	def test_members_sites_stay_while_they_are_read_again(self):
		# On a master, what reads the list while the members answer (Export Site's databases) found no site at all
		source = (APP / "static/app.js").read_text()
		start = source.index("async function loadSites()")
		# With what it reads each member with, waits for and puts together the list with (1.0.268: each member shown as it
		# answers)
		helpers = source[source.index("const MEMBER_WAIT = "):source.index("// A user given access on a master's members sees one Harbor:")] \
			+ source[source.index("// Each member's sites as last read, shown as they come:"):start]
		load = helpers + source[start:source.index("\n}\n", start) + 3]
		harness = r"""
const assert = require("node:assert/strict");
let currentUser = {admin: true, master: true}, accessSnapshot = "", serverContext = "", managedElsewhere = new Set(), sitesLoaded = false;
let defaultUmbracoVersion = "", keepAliveProblems = [], currentView = "server";
const site = {name: "test.example.com", environments: [{key: "main", database: "SQLite"}]};
let allSites = [{...site, harbor_server: "test-01"}];
let answer, seen;
const member = new Promise((resolve) => { answer = resolve; });
const api = (url) => {
	if (url === "/api/me") return Promise.resolve(currentUser);
	if (url === "/api/sites") return Promise.resolve({sites: []});
	if (url.startsWith("/api/via/")) { seen = allSites.map((item) => item.name); return member; }
	return Promise.resolve({});
};
const applyAccess = () => {}, userContext = () => {}, monitorUpdateCheck = () => {}, renderSites = () => {}, showWindowsMenu = () => {};
const joinedMembers = () => ["test-01"], onMasterItself = () => false, refreshWindowsSites = () => {};
const readDomainOwners = async () => {};
const $ = () => ({});
const serverNameOf = () => "", renderSite = () => {}, run = () => {}, refreshUsageOver = async () => {};
(async () => {
	const loading = loadSites();
	await new Promise((resolve) => setImmediate(resolve));
	assert.deepEqual(seen, ["test.example.com"]);
	answer({sites: [site]});
	await loading;
	assert.deepEqual(allSites.map((item) => item.harbor_server), ["test-01"]);
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
		result = subprocess.run(["node", "-e", load + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


	def test_a_servers_group_says_how_many_sites_are_up_and_down(self):
		"""(7) beside old-prod-01 said nothing of how they were: 5 up · 2 down, by each environment (a site's 9 said 1 up)"""
		source = (APP / "static/app.js").read_text()
		states = source[source.index("function serverSiteCount("):source.index("function renderSites() {")]
		harness = states + r"""
const el = (tag, props = {}, ...children) => ({ tag, ...props, children });
const text = (node) => typeof node === "string" ? node : (node.children || []).map(text).join(" ");
const [box] = serverSiteStates(["up", "up", "down", "", "up"]);
if (text(box).replace(/\s+/g, " ").trim() !== "3 up 1 down") throw new Error(text(box));
if (serverSiteStates(["", ""]).length) throw new Error("none to say");
if (text(serverSiteStates(["up"])[0]).trim() !== "1 up") throw new Error("only up");
// Each environment counted, not the site: kikayo's one site with 9 running said "1 up"
const envs = [{ unit: "a", state: "active" }, { unit: "b", state: "failed" }, { unit: "c", state: "inactive" }, { unit: "d", state: "activating" },
	{ mode: "remote", state: "unknown" }, { mode: "remote", state: "active" }, {}];
if (envs.map(envUpState).join(",") !== "up,down,down,,,up,") throw new Error(envs.map(envUpState).join(","));
// Its count: the sites, and their other environments after a plus (kikayo's one site with 8 more said 1, then 9 up)
const isTarget = (env) => env.key !== "main";
const site = (more) => ({ environments: [{ key: "main" }, ...Array.from({ length: more }, (_, i) => ({ key: "e" + i }))] });
if (serverSiteCount([site(8)]).textContent !== "1 + 8") throw new Error(serverSiteCount([site(8)]).textContent);
if (serverSiteCount([site(0), site(0)]).textContent !== "2") throw new Error("no more");
if (serverSiteCount([site(1), site(2)]).title !== "2 sites, and 3 more environments") throw new Error(serverSiteCount([site(1), site(2)]).title);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
