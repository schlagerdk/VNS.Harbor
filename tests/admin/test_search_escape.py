"""Esc in a dialog's search field closes the dialog, also where the browser keeps the key for the field (Safari)"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "node is needed")
class SearchEscapeTests(unittest.TestCase):
	def test_it_clears_the_text_first_and_then_closes_the_dialog(self):
		source = APP.read_text()
		start = source.index("// Esc in a search field in a dialog")
		handler = source[start:source.index("\n});", start) + 4]
		script = """
const assert = require("node:assert");
let press; const document = { addEventListener: (name, listener) => { press = listener; } };
""" + handler + """
const tried = (value, { key = "Escape", inDialog = true, refuses = false, defaultPrevented = false } = {}) => {
	const did = [];
	const dialog = { dispatchEvent: (event) => { did.push(event.type); return !refuses; }, close: () => did.push("close") };
	const field = { value, matches: () => inDialog, closest: () => dialog, dispatchEvent: (event) => did.push(event.type + ":" + field.value) };
	press({ key, target: field, defaultPrevented, preventDefault: () => did.push("kept") });
	return did;
};
assert.deepEqual(tried("anna"), ["kept", "input:"]);
assert.deepEqual(tried(""), ["kept", "cancel", "close"]);
assert.deepEqual(tried("", { refuses: true }), ["kept", "cancel"]);
for (const other of [{ key: "a" }, { inDialog: false }, { defaultPrevented: true }]) assert.deepEqual(tried("", other), []);
"""
		done = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
	unittest.main()
