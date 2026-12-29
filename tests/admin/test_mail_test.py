"""The mail server's Send test: in its dialog alone, to the default recipients typed there; on the card only on a member
that takes the master's, which has no dialog to open (1.6.65)"""
from pathlib import Path
import socket
import subprocess
import types
import unittest
from unittest.mock import Mock

from tests.admin.test_notifications_inherit import handler
from tests.admin.test_site_report import MAIL, report

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


def function(source, start):
	start = source.index(start)
	return source[start:source.index("\n}\n", start) + 3]


class MailTestRouteTests(unittest.TestCase):
	def setUp(self):
		self.send = Mock()
		mail = types.SimpleNamespace(load_mail=lambda: MAIL, validate_mail=report.validate_mail, checked_emails=report.checked_emails,
			send=self.send, test_mail_html=lambda host: "")
		self.client = handler("api_mail_test", require_admin=lambda: None, socket=socket, _keep_alive_module=types.SimpleNamespace(report=mail))

	def test_every_default_recipient_is_mailed(self):
		answer = self.client.post("/api/mail/test", json={"to": "ops@example.com, me@example.com"})
		self.assertEqual(answer.status_code, 200, answer.json)
		self.assertEqual(self.send.call_args.args[1], ["ops@example.com", "me@example.com"])

	def test_no_address_or_a_wrong_one_is_refused(self):
		for to in ("", " , ", "wrong", "ops@example.com, wrong"):
			self.assertEqual(self.client.post("/api/mail/test", json={"to": to}).status_code, 400, to)
		self.send.assert_not_called()


class MailTestButtonTests(unittest.TestCase):
	def test_on_the_card_only_where_there_is_no_dialog(self):
		harness = "let mailDefaultTo = [], notificationsOwn = null, shown;\n" + function(APP.read_text(), "async function mailCard() {") + r"""
const assert = require("node:assert/strict");
const api = async () => ({ host: "mail.example.com", port: 587, sender: "harbor@example.com", to: ["ops@example.com"] });
const tonedButton = (text) => text, toolButton = (text) => text;
const toolCard = ({ actions }) => { shown = actions; return { querySelector: () => ({ append() {} }), querySelectorAll: () => [] }; };
(async () => {
	await mailCard();
	assert.deepEqual(shown, ["Edit…"], "on the master or a server of its own");
	notificationsOwn = new Set(["mail"]);
	await mailCard();
	assert.deepEqual(shown, ["Edit…"], "a member with its own");
	notificationsOwn = new Set();
	await mailCard();
	assert.ok(shown.includes("Send test"), "a member that takes the master's");
})().catch((error) => { console.error(error); process.exit(1); });
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_the_dialog_has_no_address_of_its_own(self):
		dialog = function(APP.read_text(), "function askMail(mail) {")
		self.assertIn("extra: [testButton]", dialog)
		self.assertNotIn("testTo", dialog)


if __name__ == "__main__":
	unittest.main()
