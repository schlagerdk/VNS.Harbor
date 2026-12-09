"""The limit dialog's Save took one press: the note that follows what is typed made Save's words anew when the field
lost the focus to Save, the press began on what was gone, and the browser counted no click (1.0.218)"""
from pathlib import Path
import re
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


class UsageLimitDialogTests(unittest.TestCase):
	def test_save_is_made_anew_only_when_its_words_change(self):
		source = APP.read_text(encoding="utf-8")
		dialog = source[source.index("function askUsageLimit("):source.index("async function showKeepAliveLog(")]
		follow = dialog[dialog.index("const follow = () => {"):]
		for line in follow.splitlines():
			if '$("#form-dialog-ok").replaceChildren(' in line:
				self.assertRegex(line, r'if \(\$\("#form-dialog-ok"\)\.textContent !== \w+\)', "made anew on every change, Save's first press is lost")

	def test_a_meter_is_orange_in_the_last_third_before_too_much(self):
		source = APP.read_text(encoding="utf-8")
		self.assertTrue(re.search(r'share >= near \+ \(over - near\) \* 2 / 3 \? "high"', source))
		self.assertIn(".usage-chip.high { --gauge: #f0883e; }", (APP.parent / "style.css").read_text(encoding="utf-8"))

	def test_a_locked_site_keeps_its_usage(self):
		"""A locked site's buttons are taken away: its Disk chip and its limit in its head (an administrator's buttons)
		went with them; they stay, as chips that do nothing, dimmed as the rest"""
		source = APP.read_text(encoding="utf-8")
		keeps = re.search(r'const LOCKED_KEEPS = "([^"]+)"', source).group(1)
		self.assertNotIn(".usage-chip", keeps, "not a button there: its limit is not changed while it is locked")
		self.assertIn('if (button.matches(".usage-chip")) button.replaceWith(el("div"', source, "shown as a chip alone")
		style = (APP.parent / "style.css").read_text(encoding="utf-8")
		self.assertNotIn("site-limit-meter)", style.split(".detail-title.is-locked")[1].split("{")[0], "dimmed as the rest")

	def test_an_administrator_always_has_the_disk(self):
		"""Not measured (a member on an older Harbor, or within the first hour): an administrator still sees the Disk chip
		and sets the limit from it"""
		source = APP.read_text(encoding="utf-8")
		# Never on the admin site: its own use is the server's, on Health (1.0.238)
		self.assertIn('const uses = !site.admin && (env.usage || (currentUser.admin && env.disk_limit && env.mode !== "windows")) ? usageMeters(site, env) : null;', source)
		meters = source.split("function usageMeters")[1].split("\nfunction ")[0]
		self.assertIn("} else if (currentUser.admin || limit.mb) {", meters)
		self.assertEqual(meters.count("onclick: () => run(() => askEnvironmentLimit(site, env))"), 2)

	def test_an_administrator_always_has_the_sites_disk_in_its_head(self):
		"""No limit on the whole solution: an administrator still sees what the site takes, and sets one from there"""
		meter = APP.read_text(encoding="utf-8").split("function siteLimitMeter")[1].split("\nfunction ")[0]
		self.assertIn("if (!currentUser.admin || site.managed_by) return null;", meter)
		self.assertIn('askUsageLimit("site", site.name, "", null, site.name)', meter)
		self.assertIn("if ((site.environments || []).length < 2) return null;", meter, "one alone: its card's Disk says the same")


if __name__ == "__main__":
	unittest.main()
