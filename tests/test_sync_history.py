"""harbor/environments/history.py: when a site was synced, and whether it has changed since"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.core.system import RecordingSystem  # noqa: E402
from harbor.environments import history  # noqa: E402


class FingerprintTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Path(folder.name)
        for name, text in (("uSync/v18/ContentTypes/home.config", "<home/>"), ("uSync/v18/usync.config", "<config/>"),
                           ("uSync/v18/Content/frontpage.config", "<frontpage/>"), ("uSync/v18/Media/logo.config", "<logo/>"),
                           ("Views/Home.cshtml", "<h1>Home</h1>"), ("wwwroot/css/site.css", "body {}"), ("wwwroot/media/ab/logo.png", "png")):
            (self.site / name).parent.mkdir(parents=True, exist_ok=True)
            (self.site / name).write_text(text)

    def test_each_kind_changes_with_its_own_files_only(self):
        before = history.fingerprints(self.site)
        (self.site / "Views/Home.cshtml").write_text("<h1>Welcome</h1>")
        after = history.fingerprints(self.site)
        self.assertNotEqual(before["settings"], after["settings"])
        self.assertEqual((before["content"], before["media"]), (after["content"], after["media"]))
        (self.site / "uSync/v18/Content/frontpage.config").write_text("<frontpage changed/>")
        self.assertNotEqual(after["content"], history.fingerprint(self.site, "content"))

    def test_usync_writing_the_same_again_is_no_change(self):
        """uSync exports everything again when a site that may send starts: same contents, new times"""
        before = history.fingerprints(self.site)
        for item in (self.site / "uSync").rglob("*.config"):
            item.write_text(item.read_text())
            os.utime(item, (1, 1))
        self.assertEqual(before, history.fingerprints(self.site))

    def test_media_files_by_size_and_time(self):
        before = history.fingerprint(self.site, "media")
        (self.site / "wwwroot/media/ab/photo.jpg").write_text("jpg")
        self.assertNotEqual(before, history.fingerprint(self.site, "media"))


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.system = RecordingSystem(root=Path(folder.name))

    def test_last_sync_and_changed_since(self):
        self.assertEqual(history.between(self.system, "shop.dk", "main", "production", ["settings"], {"settings": "a"}),
                         {"settings": {"last": None, "changed": None}}, "never synced: not known")
        history.record(self.system, "shop.dk", "main", "production", ["settings"], True, {"settings": "a"}, who="anna")
        found = history.between(self.system, "shop.dk", "main", "production", ["settings", "content"], {"settings": "a", "content": "c"})
        self.assertEqual(found["settings"]["last"]["who"], "anna")
        self.assertIs(found["settings"]["changed"], False)
        self.assertEqual(found["content"], {"last": None, "changed": None})
        self.assertIs(history.between(self.system, "shop.dk", "main", "production", ["settings"], {"settings": "b"})["settings"]["changed"], True)
        # Not on this server: not known
        self.assertIsNone(history.between(self.system, "shop.dk", "main", "production", ["settings"], {})["settings"]["changed"])

    def test_cleared_they_are_gone_from_the_list_but_not_from_the_status(self):
        files = [{"path": "Views/Home.cshtml", "state": "changed"}]
        entry = history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {"settings": "a"}, files=files)
        data = history.record(self.system, "shop.dk", "main", "test", ["content"], True, {"content": "a"}, files=files)
        before = history.between(self.system, "shop.dk", "main", "test", ["settings"], {"settings": "a"})
        self.assertEqual(history.clear(self.system, "shop.dk", "main", ("settings",)), 1)
        self.assertEqual(history.clear(self.system, "shop.dk", "main", ("settings",)), 0)
        self.assertEqual([bool(item.get("cleared")) for item in history.entries(self.system, "shop.dk")], [False, True])
        # Its files are gone, the data sync's are not
        self.assertEqual([item.stem for item in history.files_folder(self.system, "shop.dk").glob("*.json")], [data["files"]])
        self.assertIsNone(history.files_of(self.system, "shop.dk", "main", entry["files"]))
        # When it was last synced, and that nothing changed since, is still known
        after = history.between(self.system, "shop.dk", "main", "test", ["settings"], {"settings": "a"})
        self.assertEqual(after["settings"]["changed"], before["settings"]["changed"])
        self.assertEqual(after["settings"]["last"]["time"], before["settings"]["last"]["time"])

    def test_the_files_a_sync_changed_are_kept_with_it(self):
        files = [{"path": "Views/Home.cshtml", "state": "changed", "kind": "", "name": "", "type": "template", "was": "x", "id": "",
                  "by": {"who": "Jane Doe", "at": 100, "what": "saved"}}]
        entry = history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {}, files=files)
        self.assertEqual(entry["count"], 1)
        kept = {key: files[0][key] for key in ("path", "state", "kind", "name", "type", "by")}
        self.assertEqual(history.files_of(self.system, "shop.dk", "test", entry["files"]), [kept])
        # Only a site it went from or to, and only an id
        self.assertIsNone(history.files_of(self.system, "shop.dk", "production", entry["files"]))
        self.assertIsNone(history.files_of(self.system, "shop.dk", "main", "../sync-history"))
        # Nor a settings sync's to someone who asks for data's
        self.assertEqual(history.files_of(self.system, "shop.dk", "test", entry["files"], ("settings",)), [kept])
        self.assertIsNone(history.files_of(self.system, "shop.dk", "test", entry["files"], ("content", "media")))
        # Nothing changed, and not known
        self.assertEqual(history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {}, files=[])["count"], 0)
        self.assertNotIn("count", history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {}))
        # They go with their sync when it leaves the history
        with mock.patch.object(history, "KEEP", 1):
            history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {})
        self.assertEqual(list(history.files_folder(self.system, "shop.dk").glob("*")), [])

    def test_a_harbor_user_is_kept_by_id(self):
        """The admin names them as they are named now: a name set in Profile later shows in the history too"""
        with mock.patch.dict("os.environ", {"HARBOR_SYNC_WHO": "anna@shop.dk (VNS Harbor)", "HARBOR_SYNC_WHO_ID": "u_anna"}):
            history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {"settings": "a"})
        last = history.between(self.system, "shop.dk", "main", "test", ["settings"], {})["settings"]["last"]
        self.assertEqual((last["who"], last["who_id"]), ("anna@shop.dk (VNS Harbor)", "u_anna"))
        # One from Umbraco has a name, not a Harbor user
        history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {"settings": "a"}, who="Anna (Umbraco)")
        self.assertNotIn("who_id", history.between(self.system, "shop.dk", "main", "test", ["settings"], {})["settings"]["last"])

    def test_a_failed_sync_is_the_last_but_not_what_was_sent(self):
        history.record(self.system, "shop.dk", "main", "test", ["content", "media"], True, {"content": "c", "media": "m"})
        history.record(self.system, "shop.dk", "main", "test", ["content", "media"], False, {"content": "c2", "media": "m"})
        found = history.between(self.system, "shop.dk", "main", "test", ["content"], {"content": "c2"})
        self.assertFalse(found["content"]["last"]["ok"])
        self.assertIs(found["content"]["changed"], True, "c2 never arrived")

    def test_only_the_newest_are_kept(self):
        for index in range(history.KEEP + 5):
            history.record(self.system, "shop.dk", "main", "test", ["settings"], True, {"settings": str(index)})
        kept = history.entries(self.system, "shop.dk")
        self.assertEqual(len(kept), history.KEEP)
        self.assertEqual(kept[0]["fingerprints"]["settings"], str(history.KEEP + 4))


if __name__ == "__main__":
    unittest.main()
