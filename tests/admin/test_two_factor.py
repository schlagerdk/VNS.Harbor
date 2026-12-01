"""Two-step sign-in (lib/two_factor.py, 1.0.149): an authenticator app's codes, recovery codes, codes by mail, and
what of it a page and a master's member are given"""
import importlib.util
from pathlib import Path
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("two_factor_under_test", ROOT_DIR / "lib/two_factor.py")
two_factor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(two_factor)

# RFC 6238's own test secret ("12345678901234567890"), in base32
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


class AppCodeTests(unittest.TestCase):
	def test_the_codes_of_rfc_6238(self):
		# Its SHA-1 values, the last six digits of each
		for at, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")):
			self.assertEqual(two_factor.code_at(RFC_SECRET, at // 30), code)

	def test_a_code_a_step_off_is_taken_and_never_twice(self):
		now = 1_800_000_000
		step = now // 30
		totp = {"secret": RFC_SECRET}
		self.assertEqual(two_factor.check_totp(totp, two_factor.code_at(RFC_SECRET, step - 1), now), step - 1)
		self.assertEqual(two_factor.check_totp(totp, " " + two_factor.code_at(RFC_SECRET, step + 1)[:3] + " " + two_factor.code_at(RFC_SECRET, step + 1)[3:], now), step + 1)
		self.assertIsNone(two_factor.check_totp(totp, two_factor.code_at(RFC_SECRET, step - 2), now), "two steps off")
		# The step used is kept: that code, and any before it, works no more
		totp["last_step"] = step
		self.assertIsNone(two_factor.check_totp(totp, two_factor.code_at(RFC_SECRET, step), now))
		self.assertIsNone(two_factor.check_totp(totp, two_factor.code_at(RFC_SECRET, step - 1), now))
		self.assertIsNone(two_factor.check_totp(totp, "12345", now))
		self.assertIsNone(two_factor.check_totp({}, "123456", now))

	def test_a_new_secret_and_its_qr_text(self):
		secret = two_factor.new_secret()
		self.assertTrue(two_factor.valid_secret(secret))
		self.assertEqual(len(secret), 32)
		uri = two_factor.otpauth_uri(secret, "anna@example.com", "Harbor admin.example.com")
		self.assertTrue(uri.startswith("otpauth://totp/Harbor%20admin.example.com:anna@example.com?secret=" + secret))
		self.assertIn("issuer=Harbor%20admin.example.com", uri)
		self.assertFalse(two_factor.valid_secret("not base32!"))


class RecoveryTests(unittest.TestCase):
	def test_ten_codes_each_once_however_typed(self):
		codes, hashes = two_factor.new_recovery_codes()
		self.assertEqual((len(codes), len(set(codes))), (10, 10))
		self.assertTrue(all(len(code) == 11 and code[5] == "-" for code in codes))
		recovery = {"hashes": hashes}
		self.assertTrue(two_factor.use_recovery(recovery, codes[3].upper().replace("-", " ")))
		self.assertFalse(two_factor.use_recovery(recovery, codes[3]), "used already")
		self.assertEqual(len(recovery["hashes"]), 9)
		self.assertFalse(two_factor.use_recovery(recovery, "aaaaa-bbbbb"))
		self.assertFalse(two_factor.use_recovery(recovery, ""))


class PendingTests(unittest.TestCase):
	def test_a_mailed_code_a_few_tries_and_a_while(self):
		pending = two_factor.Pending()
		code = pending.new_code("a", now=1000)
		self.assertFalse(pending.check_code("a", "000000" if code != "000000" else "111111", now=1001))
		self.assertTrue(pending.check_code("a", code, now=1002))
		self.assertFalse(pending.check_code("a", code, now=1003), "once")
		code = pending.new_code("b", now=1000)
		for _ in range(two_factor.EMAIL_TRIES):
			pending.check_code("b", "x", now=1001)
		self.assertFalse(pending.check_code("b", code, now=1002), "too many tries")
		code = pending.new_code("c", now=1000)
		self.assertFalse(pending.check_code("c", code, now=1000 + two_factor.EMAIL_MINUTES * 60 + 1), "ran out")

	def test_kept_over_a_restart(self):
		"""A code mailed just before the admin restarted (an update) was gone: the codes and challenges are kept in a
		file only root reads, as well as in memory (1.0.149)"""
		import os
		import tempfile
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / "pending.json"
			first = two_factor.Pending(path)
			code = first.new_code("a")
			challenge = first.new_challenge("b", ["x", "y"])
			self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
			again = two_factor.Pending(path)
			self.assertEqual(again.take_challenge("b"), (challenge, ["x", "y"]))
			self.assertTrue(again.check_code("a", code))
			self.assertEqual(two_factor.Pending(path).take_challenge("b"), (None, None), "taken is gone from the file too")

	def test_a_challenge_is_taken_once(self):
		pending = two_factor.Pending()
		challenge = pending.new_challenge("x", "u_1")
		self.assertEqual(pending.take_challenge("x"), (challenge, "u_1"))
		self.assertEqual(pending.take_challenge("x"), (None, None))


class SharedTests(unittest.TestCase):
	FACTORS = {"totp": {"secret": RFC_SECRET, "added": 5, "last_step": 9},
	           "email": {"on": True, "added": 6},
	           "passkeys": [{"id": "abc", "public_key": "PUBLIC", "sign_count": 3, "name": "Mac, Safari", "rp_id": "admin.example.com", "added": 7, "used": 8}],
	           "recovery": {"hashes": ["a" * 64, "b" * 64], "added": 4}}

	def test_a_page_is_told_no_secret(self):
		shown = two_factor.summary(self.FACTORS)
		text = str(shown)
		for secret in (RFC_SECRET, "PUBLIC", "a" * 64):
			self.assertNotIn(secret, text)
		self.assertEqual((shown["on"], shown["totp"], shown["email"], shown["recovery_left"]), (True, True, True, 2))
		self.assertEqual(shown["passkeys"], [{"id": "abc", "name": "Mac, Safari", "added": 7, "used": 8}])
		self.assertEqual(two_factor.methods(self.FACTORS), ["passkey", "totp", "email"])
		self.assertEqual(two_factor.methods({"recovery": self.FACTORS["recovery"]}), [], "recovery codes alone are no way")

	def test_a_member_gets_the_app_email_and_codes_but_no_passkey(self):
		sent = two_factor.for_members(self.FACTORS)
		self.assertEqual(set(sent), {"totp", "email", "recovery"})
		self.assertNotIn("last_step", sent["totp"])
		kept = two_factor.from_master(sent, {"totp": {"secret": RFC_SECRET, "last_step": 12}, "recovery": {"used": ["b" * 64]}})
		self.assertEqual(kept["totp"]["last_step"], 12, "the step used on the member stays used")
		self.assertEqual(kept["recovery"]["hashes"], ["a" * 64], "a code used on the member stays used")
		self.assertEqual(two_factor.from_master({"totp": {"secret": "bad!"}, "email": {"on": "yes"}}), {})


try:
	import cbor2
	from cryptography.hazmat.primitives import hashes, serialization
	from cryptography.hazmat.primitives.asymmetric import ec
	import webauthn  # noqa: F401
	HAS_WEBAUTHN = True
except ImportError:
	HAS_WEBAUTHN = False


class SoftPasskey:
	"""A passkey in software (ES256, no attestation), as a device's would answer: made once, then signing in"""

	def __init__(self, rp_id, origin):
		import hashlib
		import json
		self.hashlib, self.json = hashlib, json
		self.rp_id, self.origin = rp_id, origin
		self.key = ec.generate_private_key(ec.SECP256R1())
		self.id = b"soft-passkey-1"
		self.count = 0

	def _client(self, kind, challenge):
		return self.json.dumps({"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}).encode()

	def create(self, options):
		numbers = self.key.public_key().public_numbers()
		cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")})
		data = (self.hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x45]) + (0).to_bytes(4, "big")
		        + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose)
		attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
		b64 = two_factor.b64url
		return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
		        "response": {"clientDataJSON": b64(self._client("webauthn.create", options["challenge"])), "attestationObject": b64(attestation)}}

	def get(self, options, origin=None):
		self.count += 1
		data = self.hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x05]) + self.count.to_bytes(4, "big")
		client = self.json.dumps({"type": "webauthn.get", "challenge": options["challenge"], "origin": origin or self.origin, "crossOrigin": False}).encode()
		signature = self.key.sign(data + self.hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
		b64 = two_factor.b64url
		return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key",
		        "response": {"clientDataJSON": b64(client), "authenticatorData": b64(data), "signature": b64(signature), "userHandle": None}}


@unittest.skipUnless(HAS_WEBAUTHN, "the webauthn package (the admin's requirements.txt) is not installed here")
class PasskeyTests(unittest.TestCase):
	def test_made_then_signed_in_with_and_nothing_else_taken(self):
		import json
		rp_id, origin = "admin.example.com", "https://admin.example.com"
		device = SoftPasskey(rp_id, origin)
		challenge = b"c" * 32
		options = json.loads(two_factor.registration_options(rp_id, "u_aaaaaa", "anna", "Anna", [], challenge))
		passkey = two_factor.verify_registration(device.create(options), challenge, rp_id, origin, "Mac,  Safari", now=10)
		self.assertEqual((passkey["name"], passkey["rp_id"], passkey["added"], passkey["sign_count"]), ("Mac, Safari", rp_id, 10, 0))
		# Made for another challenge: refused
		with self.assertRaises(ValueError):
			two_factor.verify_registration(device.create(options), b"d" * 32, rp_id, origin, "")
		challenge = b"e" * 32
		options = json.loads(two_factor.authentication_options(rp_id, challenge, [passkey]))
		two_factor.verify_authentication(device.get(options), challenge, rp_id, origin, passkey, now=20)
		self.assertEqual((passkey["sign_count"], passkey["used"]), (1, 20))
		# An answer for another address, or the same answer again (its count did not go up), is refused
		with self.assertRaises(ValueError):
			two_factor.verify_authentication(device.get(options, origin="https://evil.example.net"), challenge, rp_id, origin, passkey)
		answer = device.get(options)
		two_factor.verify_authentication(answer, challenge, rp_id, origin, passkey)
		with self.assertRaises(ValueError):
			two_factor.verify_authentication(answer, challenge, rp_id, origin, passkey)


if __name__ == "__main__":
	unittest.main()
