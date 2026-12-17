"""AI's folder kept to what is here: deleted users, sites and environments take their chats with them, and a renamed
site's follow it"""
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import types
import unittest

from tests.admin.test_ai_site import lifted

ANNA, GONE, SENT = "u_aaaaaaaaaaaa", "u_bbbbbbbbbbbb", "u_cccccccccccc"
SESSION = "680e6968-439d-4fd3-bd57-8c3bf1140cbb"
OTHER = "14faeed5-5959-408f-8e60-edfcf00e3292"
IMAGE = "a" * 64 + ".png"


class AiCleanTests(unittest.TestCase):
	def setUp(self):
		place = tempfile.TemporaryDirectory()
		self.addCleanup(place.cleanup)
		self.ai, self.www = Path(place.name, "ai"), Path(place.name, "www")
		self.ai.mkdir()
		for site in ("admin.example.com", "shop.example.com"):
			(self.www / site).mkdir(parents=True)
		self.slept = []
		self.while_waiting = lambda: None

		def sleep(seconds):
			self.slept.append(seconds)
			self.while_waiting()
		self.ns = lifted("AiChat", "ai_chat_file", "AI_CHAT_KEPT", "ai_earlier_dir", "ai_earlier", "ai_chat_title", "AI_EARLIER_KEPT",
						 "ai_forget_earlier", "ai_forget_session", "AI_SESSION_FOLDERS", "ai_images_prune", "ai_chat_images", "ai_chat_file_images",
						 "AI_IMAGE_RE", "AI_IMAGE_UNSENT_KEPT", "AI_GONE_WAIT", "ai_project_name", "ai_kept_chats", "ai_end_chats", "ai_clean_users",
						 "ai_gone_folders", "ai_users_kept", "ai_clean_sites", "ai_clean_left", "ai_clean", "ai_follow_folder",
						 AI_DIR=str(self.ai), AI_IMAGES=str(self.ai / ".images"), WEB_ROOT=str(self.www), AI_CHATS={}, AI_CHATS_LOCK=threading.Lock(),
						 AI_CLEAN_LOCK=threading.Lock(), AI_TOKENS={}, hashlib=hashlib, threading=threading, re=re, glob=glob, json=json, shutil=shutil,
						 os=types.SimpleNamespace(**{**vars(os), "geteuid": lambda: 0}),
						 time=types.SimpleNamespace(time=time.time, sleep=sleep), cfg={"users": [{"id": ANNA}]},
						 site_dirs=lambda: sorted(os.listdir(self.www)), app=types.SimpleNamespace(logger=types.SimpleNamespace(exception=self.failed)))

	def failed(self, *said):
		raise AssertionError(said)

	def chat(self, uid, site, session=SESSION, folder="", earlier=False):
		"""A chat of a user's on a site, with an image, and what Claude Code keeps of it"""
		folder = folder or (str(self.www / site) if site else str(self.ai / uid / "workspace"))
		chat = self.ns["AiChat"](uid, site, folder)
		chat.session = session
		chat.add({"kind": "user", "text": "Hi", "refs": [{"image": IMAGE}]}, {"kind": "done", "error": ""})
		if earlier:
			chat.put_away()
		images = self.ai / ".images" / uid
		images.mkdir(parents=True, exist_ok=True)
		(images / IMAGE).write_bytes(b"image")
		project = self.ai / uid / "projects" / self.ns["ai_project_name"](folder)
		(project / session).mkdir(parents=True)
		(project / f"{session}.jsonl").write_text("{}")
		for kept in ("file-history", "session-env"):
			(self.ai / uid / kept / session).mkdir(parents=True)
		return folder

	def test_a_deleted_users_ai_goes_and_no_one_elses(self):
		for uid in ("root", ANNA, GONE):
			self.chat(uid, "shop.example.com")
		stopped = []
		self.ns["AI_CHATS"][(GONE, "", "x")] = types.SimpleNamespace(uid=GONE, site="", cwd="x", stop=lambda: stopped.append(GONE))
		self.ns["ai_clean"]()
		self.assertFalse((self.ai / GONE).exists())
		self.assertFalse((self.ai / ".images" / GONE).exists())
		self.assertEqual((stopped, self.ns["AI_CHATS"]), ([GONE], {}))
		for uid in ("root", ANNA):
			self.assertEqual(self.ns["ai_kept_chats"](uid), {("shop.example.com", str(self.www / "shop.example.com"))})
			self.assertTrue((self.ai / ".images" / uid / IMAGE).is_file())
			self.assertTrue((self.ai / uid / "session-env" / SESSION).is_dir())
		self.assertEqual(self.slept, [])

	def test_a_login_another_server_sent_stays_without_the_chats(self):
		self.chat(SENT, "shop.example.com")
		(self.ai / SENT / ".harbor-from").write_text("master\n")
		(self.ai / SENT / ".credentials.json").write_text("{}")
		self.ns["ai_clean"]()
		self.assertEqual(sorted(os.listdir(self.ai / SENT)), [".credentials.json", ".harbor-from"])

	def test_a_deleted_sites_chats_go_for_every_user(self):
		"""The one shown, or only earlier ones; Solution AI's chat and the other sites' stay"""
		for uid, earlier in (("root", True), (ANNA, False)):
			self.chat(uid, "old.example.com", earlier=earlier)
			self.chat(uid, "shop.example.com", OTHER)
		self.chat("root", "", "9e02b9e6-a785-4e91-a992-4654ae9c6276")
		self.ns["ai_clean"]()
		self.assertEqual(self.slept, [60])
		for uid in ("root", ANNA):
			self.assertEqual(self.ns["ai_kept_chats"](uid), {("shop.example.com", str(self.www / "shop.example.com"))})
			left = [path for path in (self.ai / uid).rglob("*") if SESSION in path.name or "old-example-com" in path.name]
			self.assertEqual(left, [])
			self.assertTrue(list((self.ai / uid / "projects").glob(f"*/{OTHER}.jsonl")))
			self.assertTrue((self.ai / ".images" / uid / IMAGE).is_file())
		self.assertTrue(os.path.isfile(self.ns["ai_chat_file"]("root", "", str(self.ai / "root" / "workspace"))))

	def test_a_folder_away_for_a_moment_keeps_its_chats(self):
		self.chat("root", "old.example.com")
		self.while_waiting = lambda: (self.www / "old.example.com").mkdir()
		self.ns["ai_clean"]()
		self.assertTrue(self.ns["ai_kept_chats"]("root"))
		self.assertTrue(list((self.ai / "root" / "projects").glob(f"*/{SESSION}.jsonl")))

	def test_nothing_goes_while_there_are_no_sites_at_all(self):
		self.chat("root", "shop.example.com")
		shutil.rmtree(self.www)
		self.www.mkdir()
		self.ns["ai_clean"]()
		self.assertTrue(self.ns["ai_kept_chats"]("root"))

	def test_a_key_left_by_a_restart_goes_and_a_running_chats_stays(self):
		self.chat("root", "shop.example.com")
		left, used, new = (self.ai / "root" / f".harbor-mcp-harbor-ai-{name}.json" for name in ("left", "used", "new"))
		for path in (left, used, new):
			path.write_text("{}")
		for path in (left, used):
			os.utime(path, (1, 1))
		self.ns["AI_CHATS"]["a"] = types.SimpleNamespace(uid="root", site="", cwd="", mcp_file=str(used), events=[])
		unused = self.ai / "root" / "session-env" / OTHER
		unused.mkdir()
		os.utime(unused, (1, 1))
		os.utime(self.ai / "root" / "session-env" / SESSION, (1, 1))
		self.ns["ai_clean"]()
		self.assertEqual([path.exists() for path in (left, used, new)], [False, True, True])
		self.assertEqual(os.listdir(self.ai / "root" / "session-env"), [SESSION])

	def test_a_link_in_a_users_folder_is_not_followed(self):
		self.chat(ANNA, "shop.example.com")
		outside = self.ai.parent / "outside"
		(outside / OTHER).mkdir(parents=True)
		os.utime(outside / OTHER, (1, 1))
		shutil.rmtree(self.ai / ANNA / "session-env")
		(self.ai / ANNA / "session-env").symlink_to(outside)
		(self.ai / ANNA / "projects" / "x").symlink_to(outside)
		self.ns["ai_clean"]()
		self.ns["ai_forget_session"](ANNA, OTHER)
		self.assertTrue((outside / OTHER).is_dir())

	def test_a_renamed_sites_chats_follow_it(self):
		old, new = str(self.www / "old.example.com"), str(self.www / "new.example.com")
		self.chat("root", "old.example.com", earlier=True)
		shown = self.ns["AiChat"]("root", "old.example.com", old)
		shown.session = OTHER
		shown.add({"kind": "user", "text": "Second"})
		# An environment of its own folder keeps that, under the site's new name
		self.chat(ANNA, "old.example.com", folder=str(self.www / "shop.example.com"))
		os.mkdir(new)
		self.ns["ai_follow_folder"](old, new, "old.example.com", "new.example.com")
		self.assertEqual(self.ns["ai_kept_chats"]("root"), {("new.example.com", new)})
		self.assertEqual(self.ns["ai_kept_chats"](ANNA), {("new.example.com", str(self.www / "shop.example.com"))})
		self.assertEqual(self.ns["AiChat"]("root", "new.example.com", new).session, OTHER)
		self.assertEqual([kept["title"] for kept in self.ns["ai_earlier"]("root", "new.example.com", new)], ["Hi"])
		self.assertTrue((self.ai / "root" / "projects" / self.ns["ai_project_name"](new) / f"{SESSION}.jsonl").is_file())
		self.ns["ai_clean"]()
		self.assertEqual(self.ns["ai_kept_chats"]("root"), {("new.example.com", new)})


if __name__ == "__main__":
	unittest.main()
