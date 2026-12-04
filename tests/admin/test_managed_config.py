import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT_DIR = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "managed_config", ROOT_DIR / "lib/managed_config.py")
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)


class ManagedConfigTests(unittest.TestCase):
    def test_unicode_folder_uses_ascii_service_and_unicode_apache_config(self):
        root = Path(self.directory.name)
        (root / "xn--5cab8c.dk.service").write_text("[Service]\nWorkingDirectory=/var/www/æøå.dk\n")
        (root / "æøå.dk.conf").write_text("ServerName xn--5cab8c.dk\n")
        self.assertIn("æøå.dk", config.handle("æøå.dk", {"kind": "service", "action": "read"})["content"])
        self.assertEqual(config.handle("æøå.dk", {"kind": "conf", "action": "read"})["path"],
                         str(root / "æøå.dk.conf"))
        with patch.object(config.subprocess, "run", return_value=Mock(stdout="", stderr="")) as run:
            config.handle("æøå.dk", {"kind": "service", "action": "apply"})
        self.assertEqual(run.call_args.args[0], ["systemctl", "restart", "xn--5cab8c.dk.service"])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.patchers = [patch.object(config, "SERVICE_DIR", root), patch.object(config, "APACHE_DIR", root)]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.service = root / "example.test.service"
        self.conf = root / "example.test.conf"
        self.service.write_text("[Service]\n")
        self.conf.write_text("<VirtualHost *:80>\n</VirtualHost>\n")
        self.conf.chmod(0o640)

    def test_read_and_save_preserve_permissions(self):
        self.assertEqual(config.handle("example.test", {"kind": "service", "action": "read"})["content"], "[Service]\n")
        config.handle("example.test", {"kind": "conf", "action": "save", "content": "updated\n"})
        self.assertEqual(self.conf.read_text(), "updated\n")
        self.assertEqual(self.conf.stat().st_mode & 0o777, 0o640)

    def test_apache_test_precedes_reload(self):
        """Both under the server's Apache lock (1.0.187), and Apache running after the reload"""
        locked = ["flock", "-w", "900", "/run/lock/harbor-apache.lock"]
        with patch.object(config.shutil, "which", return_value="/usr/bin/flock"), \
                patch.object(config.subprocess, "run", return_value=Mock(stdout="", stderr="", returncode=0)) as run:
            config.handle("example.test", {"kind": "conf", "action": "apply"})
        self.assertEqual([call.args[0] for call in run.call_args_list],
                         [["systemctl", "is-active", "--quiet", "apache2"], locked + ["apache2ctl", "configtest"],
                          locked + ["systemctl", "reload", "apache2"], ["systemctl", "is-active", "--quiet", "apache2"]])

    def test_apache_stopped_by_the_reload_is_started_again(self):
        """Sites made at once on prod-01: a reload read apache2.conf half written and Apache stopped (1.0.187)"""
        answers = iter([0, 0, 0, 3, 0])
        with patch.object(config.shutil, "which", return_value=None), \
                patch.object(config.subprocess, "run", side_effect=lambda *args, **kwargs: Mock(stdout="", stderr="", returncode=next(answers))) as run:
            result = config.handle("example.test", {"kind": "conf", "action": "apply"})
        self.assertEqual(run.call_args_list[-1].args[0], ["systemctl", "start", "apache2"])
        self.assertIn("Apache had stopped", result["output"])

    def test_legacy_bytes_require_explicit_encoding_without_modifying_file(self):
        original = b"# Legacy \x84service\x94\n[Service]\n"
        self.service.write_bytes(original)
        result = config.handle("example.test", {"kind": "service", "action": "read"})
        self.assertTrue(result["encoding_required"])
        self.assertNotIn("content", result)
        self.assertEqual(self.service.read_bytes(), original)
        result = config.handle("example.test", {"kind": "service", "action": "read", "encoding": "cp1252"})
        self.assertEqual(result["encoding"], "cp1252")
        self.assertEqual(result["content"], original.decode("cp1252"))
        config.handle("example.test", {"kind": "service", "action": "save", "content": result["content"]})
        self.assertEqual(self.service.read_bytes(), original.decode("cp1252").encode("utf-8"))
        self.assertEqual(config.handle("example.test", {"kind": "service", "action": "read"})["encoding"], "utf-8")

    def test_explicit_decoding_is_strict_and_encodings_are_allowlisted(self):
        self.conf.write_bytes(b"# \x81\n")
        for encoding in ("cp1252", "unknown", "utf-16"):
            with self.subTest(encoding=encoding), self.assertRaises(ValueError):
                config.handle("example.test", {"kind": "conf", "action": "read", "encoding": encoding})
        self.assertEqual(config.handle("example.test", {
            "kind": "conf", "action": "read", "encoding": "cp850"})["content"], "# ü\n")

    def test_failed_config_test_never_reloads(self):
        with patch.object(config.subprocess, "run", side_effect=subprocess.CalledProcessError(
                1, ["apache2ctl", "configtest"], stderr="Syntax error")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                config.handle("example.test", {"kind": "conf", "action": "apply"})
        self.assertEqual(run.call_count, 1)

    def test_daemon_reload_precedes_restart(self):
        with patch.object(config.subprocess, "run", return_value=Mock(stdout="", stderr="")) as run:
            config.handle("example.test", {"kind": "service", "action": "apply"})
        self.assertEqual([call.args[0] for call in run.call_args_list],
                         [["systemctl", "daemon-reload"], ["systemctl", "restart", "example.test.service"]])

    def test_invalid_targets_are_rejected(self):
        for unit, kind in (("../outside", "service"), ("example.test", "other")):
            with self.assertRaises(ValueError):
                config.handle(unit, {"kind": kind, "action": "read"})


if __name__ == "__main__":
    unittest.main()
