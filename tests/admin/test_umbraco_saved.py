"""A file saved in Umbraco's backoffice was taken only at the next look (every ten minutes), three saves as one version,
and without who saved it: the package tells Harbor at once (harbor_api_saved), here or on the environment's server"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class UmbracoSavedTests(unittest.TestCase):
	def test_the_package_tells_harbor_of_each_save(self):
		composer = (ROOT / "nuget/HarborComposer.cs").read_text()
		for kind in ("Template", "PartialView", "Script", "Stylesheet"):
			self.assertIn(f"builder.AddNotificationHandler<{kind}SavedNotification, HarborSaved>();", composer)
		saved = (ROOT / "nuget/HarborSaved.cs").read_text()
		self.assertIn('"/api/harbor/v1/saved"', saved)
		# Never holding the save up
		self.assertIn("_ = System.Threading.Tasks.Task.Run(() => Send(connection, who));", saved)

	def test_harbor_takes_it_here_or_on_its_server_and_answers_at_once(self):
		source = (ROOT / "admin/app.py").read_text()
		body = source[source.index("def harbor_api_saved():"):source.index("# Changes in the site's own Umbraco")]
		self.assertIn('@app.route(HARBOR_API + "saved", methods=["POST"])', source)
		self.assertIn("threading.Thread(target=history_snapshot, args=(site, folder, reason), daemon=True).start()", body)
		self.assertIn("remote.ask(System(), site, source, \"POST\"", body)
		self.assertEqual(body.count("return jsonify(ok=True"), 3)
		self.assertIn('@app.route("/api/sites/<name>/changes/saved", methods=["POST"])', source)
		self.assertRegex(source, r"ENV_VIA_CHANGES = re.compile\(r\"[^\n]*\|saved\)")

	def test_the_folders_are_looked_at_every_half_minute(self):
		source = (ROOT / "admin/app.py").read_text()
		self.assertIn("HISTORY_WATCH_SECONDS = 30\n", source)
		self.assertIn("time.sleep(HISTORY_WATCH_SECONDS)", source)
		self.assertIsNone(re.search(r"time\.sleep\(600\)\n\s+try:\n\s+site_history\.watch", source))


if __name__ == "__main__":
	unittest.main()
