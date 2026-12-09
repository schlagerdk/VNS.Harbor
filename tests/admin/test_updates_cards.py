"""Settings, Updates: Harbor's release and Roll back are one card, side by side with the OS updates (1.0.238)"""
from pathlib import Path
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


class UpdatesCardsTests(unittest.TestCase):
	def test_roll_back_is_on_harbors_card(self):
		source = APP_JS.read_text()
		start = source.index("\tconst version = toolCard({ icon: \"package\", tone: \"purple\", attention: \"harbor\"")
		part = source[start - 400:source.index('$("#server-updates-list").replaceChildren(', start) + 80]
		self.assertIn('$("#server-updates-list").replaceChildren(version, os);', part)
		self.assertNotIn('title: "Roll back"', part)
		actions = part[part.index("actions: [check,"):part.index('version.classList.add("actions-below");')]
		# Roll back… chooses the release in its dialog, not only the one before (1.0.238)
		self.assertIn('tonedButton("Roll back…", "undo", "amber", rollbackHarbor)', actions)
		dialog = source[source.index("async function rollbackHarbor() {"):]
		dialog = dialog[:dialog.index("\n}\n")]
		self.assertIn("askRollback(kept, ", dialog)
		self.assertIn('json: { action: "rollback", release }', dialog)
		# The same choice on a member's card in Servers (1.0.246): the releases as cards, one chosen before Roll back
		chooser = source[source.index("function askRollback("):]
		chooser = chooser[:chooser.index("\n}\n")]
		self.assertIn('pickCards("release", kept.map(', chooser)
		self.assertIn("await go(release.value);", chooser)
		self.assertIn('askRollback(item.rollbacks?.length ? item.rollbacks : [item.rollback],', source)
		# Half the row each: neither wide, the OS updates' buttons under its chips
		self.assertNotIn("tool-card-wide", part)
		self.assertIn('os.classList.add("actions-below");', part)

	def test_both_cards_check_now_at_the_left(self):
		"""Harbor's said Check for updates and the OS updates' Check now, each at the right among the rest (1.0.238)"""
		source = APP_JS.read_text()
		self.assertIn('const check = tonedButton("Check now", "search", "teal",', source)
		self.assertIn('for (const card of [version, os]) card.querySelector(":scope > .tool-actions > button")?.classList.add("tool-action-first");', source)
		css = (APP_JS.parent / "style.css").read_text()
		self.assertIn(".tool-card.actions-below > .tool-actions > .tool-action-first { margin-right: auto; }", css)


if __name__ == "__main__":
	unittest.main()
