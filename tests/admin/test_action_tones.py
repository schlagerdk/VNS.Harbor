"""A button's colour says what kind of action it is, the same everywhere: its label decides it through one map,
ACTION_TONES in app.js, whatever tone the code that made it asked for (1.0.194)"""
import json
from pathlib import Path
import re
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"
STYLE = APP_JS.parent / "style.css"


class ActionToneTests(unittest.TestCase):
	def test_each_kind_of_action_has_its_colour(self):
		text = APP_JS.read_text()
		start = text.index("const ACTION_TONES = [")
		table = text[start:text.index("// A button's tone by its label", start)]
		labels = {
			# Settings changed are gray for now, as what is secondary (purple tried as too many colours on a page)
			"gray": ["Back", "Cancel", "Copy link", "Edit…", "Edit service", "Change bindings…", "Rename…", "Sync setup…", "Settings…", "Set",
				"Umbraco access…", "Change environment", "Show all"],
			"red": ["Delete site…", "Remove environment", "Stop", "Clear logs", "Reset", "Turn off", "Purge cache…", "Cancel move…", "Block"],
			"orange": ["Restart", "Restart Apache", "Switch over…", "Take over…"],
			"amber": ["Lock", "Lock site"],
			"teal": ["Check", "Check for updates", "Test run", "Send a test", "Measure now"],
			# Moves or copies data: purple (pink before)
			"purple": ["Sync", "Sync settings…", "Copy", "Copy all 3", "Copy site", "Import…", "Export…", "Migrate…", "Convert…", "Upload", "Restore…", "Roll back…", "Backup"],
			"green": ["Publish", "Publish all", "Add", "New file", "Install SQL tools", "Start", "Save", "Set up", "Unlock", "Unblock", "Issue certificate", "Turn on"],
			"blue": ["Shell", "Files", "Changes", "Logs", "Error logs", "Open", "Manage", "Download", "See usage", "SQL Server…", "Refresh domains", "Tools…", "Server tools…", "Show"],
		}
		harness = "%s\nconst labels = %s;\nconsole.log(JSON.stringify(Object.fromEntries(Object.entries(labels).map(([tone, list]) => [tone, list.map((label) => toneFor(label, \"none\"))]))));" % (table, json.dumps(labels))
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		found = json.loads(result.stdout)
		for tone, list_ in labels.items():
			with self.subTest(tone):
				self.assertEqual(found[tone], [tone] * len(list_), list_)
		# A label the map does not know keeps the tone it was given
		result = subprocess.run(["node", "-e", table + '\nconsole.log(toneFor("Whatever", "blue"), toneFor("", "gray"))'], capture_output=True, text=True)
		self.assertEqual(result.stdout.split(), ["blue", "gray"])
		# Asked for by the code: purple (settings) is gray, pink (data) purple
		result = subprocess.run(["node", "-e", table + '\nconsole.log(toneFor("Whatever", "purple"), toneFor("Whatever", "pink"))'], capture_output=True, text=True)
		self.assertEqual(result.stdout.split(), ["gray", "purple"])

	def test_every_way_a_button_gets_a_tone_asks_the_map(self):
		text = APP_JS.read_text()
		self.assertIn("button.dataset.tone = toneFor(text, tone);", text[text.index("function tonedButton("):])
		self.assertEqual(text.count("button.dataset.tone = toneFor(label, style[1]);"), 1)
		self.assertEqual(text.count("button.dataset.tone = toneFor(button.textContent, style[1]);"), 2)
		self.assertIn("button.dataset.tone = toneFor(button.textContent, found[2]);", text)
		# A button of the page's own HTML is no exception
		self.assertEqual(re.findall(r'\$\("#[\w-]+"\)\.dataset\.tone = (?!closeOnly \? "gray" : toneFor\()', text), [])
		# A confirmation's button is the colour of what it does, as the button that opened it: Clear logs red, not green
		self.assertIn('okButton.dataset.tone = toneFor(ok, danger ? "red" : "green");', text)
		self.assertIn('$("#form-dialog-ok").dataset.tone = closeOnly ? "gray" : toneFor(ok, danger ? "red" : "green");', text)
		css = STYLE.read_text()
		self.assertIn("button.primary[data-tone] { --tone-fill: #238636; background: var(--tone-fill);", css)
		for tone in ("green", "red", "orange", "amber", "teal", "blue", "purple", "gray"):
			with self.subTest(tone):
				self.assertIn(f'button.primary[data-tone="{tone}"] {{ --tone-fill: #', css)
		# Orange is its own, not the red of Delete
		self.assertIn('button[data-tone="orange"] { --tone: #f0883e; }', STYLE.read_text())


if __name__ == "__main__":
	unittest.main()
