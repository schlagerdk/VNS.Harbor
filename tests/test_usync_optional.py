"""VNS.Harbor took two sites without uSync down (18.4.0.2): Umbraco reads every type of the package as a site starts,
and the uSync import's async state machine held uSync's types, so it could not be loaded there"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UsyncOptionalTests(unittest.TestCase):
	def test_usync_is_used_only_inside_method_bodies(self):
		source = (ROOT / "nuget/UsyncImport.cs").read_text()
		code = re.sub(r"//.*", "", source)
		# No async method (its state machine holds its awaiters) and no lambda (its closure): their types hold uSync's
		self.assertNotRegex(code, r"\basync\b")
		self.assertNotRegex(code, r"\bawait\b")
		self.assertNotRegex(code, r"=>\s*[^;{]*\baction\b")
		self.assertNotIn(".Where(", code)
		self.assertNotIn(".Select(", code)
		# Only this file uses uSync's types
		for path in (ROOT / "nuget").glob("*.cs"):
			if path.name != "UsyncImport.cs":
				self.assertNotRegex(path.read_text(), r"using uSync", path.name)


if __name__ == "__main__":
	unittest.main()
