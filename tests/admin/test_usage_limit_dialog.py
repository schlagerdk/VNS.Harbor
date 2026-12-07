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
		self.assertIn(".usage-gauge.high { --gauge: #f0883e; }", (APP.parent / "style.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
	unittest.main()
