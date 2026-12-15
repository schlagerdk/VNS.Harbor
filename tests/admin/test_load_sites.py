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
let syncAsked = [];
const refreshSyncWaiting = (servers) => { syncAsked = servers; };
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
	// What waits to be synced is asked of this server and each member
	assert.deepEqual(syncAsked, ["", "test-01"]);
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
		result = subprocess.run(["node", "-e", load + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


	def test_the_page_is_not_said_to_be_empty_while_sites_are_still_read(self):
		"""A master without sites of its own showed Your first site for a moment: the members' list, drawn last, did not wait"""
		source = (APP / "static/app.js").read_text()
		start = source.index("const sitesStillRead = ")
		words = source[start:source.index("// A site is running when any of its services is", start)]
		harness = r"""
const assert = require("node:assert/strict");
let currentUser = {admin: true, master: true}, serverContext = "", multiSelecting = false, sitesLoaded = true, windowsSitesRead = true, windowsListed = 0;
let memberSites = [];
const memberSitesRead = {"test-01": {state: "loading"}};
const nodes = {};
const $ = (id) => nodes[id] ||= {hidden: true, replaceChildren: () => {}, classList: {toggle: () => {}, remove: () => {}}};
const memberSitesWaiting = () => false, overviewSites = () => [], listedSites = () => [], matches = () => true;
const empty = () => { renderMemberSites(); return !$("#no-sites").hidden; };
assert.equal(empty(), false);
memberSitesRead["test-01"].state = "done";
assert.equal(empty(), true);
windowsSitesRead = false;
assert.equal(empty(), false);
currentUser.admin = false;
assert.equal(empty(), true);
sitesLoaded = false;
assert.equal(empty(), false);
"""
		result = subprocess.run(["node", "-e", words + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_a_members_site_reloaded_waits_for_its_member_instead_of_going_to_all_sites(self):
		"""A site on a member, reloaded on the master, went to All sites: the master's own sites had come, the member's not"""
		source = (APP / "static/app.js").read_text()
		start = source.index("// Each member's sites as last read, shown as they come:")
		helpers = source[start:source.index("// Each member's keep-alive problems as last read")]
		render = source[source.index("function renderSite(name) {"):]
		guard = render[render.index("const site = allSites.find"):render.index("const actions = el(")]
		harness = helpers + "function guard(name) {\n" + guard + "\treturn site;\n}\n" + r"""
let allSites = [{name: "own.example.com"}], sitesLoaded = true, went = "", said = "";
const go = (hash) => { went = hash; };
const node = () => ({replaceChildren() {}, append(item) { said = item.textContent; }, classList: {remove() {}}});
const $ = () => node();
const el = (tag, props) => props;
memberSitesRead["test-01"] = {state: "loading", sites: []};
guard("shop.example.com");
if (went || said !== "Loading…") throw new Error("first read: " + went + " " + said);
memberSitesRead["test-01"] = {state: "done", sites: [], answered: true};
guard("shop.example.com");
if (went !== "#sites") throw new Error("answered: " + went);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_a_servers_group_says_how_many_sites_are_up_and_down(self):
		"""(7) beside old-prod-01 said nothing of how they were: 5 up · 2 down, by each environment (a site's 9 said 1 up)"""
		source = (APP / "static/app.js").read_text()
		states = source[source.index("const countOf = "):source.index("function renderSites() {")]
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
// A static site said as static while Apache runs: prod-01's 15 said nothing (19 sites, 4 up, all of them answering)
const statics = [{ apache: "active" }, { apache: "failed" }, { mode: "remote", apache: "active" }, { unit: "a", state: "active", apache: "failed" }];
if (statics.map((env) => envUpState(env)).join(",") !== "static,down,,up") throw new Error(statics.map((env) => envUpState(env)).join(","));
// A server with an older Harbor does not say Apache's state: an HTML site is static by its kind
if (envUpState({}, { kind: "html" }) !== "static") throw new Error("html by its kind");
const [mixed] = serverSiteStates(["up", "static", "static", "down"]);
if (text(mixed).replace(/\s+/g, " ").trim() !== "1 up 2 static 1 down") throw new Error(text(mixed));
// Its count in words: the sites, and their other environments with them (kikayo's one site with 8 more said 1, then 9 up)
const isTarget = (env) => env.key !== "main";
const site = (more) => ({ environments: [{ key: "main" }, ...Array.from({ length: more }, (_, i) => ({ key: "e" + i }))] });
const said = (sites) => serverSiteCount(sites).textContent;
if (said([site(8)]) !== "1 site & 8 environments") throw new Error(said([site(8)]));
if (said([site(0), site(0)]) !== "2 sites") throw new Error(said([site(0), site(0)]));
if (said([site(1)]) !== "1 site & 1 environment") throw new Error(said([site(1)]));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_environments_of_a_server_that_does_not_answer_are_shown_where_they_are(self):
		"""test-01 down hid its sites' environments on prod-01 everywhere: they were under its main sites, as last read"""
		source = (APP / "static/app.js").read_text()
		start = source.index("// Each member's sites as last read, shown as they come:")
		compose = source[start:source.index("async function loadSites()")]
		harness = compose + r"""
let currentUser = {admin: true}, managedElsewhere = new Set();
const serverNameOf = (host) => host.split(".")[0];
const main = {name: "shop.example.com", environments: []};
const env = {name: "shop.example.com", managed_by: {site: "shop.example.com", host: "test-01.example.com"}, environments: []};
const shown = () => composeSites([], ["test-01", "prod-01"]).map((site) => site.harbor_server).sort().join(",");
// Both answer: the environment is its main site's
memberSitesRead["test-01"] = {state: "done", sites: [main], answered: true};
memberSitesRead["prod-01"] = {state: "done", sites: [env], answered: true};
if (shown() !== "test-01") throw new Error("both: " + shown());
// test-01 does not answer: prod-01's environment is a site of its own, its main site still as last read
memberSitesRead["test-01"] = {state: "quiet", sites: [main], answered: false};
if (shown() !== "prod-01,test-01") throw new Error("quiet: " + shown());
if (managedElsewhere.size) throw new Error("still hidden elsewhere");
// Asked again, not answered yet: still shown
memberSitesRead["test-01"] = {state: "loading", sites: [main], answered: false};
if (shown() !== "prod-01,test-01") throw new Error("asked again: " + shown());
// Read for the first time: it waits for it, not shown on its own a moment
memberSitesRead["test-01"] = {state: "loading", sites: []};
if (shown() !== "") throw new Error("first read: " + shown());
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
