"""The backup history (1.0.188): each backup leaves a copy in history/<name>/, thinned as Proxmox thins its backups"""
from datetime import datetime, timedelta
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("backup_history_files", ROOT / "lib/backup_files.py")
files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files)
sys.path.insert(0, str(ROOT / "lib"))
import sql_admin  # noqa: E402


def every(start, step, count):
    return [start - step * index for index in range(count)]


class KeptTests(unittest.TestCase):
    """As Proxmox's prune: each rule keeps the newest of its periods, a period another rule kept counting as one"""
    def test_proxmox_values_over_a_year_of_backups_every_four_hours(self):
        now = datetime(2026, 12, 4, 12, 15)
        times = every(now, timedelta(hours=4), 6 * 400)
        keep = files.kept(times, {"last": 3, "hourly": 0, "daily": 7, "weekly": 4, "monthly": 6, "yearly": 2})
        newest = sorted(times, reverse=True)
        # The last 3
        self.assertTrue(set(newest[:3]) <= keep)
        # One a day for 7 days (today's newest is among the last 3, so the 7 days reach back 9 days in all)
        days = {when.date() for when in keep}
        self.assertEqual(len([day for day in days if day >= (now - timedelta(days=9)).date()]), 8)
        # 3 + 7 + 4 + 6, and of yearly 2 only 2025: 2026 is kept already, and the backups reach no further back
        self.assertEqual(len(keep), 21)
        self.assertEqual(min(keep).year, 2025)

    def test_a_rule_counts_a_period_already_kept(self):
        now = datetime(2026, 12, 4, 20, 0)
        times = every(now, timedelta(hours=4), 18)
        # Last 1 keeps today's newest: daily 2 then keeps yesterday's and the day before's newest, not today's again
        keep = files.kept(times, {"last": 1, "hourly": 0, "daily": 2, "weekly": 0, "monthly": 0, "yearly": 0})
        self.assertEqual(sorted(keep), [datetime(2026, 12, 2, 20, 0), datetime(2026, 12, 3, 20, 0), now])

    def test_only_the_newest_copy_until_rules_are_set(self):
        self.assertEqual(files.DEFAULT_KEEP, {"last": 1, "hourly": 0, "daily": 0, "weekly": 0, "monthly": 0, "yearly": 0})
        times = [datetime(2026, 12, 4, hour) for hour in (1, 5, 9)]
        self.assertEqual(files.kept(times, files.DEFAULT_KEEP), {datetime(2026, 12, 4, 9)})

    def test_all_zero_keeps_every_one(self):
        times = every(datetime(2026, 12, 4), timedelta(hours=4), 10)
        self.assertEqual(files.kept(times, {key: 0 for key in files.KEEP}), set(times))

    def test_a_week_is_iso_s(self):
        # 2026-12-27 is a Sunday: its ISO week is the week before Monday 2026-12-28's
        times = [datetime(2026, 12, 28, 1), datetime(2026, 12, 27, 23), datetime(2026, 12, 27, 1)]
        keep = files.kept(times, {"last": 0, "hourly": 0, "daily": 0, "weekly": 2, "monthly": 0, "yearly": 0})
        self.assertEqual(keep, {datetime(2026, 12, 28, 1), datetime(2026, 12, 27, 23)})


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def backup(self, name, when, content=b"backup"):
        path = self.root / name
        path.write_bytes(content)
        stamp = when.timestamp()
        os.utime(path, (stamp, stamp))
        return path

    def test_a_copy_per_backup_thinned_by_the_rules(self):
        rules = {"last": 2, "hourly": 0, "daily": 0, "weekly": 0, "monthly": 0, "yearly": 0}
        start = datetime(2026, 12, 4, 0, 15)
        for index in range(4):
            path = self.backup("shop.dk.bak", start + timedelta(hours=4 * index), f"backup {index}".encode())
            done = files.archive({"directory": str(self.root), "files": {str(path): None}, "keep": rules})
        folder = self.root / "history" / "shop.dk"
        self.assertEqual(sorted(item.name for item in folder.iterdir()), ["2026-12-04_081500.bak", "2026-12-04_121500.bak"])
        self.assertEqual((folder / "2026-12-04_121500.bak").read_bytes(), b"backup 3")
        self.assertEqual(len(done["removed"]), 1)
        # The primary is never touched
        self.assertEqual(path.read_bytes(), b"backup 3")

    def test_saved_rules_thin_every_database_s_history_at_once(self):
        start = datetime(2026, 12, 4, 0, 15)
        for name in ("shop.dk.bak", "blog.dk.bak"):
            for index in range(4):
                files.archive({"directory": str(self.root), "files": {str(self.backup(name, start + timedelta(hours=index))): None},
                               "keep": dict.fromkeys(files.KEEP, 0)})
        done = files.keep({"directory": str(self.root), "keep": {"last": 2, "hourly": 0, "daily": 0, "weekly": 0, "monthly": 0, "yearly": 0}})
        self.assertEqual(len(done["removed"]), 4)
        for name in ("shop.dk", "blog.dk"):
            folder = self.root / "history" / name
            self.assertEqual(sorted(item.name for item in folder.iterdir()), ["2026-12-04_021500.bak", "2026-12-04_031500.bak"])
        # Only reading the rules deletes nothing
        self.assertEqual(files.keep({"directory": str(self.root)})["removed"], [])

    def test_the_same_backup_is_copied_once(self):
        path = self.backup("shop.dk.bak", datetime(2026, 12, 4, 12, 15))
        files.archive({"directory": str(self.root), "files": {str(path): None}})
        again = files.archive({"directory": str(self.root), "files": {str(path): None}})
        self.assertEqual(again["made"], [])
        self.assertEqual(len(list((self.root / "history" / "shop.dk").iterdir())), 1)

    def test_no_copy_without_room_and_the_reason_said(self):
        path = self.backup("shop.dk.bak", datetime(2026, 12, 4, 12, 15))
        with patch.object(files.shutil, "disk_usage", return_value=type("Usage", (), {"free": 1})()):
            done = files.archive({"directory": str(self.root), "files": {str(path): None}})
        self.assertEqual(done["made"], [])
        self.assertIn("no room", done["said"][0])

    def test_only_a_backup_in_the_folder(self):
        outside = tempfile.NamedTemporaryFile(suffix=".bak", delete=False)
        self.addCleanup(os.unlink, outside.name)
        with self.assertRaises(ValueError):
            files.archive({"directory": str(self.root), "files": {outside.name: None}})
        other = self.root / "notes.txt"
        other.write_text("x")
        with self.assertRaises(ValueError):
            files.archive({"directory": str(self.root), "files": {str(other): None}})

    def test_the_history_listed_and_the_rules_saved(self):
        for when in (datetime(2026, 12, 4, 8, 15), datetime(2026, 12, 4, 12, 15)):
            files.archive({"directory": str(self.root), "files": {str(self.backup("shop.dk.bak", when)): None}, "keep": dict.fromkeys(files.KEEP, 0)})
        # A file there that is not a copy is left alone and not listed
        (self.root / "history" / "shop.dk" / "notes.txt").write_text("x")
        found = files.history({"directory": str(self.root)})
        self.assertEqual([item["finished"] for item in found["copies"]], ["2026-12-04T12:15:00", "2026-12-04T08:15:00"])
        self.assertEqual({item["database"] for item in found["copies"]}, {"shop.dk"})
        self.assertEqual(found["keep"], files.DEFAULT_KEEP)
        saved = files.keep({"directory": str(self.root), "keep": {"last": 5, "daily": 0}})["keep"]
        self.assertEqual(saved, {**files.DEFAULT_KEEP, "last": 5, "daily": 0})
        self.assertEqual(json.loads((self.root / "history" / "keep.json").read_text())["last"], 5)
        self.assertEqual(files.keep({"directory": str(self.root)})["keep"]["last"], 5)
        for wrong in ({"last": -1}, {"last": "3"}, {"last": True}, {"every": 1}, {"last": 1001}):
            with self.assertRaises(ValueError, msg=wrong):
                files.keep({"directory": str(self.root), "keep": wrong})

    def test_a_copy_is_inspected_and_deleted_its_folder_with_its_last(self):
        path = self.backup("shop.dk.bak", datetime(2026, 12, 4, 12, 15))
        copy = files.archive({"directory": str(self.root), "files": {str(path): None}})["made"][0]
        found = files.operate({"directory": str(self.root), "operation": "inspect", "files": {copy: None}})
        files.operate({"directory": str(self.root), "operation": "delete", "files": found})
        self.assertFalse((self.root / "history" / "shop.dk").exists())
        self.assertTrue(path.exists())
        # Not a file elsewhere under the folder
        stray = self.root / "other" / "x" / "y.bak"
        stray.parent.mkdir(parents=True)
        stray.write_text("x")
        with self.assertRaises(ValueError):
            files.operate({"directory": str(self.root), "operation": "inspect", "files": {str(stray): None}})


class ScheduledJobTests(unittest.TestCase):
    def test_the_scheduled_backup_keeps_a_copy_and_says_so(self):
        sys.path.insert(0, str(ROOT))
        from harbor.sql.databases import keep_copies
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        (root / "var/opt/mssql/backup").mkdir(parents=True)
        (root / "var/opt/mssql/backup/shop.dk.bak").write_bytes(b"backup")
        said, warned = [], []
        system = type("System", (), {"path": lambda self, value: root / value.lstrip("/"), "say": lambda self, text: said.append(text),
                                      "warn": lambda self, text: warned.append(text)})()
        # A database whose backup failed has no file: it is passed over
        keep_copies(system, "/var/opt/mssql/backup", ["/var/opt/mssql/backup/shop.dk.bak", "/var/opt/mssql/backup/gone.dk.bak"])
        self.assertEqual(len(list((root / "var/opt/mssql/backup/history/shop.dk").iterdir())), 1)
        self.assertEqual(said, ["History: 1 copy kept, 0 older removed (keeps last 1)"])
        self.assertEqual(warned, [])


class ListedTests(unittest.TestCase):
    def test_the_primary_s_own_copy_is_marked_and_listed_once(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        primary = root / "shop.dk.bak"
        # Two backups seconds apart, of the same size: both kept, the second the primary's own copy
        for second in (10, 13):
            primary.write_bytes(b"backup")
            stamp = datetime(2026, 12, 4, 12, 15, second).timestamp()
            os.utime(primary, (stamp, stamp))
            files.archive({"directory": str(root), "files": {str(primary): None}, "keep": dict.fromkeys(files.KEEP, 0)})
        found = files.history({"directory": str(root)})["copies"]
        self.assertEqual([(item["finished"], item["primary"]) for item in found], [("2026-12-04T12:15:13", True), ("2026-12-04T12:15:10", False)])
        settings = {"host": ".", "backup_directory": str(root)}
        listed = sql_admin.history_copies(settings)
        self.assertEqual([item["finished"] for item in listed], ["2026-12-04T12:15:10"])
        self.assertTrue(listed[0]["id"].startswith("file-"))


if __name__ == "__main__":
    unittest.main()
