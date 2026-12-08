"""An address's name in New mailbox and New alias is lower case as it is typed: capitals stood in the field, though
mailcow keeps them lower case (1.0.222). Every field of an email address is too, and an alias's addresses are chips
(1.0.225)"""
import re
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


class LowerCaseAddressTests(unittest.TestCase):
	def test_typed_in_lower_case(self):
		source = APP.read_text()
		start = source.index("const lowerCaseValue = ")
		helper = source[start:source.index("\n};\n", start) + 4]
		start = source.index("function lowerCaseField(")
		helper += source[start:source.index("\n}\n", start) + 3]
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

	def test_email_fields_marked(self):
		source = APP.read_text()
		self.assertIn('document.addEventListener("input", (event) => { if (event.target.matches?.(EMAIL_FIELD)) lowerCaseValue(event.target); }, true);', source)
		for name in ("emails", "default_to", "sync_user", "setup_to", "cf_account"):
			for line in re.findall(r'el\("input", \{ name: "%s"[^\n]*' % name, source):
				self.assertIn('inputMode: "email"', line, name)
		self.assertIn('el("input", { name: "sender", type: "email"', source)
		self.assertIn("const lower = address.toLowerCase();", source, "chips in lower case")

	def test_dns_names_lower_case_but_not_text(self):
		"""A DNS record's names are typed in lower case (SMTP.GOOGLE.COM stood in MX's field); TXT and CAA's value keep
		theirs, where case can matter (1.0.227)"""
		source = APP.read_text()
		self.assertIn('const host = (name, props = {}) => lowerCaseField(text(name, { autocapitalize: "off", ...props }));', source)
		for name in ("dns_host", "dns_address", "dns_target", "dns_srv_target"):
			self.assertIn(f'host("{name}"', source, name)
		self.assertIn('caaValue = text("dns_caa_value"', source)
		self.assertIn('txt = el("textarea", { name: "dns_text"', source)

	def test_alias_goes_to_as_chips(self):
		source = APP.read_text()
		self.assertIn('className: "dns-record-content mail-alias-goto" }, ...alias.goto.map(', source)
		self.assertNotIn('textContent: alias.goto.join(", ")', source)
		self.assertIn('tonedButton("Edit…", "pencil", "amber", () => newMailAlias(alias))', source)
		self.assertIn("if (alias) goto.fill(alias.goto);", source)


if __name__ == "__main__":
	unittest.main()
