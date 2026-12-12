"""Settings' Users and Templates as a list: a click anywhere on a line opens its editor, as its Edit… does (1.0.289)"""
import json
from pathlib import Path
import subprocess
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


def function_source(text, name):
	"""A top-level JS function's source, up to the closing brace at the start of a line"""
	start = text.index(f"\nfunction {name}(") + 1
	return text[start:text.index("\n}\n", start) + 2]


HARNESS = """
const classes = new Set();
const line = { classList: { add: (name) => classes.add(name) } };
let opened = 0;
%s
editableLine(() => { opened += 1; }, line);
const at = (inside) => ({ target: { closest: () => inside ? {} : null } });
line.onclick(at(false));
const fromLine = opened;
line.onclick(at(true));
console.log(JSON.stringify({ fromLine, fromButton: opened - fromLine, marked: classes.has("editable-line") }));
"""


class EditableLineTests(unittest.TestCase):
	def test_the_whole_line_opens_its_editor(self):
		text = (ADMIN / "static/app.js").read_text()
		result = subprocess.run(["node", "-e", HARNESS % function_source(text, "editableLine")], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), {"fromLine": 1, "fromButton": 0, "marked": True})
		self.assertIn("editableLine(() => openUserEditor(user), ", function_source(text, "userLine"))
		self.assertIn("editableLine(() => openTemplateEditor(template), ", function_source(text, "templateLine"))
		self.assertIn(".user-line.editable-line { cursor: pointer; }", (ADMIN / "static/style.css").read_text())


if __name__ == "__main__":
	unittest.main()
