import ast
from pathlib import Path
import unittest

from flask import Flask, jsonify, request


ROOT_DIR = Path(__file__).resolve().parents[2]


class PastCloudflareTests(unittest.TestCase):
	"""Cloudflare puts its own page in place of a 502's body: mailcow's refusal of an alias domain read as the admin
	site starting"""

	def setUp(self):
		self.app = Flask(__name__)
		ns = dict(app=self.app, request=request)
		nodes = [node for node in ast.parse((ROOT_DIR / "admin/app.py").read_text()).body
		         if isinstance(node, ast.FunctionDef) and node.name == "past_cloudflare"]
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "past cloudflare", "exec"), ns)

		@self.app.route("/api/refused")
		def refused():
			return jsonify(error="That name is a domain in mailcow already."), 502

		@self.app.route("/page")
		def page():
			return "down", 502

		self.client = self.app.test_client()

	def test_a_refusal_behind_cloudflare_keeps_its_error(self):
		response = self.client.get("/api/refused", headers={"CF-Ray": "a1b2c3-CPH"})
		self.assertEqual(response.status_code, 424)
		self.assertEqual(response.json["error"], "That name is a domain in mailcow already.")

	def test_unchanged_without_cloudflare_or_outside_the_api(self):
		self.assertEqual(self.client.get("/api/refused").status_code, 502)
		self.assertEqual(self.client.get("/page", headers={"CF-Ray": "a1b2c3-CPH"}).status_code, 502)


if __name__ == "__main__":
	unittest.main()
