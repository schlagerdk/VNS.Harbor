"""An Umbraco or C# site with no project here (published from elsewhere, or copied as it runs) looked like one built
here: it says Standalone beside its kind, on its card and its page (kindBadges)"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "Needs node")
class StandaloneBadgeTests(unittest.TestCase):
	def test_a_site_with_no_project_says_standalone(self):
		text = APP.read_text()
		code = text[text.index("function kindBadges(site) {"):]
		code = code[:code.index("\n}\n") + 3]
		harness = """
const kindLabel = { umbraco: "Umbraco", csharp: "C# / .NET", python: "Python", html: "HTML" }, versionColors = 8;
const el = (tag, props = {}, ...kids) => ({ className: props.className || "", textContent: props.textContent || "", kids: [...kids], append(...more) { this.kids.push(...more); } });
const dotnetBadge = () => el("span", { className: "badge dotnet" });
%s
const said = (site) => kindBadges(site).kids.some((badge) => badge.className === "badge standalone");
const check = (got, wanted, what) => { if (got !== wanted) throw new Error(what); };
check(said({ kind: "umbraco", has_project: false }), true, "an Umbraco site with no project");
check(said({ kind: "csharp", has_project: false }), true, "a C# site with no project");
check(said({ kind: "umbraco", has_project: true }), false, "one with its project here");
check(said({ kind: "umbraco" }), false, "a Windows site (not known)");
check(said({ kind: "html", has_project: false }), false, "an HTML site has none to have");
check(said({ kind: "umbraco", has_project: false, managed_by: { host: "test-01" } }), false, "one managed from another server");
""" % code
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
