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

	def test_a_deleted_items_file_is_no_change(self):
		"""Every import said 2 items changed: uSync answers Hidden for a deleted item's file it passes over, above
		every real change in ChangeType, and does not count it itself"""
		for name in USES_USYNC:
			code = re.sub(r"//.*", "", (ROOT / "nuget" / name).read_text())
			self.assertEqual(re.findall(r"if \((action\.Change > [^{]*)\) \{", code),
				["action.Change > ChangeType.NoChange && action.Change < ChangeType.Hidden"], name)


if __name__ == "__main__":
	unittest.main()
