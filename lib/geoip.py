"""Which country and continent an IP address is in, from DB-IP's free country database (DB-IP Lite, CC BY 4.0:
"IP Geolocation by DB-IP", https://db-ip.com), kept on the server and read here: nothing is sent anywhere to look an
address up. Standard library only (a small reader of the MaxMind DB format the file is in).

  /var/lib/harbor/geoip/dbip-country-lite.mmdb   the database, fetched again each month (harbor server geoip)

  geoip.py update        fetch this month's database (or last month's, early in a month)
  geoip.py lookup ADDR   its country and continent, as JSON
"""
import datetime
import functools
import gzip
import ipaddress
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import urllib.request

FOLDER = Path("/var/lib/harbor/geoip")
DATABASE = FOLDER / "dbip-country-lite.mmdb"
SOURCE = "https://download.db-ip.com/free/dbip-country-lite-{month}.mmdb.gz"
ATTRIBUTION = "IP Geolocation by DB-IP"
ATTRIBUTION_URL = "https://db-ip.com"
MAX_DOWNLOAD = 200 * 1024 * 1024
METADATA_MARKER = b"\xab\xcd\xefMaxMind.com"

CONTINENTS = {"AF": "Africa", "AN": "Antarctica", "AS": "Asia", "EU": "Europe", "NA": "North America", "OC": "Oceania", "SA": "South America"}
# Every country (ISO 3166-1), its name and its continent: what the admin offers to choose from
COUNTRIES = """AD Andorra EU|AE United Arab Emirates AS|AF Afghanistan AS|AG Antigua and Barbuda NA|AI Anguilla NA|AL Albania EU|AM Armenia AS
|AO Angola AF|AQ Antarctica AN|AR Argentina SA|AS American Samoa OC|AT Austria EU|AU Australia OC|AW Aruba NA|AX Åland Islands EU|AZ Azerbaijan AS
|BA Bosnia and Herzegovina EU|BB Barbados NA|BD Bangladesh AS|BE Belgium EU|BF Burkina Faso AF|BG Bulgaria EU|BH Bahrain AS|BI Burundi AF|BJ Benin AF
|BL Saint Barthélemy NA|BM Bermuda NA|BN Brunei AS|BO Bolivia SA|BQ Caribbean Netherlands NA|BR Brazil SA|BS Bahamas NA|BT Bhutan AS|BV Bouvet Island AN
|BW Botswana AF|BY Belarus EU|BZ Belize NA|CA Canada NA|CC Cocos (Keeling) Islands AS|CD Congo (DRC) AF|CF Central African Republic AF|CG Congo AF
|CH Switzerland EU|CI Côte d'Ivoire AF|CK Cook Islands OC|CL Chile SA|CM Cameroon AF|CN China AS|CO Colombia SA|CR Costa Rica NA|CU Cuba NA
|CV Cabo Verde AF|CW Curaçao NA|CX Christmas Island AS|CY Cyprus EU|CZ Czechia EU|DE Germany EU|DJ Djibouti AF|DK Denmark EU|DM Dominica NA
|DO Dominican Republic NA|DZ Algeria AF|EC Ecuador SA|EE Estonia EU|EG Egypt AF|EH Western Sahara AF|ER Eritrea AF|ES Spain EU|ET Ethiopia AF
|FI Finland EU|FJ Fiji OC|FK Falkland Islands SA|FM Micronesia OC|FO Faroe Islands EU|FR France EU|GA Gabon AF|GB United Kingdom EU|GD Grenada NA
|GE Georgia AS|GF French Guiana SA|GG Guernsey EU|GH Ghana AF|GI Gibraltar EU|GL Greenland NA|GM Gambia AF|GN Guinea AF|GP Guadeloupe NA
|GQ Equatorial Guinea AF|GR Greece EU|GS South Georgia and the South Sandwich Islands AN|GT Guatemala NA|GU Guam OC|GW Guinea-Bissau AF|GY Guyana SA
|HK Hong Kong AS|HM Heard Island and McDonald Islands AN|HN Honduras NA|HR Croatia EU|HT Haiti NA|HU Hungary EU|ID Indonesia AS|IE Ireland EU
|IL Israel AS|IM Isle of Man EU|IN India AS|IO British Indian Ocean Territory AS|IQ Iraq AS|IR Iran AS|IS Iceland EU|IT Italy EU|JE Jersey EU
|JM Jamaica NA|JO Jordan AS|JP Japan AS|KE Kenya AF|KG Kyrgyzstan AS|KH Cambodia AS|KI Kiribati OC|KM Comoros AF|KN Saint Kitts and Nevis NA
|KP North Korea AS|KR South Korea AS|KW Kuwait AS|KY Cayman Islands NA|KZ Kazakhstan AS|LA Laos AS|LB Lebanon AS|LC Saint Lucia NA|LI Liechtenstein EU
|LK Sri Lanka AS|LR Liberia AF|LS Lesotho AF|LT Lithuania EU|LU Luxembourg EU|LV Latvia EU|LY Libya AF|MA Morocco AF|MC Monaco EU|MD Moldova EU
|ME Montenegro EU|MF Saint Martin NA|MG Madagascar AF|MH Marshall Islands OC|MK North Macedonia EU|ML Mali AF|MM Myanmar AS|MN Mongolia AS
|MO Macao AS|MP Northern Mariana Islands OC|MQ Martinique NA|MR Mauritania AF|MS Montserrat NA|MT Malta EU|MU Mauritius AF|MV Maldives AS
|MW Malawi AF|MX Mexico NA|MY Malaysia AS|MZ Mozambique AF|NA Namibia AF|NC New Caledonia OC|NE Niger AF|NF Norfolk Island OC|NG Nigeria AF
|NI Nicaragua NA|NL Netherlands EU|NO Norway EU|NP Nepal AS|NR Nauru OC|NU Niue OC|NZ New Zealand OC|OM Oman AS|PA Panama NA|PE Peru SA
|PF French Polynesia OC|PG Papua New Guinea OC|PH Philippines AS|PK Pakistan AS|PL Poland EU|PM Saint Pierre and Miquelon NA|PN Pitcairn Islands OC
|PR Puerto Rico NA|PS Palestine AS|PT Portugal EU|PW Palau OC|PY Paraguay SA|QA Qatar AS|RE Réunion AF|RO Romania EU|RS Serbia EU|RU Russia EU
|RW Rwanda AF|SA Saudi Arabia AS|SB Solomon Islands OC|SC Seychelles AF|SD Sudan AF|SE Sweden EU|SG Singapore AS|SH Saint Helena AF|SI Slovenia EU
|SJ Svalbard and Jan Mayen EU|SK Slovakia EU|SL Sierra Leone AF|SM San Marino EU|SN Senegal AF|SO Somalia AF|SR Suriname SA|SS South Sudan AF
|ST São Tomé and Príncipe AF|SV El Salvador NA|SX Sint Maarten NA|SY Syria AS|SZ Eswatini AF|TC Turks and Caicos Islands NA|TD Chad AF
|TF French Southern Territories AN|TG Togo AF|TH Thailand AS|TJ Tajikistan AS|TK Tokelau OC|TL Timor-Leste AS|TM Turkmenistan AS|TN Tunisia AF
|TO Tonga OC|TR Turkey AS|TT Trinidad and Tobago NA|TV Tuvalu OC|TW Taiwan AS|TZ Tanzania AF|UA Ukraine EU|UG Uganda AF
|UM U.S. Outlying Islands OC|US United States NA|UY Uruguay SA|UZ Uzbekistan AS|VA Vatican City EU|VC Saint Vincent and the Grenadines NA
|VE Venezuela SA|VG British Virgin Islands NA|VI U.S. Virgin Islands NA|VN Vietnam AS|VU Vanuatu OC|WF Wallis and Futuna OC|WS Samoa OC
|XK Kosovo EU|YE Yemen AS|YT Mayotte AF|ZA South Africa AF|ZM Zambia AF|ZW Zimbabwe AF"""


def countries():
	"""[{code, name, continent}], by name"""
	found = []
	for item in COUNTRIES.replace("\n", "").split("|"):
		code, rest = item.split(" ", 1)
		name, continent = rest.rsplit(" ", 1)
		found.append({"code": code, "name": name, "continent": continent})
	return sorted(found, key=lambda item: item["name"])


COUNTRY_CODES = {item["code"] for item in countries()}


# ---- the MaxMind DB format (https://maxmind.github.io/MaxMind-DB/): a binary search tree of the address's bits,
# whose leaves point into a data section of typed values

class Reader:
	def __init__(self, data):
		self.data = data
		at = data.rfind(METADATA_MARKER, max(0, len(data) - 128 * 1024))
		if at < 0:
			raise ValueError("Not a MaxMind DB file")
		self.metadata_start = at + len(METADATA_MARKER)
		meta, _ = self._decode(self.metadata_start, self.metadata_start)
		self.node_count = int(meta["node_count"])
		self.record_size = int(meta["record_size"])
		self.ip_version = int(meta["ip_version"])
		if self.record_size not in (24, 28, 32):
			raise ValueError(f"Record size {self.record_size} is not one this reader knows")
		self.node_bytes = self.record_size // 4
		self.tree_size = self.node_bytes * self.node_count
		self.data_start = self.tree_size + 16
		self.build_epoch = int(meta.get("build_epoch") or 0)
		self.database_type = str(meta.get("database_type") or "")
		# Where an IPv4 address starts in an IPv6 tree: after 96 bits of zeros
		node = 0
		if self.ip_version == 6:
			for _ in range(96):
				if node >= self.node_count:
					break
				node = self._record(node, 0)
		self.ipv4_start = node

	def _record(self, node, bit):
		data, offset = self.data, node * self.node_bytes
		if self.record_size == 24:
			at = offset + bit * 3
			return int.from_bytes(data[at:at + 3], "big")
		if self.record_size == 28:
			middle = data[offset + 3]
			if bit == 0:
				return ((middle & 0xF0) << 20) | int.from_bytes(data[offset:offset + 3], "big")
			return ((middle & 0x0F) << 24) | int.from_bytes(data[offset + 4:offset + 7], "big")
		at = offset + bit * 4
		return int.from_bytes(data[at:at + 4], "big")

	def lookup(self, address):
		"""The record for an address (a dict), or None"""
		ip = ipaddress.ip_address(address)
		if ip.version == 6 and ip.ipv4_mapped:
			ip = ip.ipv4_mapped
		if ip.version == 6 and self.ip_version == 4:
			return None
		bits = ip.max_prefixlen
		number = int(ip)
		node = self.ipv4_start if ip.version == 4 else 0
		for index in range(bits):
			if node >= self.node_count:
				break
			node = self._record(node, (number >> (bits - 1 - index)) & 1)
		if node == self.node_count:
			return None
		if node < self.node_count:
			raise ValueError("Invalid search tree")
		offset = node - self.node_count - 16
		value, _ = self._decode(self.data_start + offset, self.data_start)
		return value

	def _decode(self, at, base):
		"""(value, the offset after it) of the value at an offset; base: where its pointers count from"""
		data = self.data
		control = data[at]
		at += 1
		kind = control >> 5
		if kind == 1:
			size = (control >> 3) & 0x3
			small = control & 0x7
			if size == 0:
				pointer = (small << 8) | data[at]
			elif size == 1:
				pointer = ((small << 16) | int.from_bytes(data[at:at + 2], "big")) + 2048
			elif size == 2:
				pointer = ((small << 24) | int.from_bytes(data[at:at + 3], "big")) + 526336
			else:
				pointer = int.from_bytes(data[at:at + 4], "big")
			value, _ = self._decode(base + pointer, base)
			return value, at + size + 1
		if kind == 0:
			kind = 7 + data[at]
			at += 1
		size = control & 0x1F
		if size == 29:
			size = 29 + data[at]
			at += 1
		elif size == 30:
			size = 285 + int.from_bytes(data[at:at + 2], "big")
			at += 2
		elif size == 31:
			size = 65821 + int.from_bytes(data[at:at + 3], "big")
			at += 3
		if kind == 2:
			return data[at:at + size].decode("utf-8"), at + size
		if kind == 3:
			return struct.unpack(">d", data[at:at + 8])[0], at + 8
		if kind == 4:
			return bytes(data[at:at + size]), at + size
		if kind in (5, 6, 9, 10):
			return int.from_bytes(data[at:at + size], "big"), at + size
		if kind == 8:
			return int.from_bytes(data[at:at + size].rjust(4, b"\0"), "big", signed=True), at + size
		if kind == 7:
			found = {}
			for _ in range(size):
				key, at = self._decode(at, base)
				found[key], at = self._decode(at, base)
			return found, at
		if kind == 11:
			items = []
			for _ in range(size):
				item, at = self._decode(at, base)
				items.append(item)
			return items, at
		if kind == 14:
			return bool(size), at
		if kind == 15:
			return struct.unpack(">f", data[at:at + 4])[0], at + 4
		raise ValueError(f"Unknown data type {kind}")


# ---- the database on this server: read once, again when the file is new

_LOCK = threading.Lock()
_LOADED = {"mtime": None, "reader": None}


def reader(path=DATABASE):
	"""The database's reader, or None when there is none (yet)"""
	try:
		mtime = os.path.getmtime(path)
	except OSError:
		return None
	with _LOCK:
		if _LOADED["mtime"] != mtime:
			try:
				_LOADED["reader"] = Reader(Path(path).read_bytes())
			except (OSError, ValueError):
				_LOADED["reader"] = None
			_LOADED["mtime"] = mtime
			where.cache_clear()
		return _LOADED["reader"]


@functools.lru_cache(maxsize=4096)
def where(address):
	"""(country code, continent code) of an address, ("", "") when it is not known or there is no database"""
	found = reader()
	if found is None:
		return "", ""
	try:
		record = found.lookup(address)
	except ValueError:
		return "", ""
	if not isinstance(record, dict):
		return "", ""
	country = (record.get("country") or {}).get("iso_code") or ""
	continent = (record.get("continent") or {}).get("code") or ""
	return str(country), str(continent)


def state(path=DATABASE):
	"""What the admin shows of the database: whether there is one, and when it was made"""
	found = reader(path)
	return {"ready": found is not None, "built": found.build_epoch if found else 0,
	        "attribution": ATTRIBUTION, "attribution_url": ATTRIBUTION_URL}


def update(folder=FOLDER, today=None, opener=urllib.request.urlopen):
	"""This month's database fetched (last month's when this month's is not out yet), checked and put in place"""
	today = today or datetime.date.today()
	months = [today.strftime("%Y-%m"), (today.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")]
	failed = []
	for month in months:
		url = SOURCE.format(month=month)
		try:
			request = urllib.request.Request(url, headers={"User-Agent": "Harbor"})
			with opener(request, timeout=120) as response:
				packed = response.read(MAX_DOWNLOAD + 1)
		except OSError as exc:
			failed.append(f"{url}: {exc}")
			continue
		if len(packed) > MAX_DOWNLOAD:
			raise ValueError("The database is larger than expected: not used")
		data = gzip.decompress(packed)
		checked = Reader(data)
		if not checked.node_count:
			raise ValueError("The database is empty: not used")
		folder = Path(folder)
		folder.mkdir(parents=True, exist_ok=True)
		descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=".geoip-")
		with os.fdopen(descriptor, "wb") as stream:
			stream.write(data)
		os.chmod(temporary, 0o644)
		os.replace(temporary, folder / DATABASE.name)
		return month
	raise OSError("Could not fetch DB-IP's country database: " + "; ".join(failed))


def main(argv):
	if argv[:1] == ["update"]:
		print(f"DB-IP country database of {update()} in place")
		return 0
	if len(argv) == 2 and argv[0] == "lookup":
		country, continent = where(argv[1])
		print(json.dumps({"country": country, "continent": continent}))
		return 0
	print(__doc__, file=sys.stderr)
	return 2


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
