"""VNS.Harbor took two sites without uSync down (18.4.0.2): Umbraco reads every type of the package as a site starts,
and the uSync import's async state machine held uSync's types, so it could not be loaded there"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
USES_USYNC = ("UsyncImport.cs", "UsyncContent.cs")


class UsyncOptionalTests(unittest.TestCase):
	def test_usync_is_used_only_inside_method_bodies(self):
		for name in USES_USYNC:
			code = re.sub(r"//.*", "", (ROOT / "nuget" / name).read_text())
			# No async method (its state machine holds its awaiters) and no lambda (its closure): their types hold uSync's
			self.assertNotRegex(code, r"\basync\b", name)
			self.assertNotRegex(code, r"\bawait\b", name)
			self.assertNotRegex(code, r"=>\s*[^;{]*\b(action|pair)\b", name)
			self.assertNotIn(".Where(", code, name)
			self.assertNotIn(".Select(", code, name)
		# Only these files use uSync's types
		for path in (ROOT / "nuget").glob("*.cs"):
			if path.name not in USES_USYNC:
				self.assertNotRegex(path.read_text(), r"using uSync", path.name)


if __name__ == "__main__":
	unittest.main()
