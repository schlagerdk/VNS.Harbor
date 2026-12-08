"""A type chosen in a DNS record's dialog puts the caret in its Name, and a new record opens with it there (1.0.227)"""
from pathlib import Path
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


class DnsRecordFocusTests(unittest.TestCase):
	def test_name_has_the_focus(self):
		source = APP.read_text()
		start = source.index("function editDnsRecord(")
		dialog = source[start:source.index("\n}\n", start)]
		self.assertIn('for (const input of types.querySelectorAll("input")) input.onchange = () => {\n\t\tshow();\n\t\tname.focus();\n\t};', dialog)
		self.assertIn("[record.type] || target : name).dataset.focus = \"\";", dialog)


if __name__ == "__main__":
	unittest.main()
