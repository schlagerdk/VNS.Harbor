"""Settings, AI chats: every chat kept on a server, of every user, listed with the room it takes and deleted with
Claude's own copy and its images (1.6.53)"""
from pathlib import Path
import ast
import glob
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/app.py"
NAMES = ("AI_CHAT_KEPT", "AI_EARLIER_KEPT", "AI_SESSION_FOLDERS", "AI_IMAGE_RE", "AI_IMAGE_UNSENT_KEPT", "ai_chat_file", "ai_earlier_dir",
		 "ai_chat_title", "ai_earlier", "AiChat", "ai_forget_earlier", "ai_forget_session", "ai_chat_images", "ai_chat_file_images",
		 "ai_images_prune", "ai_users_kept", "ai_end_chats", "ai_session_size", "ai_every_chat", "ai_delete_kept", "AI_KEPT_REF", "ai_kept_read", "ai_project_name", "ai_memory_dir", "ai_memory_notes")


def lifted(**namespace):
	tree = ast.parse(APP.read_text())
	nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in NAMES
			 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in NAMES]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "ai", "exec"), namespace)
	return namespace


class AiKeptTests(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.folder)
		self.ns = lifted(AI_DIR=self.folder, AI_IMAGES=os.path.join(self.folder, ".images"), AI_CHATS={}, AI_CHATS_LOCK=threading.Lock(),
						 cfg={"users": [{"id": "u_abc123", "name": "Ann"}]}, os=os, json=json, re=re, glob=glob, shutil=shutil,
						 hashlib=hashlib, threading=threading, time=time)

	def chat(self, uid, site, cwd, session, asked, earlier=None):
		path = self.ns["ai_chat_file"](uid, site, cwd)
		if earlier:
			path = os.path.join(self.ns["ai_earlier_dir"](uid, site, cwd), f"{earlier}.json")
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "w") as out:
			json.dump({"site": site, "folder": cwd, "session": session,
					   "events": [{"kind": "user", "text": asked, "seq": 1}, {"kind": "done", "error": "", "seq": 2}]}, out)
		transcript = Path(self.folder, uid, "projects", "-var-www-" + site, session + ".jsonl")
		transcript.parent.mkdir(parents=True, exist_ok=True)
		transcript.write_text("x" * 5000)
		return path, transcript

	def test_every_users_chats_are_listed_with_their_room_and_deleted_with_claudes_copy(self):
		now, now_transcript = self.chat("u_abc123", "shop.example.com", "/var/www/shop.example.com", "aaaaaaaa-1111", "Fix the header")
		old, old_transcript = self.chat("u_abc123", "shop.example.com", "/var/www/shop.example.com", "bbbbbbbb-2222", "Add a page", earlier="1700000000000")
		self.chat("u_gone99", "blog.example.com", "/var/www/blog.example.com", "cccccccc-3333", "Hello")
		# What Claude remembers of the shop's folder: said with each of its chats, to be deleted with them
		memory = Path(self.ns["ai_memory_dir"]("u_abc123", "/var/www/shop.example.com"))
		memory.mkdir(parents=True)
		(memory / "MEMORY.md").write_text("- [Header](header.md)")
		(memory / "header.md").write_text("The header is in a partial")
		self.assertEqual(memory.parent.name, "-var-www-shop-example-com")
		found = self.ns["ai_every_chat"]()
		self.assertEqual(sorted((chat["site"], chat["memory"]) for chat in found), [("blog.example.com", 0), ("shop.example.com", 2), ("shop.example.com", 2)])
		self.assertEqual(sorted((chat["user"], chat["site"], chat["title"], chat["earlier"]) for chat in found),
						 [("", "blog.example.com", "Hello", False), ("Ann", "shop.example.com", "Add a page", True), ("Ann", "shop.example.com", "Fix the header", False)])
		# Harbor's copy and Claude Code's transcript together
		self.assertTrue(all(chat["size"] > 5000 for chat in found))
		# Whose it is: the asker's own is opened to go on with, another user's only read
		self.assertEqual({(chat["uid"], chat["mine"]) for chat in self.ns["ai_every_chat"]("u_abc123")}, {("u_abc123", True), ("u_gone99", False)})
		earlier = next(chat for chat in found if chat["earlier"])
		self.assertTrue(self.ns["ai_delete_kept"](earlier["uid"], earlier["ref"]))
		self.assertFalse(os.path.exists(old) or old_transcript.exists())
		shown = next(chat for chat in found if chat["title"] == "Fix the header")
		self.assertTrue(self.ns["ai_delete_kept"](shown["uid"], shown["ref"]))
		self.assertFalse(os.path.exists(now) or now_transcript.exists())
		self.assertEqual([chat["title"] for chat in self.ns["ai_every_chat"]()], ["Hello"])
		# One already gone is not there to delete, nor to read; nor is a path that is not a chat's
		self.assertFalse(self.ns["ai_delete_kept"](shown["uid"], shown["ref"]))
		self.assertIsNone(self.ns["ai_kept_read"](shown["uid"], shown["ref"]))
		self.assertIsNone(self.ns["ai_kept_read"]("u_gone99", "../../etc/passwd"))
		blog = self.ns["ai_every_chat"]()[0]
		self.assertEqual(self.ns["ai_kept_read"](blog["uid"], blog["ref"])["events"][0]["text"], "Hello")


if __name__ == "__main__":
	unittest.main()
