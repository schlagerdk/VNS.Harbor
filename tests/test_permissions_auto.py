"""Fix permissions by itself each night, when it is turned on (harbor/sites/permissions_auto.py)"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harbor.core.system import RecordingSystem, Result  # noqa: E402
from harbor.sites import permissions_auto  # noqa: E402

HELPER = str(permissions_auto.HELPER)


class PermissionsAutoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for site in ("good.dk", "shop.dk", "broken.dk"):
            (self.root / "var/www" / site).mkdir(parents=True)

    def system(self, answers=None):
        return RecordingSystem(root=self.root, answers=answers or {})

    def test_installed_as_harbors_own_job(self):
        system = self.system()
        self.assertFalse(permissions_auto.status(system)["on"])
        permissions_auto.install(system)
        cron = (self.root / "etc/cron.d/vns-fix-permissions").read_text()
        self.assertRegex(cron, r"\n\d+ 3 \* \* \* root /usr/bin/python3 \S+ server fix-permissions run >> /var/log/harbor-fix-permissions.log 2>&1\n$")
        self.assertTrue(permissions_auto.status(system)["on"])
        # Not one a user turns off: no off, and every update and init put it in place
        self.assertFalse(hasattr(permissions_auto, "turn_off"))
        root = Path(__file__).resolve().parents[1]
        for path in ("harbor/install/update.py", "harbor/server/init.py"):
            self.assertIn('"server", "fix-permissions", "install"', (root / path).read_text(), path)

    def test_only_the_sites_with_something_to_fix_are_fixed_and_kept(self):
        check = lambda site: f"env CHECK=1 SITE={site} ROOT=/var/www/{site} python3 {HELPER}"  # noqa: E731
        fix = lambda site: f"env SITE={site} ROOT=/var/www/{site} python3 {HELPER}"  # noqa: E731
        system = self.system({
            check("good.dk"): json.dumps({"needed": False, "example": ""}),
            check("shop.dk"): json.dumps({"needed": True, "example": "/var/www/shop.dk/Program.cs"}),
            check("broken.dk"): json.dumps({"needed": True, "example": "/var/www/broken.dk"}),
            fix("broken.dk"): Result(1, "", "Service WorkingDirectory is missing\n"),
        })
        self.assertEqual(permissions_auto.run(system, now=1000), 1, "one could not be fixed")
        self.assertNotIn(fix("good.dk"), system.commands)
        self.assertIn(fix("shop.dk"), system.commands)
        state = json.loads((self.root / "var/lib/harbor/fix-permissions.json").read_text())
        self.assertEqual(state, {"at": 1000, "fixed": [{"site": "shop.dk", "example": "/var/www/shop.dk/Program.cs"}],
                                 "failed": [{"site": "broken.dk", "error": "Service WorkingDirectory is missing"}]})


if __name__ == "__main__":
    unittest.main()
