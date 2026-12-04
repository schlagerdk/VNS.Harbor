"""Blocking…'s dialog (1.0.194): what those kept out get last and not chosen beforehand, Save off until something is
changed, and Save bringing it into view when someone is kept out and nothing is chosen for them"""
from pathlib import Path
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


class SiteBlockingDialogTests(unittest.TestCase):
	def dialog(self):
		text = APP_JS.read_text()
		start = text.index("const openSiteBlocking = ")
		return text[start:text.index("\n});\n", start)]

	def test_save_is_off_until_something_is_changed(self):
		dialog = self.dialog()
		self.assertIn("const openedRules = rulesNow(), opened = JSON.stringify(openedRules);", dialog)
		self.assertIn("saveOk.disabled = same;", dialog)
		# Only an address always allowed, no one kept out now or before: nothing to save
		self.assertIn("const same = JSON.stringify(now) === opened || (!keepsOut(now) && !keepsOut(openedRules));", dialog)
		# The form dialog's own check on each change (a field left, a textarea's change) keeps it off while unchanged:
		# an address added and taken out again turned Save on (1.0.194)
		self.assertIn('if (same) reach.dataset.blocked = ""; else delete reach.dataset.blocked;', dialog)
		self.assertIn('Boolean(form.querySelector("[data-blocked]"))', APP_JS.read_text())
		# Add mine changes the list in code and says so
		self.assertIn('list.dispatchEvent(new Event("input", { bubbles: true }));', dialog)
		# What Save sends is what is compared
		# Listened to on its own parts, never on the fields every form dialog shares
		self.assertNotIn('$("#form-dialog-fields").addEventListener', dialog)

	def test_what_those_kept_out_get_is_last_and_chosen_not_assumed(self):
		dialog = self.dialog()
		fields = dialog[dialog.index("fields: ["):dialog.index("submit:")]
		self.assertLess(fields.index("onlyPart, everywherePart"), fields.index("responseHead, responseBox"))
		self.assertIn('rules.active ? rules.response || "" : "", "four");', dialog)
		self.assertNotIn("access-you", dialog)
		self.assertIn("for (const part of [reach, responseBox, onlyPart, everywherePart])", dialog)

	def test_save_brings_it_into_view_when_it_is_missing(self):
		dialog = self.dialog()
		submit = dialog[dialog.index("submit:"):]
		self.assertIn("if (!now.response && keepsOut(now)) {", submit)
		# Hidden until someone is kept out
		self.assertIn("responseHead.hidden = responseBox.hidden = !keepsOut(now);", dialog)
		# These addresses only chosen with none listed keeps no one out yet: no Save, no Reset, nothing asked (1.0.194)
		self.assertIn('const keepsOut = (rules) => rules.mode === "only" ? rules.only.length > 0 : rules.countries.length > 0 || rules.continents.length > 0 || rules.block.length > 0;', dialog)
		self.assertIn('responseBox.scrollIntoView({ block: "center", behavior: "smooth" });', submit)
		self.assertIn("return false;", submit)
		# No one kept out: nothing asked, the No access page kept
		self.assertIn('json: { ...now, response: now.response || "page" }', submit)

	def test_a_country_clicked_stays_where_it_is(self):
		"""Afghanistan ticked moved to Kept out at the list's end, gone from under the pointer (1.0.194): a country ticked
		on its own stays; a region, or a country in a chosen region, moves them"""
		text = APP_JS.read_text()
		start = text.index("function countryPicker(")
		picker = text[start:text.index("\n}\n", start)]
		change = picker[picker.index('countries.addEventListener("change"'):]
		self.assertIn("if (inChosen || Boolean(box?.checked) !== inChosen) regroup();", change)
		self.assertIn("else headings();", change)

	def test_reset_empties_the_form(self):
		dialog = self.dialog()
		self.assertIn('const reset = tonedButton("Reset", "undo", "red", () => {', dialog)
		self.assertIn("picker.clear();", dialog)
		self.assertIn('ok: "Save", extra: [reset],', dialog)
		# Only on rules saved before: on a site with none, what is typed is undone by Cancel (1.0.194)
		self.assertIn("reset.hidden = !(keepsOut(openedRules) || openedRules.allow.length) || (!keepsOut(now) && !now.allow.length);", dialog)

if __name__ == "__main__":
	unittest.main()
