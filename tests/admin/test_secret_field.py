"""A password in a dialog (secretField): shown as dots, also one a password manager fills in (autofill), whose value
was shown as it is and not taken"""
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "node is not here")
class SecretFieldTests(unittest.TestCase):
	def test_a_filled_in_password_is_taken_and_shown_as_dots(self):
		source = APP.read_text()
		start = source.index("function secretField(input) {")
		end = source.index("\n}\n", start) + 3
		harness = r"""
const assert = require("node:assert/strict");
// An input as the browser has one: its own value (what it shows), its listeners, its selection
class Input {
	constructor() { this.raw = ""; this.dataset = {}; this.listeners = {}; this.selectionStart = 0; this.selectionEnd = 0; this.form = null; }
	addEventListener(type, handler) { (this.listeners[type] ||= []).push(handler); }
	dispatchEvent(event) { for (const handler of this.listeners[event.type] || []) handler(event); return true; }
	setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }
}
const VALUE = { get() { return this.raw; }, set(value) { this.raw = value; } };
class Event { constructor(type) { this.type = type; } }
""" + source[start:end] + r"""
const input = new Input();
secretField(input);

// Typed: a key at a time, shown as dots
input.dispatchEvent({ type: "beforeinput", inputType: "insertText", data: "ab", preventDefault() {} });
assert.equal(input.value, "ab");
assert.equal(input.raw, "••");

// Filled in by a password manager: set as the field's own value with an input event, no key typed
input.raw = "s3cret!";
input.dispatchEvent(new Event("input"));
assert.equal(input.value, "s3cret!", "the filled-in password is the field's value");
assert.equal(input.raw, "•••••••", "and it is shown as dots, never as itself");

// Our own input event (after a key) changes nothing
input.dispatchEvent(new Event("input"));
assert.equal(input.value, "s3cret!");
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
