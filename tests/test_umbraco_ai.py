"""Harbor AI in Umbraco: who may use it there (harbor/umbraco/ai.py)"""
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.core.system import RecordingSystem  # noqa: E402
from harbor.umbraco import ai  # noqa: E402

SITE, ANNA, BO = "shop.example.com", "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"


class UmbracoAiTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.system = RecordingSystem(root=Path(folder.name))

	def login(self, user="u_1", key=ANNA, now=1000, env="main"):
		return ai.open_session(self.system, SITE, env, ai.ticket(self.system, SITE, env, user, 3, now=now), key, "Anna", now=now)

	def who(self, key=ANNA, session="", now=1000, env="main"):
		return ai.who(self.system, SITE, env, key, session, now=now)

	def test_off_until_it_is_turned_on_and_closed_at_once_when_turned_off(self):
		self.assertEqual(ai.mode(self.system, SITE, "main"), "")
		self.assertEqual(ai.ticket(self.system, SITE, "main", "u_1"), "")
		self.assertIsNone(self.login())
		ai.set_mode(self.system, SITE, "main", "any")
		session, user = self.login()
		self.assertEqual(user, "u_1")
		self.assertTrue(self.who(session=session))
		# Another environment is a choice of its own
		self.assertIsNone(self.who(session=session, env="staging"))
		ai.set_mode(self.system, SITE, "main", "")
		self.assertIsNone(self.who(session=session))
		self.assertEqual(ai.links(self.system, SITE, "main"), [])
		# On again: whoever was linked before is not
		ai.set_mode(self.system, SITE, "main", "any")
		self.assertIsNone(self.who())
		with self.assertRaises(ValueError):
			ai.set_mode(self.system, SITE, "main", "everyone")

	def test_only_through_harbor_takes_a_session_never_the_key_alone(self):
		ai.set_mode(self.system, SITE, "main", "harbor")
		session, _ = self.login()
		self.assertEqual(self.who(session=session), {"user": "u_1", "version": 3, "how": "session"})
		self.assertIsNone(self.who())
		self.assertIsNone(self.who(session="0" * 64))
		# Another Umbraco user in the same browser
		self.assertIsNone(self.who(key=BO, session=session))
		# Also with an ordinary login: the linked user, nobody else
		ai.set_mode(self.system, SITE, "main", "any")
		self.assertEqual(self.who(), {"user": "u_1", "version": None, "how": "link"})
		self.assertIsNone(self.who(key=BO))
		self.assertIsNone(self.who(key="anna@example.com"))

	def test_a_ticket_works_once_and_not_for_long(self):
		ai.set_mode(self.system, SITE, "main", "harbor")
		ticket = ai.ticket(self.system, SITE, "main", "u_1", now=1000)
		self.assertIsNone(ai.open_session(self.system, SITE, "staging", ticket, ANNA, now=1000))
		self.assertTrue(ai.open_session(self.system, SITE, "main", ticket, ANNA, now=1000))
		self.assertIsNone(ai.open_session(self.system, SITE, "main", ticket, ANNA, now=1000))
		late = ai.ticket(self.system, SITE, "main", "u_1", now=1000)
		self.assertIsNone(ai.open_session(self.system, SITE, "main", late, ANNA, now=1000 + ai.TICKET))
		self.assertIsNone(ai.open_session(self.system, SITE, "main", "made up", ANNA, now=1000))

	def test_a_session_ends_unused_after_its_time_or_logged_out(self):
		ai.set_mode(self.system, SITE, "main", "harbor")
		session, _ = self.login()
		now = 1000
		# Used, it goes on, but never past its time
		while now + 3600 < 1000 + ai.SESSION:
			now += 3600
			self.assertTrue(self.who(session=session, now=now))
		self.assertIsNone(self.who(session=session, now=1000 + ai.SESSION))
		idle, _ = self.login()
		self.assertIsNone(self.who(session=idle, now=1000 + ai.SESSION_IDLE))
		out, _ = self.login()
		ai.close_session(self.system, SITE, "main", out)
		self.assertIsNone(self.who(session=out))

	def test_unlinked_is_closed_at_once_and_a_link_is_not_taken_over(self):
		ai.set_mode(self.system, SITE, "main", "any")
		session, _ = self.login()
		# Another Harbor user with the same Umbraco user: their own session, and the link stays the first one's
		other, user = self.login(user="u_2")
		self.assertEqual((user, self.who(session=other)["user"], self.who()["user"]), ("u_2", "u_2", "u_1"))
		self.assertTrue(ai.unlink(self.system, SITE, "main", ANNA))
		for given in (session, other, ""):
			self.assertIsNone(self.who(session=given))
		self.assertFalse(ai.unlink(self.system, SITE, "main", ANNA))

	def test_no_secret_is_kept_and_only_root_reads_it(self):
		ai.set_mode(self.system, SITE, "main", "harbor")
		ticket = ai.ticket(self.system, SITE, "main", "u_1")
		session, _ = self.login()
		kept = ai.path(self.system, SITE)
		self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
		self.assertNotIn(ticket, kept.read_text())
		self.assertNotIn(session, kept.read_text())
		self.assertEqual(list(json.loads(kept.read_text())), ["main"])


if __name__ == "__main__":
	unittest.main()
