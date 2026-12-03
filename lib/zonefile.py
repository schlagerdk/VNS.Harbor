"""A domain's records as a BIND zone file (RFC 1035), the form Cloudflare, Simply.com and most DNS hosts export and
import: written out for Export on the DNS page, and read back for Import in the shape lib/cloudflare.py's record_body
checks (name, type, TTL, content and priority, or the parts of SRV and CAA).

Standard library only. A proxied record is marked as Cloudflare's own export marks it (; cf_tags=cf-proxied:true), so
a file from Cloudflare keeps its proxy, and one from Harbor goes back into Cloudflare as it was.
"""
import re

# Read but not made: the host keeps its SOA itself, and DNSSEC's own records come from signing the zone
KEPT_BY_HOST = ("SOA", "DNSKEY", "DS", "RRSIG", "NSEC", "NSEC3", "NSEC3PARAM", "CDS", "CDNSKEY")
CLASSES = ("IN", "CH", "HS", "CS")
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
# Auto (Cloudflare's TTL 1) written as Cloudflare answers it, so another host has a real TTL
AUTO_TTL = 300
PROXIED = re.compile(r"cf-proxied:\s*true", re.I)


# ---- Export

def _strings(content):
	"""A TXT record's text as its quoted strings (each at most 255 characters), escapes kept"""
	content = str(content or "").strip()
	if content.startswith('"'):
		parts = re.findall(r'"((?:[^"\\]|\\.)*)"', content)
	else:
		parts = [content.replace("\\", "\\\\").replace('"', '\\"')]
	out = []
	for part in parts:
		# Split where a string is longer than DNS allows, never inside an escape
		while len(part) > 255:
			cut = 255
			while cut > 1 and part[cut - 1] == "\\" and (len(part[:cut]) - len(part[:cut].rstrip("\\"))) % 2:
				cut -= 1
			out.append(part[:cut])
			part = part[cut:]
		out.append(part)
	return " ".join(f'"{part}"' for part in out) or '""'


def _host(value):
	value = str(value or "").strip()
	return value if value.endswith(".") or not value else value + "."


def rdata(record):
	"""A record's data as a zone file writes it, or None when it has none to write"""
	kind = str(record.get("type") or "").upper()
	data = record.get("data") if isinstance(record.get("data"), dict) else None
	content = str(record.get("content") or "").strip()
	if kind == "SRV":
		if not data:
			return content or None
		return f"{int(data.get('priority') or 0)} {int(data.get('weight') or 0)} {int(data.get('port') or 0)} {_host(data.get('target'))}"
	if kind == "CAA":
		if not data:
			return content or None
		value = str(data.get("value") or "").replace("\\", "\\\\").replace('"', '\\"')
		return f"{int(data.get('flags') or 0)} {data.get('tag', 'issue')} \"{value}\""
	if not content:
		return None
	if kind == "TXT":
		return _strings(content)
	if kind == "MX":
		return f"{int(record.get('priority') or 0)} {_host(content)}"
	if kind in ("CNAME", "NS", "PTR"):
		return _host(content)
	return content


def export(records, zone, stamp=""):
	"""The records of a zone as a zone file: names whole (with the final dot), by type and name, TTL Auto as 300"""
	zone = zone.rstrip(".").lower()
	lines = [f";; {zone}" + (f", exported by Harbor {stamp}" if stamp else ", exported by Harbor"), f"$ORIGIN {zone}.", f"$TTL {AUTO_TTL}", ""]
	width = max([len(str(item.get("name") or "")) + 1 for item in records] + [len(zone) + 1])
	for record in sorted(records, key=lambda item: (str(item.get("type") or ""), str(item.get("name") or ""))):
		kind = str(record.get("type") or "").upper()
		written = rdata(record)
		if not kind or written is None or kind in KEPT_BY_HOST:
			continue
		ttl = int(record.get("ttl") or 1)
		line = f"{_host(record.get('name') or zone):<{width}}\t{AUTO_TTL if ttl == 1 else ttl}\tIN\t{kind}\t{written}"
		if record.get("proxied"):
			line += " ; cf_tags=cf-proxied:true"
		lines.append(line)
	return "\n".join(lines) + "\n"


# ---- Import

class _Lines:
	"""A zone file read as its entries: each the tokens of one record (parentheses join lines), the comment after it,
	whether it began with white space (the owner left out: the one before), and the line it starts on"""

	def __init__(self, text):
		self.text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")

	def __iter__(self):
		tokens, comment, indented, start, depth = [], "", False, 0, 0
		for number, line in enumerate(self.text.split("\n"), 1):
			if depth == 0:
				tokens, comment, indented, start = [], "", bool(line[:1].isspace()), number
			index = 0
			while index < len(line):
				char = line[index]
				if char.isspace():
					index += 1
				elif char == ";":
					comment += line[index + 1:]
					break
				elif char == "(":
					depth += 1
					index += 1
				elif char == ")":
					depth = max(0, depth - 1)
					index += 1
				elif char == '"':
					end = index + 1
					while end < len(line) and line[end] != '"':
						end += 2 if line[end] == "\\" else 1
					tokens.append(line[index:end + 1] if end < len(line) else line[index:] + '"')
					index = end + 1
				else:
					end = index
					while end < len(line) and not line[end].isspace() and line[end] not in ';()"':
						end += 2 if line[end] == "\\" else 1
					tokens.append(line[index:end])
					index = end
			if depth == 0 and tokens:
				yield start, tokens, comment, indented


def ttl_seconds(value):
	"""A TTL as a number of seconds (3600, or 1h30m as BIND writes it), or None"""
	value = str(value or "").lower()
	if value.isdigit():
		return int(value)
	parts = re.fullmatch(r"(?:\d+[smhdw])+", value)
	if not parts:
		return None
	return sum(int(number) * UNITS[unit] for number, unit in re.findall(r"(\d+)([smhdw])", value))


def nearest_ttl(seconds, ttls):
	"""A TTL as one the host takes: Auto (1) kept, else the first one as long or longer, the longest at most"""
	if seconds == 1 and 1 in ttls:
		return 1
	steps = sorted(ttl for ttl in ttls if ttl != 1)
	return next((ttl for ttl in steps if ttl >= seconds), steps[-1])


def _absolute(name, origin):
	name = name.strip()
	if name == "@":
		return origin
	if name.endswith("."):
		return name[:-1].lower()
	return f"{name}.{origin}".lower() if origin else name.lower()


def _unquoted(token):
	return token[1:-1] if len(token) > 1 and token.startswith('"') and token.endswith('"') else token


def parse(text, zone, ttls, types):
	"""The records of a zone file, for record_body: ([{line, text, type, name, ttl, proxied, content, priority} or SRV's
	and CAA's parts], [{line, text, why}] left out). types: the ones that may be made; the zone's SOA and its own name
	servers are the host's, and are left out without being counted as wrong"""
	zone = zone.rstrip(".").lower()
	origin, default_ttl, owner = zone, None, zone
	found, left = [], []
	for line, tokens, comment, indented in _Lines(text):
		shown = " ".join(tokens)[:200]
		first = tokens[0].upper()
		if first == "$ORIGIN" and len(tokens) > 1:
			origin = _absolute(tokens[1], origin)
			continue
		if first == "$TTL" and len(tokens) > 1:
			default_ttl = ttl_seconds(tokens[1])
			continue
		if first.startswith("$"):
			left.append({"line": line, "text": shown, "why": f"{tokens[0]} is not read"})
			continue
		rest = list(tokens)
		if not indented:
			owner = _absolute(rest.pop(0), origin)
		ttl = None
		while rest:
			if rest[0].upper() in CLASSES:
				rest.pop(0)
			elif ttl is None and ttl_seconds(rest[0]) is not None:
				ttl = ttl_seconds(rest.pop(0))
			else:
				break
		if not rest:
			left.append({"line": line, "text": shown, "why": "It has no type"})
			continue
		kind, data = rest[0].upper(), rest[1:]
		name = owner
		if kind == "SOA" or (kind == "NS" and name == zone):
			continue
		if kind in KEPT_BY_HOST:
			continue
		if name != zone and not name.endswith("." + zone):
			left.append({"line": line, "text": shown, "why": f"{name} is not in {zone}"})
			continue
		if kind not in types:
			left.append({"line": line, "text": shown, "why": f"{kind} records are not made here"})
			continue
		if not data:
			left.append({"line": line, "text": shown, "why": "It has no data"})
			continue
		seconds = ttl if ttl is not None else default_ttl if default_ttl is not None else 3600
		entry = {"line": line, "text": shown, "type": kind, "name": name, "ttl": nearest_ttl(seconds, ttls), "proxied": bool(PROXIED.search(comment))}
		try:
			if kind == "MX":
				entry.update(priority=int(data[0]), content=_absolute(data[1], origin))
			elif kind == "SRV":
				entry.update(priority=int(data[0]), weight=int(data[1]), port=int(data[2]), target=_absolute(data[3], origin))
			elif kind == "CAA":
				entry.update(flags=int(data[0]), tag=data[1].lower(), value=_unquoted(" ".join(data[2:])))
			elif kind == "TXT":
				parts = [token if token.startswith('"') else f'"{token}"' for token in data]
				entry["content"] = " ".join(parts)
			elif kind in ("CNAME", "NS", "PTR"):
				entry["content"] = _absolute(data[0], origin)
			else:
				entry["content"] = " ".join(data)
		except (IndexError, ValueError):
			left.append({"line": line, "text": shown, "why": f"Its {kind} data is not complete"})
			continue
		found.append(entry)
	return found, left


def _norm(value):
	return re.sub(r'"\s*"', "", str(value or "")).strip().strip('"').rstrip(".").lower()


def same(body, record):
	"""Whether a record is there already: the same type, name and data, as DNS answers it (TTL and proxy aside)"""
	if str(body.get("type")) != str(record.get("type")) or str(body.get("name") or "").rstrip(".").lower() != str(record.get("name") or "").rstrip(".").lower():
		return False
	if isinstance(body.get("data"), dict):
		have = record.get("data") if isinstance(record.get("data"), dict) else {}
		return all(_norm(have.get(key, "")) == _norm(value) for key, value in body["data"].items())
	if _norm(body.get("content")) != _norm(record.get("content")):
		return False
	return body.get("type") != "MX" or int(body.get("priority") or 0) == int(record.get("priority") or 0)
