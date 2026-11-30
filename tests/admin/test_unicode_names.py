"""Names with æ, ø and å: DNS keeps them in punycode, the page shows them as they read (xn--tmrerentreprisen-lxb.dk
as tømrerentreprisen.dk), a text with one in it too, and a label that is not punycode as it is"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "node is not installed here")
class UnicodeNamesTests(unittest.TestCase):
	def test_punycode_shown_as_it_reads(self):
		source = APP.read_text()
		start = source.index("function punyDecode(")
		end = source.index("// Shown so wherever the page writes text", start)
		harness = source[start:end] + r"""
const assert = require("node:assert/strict");
assert.equal(unicodeNames("xn--tmrerentreprisen-lxb.dk"), "tømrerentreprisen.dk");
assert.equal(unicodeNames("www.xn--blbrgrd-fxak7p.dk"), "www.blåbærgrød.dk");
assert.equal(unicodeNames("Moved to xn--tmrerentreprisen-lxb.dk/shop"), "Moved to tømrerentreprisen.dk/shop");
assert.equal(unicodeNames("example.dk"), "example.dk");
// Not punycode: left as it is
assert.equal(unicodeNames("xn--!!.dk"), "xn--!!.dk");
assert.equal(unicodeNames("xn--zz.dk"), "xn--zz.dk");
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
