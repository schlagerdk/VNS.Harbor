"""An address's name in New mailbox and New alias is lower case as it is typed: capitals stood in the field, though
mailcow keeps them lower case (1.0.222)"""
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


class LowerCaseAddressTests(unittest.TestCase):
	def test_typed_in_lower_case(self):
		source = APP.read_text()
		start = source.index("function lowerCaseField(")
		helper = source[start:source.index("\n}\n", start) + 3]
		self.assertEqual(source.count('const local = lowerCaseField(el("input", { name: "local_part"'), 2, "both fields")
		harness = helper + r"""
const assert = require("node:assert/strict");
const input = { value: "", selectionStart: 0, selectionEnd: 0, listeners: [],
	addEventListener(kind, listener) { this.listeners.push(listener); },
	setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; } };
lowerCaseField(input);
Object.assign(input, { value: "viSerereERerER", selectionStart: 3, selectionEnd: 3 });
input.listeners.forEach((listener) => listener());
assert.equal(input.value, "viserereererer");
assert.equal(input.selectionStart, 3, "the caret where it was");
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
