"""The example under a Cloudflare redirect's pattern: what each * takes, by where it stands"""
from pathlib import Path
import json
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "Needs node")
class WildcardExampleTests(unittest.TestCase):
    def example(self, pattern, target=""):
        source = APP.read_text()
        code = source[source.index("function cfWildcardExample("):source.index("// Page rules are not made any more")]
        harness = """
const el = (tag, props = {}, ...children) => ({ tag, ...props, children, replaceChildren(...items) { this.children = items; } });
const svgIcon = () => "";
const dnsZone = { name: "example.com" };
const text = (node) => typeof node === "string" ? node : node.textContent ?? (node.children || []).map(text).join("");
const input = (value) => ({ value, addEventListener() {} });
const box = cfWildcardExample(input(PATTERN), input(TARGET), "redirect");
const example = box.children.find((child) => child.className === "cf-wild-example");
console.log(JSON.stringify(example.children.filter((child) => child.tag === "code").map(text)));
""".replace("PATTERN", json.dumps(pattern)).replace("TARGET", json.dumps(target))
        result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_the_star_after_http_is_the_s_of_https(self):
        """http*//www.narhat.dk/* showed httpshop//www…: the * after http is the s (and here its colon too)"""
        self.assertEqual(self.example("http*//www.example.com/*", "https://example.com/${2}"), ["https://www.example.com/blog", "https://example.com/blog"])
        self.assertEqual(self.example("http*://www.example.com/*")[0], "https://www.example.com/blog")
        # And a * for the name before the domain is www, as it mostly is (http*//*.narhat.dk/* showed blog there)
        self.assertEqual(self.example("http*//*.example.com/*", "https://example.com/${3}"), ["https://www.example.com/blog", "https://example.com/blog"])

    def test_a_star_in_the_name_and_in_the_path(self):
        self.assertEqual(self.example("https://*.example.com/*")[0], "https://www.example.com/blog")
        self.assertEqual(self.example("https://*example.com/*")[0], "https://www.example.com/blog")
        self.assertEqual(self.example("https://www.example.com/*/*")[0], "https://www.example.com/blog/news/2024")


if __name__ == "__main__":
    unittest.main()
