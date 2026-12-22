"""An AI chat opened stood short of its end: it was scrolled there, then the head's buttons came (New chat, Chats,
Terminal) and its title took two lines, so the list grew lower and what came last was cut off (1.6.54)"""
from pathlib import Path
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


class AiFollowTests(unittest.TestCase):
	def test_the_list_is_kept_at_its_end_when_it_is_made_lower(self):
		source = APP_JS.read_text()
		self.assertIn('new ResizeObserver(aiFollow).observe($("#ai-messages"));', source)
		# Only while it is followed: scrolled up to read, it stays where it is
		follow = source[source.index("function aiFollow() {"):]
		self.assertIn("if (aiChat?.follow) list.scrollTop = list.scrollHeight;", follow[:follow.index("\n}\n")])


if __name__ == "__main__":
	unittest.main()
