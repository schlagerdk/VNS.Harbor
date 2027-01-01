"""The filters above the sites (All, With environments, Umbraco, …) work for every user, also one whose header has no
search (a user's never had one, so a click on a filter was undone at once; 1.0.77)"""
import ast
import json
from pathlib import Path
import subprocess
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


def function_source(text, name):
	"""A top-level JS function's source, up to the closing brace at the start of a line"""
	start = text.index(f"\nfunction {name}(") + 1
	return text[start:text.index("\n}\n", start) + 2]


class SiteFilterTests(unittest.TestCase):
	def test_a_filter_stays_chosen_without_the_search(self):
		render = function_source((ADMIN / "static/app.js").read_text(), "renderSites")
		head = render[:render.index("renderStats(siteCount <= 1);")]
		harness = """
let filter = "umbraco", query = "shop";
const field = { value: "shop", hidden: false };
const $ = () => field;
const run = (sites, header) => {
	const listedSites = () => sites;
	const currentUser = { header };
	eval(%s);
	return { filter, query, hidden: field.hidden };
};
console.log(JSON.stringify([run([1, 2, 3], { search: false }), run([1], { search: true })]));
""" % json.dumps(head[head.index("{") + 1:])
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		without_search, one_site = json.loads(result.stdout)
		self.assertEqual(without_search, {"filter": "umbraco", "query": "", "hidden": True}, "the filter is kept, the search emptied")
		# One site needs no filter: renderStats shows All then, the one chosen kept for when there are more
		self.assertEqual(one_site["filter"], "umbraco", "the choice is not undone here")
		stats = function_source((ADMIN / "static/app.js").read_text(), "renderStats")
		self.assertIn('filter = !one && [...usefulChips, ...pending].some(([key]) => key === filterChosen) ? filterChosen : "all";', stats)

	def test_a_filter_chosen_is_kept_over_a_reload(self):
		"""A filter chosen was gone after a reload (Changes' With changes, the sites' Umbraco): kept in the browser, by
		list, and All (the list's first) is no choice to keep"""
		text = (ADMIN / "static/app.js").read_text()
		code = text[text.index("const FILTERS_KEPT = "):text.index("// The chip chosen (filterChosen, kept)")]
		harness = """
const store = {};
const localStorage = { getItem: (key) => store[key] ?? null, setItem: (key, value) => { store[key] = String(value); } };
%s
const check = (got, wanted) => { if (JSON.stringify(got) !== JSON.stringify(wanted)) throw new Error(JSON.stringify(got) + " != " + JSON.stringify(wanted)); };
check(keptFilter("changes", "all"), "all");
keepFilter("changes", "changes", "all");
keepFilter("sites-umbraco", 17, null);
check(keptFilter("changes", "all"), "changes");
check(keptFilter("sites-umbraco", null), 17);
keepFilter("changes", "all", "all");
check(keptFilter("changes", "all"), "all");
check(JSON.parse(store["vns-filters"]), { "sites-umbraco": 17 });
""" % code
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		for name in ('"sites"', '"sites-umbraco"', '"convert"', '"changes"', '"windows"'):
			self.assertIn(f"keepFilter({name}, ", text)
			self.assertIn(f"keptFilter({name}, ", text)

	def test_a_user_has_the_site_search(self):
		tree = ast.parse((ADMIN / "app.py").read_text())
		me = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_me")
		header = next(keyword.value for node in ast.walk(me) if isinstance(node, ast.Call)
					  for keyword in node.keywords if keyword.arg == "header")
		user_header = eval(compile(ast.Expression(header.orelse), "app.py", "eval"), {"HEADER_PARTS": ("search", "addresses", "files", "terminal")})
		self.assertEqual(user_header, {"search": True, "addresses": False, "files": False, "terminal": False})

	def test_the_filters_take_in_the_windows_sites(self):
		"""Umbraco, its versions and C# / .NET counted and filtered this server's sites, never the Windows servers' (1.0.120)"""
		text = (ADMIN / "static/app.js").read_text()
		start = text.index("const umbracoMajorOf = ")
		parts = [text[start:text.index("\n", start)], function_source(text, "umbracoMajors"), function_source(text, "windowsSearched"),
				 text[text.index("function searchWords("):text.index("async function run(action)")]]
		start = text.index("const windowsMatches = ")
		parts.append(text[start:text.index(";\n", start) + 2])
		harness = """
let filter = "all", umbracoMajor = null, multiSelecting = false;
const kindLabel = { umbraco: "Umbraco", csharp: "C# / .NET" };
const currentUser = { admin: true };
const $ = () => ({ value: "" });
const windowsSites = [{ name: "win", sites: [{ folder: "a", kind: "umbraco", umbraco_version: "7.15.11" },
	{ folder: "b", kind: "umbraco", umbraco_version: "18.3.0" }, { folder: "c", kind: "csharp" }] }];
%s
const shown = () => windowsSearched()[0].sites.filter(windowsMatches).map((site) => site.folder).join("");
const out = { all: shown() };
filter = "umbraco"; out.umbraco = shown();
umbracoMajor = 7; out.v7 = shown();
filter = "csharp"; umbracoMajor = null; out.csharp = shown();
filter = "running"; out.running = shown();
// While sites are chosen for a multi action, which cannot choose them, they are not listed
multiSelecting = true; out.choosing = windowsSearched().length; multiSelecting = false;
// A version chosen stays, also as the only one left (Multi action lists fewer sites); not chosen, one version has no chip
out.kept = umbracoMajors([{ kind: "umbraco", umbraco_version: "18.3.2" }], 18).length;
out.single = umbracoMajors([{ kind: "umbraco", umbraco_version: "18.3.2" }]).length;
// While sites are chosen for a multi action, the one version there is shown too
out.choosingOne = umbracoMajors([{ kind: "umbraco", umbraco_version: "18.3.2" }], null, true).map(([major]) => major);
out.majors = umbracoMajors([{ kind: "umbraco", umbraco_version: "13.1.0" }, ...windowsSites[0].sites]).map(([major]) => major);
console.log(JSON.stringify(out));
""" % "\n".join(parts)
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), {"all": "abc", "umbraco": "ab", "v7": "a", "csharp": "c", "running": "", "choosing": 0, "kept": 1, "single": 0, "choosingOne": [18], "majors": [18, 13, 7]})

	def test_what_waits_to_be_synced_is_filtered_under_umbraco(self):
		"""Settings to sync and Data to sync: counted and listed by the server each site is on, and never a Windows site"""
		text = (ADMIN / "static/app.js").read_text()
		parts = [text[text.index("const syncWaitKinds = "):text.index("function refreshSyncWaiting(")], function_source(text, "matches")]
		for name in ("const umbracoMajorOf = ", "const windowsMatches = "):
			start = text.index(name)
			parts.append(text[start:text.index(";\n", start) + 2])
		harness = """
let filter = "umbraco", umbracoMajor = null, serverContext = "";
const kindLabel = { umbraco: "Umbraco" }, attentionFilters = {};
const siteState = () => "active", matchesQuery = () => true;
%s
syncWaiting[""] = { a: ["settings", "data"], b: ["data"] };
syncWaiting.member = { a: ["settings"] };
const sites = [{ name: "a", kind: "umbraco", umbraco_version: "18.4.0" }, { name: "b", kind: "umbraco", umbraco_version: "17.1.0" },
	{ name: "c", kind: "umbraco", umbraco_version: "18.4.0" }, { name: "a", kind: "umbraco", umbraco_version: "18.4.0", harbor_server: "member" }];
const shown = () => sites.filter(matches).map((site) => site.name + (site.harbor_server ? "@" + site.harbor_server : "")).join(" ");
const out = { chips: syncWaitChips(sites), all: shown() };
umbracoMajor = "settings"; out.settings = shown(); out.windows = windowsMatches({ kind: "umbraco", umbraco_version: "18.4.0" });
umbracoMajor = "data"; out.data = shown();
umbracoMajor = 18; out.v18 = shown();
console.log(JSON.stringify(out));
""" % "\n".join(parts)
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), {"chips": [["settings", 2], ["data", 2]], "all": "a b c a@member", "settings": "a a@member",
			"windows": False, "data": "a b", "v18": "a c a@member"})

	def test_down_and_expiry_set_find_the_sites_on_every_server(self):
		"""One that says it has expired was up on Linux, and one that runs but does not answer too; neither could be listed"""
		text = (ADMIN / "static/app.js").read_text()
		start = text.index("const windowsMatches = ")
		parts = [text[text.index("const countOf = "):text.index("function renderSites() {")], function_source(text, "siteState"), function_source(text, "matches"),
				 function_source(text, "problemEnvironment"), function_source(text, "problemOf"), text[start:text.index(";\n", start) + 2]]
		harness = """
let filter = "down", umbracoMajor = null, currentUser = { admin: true };
const kindLabel = {}, attentionFilters = {}, matchesQuery = () => true, expiryText = () => "Its last day was";
const isTarget = (env) => env.key !== "main", envKeyOf = (env) => env.key, isRemoteEnv = (env) => env.mode === "remote";
const managedElsewhere = new Set(["prod|live.example.com"]);
const keepAliveProblems = [{ name: "silent", check: "down", message: "HTTP 500" }, { server: "prod", name: "live.example.com", check: "down", message: "timed out" },
	{ name: "cert", check: "certificate", message: "" }, { server: "prod", name: "up", check: "down", message: "another server's" }];
%s
const main = (more = {}) => ({ key: "main", unit: "a", state: "active", ...more });
const page = { shown: true, days: -1 }, later = { shown: false, days: 9 };
const sites = [{ name: "up", environments: [main()] }, { name: "stopped", environments: [main({ state: "inactive" })] },
	{ name: "expired", expiry: page, environments: [main()] }, { name: "static", kind: "html", expiry: page, environments: [{ key: "main" }] },
	{ name: "env", environments: [main(), { key: "prod", unit: "b", state: "active", expiry: page }] },
	{ name: "silent", environments: [main()] }, { name: "cert", environments: [main()] }, { name: "later", expiry: later, environments: [main()] },
	{ name: "managed", environments: [main(), { key: "prod", mode: "remote", state: "active", binding: "live.example.com" }] }];
const windows = [{ folder: "w-up", keep_alive: { state: "active" } }, { folder: "w-expired", keep_alive: { state: "active", expired: true } },
	{ folder: "w-failed", keep_alive: { state: "failed" } }, { folder: "w-later", expiry: later }];
const shown = () => [...sites.filter(matches).map((site) => site.name), ...windows.filter(windowsMatches).map((site) => site.folder)].join(" ");
const out = { down: shown() };
filter = "expiry"; out.expiry = shown();
filter = "running"; out.running = shown();
out.why = ["expired", "silent"].map((name) => sites.find((site) => site.name === name)).map((site) => envDownWhy(site.environments[0], site).word);
currentUser = { admin: false }; filter = "expiry"; out.user = shown();
console.log(JSON.stringify(out));
""" % "\n".join(parts)
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), {"down": "stopped expired static env silent managed w-expired w-failed", "expiry": "expired static env later w-later",
			"running": "up env silent cert later managed", "why": ["Expired", "Not answering"], "user": ""})


if __name__ == "__main__":
	unittest.main()
