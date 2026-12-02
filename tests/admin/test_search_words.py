"""Every search field's words: each must be found, one with ! before it must not (!anden.dk: all but anden.dk)"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "Needs node")
class SearchWordsTests(unittest.TestCase):
	def test_a_word_with_an_exclamation_mark_leaves_it_out(self):
		source = APP.read_text()
		code = source[source.index("function searchWords("):source.index("async function run(action)")]
		harness = """
const assert = require("node:assert/strict");
const names = ["anden.dk", "test.nomeco.dk", "chain.nomeco.dk", "502.dk"];
const shown = (value) => names.filter((name) => matchesSearch(name, value)).join(" ");
assert.equal(shown(""), names.join(" "));
assert.equal(shown("!anden.dk"), "test.nomeco.dk chain.nomeco.dk 502.dk");
assert.equal(shown("nomeco !test"), "chain.nomeco.dk");
assert.equal(shown("NOMECO"), "test.nomeco.dk chain.nomeco.dk");
// A ! alone, while the word after it is being typed, leaves nothing out
assert.equal(shown("!"), names.join(" "));
assert.equal(shown("! anden"), "anden.dk");
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
