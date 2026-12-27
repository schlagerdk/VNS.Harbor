"""Files shows pictures and PDFs (1.0.79): sent as they are with ?inline=1, framed by the admin only, nothing of them run;
SVG and HTML, which could run in the admin, are only downloaded"""
import ast
import base64
import io
import json
import os
from pathlib import Path
import unittest

from flask import Flask, Response, abort, send_file

APP = Path(__file__).resolve().parents[2] / "admin/app.py"


class FilePreviewTests(unittest.TestCase):
	def setUp(self):
		self.app = Flask(__name__)
		self.app.testing = True
		# g: headers() signs an answer to the VNS.Harbor package only when a site's token is on it (none here)
		ns = {"app": self.app, "os": os, "send_file": send_file, "abort": abort, "request": __import__("flask").request, "g": __import__("flask").g,
			  "Response": Response, "base64": base64, "json": json}
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("file_response", "headers", "via_response")
				 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "PREVIEW_TYPES"]
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "app.py", "exec"), ns)

		@self.app.route("/file/<name>")
		def file(name):
			return ns["file_response"](io.BytesIO(b"content"), name)

		@self.app.route("/via/<name>")
		def via(name):
			# As harbor master call gives a member's answer: its status, type, disposition and bytes, no other header
			there = self.app.test_client().get(f"/file/{name}", query_string=__import__("flask").request.query_string.decode())
			return ns["via_response"]({"status": there.status_code, "type": there.headers["Content-Type"],
									   "disposition": there.headers.get("Content-Disposition", ""), "data": base64.b64encode(there.data).decode()})

		@self.app.route("/via-page")
		def via_page():
			return ns["via_response"]({"status": 200, "type": "text/html", "disposition": "inline", "data": base64.b64encode(b"<p>").decode()})

		self.client = self.app.test_client()

	def test_a_picture_or_pdf_is_shown_and_nothing_of_it_runs(self):
		for name, kind in (("Billede.jpg", "image/jpeg"), ("Faktura.PDF", "application/pdf"), ("logo.png", "image/png")):
			response = self.client.get(f"/file/{name}?inline=1")
			self.assertEqual(response.status_code, 200, name)
			self.assertEqual(response.mimetype, kind)
			self.assertTrue(response.headers["Content-Disposition"].startswith("inline"))
			self.assertEqual(response.headers["X-Frame-Options"], "SAMEORIGIN")
			self.assertIn("default-src 'none'", response.headers["Content-Security-Policy"])
			self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
			self.assertNotIn("X-Harbor-Preview", response.headers)

	def test_what_could_run_is_only_downloaded(self):
		for name in ("drawing.svg", "page.html", "script.js"):
			self.assertEqual(self.client.get(f"/file/{name}?inline=1").status_code, 400, name)
			download = self.client.get(f"/file/{name}")
			self.assertTrue(download.headers["Content-Disposition"].startswith("attachment"))
			self.assertEqual(download.headers["X-Frame-Options"], "DENY")
			self.assertIn("frame-ancestors 'none'", download.headers["Content-Security-Policy"])

	def test_a_members_pdf_is_shown_on_the_masters_page_too(self):
		"""1.6.58: the mark for the preview was lost on the way through the master, so the browser refused the frame"""
		for name in ("Faktura.pdf", "Billede.jpg"):
			response = self.client.get(f"/via/{name}?inline=1")
			self.assertEqual(response.data, b"content")
			self.assertEqual(response.headers["X-Frame-Options"], "SAMEORIGIN", name)
			self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
			self.assertNotIn("X-Harbor-Preview", response.headers)

	def test_nothing_else_of_a_member_is_framed(self):
		for url in ("/via/Faktura.pdf", "/via/page.html", "/via/page.html?inline=1", "/via-page"):
			response = self.client.get(url)
			self.assertEqual(response.headers["X-Frame-Options"], "DENY", url)
			self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])


if __name__ == "__main__":
	unittest.main()
