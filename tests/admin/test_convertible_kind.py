"""An HTML site whose folder holds a Python app not converted yet is HTML still: dl.502.dk showed PYTHON with Convert to
Python… beside it (1.0.162)"""
import ast
import glob
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))
APP = ROOT_DIR / "admin/app.py"


def read_text(path):
	try:
		return Path(path).read_text()
	except OSError:
		return ""


class ConvertibleKindTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		base = Path(folder.name)
		self.www, self.apache, self.services = base / "www", base / "apache", base / "services"
		for path in (self.www / "dl.example.com/app", self.apache, self.services):
			path.mkdir(parents=True)
		(self.www / "dl.example.com/app/app.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
		(self.apache / "dl.example.com.conf").write_text("<VirtualHost *:80>\n  ServerName dl.example.com\n</VirtualHost>\n")
		nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in ("site_kind", "site_convertible")]
		self.ns = {"os": os, "glob": glob, "WEB_ROOT": str(self.www), "APACHE_SITES": str(self.apache), "SERVICE_DIR": str(self.services),
				   "service_name": lambda name: name, "read_text": read_text, "published_project_info": lambda root, text: None}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "kind", "exec"), self.ns)

	def test_html_until_it_is_converted(self):
		self.assertEqual(self.ns["site_convertible"]("dl.example.com"), "python")
		self.assertEqual(self.ns["site_kind"]("dl.example.com"), "html")
		# Converted: its service runs the app
		(self.services / "dl.example.com.service").write_text("ExecStart=/var/www/dl.example.com/venv/bin/gunicorn --bind 127.0.0.1:4000 app:app\n")
		self.assertEqual(self.ns["site_convertible"]("dl.example.com"), "")
		self.assertEqual(self.ns["site_kind"]("dl.example.com"), "python")


if __name__ == "__main__":
	unittest.main()
