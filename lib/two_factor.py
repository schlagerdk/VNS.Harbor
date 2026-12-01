"""Two-step sign-in for the admin: passkeys (Touch ID, Face ID, Windows Hello, a security key), a code from an
authenticator app (TOTP, RFC 6238), a code by email, and recovery codes for when the others are lost.

A user's methods are kept in their user (two_factor; root's in the config's own two_factor):

  totp      {secret, added, last_step}           the app's secret (base32) and the last step used, never twice
  email     {on: true, added}                    a code mailed to their email at each sign-in
  passkeys  [{id, public_key, sign_count, name, rp_id, added, used}]
  recovery  {hashes, added}                      one-time codes, kept as SHA-256

A passkey signs in alone (it is two steps itself: the device and a fingerprint or face); a password needs one of the
others too. Passkeys need the webauthn package (the admin's requirements.txt), and the QR code segno; the rest is the
standard library.
"""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import struct
import time

ISSUER = "Harbor"
STEP = 30
DIGITS = 6
# A code a step early or late is taken too: a phone's clock a little off
DRIFT = 1
RECOVERY_COUNT = 10
EMAIL_MINUTES = 10
EMAIL_TRIES = 5
CHALLENGE_MINUTES = 5
METHODS = ("passkeys", "totp", "email")


def methods(factors):
	"""The ways a user can give their second step, in the order offered: [] when they have none"""
	factors = factors or {}
	found = []
	if factors.get("passkeys"):
		found.append("passkey")
	if (factors.get("totp") or {}).get("secret"):
		found.append("totp")
	if (factors.get("email") or {}).get("on"):
		found.append("email")
	return found


def summary(factors, now=None):
	"""What a page may know of a user's methods: never a secret, a public key or a hash"""
	factors = factors or {}
	return {
		"on": bool(methods(factors)),
		"passkeys": [{"id": item["id"], "name": item.get("name", ""), "added": item.get("added", 0), "used": item.get("used", 0)}
		             for item in factors.get("passkeys") or []],
		"totp": bool((factors.get("totp") or {}).get("secret")),
		"totp_added": (factors.get("totp") or {}).get("added", 0),
		"email": bool((factors.get("email") or {}).get("on")),
		"recovery_left": len((factors.get("recovery") or {}).get("hashes") or []),
		"recovery_added": (factors.get("recovery") or {}).get("added", 0),
	}


def for_members(factors):
	"""What of an administrator's methods a master sends its members: the app, email and recovery codes. A passkey is
	bound to the address it was made on, so it stays where it was made"""
	factors = factors or {}
	sent = {}
	if (factors.get("totp") or {}).get("secret"):
		sent["totp"] = {"secret": factors["totp"]["secret"], "added": factors["totp"].get("added", 0)}
	if (factors.get("email") or {}).get("on"):
		sent["email"] = {"on": True, "added": factors["email"].get("added", 0)}
	if (factors.get("recovery") or {}).get("hashes"):
		sent["recovery"] = {"hashes": list(factors["recovery"]["hashes"]), "added": factors["recovery"].get("added", 0)}
	return sent


def from_master(given, kept=None):
	"""A member's copy of what the master sent, checked: the app's last step kept from what was used here"""
	given = given if isinstance(given, dict) else {}
	kept = kept or {}
	clean = {}
	totp = given.get("totp")
	if isinstance(totp, dict) and valid_secret(totp.get("secret")):
		clean["totp"] = {"secret": totp["secret"], "added": int(totp.get("added") or 0)}
		if (kept.get("totp") or {}).get("secret") == totp["secret"]:
			clean["totp"]["last_step"] = int(kept["totp"].get("last_step") or 0)
	if isinstance(given.get("email"), dict) and given["email"].get("on") is True:
		clean["email"] = {"on": True, "added": int(given["email"].get("added") or 0)}
	recovery = given.get("recovery")
	if isinstance(recovery, dict) and isinstance(recovery.get("hashes"), list):
		hashes = [item for item in recovery["hashes"] if isinstance(item, str) and len(item) == 64][:RECOVERY_COUNT]
		# One used here stays used, though the master still has it
		used = set((kept.get("recovery") or {}).get("used") or [])
		clean["recovery"] = {"hashes": [item for item in hashes if item not in used], "added": int(recovery.get("added") or 0), "used": sorted(used)}
	return clean


# ---- an authenticator app (TOTP)

def new_secret():
	"""A new secret for an app: 160 bits, base32 as apps want it"""
	return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def valid_secret(secret):
	try:
		return isinstance(secret, str) and 16 <= len(secret) <= 64 and bool(_key(secret))
	except (ValueError, TypeError):
		return False


def _key(secret):
	return base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))


def code_at(secret, step):
	"""The app's code for one step of 30 seconds"""
	digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
	offset = digest[-1] & 0x0F
	number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
	return str(number % 10 ** DIGITS).zfill(DIGITS)


def check_totp(totp, code, now=None):
	"""The step a code is right for (a step early or late taken too), or None; never a step used before"""
	code = "".join(str(code or "").split())
	if not (totp or {}).get("secret") or not code.isdigit() or len(code) != DIGITS:
		return None
	current = int((now or time.time()) // STEP)
	last = int(totp.get("last_step") or 0)
	for step in range(current - DRIFT, current + DRIFT + 1):
		if step > last and hmac.compare_digest(code_at(totp["secret"], step), code):
			return step
	return None


def otpauth_uri(secret, account, issuer=ISSUER):
	"""What the QR code holds: the app adds the account with its name and Harbor's"""
	from urllib.parse import quote
	label = quote(f"{issuer}:{account}", safe="@:")
	return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def qr_svg(text):
	"""The QR code as an SVG, black on white with its quiet zone, to be read in either theme"""
	import segno
	return segno.make(text, error="m").svg_inline(scale=5, dark="#000", light="#fff", border=4, omitsize=False)


# ---- recovery codes

def new_recovery_codes(count=RECOVERY_COUNT):
	"""(codes as shown once, their hashes as kept): ten codes of ten letters and digits, as xxxxx-xxxxx"""
	alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
	codes = []
	for _ in range(count):
		raw = "".join(secrets.choice(alphabet) for _ in range(10))
		codes.append(f"{raw[:5]}-{raw[5:]}")
	return codes, [hash_code(code) for code in codes]


def hash_code(code):
	return hashlib.sha256(normal_code(code).encode()).hexdigest()


def normal_code(code):
	return "".join(char for char in str(code or "").lower() if char.isalnum())


def use_recovery(recovery, code):
	"""Whether the code is one of the user's; it is taken out, so it works once"""
	if not recovery or not normal_code(code):
		return False
	wanted = hash_code(code)
	for item in list(recovery.get("hashes") or []):
		if hmac.compare_digest(item, wanted):
			recovery["hashes"].remove(item)
			recovery.setdefault("used", []).append(item)
			return True
	return False


# ---- codes by mail, and the challenges of passkeys: kept a short while, in memory and in a file only root reads (a
# code mailed just before the admin restarts, as it does at an update, still works after)

class Pending:
	"""Short-lived secrets by key: a mailed code (kept as a hash, a few tries) or a passkey's challenge (once). With a
	path, each change is written there too (0600), and what is there is read as it is made"""

	def __init__(self, path=None):
		import threading
		self.path = Path(path) if path else None
		self.items = {}
		self.lock = threading.Lock()
		self._load()

	def _load(self):
		if not self.path:
			return
		try:
			found = json.loads(self.path.read_text(encoding="utf-8"))
		except (OSError, ValueError):
			return
		for key, item in (found.items() if isinstance(found, dict) else []):
			if isinstance(item, dict) and isinstance(item.get("until"), (int, float)):
				if "challenge" in item:
					item["challenge"] = unb64url(item["challenge"])
				self.items[key] = item
		self._clean(time.time())

	def _save(self):
		if not self.path:
			return
		kept = {key: {**item, **({"challenge": b64url(item["challenge"])} if "challenge" in item else {})} for key, item in self.items.items()}
		temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}")
		try:
			with open(temporary, "w", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
				json.dump(kept, stream)
			os.replace(temporary, self.path)
		except OSError:
			pass

	def _clean(self, now):
		for key in [key for key, item in self.items.items() if item["until"] < now]:
			del self.items[key]

	def new_code(self, key, now=None):
		now = now or time.time()
		code = str(secrets.randbelow(10 ** DIGITS)).zfill(DIGITS)
		with self.lock:
			self._clean(now)
			self.items[key] = {"hash": hash_code(code), "until": now + EMAIL_MINUTES * 60, "tries": 0}
			self._save()
		return code

	def check_code(self, key, code, now=None):
		now = now or time.time()
		with self.lock:
			self._clean(now)
			item = self.items.get(key)
			if not item or "hash" not in item:
				return False
			item["tries"] += 1
			right = hmac.compare_digest(item["hash"], hash_code(code)) and len(normal_code(code)) == DIGITS
			if right or item["tries"] >= EMAIL_TRIES:
				del self.items[key]
			self._save()
			return right

	def new_challenge(self, key, data=None, now=None):
		now = now or time.time()
		challenge = secrets.token_bytes(32)
		with self.lock:
			self._clean(now)
			self.items[key] = {"challenge": challenge, "data": data, "until": now + CHALLENGE_MINUTES * 60}
			self._save()
		return challenge

	def mark(self, key, data, now=None):
		"""Something kept a short while to be looked at, not taken (a sign-in's second step given)"""
		self.new_challenge(key, data, now)

	def peek(self, key, now=None):
		"""What was kept by a key, left there; None when there is none"""
		with self.lock:
			self._clean(now or time.time())
			item = self.items.get(key)
		return item["data"] if item else None

	def take_challenge(self, key, now=None):
		"""(challenge, data) once, or (None, None)"""
		with self.lock:
			self._clean(now or time.time())
			item = self.items.pop(key, None)
			if item:
				self._save()
		return (item["challenge"], item["data"]) if item and "challenge" in item else (None, None)


# ---- passkeys (WebAuthn), through the webauthn package

def b64url(data):
	return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64url(text):
	return base64.urlsafe_b64decode(str(text) + "=" * (-len(str(text)) % 4))


def registration_options(rp_id, user_id, username, display, existing, challenge):
	"""What the browser needs to make a passkey: one kept on the device (it signs in alone), with its fingerprint or face"""
	import webauthn
	from webauthn.helpers.structs import AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement, UserVerificationRequirement
	options = webauthn.generate_registration_options(
		rp_id=rp_id, rp_name=ISSUER, user_id=user_id.encode(), user_name=username, user_display_name=display or username, challenge=challenge,
		authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED),
		exclude_credentials=[PublicKeyCredentialDescriptor(id=unb64url(item["id"])) for item in existing if item.get("rp_id") == rp_id])
	return webauthn.options_to_json(options)


def verify_registration(credential, challenge, rp_id, origin, name, now=None):
	"""The passkey to keep, from what the browser made; raises ValueError when it is not right"""
	import webauthn
	try:
		found = webauthn.verify_registration_response(credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
		                                              expected_origin=origin, require_user_verification=True)
	except Exception as error:  # noqa: BLE001  (the package raises its own for every way it is wrong)
		raise ValueError(f"The passkey could not be checked: {error}") from None
	return {"id": b64url(found.credential_id), "public_key": b64url(found.credential_public_key), "sign_count": found.sign_count,
	        "name": clean_name(name) or "Passkey", "rp_id": rp_id, "added": int(now or time.time()), "used": 0}


def authentication_options(rp_id, challenge, allowed=None):
	"""What the browser needs to sign in with a passkey: any kept for this address, or only the user's (allowed)"""
	import webauthn
	from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement
	options = webauthn.generate_authentication_options(
		rp_id=rp_id, challenge=challenge, user_verification=UserVerificationRequirement.REQUIRED,
		allow_credentials=[PublicKeyCredentialDescriptor(id=unb64url(item["id"])) for item in allowed or [] if item.get("rp_id") == rp_id] or None)
	return webauthn.options_to_json(options)


def verify_authentication(credential, challenge, rp_id, origin, passkey, now=None):
	"""Whether the browser's answer is this passkey's: its count and when it was used are updated; ValueError if not"""
	import webauthn
	try:
		found = webauthn.verify_authentication_response(credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
		                                                expected_origin=origin, credential_public_key=unb64url(passkey["public_key"]),
		                                                credential_current_sign_count=int(passkey.get("sign_count") or 0),
		                                                require_user_verification=True)
	except Exception as error:  # noqa: BLE001
		raise ValueError(f"The passkey was not taken: {error}") from None
	passkey["sign_count"] = found.new_sign_count
	passkey["used"] = int(now or time.time())


def credential_id(credential):
	"""The id of the passkey the browser answered with"""
	if not isinstance(credential, dict) or not isinstance(credential.get("id"), str) or len(credential["id"]) > 1400:
		raise ValueError("No passkey was given.")
	return credential["id"]


def clean_name(value):
	return " ".join(str(value or "").split())[:60]
