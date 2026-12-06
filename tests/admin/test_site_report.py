"""Keep-alive's log of what is wrong with the sites, and its report by mail (lib/site_report.py, 1.0.70)"""
from datetime import datetime
from email.utils import parsedate_to_datetime
import importlib.util
from pathlib import Path
import tempfile
import re
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("site_report", ROOT_DIR / "lib/site_report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

MAIL = {"host": "smtp.example.com", "port": 587, "security": "starttls", "user": "", "password": "", "sender": "harbor@example.com"}


class SiteReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.sent = []

    def send(self, settings, to, subject, body, html=None):
        self.sent.append((to, subject, body, html))

    def run_with(self, results, settings=None, at=None):
        at = at or datetime(2026, 11, 24, 10, 0).timestamp()
        return report.record(results, settings, self.state, now=at, mail=MAIL, sender=self.send, hostname="web-01")

    def test_a_new_users_login_mail_has_what_they_need_escaped(self):
        html = report.login_mail_html("admin.example.com", "Anna <b>", "anna", "p<4ss&word", "https://admin.example.com/")
        for shown in ("https://admin.example.com/", ">anna<", "p&lt;4ss&amp;word", "Anna &lt;b&gt;", "Log in to Harbor"):
            self.assertIn(shown, html)
        self.assertNotIn("p<4ss", html)
        # Changed later with no password given: a link to choose one, and no password line
        chosen = report.login_mail_html("admin.example.com", "", "anna", "", "https://admin.example.com/", choose="https://admin.example.com/reset?token=x", days=7)
        self.assertIn("Choose your password", chosen)
        self.assertIn("within 7 days", chosen)
        self.assertNotIn(">Password<", chosen)

    def test_a_problem_is_logged_when_it_starts_and_when_it_ends_once_each(self):
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": list(report.CHECKS)}
        self.run_with([{"name": "shop.example.com", "problems": {"down": "HTTP 502"}}], on)
        self.run_with([{"name": "shop.example.com", "problems": {"down": "HTTP 502"}}], on)
        self.run_with([{"name": "shop.example.com", "problems": {}}], on)
        self.assertEqual([(item["event"], item["check"]) for item in report.events(self.state)], [("failed", "down"), ("recovered", "down")])
        # A mail when it broke, one when it came back: not one each run
        self.assertEqual(len(self.sent), 2)
        self.assertIn("shop.example.com", self.sent[0][1])
        self.assertIn("Started: shop.example.com - Not answering: HTTP 502", self.sent[0][2])
        self.assertIn("Solved: shop.example.com", self.sent[1][2])

    def test_an_environment_is_named_and_linked_by_its_own_address(self):
        """An environment on another server is site/environment here: the mail must not make an address of that"""
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": list(report.CHECKS)}
        name = "test.example.com/production-2"
        self.run_with([{"name": name, "url": "https://www.example.com/", "problems": {"down": "HTTP 502"}}], on)
        # Solved in a later run that no longer knows the address: the one kept is used
        self.run_with([{"name": name, "problems": {}}], on)
        self.assertEqual(len(self.sent), 2)
        for to, subject, body, html in self.sent:
            self.assertNotIn("https://test.example.com/production-2", html)
            self.assertNotIn(name, subject)
            self.assertIn("www.example.com", subject)
            self.assertIn('href="https://www.example.com/"', html)
            self.assertIn("www.example.com (test.example.com, environment production-2)", body)
        self.assertIn("www.example.com: answering", self.sent[1][3])

    def test_only_the_chosen_checks_are_mailed_but_all_are_logged(self):
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": ["certificate"]}
        self.run_with([{"name": "a.example.com", "problems": {"certificate_soon": "Expires in 5 days"}}], on)
        self.assertEqual(self.sent, [])
        self.assertEqual(len(report.events(self.state)), 1)
        self.run_with([{"name": "a.example.com", "problems": {"certificate": "certificate has expired"}}], on)
        self.assertEqual(len(self.sent), 1)

    def test_what_was_wrong_before_the_report_took_it_in_is_told_once(self):
        """A site stopped before Site stopped was chosen was never mailed: the report told only of what changed (1.0.70)"""
        self.run_with([{"name": "a.example.com", "problems": {"stopped": "Visitors see the page that says it is updating"}}],
                      {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": ["down"]})
        self.assertEqual(self.sent, [])
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": ["down", "stopped"]}
        self.run_with([{"name": "a.example.com", "problems": {"stopped": "Visitors see the page that says it is updating"}}], on)
        self.run_with([{"name": "a.example.com", "problems": {"stopped": "Visitors see the page that says it is updating"}}], on)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Started: a.example.com - Site stopped", self.sent[0][2])
        self.run_with([{"name": "a.example.com", "problems": {}}], on)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("Solved: a.example.com", self.sent[1][2])

    def test_a_site_not_checked_any_more_says_nothing(self):
        self.run_with([{"name": "gone.example.com", "problems": {"down": "refused"}}])
        self.run_with([])
        self.assertEqual([item["event"] for item in report.events(self.state)], ["failed"])

    def test_daily_once_a_day_after_seven_and_only_with_something_to_tell(self):
        daily = {"enabled": True, "emails": ["ops@example.com"], "when": "daily", "checks": list(report.CHECKS)}
        self.run_with([{"name": "a.example.com", "problems": {}}], daily, datetime(2026, 11, 24, 8).timestamp())
        self.assertEqual(self.sent, [])
        self.run_with([{"name": "a.example.com", "problems": {"down": "timed out"}}], daily, datetime(2026, 11, 24, 9).timestamp())
        self.assertEqual(self.sent, [])
        self.run_with([{"name": "a.example.com", "problems": {"down": "timed out"}}], daily, datetime(2026, 11, 25, 6).timestamp())
        self.assertEqual(self.sent, [], "Not before seven")
        self.run_with([{"name": "a.example.com", "problems": {"down": "timed out"}}], daily, datetime(2026, 11, 25, 7, 5).timestamp())
        self.run_with([{"name": "a.example.com", "problems": {"down": "timed out"}}], daily, datetime(2026, 11, 25, 9).timestamp())
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Daily site report: 1 problem", self.sent[0][1])

    def test_a_mail_that_cannot_be_sent_is_kept_for_the_admin(self):
        def fail(*args, **kwargs):
            raise OSError("Connection refused")
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": list(report.CHECKS)}
        report.record([{"name": "a.example.com", "problems": {"down": "HTTP 500"}}], on, self.state, now=1000, mail=MAIL, sender=fail)
        self.assertEqual(report.read_json(self.state / "report.json", {})["mail_error"]["error"], "Connection refused")

    def test_a_test_run_mails_how_every_site_is_and_leaves_the_log(self):
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": ["down", "certificate"]}
        result = report.test_report([{"name": "a.example.com", "problems": {"down": "HTTP 502", "certificate_soon": "Expires in 3 days"}},
                                     {"name": "b.example.com", "problems": {}}], on, "web-01", mail=MAIL, sender=self.send)
        self.assertEqual(result["to"], ["ops@example.com"])
        self.assertIn("TEST: 1 problem on 2 sites", result["subject"])
        self.assertIn("a.example.com - Not answering: HTTP 502", result["body"])
        # Only the checks chosen; a site with only an unchosen problem is fine
        self.assertNotIn("Expires in 3 days", result["body"])
        self.assertEqual(self.sent[0][1], result["subject"])
        self.assertEqual(report.events(self.state), [])
        # Without recipients it is shown, not sent
        self.assertIn("No recipients", report.test_report([], {}, "web-01", mail=MAIL, sender=self.send)["error"])

    def test_the_mail_has_an_html_part_that_says_how_long_it_lasted(self):
        """The mails were plain text, hard to read at a glance: they have an HTML part beside it (1.0.92)"""
        on = {"enabled": True, "emails": ["ops@example.com"], "when": "change", "checks": list(report.CHECKS)}
        start = datetime(2026, 11, 24, 10, 0).timestamp()
        self.run_with([{"name": "<b>shop.example.com", "problems": {"down": "timed out"}}], on, start)
        self.run_with([{"name": "<b>shop.example.com", "problems": {}}], on, start + 9 * 3600 + 34 * 60)
        started, solved = self.sent[0][3], self.sent[1][3]
        self.assertIn("<!doctype html>", started)
        self.assertIn("&lt;b&gt;shop.example.com", started)
        self.assertNotIn("<b>shop", started)
        self.assertIn("Not answering", started)
        self.assertIn("Answering again", solved)
        self.assertIn("it lasted 9 h 34 min", solved)
        self.assertIn("(it lasted 9 h 34 min)", self.sent[1][2])
        self.assertIn("Nothing is wrong now", solved)

    def test_a_mail_has_a_date_and_a_message_id_on_the_senders_domain(self):
        """Without them the mail server's spam filter scored every mail 3.5 up (MISSING_DATE, MISSING_MID) (1.0.147)"""
        sent = []

        class Server:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def send_message(self, message):
                sent.append(message)

        real = report.smtplib.SMTP
        report.smtplib.SMTP = Server
        self.addCleanup(setattr, report.smtplib, "SMTP", real)
        report.send({**MAIL, "security": "none", "sender": "Harbor <harbor@example.com>"}, ["ops@example.org"], "Hej", "Body", html="<p>Body</p>")
        message = sent[0]
        self.assertRegex(message["Message-ID"], r"^<[^@<>]+@example\.com>$")
        self.assertIsNotNone(parsedate_to_datetime(message["Date"]))

    def test_the_text_part_has_the_links_of_the_html_part(self):
        """The HTML part linked to the site, the text part only named it: the spam filter scored an odd number of links in
        the two (URI_COUNT_ODD) and parts that differ (1.0.150). Each link of the HTML is in the text as often"""
        sent = []

        class Server:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def send_message(self, message):
                sent.append(message)

        real = report.smtplib.SMTP
        report.smtplib.SMTP = Server
        self.addCleanup(setattr, report.smtplib, "SMTP", real)
        html = '<p><a href="https://shop.example.com">shop.example.com</a> and <a href="https://shop.example.com">again</a>, <a href="https://docs.example.com/x">docs</a></p>'
        report.send({**MAIL, "security": "none"}, ["ops@example.org"], "Down", "shop.example.com is down. See https://docs.example.com/x\n", html=html)
        text = sent[0].get_body(("plain",)).get_content()
        self.assertEqual(text.count("https://shop.example.com"), 2)
        self.assertEqual(text.count("https://docs.example.com/x"), 1)
        self.assertTrue(text.startswith("shop.example.com and again, docs"), "the HTML's words first")

    def test_the_text_part_says_what_the_html_part_says(self):
        """The health mail's text was written apart and said less than its HTML (no heading, lead, labels, times or
        footer): the spam filter scored parts that differ (R_PARTS_DIFFER). The text part is the HTML's own words"""
        sent = []

        class Server:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def send_message(self, message):
                sent.append(message)

        real = report.smtplib.SMTP
        report.smtplib.SMTP = Server
        self.addCleanup(setattr, report.smtplib, "SMTP", real)
        html = report.page("test-01", "amber", "Updates waiting", "1 thing needs someone now.",
                           [report.section("Needs someone", report.row("amber", "Updates", "Updates waiting", "12 packages", "Since 03.12.2026 09:10"), 1)],
                           "The health of <strong>test-01</strong>, checked every 5 minutes.", "Server health")
        report.send({**MAIL, "security": "none"}, ["ops@example.org"], "Updates", "Needs someone: Updates waiting\n", html=html)
        text = sent[0].get_body(("plain",)).get_content()
        words = lambda value: set(re.findall(r"[\w.:-]+", value.lower()))
        self.assertEqual(words(text), words(report.html_text(html)))
        for said in ("Harbor Server health", "Updates waiting", "1 thing needs someone now.", "12 packages", "Since 03.12.2026 09:10",
                     "The health of test-01, checked every 5 minutes."):
            self.assertIn(said, text)
        self.assertNotIn("color", text, "nothing of the page's style")

    def test_a_mail_hides_nothing(self):
        """A hidden preheader (the lead for the inbox's preview) was scored MANY_INVISIBLE_PARTS by the mail server's spam
        filter on every mail (1.0.149): nothing in a mail is hidden"""
        markup = report.page("web-01", "blue", "Title", "The lead", [], "Footer")
        self.assertNotIn("display:none", markup)
        self.assertNotIn("&#8203;", markup)
        self.assertIn("The lead", markup)

    def test_settings_are_checked(self):
        with self.assertRaises(ValueError):
            report.validate_report({"enabled": True, "emails": [], "when": "change", "checks": ["down"]})
        with self.assertRaises(ValueError):
            report.validate_report({"enabled": False, "emails": ["not an address"], "when": "change", "checks": ["down"]})
        with self.assertRaises(ValueError):
            report.validate_report({"enabled": False, "emails": [], "when": "weekly", "checks": ["down"]})
        # An empty password keeps the one saved; without a user there is none
        kept = report.validate_mail({**MAIL, "user": "harbor", "password": ""}, {"password": "secret"})
        self.assertEqual(kept["password"], "secret")
        with self.assertRaises(ValueError):
            report.validate_mail({**MAIL, "sender": "harbor"})


if __name__ == "__main__":
    unittest.main()


class DefaultRecipientsTests(unittest.TestCase):
    """The mail server's default recipients (1.0.199): mailed by a notification that names no one of its own"""

    def test_kept_with_the_mail_server_and_used_where_none_are_named(self):
        from unittest import mock
        settings = report.validate_mail({"host": "mail.example.com", "port": 587, "security": "starttls", "sender": "harbor@example.com",
                                         "to": [" ops@example.com", "ops@example.com", "dev@example.com"]})
        self.assertEqual(settings["to"], ["ops@example.com", "dev@example.com"])
        with self.assertRaises(ValueError):
            report.validate_mail({**settings, "to": ["not an address"]})
        self.assertEqual(report.recipients(["own@example.com"], settings), ["own@example.com"])
        self.assertEqual(report.recipients([], settings), ["ops@example.com", "dev@example.com"])
        self.assertEqual(report.recipients([], {}), [])
        # A report on with no one of its own: refused without default recipients, taken with them
        with mock.patch.object(report, "load_mail", return_value={}):
            with self.assertRaises(ValueError):
                report.validate_report({"enabled": True, "emails": []})
        with mock.patch.object(report, "load_mail", return_value=settings):
            self.assertEqual(report.validate_report({"enabled": True, "emails": []})["emails"], [])
