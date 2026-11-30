"""Harbor signs its answers to the VNS.Harbor package (X-Harbor-Signature), so the package takes only what Harbor itself
answered to that request: not a page an admin site kept to some addresses redirects others to, nor an earlier answer"""
import ast
import hashlib
import hmac
from pathlib import Path
import re
import unittest

import flask

APP = Path(__file__).resolve().parents[2] / "admin/app.py"
TOKEN = "a" * 64
NONCE = "0123456789abcdef0123456789abcdef"


def lifted():
	tree = ast.parse(APP.read_text())
	def wanted_node(node):
		if isinstance(node, ast.FunctionDef):
			return node.name in ("harbor_signature", "headers")
		return isinstance(node, ast.Assign) and any(getattr(target, "id", "") == "HARBOR_NONCE" for target in node.targets)
	wanted = [node for node in tree.body if wanted_node(node)]
	for node in wanted:
		if isinstance(node, ast.FunctionDef):
			node.decorator_list = []
	app = flask.Flask(__name__)
	ns = {"re": re, "hmac": hmac, "hashlib": hashlib, "request": flask.request, "g": flask.g}
	exec(compile(ast.Module(body=wanted, type_ignores=[]), str(APP), "exec"), ns)
	return app, ns


class HarborSignatureTest(unittest.TestCase):
	def setUp(self):
		self.app, self.ns = lifted()

	def answer(self, token, nonce, body=b'{"site": "example.com"}'):
		headers = {"X-Harbor-Nonce": nonce} if nonce is not None else {}
		with self.app.test_request_context("/api/harbor/v1/site", headers=headers):
			if token:
				flask.g.harbor_token = token
			return self.ns["headers"](flask.Response(body, mimetype="application/json"))

	def test_an_answer_to_a_site_is_signed_for_its_nonce_with_its_token(self):
		body = b'{"site": "example.com"}'
		response = self.answer(TOKEN, NONCE, body)
		expected = hmac.new(TOKEN.encode(), NONCE.encode() + b"\n" + body, hashlib.sha256).hexdigest()
		self.assertEqual(expected, response.headers["X-Harbor-Signature"])

	def test_the_signature_holds_for_that_nonce_and_body_only(self):
		signature = self.answer(TOKEN, NONCE).headers["X-Harbor-Signature"]
		self.assertNotEqual(signature, self.answer(TOKEN, "f" * 32).headers["X-Harbor-Signature"])
		self.assertNotEqual(signature, self.answer(TOKEN, NONCE, b'{"site": "other"}').headers["X-Harbor-Signature"])
		self.assertNotEqual(signature, self.answer("b" * 64, NONCE).headers["X-Harbor-Signature"])

	def test_nothing_is_signed_without_a_site_token_or_a_valid_nonce(self):
		self.assertNotIn("X-Harbor-Signature", self.answer(None, NONCE).headers)
		self.assertNotIn("X-Harbor-Signature", self.answer(TOKEN, None).headers)
		self.assertNotIn("X-Harbor-Signature", self.answer(TOKEN, "not hex").headers)
		self.assertNotIn("X-Harbor-Signature", self.answer(TOKEN, "ab").headers)

	def test_the_package_checks_the_same_signature(self):
		# The C# side (HarborApiController.Signed) signs the nonce, a newline and the body with the token, as here
		source = (APP.parents[1] / "nuget/HarborApiController.cs").read_text()
		self.assertIn('Encoding.ASCII.GetBytes(nonce + "\\n")', source)
		self.assertIn("HMACSHA256.HashData(Encoding.UTF8.GetBytes(token), signedBytes)", source)
		self.assertIn('"X-Harbor-Nonce"', source)
		self.assertIn('"X-Harbor-Signature"', source)
		self.assertIn("AllowAutoRedirect = false", (APP.parents[1] / "nuget/HarborComposer.cs").read_text())


if __name__ == "__main__":
	unittest.main()
