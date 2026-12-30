"""A SQLite file opened in the admin (Files, and Open... beside a site's database): its tables, their rows read, changed,
added and deleted, their columns and indexes designed, and SQL run in it. One operation a run: JSON on stdin, the answer
as JSON on stdout, {"error": ...} when it could not be done.

It runs on its own, here or sent over SSH to another server (harbor/core/names.standalone), where the file is given by
SQLITE_FILE (a whole path), or by "path" in the operation: in the site's folder (SITE), or from / with SERVER_ROOT=1.

It works in the file as the site does: as the file's owner, so SQLite's -wal and -shm beside it stay the site's, waiting
for the site's own writes, and with foreign keys kept. No SQL reaches another file (ATTACH, VACUUM INTO). SQLite's ALTER
TABLE cannot change a column's type, NULL, default or key: the table is then made anew as SQLite's documentation has it,
in one transaction, from its own CREATE TABLE, so what the designer does not show (CHECK, REFERENCES, COLLATE ...) stays.
"""
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
import time

HEADER = b"SQLite format 3\0"
# How long one operation may take, and how much of a value and of a result is sent to the page
SECONDS = 60
SHORT = 300
MAX_ROWS = 2000
MAX_CELL = 20000
MAX_ANSWER = 16 * 1024 * 1024
OFFERED = ["INTEGER", "TEXT", "REAL", "NUMERIC", "BLOB"]
FUNCTIONS = ["CURRENT_TIMESTAMP", "CURRENT_DATE", "CURRENT_TIME", "NULL", "(datetime('now', 'localtime'))", "(unixepoch())", "(lower(hex(randomblob(16))))"]
KEYWORD_DEFAULTS = {"CURRENT_TIMESTAMP", "CURRENT_DATE", "CURRENT_TIME", "NULL", "TRUE", "FALSE"}
TYPE = re.compile(r"[^\W\d]\w*(?: \w+)*(?: ?\( ?[+-]?\d+ ?(?:, ?[+-]?\d+ ?)?\))?|")
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|0[xX][0-9a-fA-F]+")
TOKEN = re.compile(r"""\s+|--[^\n]*(?:\n|$)|/\*.*?(?:\*/|$)|'(?:[^']|'')*'|"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\]"""
                   r"""|[^\W\d][\w$]*|[0-9.][\w.]*|.""", re.S)
# What changes this program's own limits, or the file beneath SQLite
DENIED_PRAGMAS = {"query_only", "temp_store_directory", "data_store_directory", "writable_schema", "trusted_schema"}
READS = {"open", "table", "rows", "row"}


def identifier(name):
	return '"' + str(name).replace('"', '""') + '"'


def literal(text):
	return "'" + str(text).replace("'", "''") + "'"


def checked_name(value, what="name"):
	value = str(value or "").strip()
	if not value or len(value) > 128 or re.search(r"[\x00-\x1f]", value):
		raise ValueError(f"Give the {what} a name of 1 to 128 characters.")
	if what != "column" and value.lower().startswith("sqlite_"):
		raise ValueError("A name starting with sqlite_ is SQLite's own.")
	return value


# ---- the file
def is_sqlite(path):
	"""Whether a file is a SQLite database: by what it starts with. An empty one is a database with nothing in it yet"""
	with open(path, "rb") as stream:
		start = stream.read(16)
	return not start or start == HEADER


def as_owner(path):
	"""Go on as the file's owner, when run as root and the owner can write beside the file (SQLite's journal is there); as a
	folder's, when the owner can write in it"""
	if not hasattr(os, "geteuid") or os.geteuid() != 0:
		return
	info = os.stat(path)
	if info.st_uid == 0:
		return
	groups = os.getgroups()
	os.setgroups([info.st_gid])
	os.setegid(info.st_gid)
	os.seteuid(info.st_uid)
	if os.access(path, os.R_OK | os.W_OK, effective_ids=True) and os.access(path if os.path.isdir(path) else os.path.dirname(path), os.W_OK | os.X_OK, effective_ids=True):
		return
	os.seteuid(0)
	os.setegid(0)
	os.setgroups(groups)


def data_folder(root):
	"""Where a new database goes in the folder a site runs from: where a publish leaves it alone, and never one that is served
	to everyone, as all of a static site's is"""
	if (root / "umbraco").is_dir():
		return "umbraco/Data"
	if (root / "appsettings.json").is_file() or any(root.glob("*.runtimeconfig.json")):
		return "app_data" if (root / "app_data").is_dir() and not (root / "App_Data").is_dir() else "App_Data"
	if any(root.glob("*.py")):
		return "data"
	if any(root.glob("app/*.py")):
		return "app/data"
	raise ValueError("There is no place for a database here: only a .NET or Python site has code to use one.")


def create(root, data):
	"""A new, empty SQLite database of a site's own, as the owner of the site's folder, so the site can write to it"""
	name = str(data.get("name") or "").strip()
	if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", name):
		raise ValueError("Write a name of letters, digits, dots, hyphens and underscores.")
	if not name.lower().endswith((".db", ".db3", ".sqlite", ".sqlite3")):
		name += ".db"
	if name.lower() == "umbraco.sqlite.db":
		raise ValueError("That is the name of Umbraco's own database. Choose another.")
	root = Path(root).resolve()
	relative = data_folder(root)
	folder = root / relative
	if not folder.resolve().is_relative_to(root):
		raise ValueError("Path outside the site's folder")
	# The nearest folder there is: the data folder itself, or what it is made in
	as_owner(str(next(path for path in (folder, *folder.parents) if path.is_dir())))
	os.umask(0o027)
	folder.mkdir(parents=True, exist_ok=True)
	if any(item.name.lower() == name.lower() for item in folder.iterdir()):
		raise ValueError(f"{name} is there already.")
	path = folder / name
	os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640))
	connection = sqlite3.connect(path, isolation_level=None)
	try:
		# Readers and a writer at once, as Umbraco's own has it. It also writes the file's first page: a database from the start
		connection.execute("PRAGMA journal_mode = WAL")
	finally:
		connection.close()
	return {"path": f"{relative}/{name}", "changed": True}


def remove(path, data):
	"""A site's own database deleted for good, with what SQLite keeps beside it. Never Umbraco's, nor a file that is no database"""
	if data.get("read_only"):
		raise ValueError("The site is locked: nothing is deleted in it until it is unlocked.")
	if not os.path.isfile(path):
		raise ValueError("The file is not there.")
	if os.path.basename(path).lower() == "umbraco.sqlite.db":
		raise ValueError("Umbraco's own database is not deleted here.")
	if not is_sqlite(path):
		raise ValueError("The file is not a SQLite database.")
	for end in ("", "-wal", "-shm", "-journal"):
		try:
			os.unlink(path + end)
		except FileNotFoundError:
			pass
	return {"changed": True}


def allowed(action, first, second, _database, _source):
	"""SQLite asks for each part of a statement. ATTACH with no name is VACUUM's own, a file of its own for the while"""
	if action == sqlite3.SQLITE_ATTACH and first != "":
		return sqlite3.SQLITE_DENY
	if action == sqlite3.SQLITE_PRAGMA and str(first).lower() in DENIED_PRAGMAS:
		return sqlite3.SQLITE_DENY
	return sqlite3.SQLITE_OK


def connect(path, read_only=False):
	connection = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=rw", uri=True, timeout=10, isolation_level=None)
	connection.text_factory = lambda raw: raw.decode("utf-8", errors="replace")
	connection.execute("PRAGMA foreign_keys = ON")
	connection.execute("PRAGMA trusted_schema = OFF")
	if read_only:
		connection.execute("PRAGMA query_only = ON")
	connection.set_authorizer(allowed)
	until = time.monotonic() + SECONDS
	connection.set_progress_handler(lambda: time.monotonic() > until, 20000)
	return connection


# ---- values: null, a text as it is, a number as {"n": "12"} (JavaScript's are not exact above 2^53), a blob as {"b": its
# size, "x": its first bytes}. short: a long text is {"s": its start, "l": its length}
def shown(value, short=0):
	if value is None:
		return None
	if isinstance(value, (int, float)):
		return {"n": repr(value)}
	if isinstance(value, (bytes, memoryview)):
		value = bytes(value)
		return {"b": len(value), "x": value[:32].hex()}
	if short and len(value) > short:
		return {"s": value[:short], "l": len(value)}
	return value


def given(value):
	if value is None or isinstance(value, str):
		return value
	if isinstance(value, dict) and isinstance(value.get("n"), str):
		text = value["n"]
		return int(text) if re.fullmatch(r"-?\d+", text) else float(text)
	raise ValueError("A value is text, a number or NULL.")


# ---- what is in it
def kind_of(connection, table):
	row = connection.execute("SELECT type, sql FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (str(table or ""),)).fetchone()
	if row is None:
		raise ValueError(f"There is no table {table}.")
	return row


def table_info(connection, table):
	return connection.execute(f"PRAGMA table_xinfo({identifier(table)})").fetchall()


def row_key(connection, table):
	"""What finds one row: ("rowid", its name), ("pk", its columns), or None for a view"""
	if kind_of(connection, table)[0] == "view":
		return None
	columns = table_info(connection, table)
	names = {row[1].lower() for row in columns}
	name = next((name for name in ("rowid", "_rowid_", "oid") if name not in names), None)
	if name:
		try:
			connection.execute(f"SELECT {name} FROM {identifier(table)} LIMIT 0")
			return "rowid", name
		except sqlite3.OperationalError:
			pass
	key = [row[1] for row in sorted((row for row in columns if row[5]), key=lambda row: row[5])]
	return ("pk", key) if key else None


def where_key(connection, table, key):
	found = row_key(connection, table)
	if found is None:
		raise ValueError(f"The rows of {table} cannot be told apart, so they are only read here.")
	if not isinstance(key, list) or len(key) != (1 if found[0] == "rowid" else len(found[1])):
		raise ValueError("Unknown row")
	names = [found[1]] if found[0] == "rowid" else [identifier(name) for name in found[1]]
	return " AND ".join(f"{name} IS ?" for name in names), [given(value) for value in key]


def opened(connection, path):
	"""Its tables and views with their rows counted (as long as that is quick), by name"""
	tables = []
	until = time.monotonic() + 4
	for name, kind, sql in connection.execute("SELECT name, type, sql FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' "
	                                          "ORDER BY type, name COLLATE NOCASE").fetchall():
		rows = None
		if kind == "table" and time.monotonic() < until:
			try:
				rows = connection.execute(f"SELECT count(*) FROM {identifier(name)}").fetchone()[0]
			except sqlite3.Error:
				# A virtual table whose module is not here
				rows = None
		tables.append({"name": name, "type": kind, "rows": rows, "virtual": bool(re.match(r"\s*CREATE\s+VIRTUAL\b", sql or "", re.I))})
	size = sum(os.path.getsize(path + end) for end in ("", "-wal") if os.path.exists(path + end))
	return {"tables": tables, "size": size, "version": sqlite3.sqlite_version, "types": OFFERED, "functions": FUNCTIONS}


def read_table(connection, table):
	"""A table as the designer has it, with its indexes, triggers, foreign keys and the SQL that made it"""
	kind, sql = kind_of(connection, table)
	columns = []
	autoincrement = kind == "table" and any(token.upper() == "AUTOINCREMENT" for token in TOKEN.findall(sql or ""))
	for cid, name, declared, not_null, default, primary, hidden in table_info(connection, table):
		if hidden == 1:
			continue
		columns.append({"id": cid + 1, "name": name, "type": declared, "nullable": not not_null, "default": default_shown(default),
		                "primary": bool(primary), "identity": bool(primary and autoincrement), "generated": hidden in (2, 3)})
	found = {"name": table, "type": kind, "sql": sql or "", "columns": columns, "indexes": [], "triggers": [], "foreign_keys": [],
	         "designed": kind == "table" and not re.match(r"\s*CREATE\s+VIRTUAL\b", sql or "", re.I)}
	if kind == "table":
		for _seq, name, unique, origin, partial in connection.execute(f"PRAGMA index_list({identifier(table)})").fetchall():
			parts = [row[2] for row in connection.execute(f"PRAGMA index_info({identifier(name)})").fetchall()]
			# One SQLite made itself for a UNIQUE or PRIMARY KEY is the table's own
			found["indexes"].append({"name": name, "unique": bool(unique), "own": origin != "c", "partial": bool(partial),
			                         "columns": [part if part is not None else "(expression)" for part in parts]})
		keys = {}
		for number, _seq, parent, column, to, on_update, on_delete, _match in connection.execute(f"PRAGMA foreign_key_list({identifier(table)})").fetchall():
			entry = keys.setdefault(number, {"table": parent, "columns": [], "to": [], "on_update": on_update, "on_delete": on_delete})
			entry["columns"].append(column)
			if to is not None:
				entry["to"].append(to)
		found["foreign_keys"] = list(keys.values())
	found["triggers"] = [{"name": name, "sql": text} for name, text in connection.execute(
		"SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND lower(tbl_name) = lower(?) ORDER BY name", (table,))]
	return found


# ---- rows
def read_rows(connection, data):
	table = data.get("table")
	key = row_key(connection, table)
	columns = [row[1] for row in table_info(connection, table) if row[6] != 1]
	limit = max(1, min(500, int(data.get("limit") or 100)))
	offset = max(0, int(data.get("offset") or 0))
	where, values = "", []
	search = str(data.get("search") or "").strip()
	if search:
		pattern = "%" + re.sub(r"([\\%_])", r"\\\1", search) + "%"
		where = " WHERE " + " OR ".join(f"{identifier(name)} LIKE ? ESCAPE '\\'" for name in columns)
		values = [pattern] * len(columns)
	order = ""
	if data.get("sort"):
		if data["sort"] not in columns:
			raise ValueError(f"There is no column {data['sort']}.")
		order = f" ORDER BY {identifier(data['sort'])} {'DESC' if data.get('descending') else 'ASC'}"
	names = [] if key is None else [key[1]] if key[0] == "rowid" else [identifier(name) for name in key[1]]
	chosen = ", ".join(names + [identifier(name) for name in columns])
	total = connection.execute(f"SELECT count(*) FROM {identifier(table)}{where}", values).fetchone()[0]
	rows = connection.execute(f"SELECT {chosen} FROM {identifier(table)}{where}{order} LIMIT ? OFFSET ?", [*values, limit, offset]).fetchall()
	return {"columns": columns, "total": total, "offset": offset, "limit": limit, "editable": key is not None,
	        "rows": [{"key": [shown(value) for value in row[:len(names)]] if names else None,
	                  "values": [shown(value, SHORT) for value in row[len(names):]]} for row in rows]}


def read_row(connection, data):
	table = data.get("table")
	where, values = where_key(connection, table, data.get("key"))
	columns = [row[1] for row in table_info(connection, table) if row[6] != 1]
	row = connection.execute(f"SELECT {', '.join(identifier(name) for name in columns)} FROM {identifier(table)} WHERE {where}", values).fetchone()
	if row is None:
		raise ValueError("The row is not there any more.")
	return {"values": [shown(value) for value in row]}


def change_row(connection, data):
	"""One row added, changed (only the columns given) or deleted: exactly one, or nothing is"""
	table, action = data.get("table"), data["op"]
	if kind_of(connection, table)[0] != "table":
		raise ValueError(f"{table} is a view: its rows are changed in the tables it reads.")
	if action != "delete":
		values = data.get("values")
		known = {row[1] for row in table_info(connection, table) if row[6] == 0}
		if not isinstance(values, dict) or not set(values) <= known:
			raise ValueError("Unknown columns")
		names, sent = [identifier(name) for name in values], [given(value) for value in values.values()]
	if action == "insert":
		sql = f"INSERT INTO {identifier(table)} " + (f"({', '.join(names)}) VALUES ({', '.join('?' * len(names))})" if names else "DEFAULT VALUES")
		connection.execute(sql, sent)
		return {"ok": True, "changed": True}
	where, key = where_key(connection, table, data.get("key"))
	if action == "update" and not names:
		return {"ok": True}
	connection.execute("BEGIN IMMEDIATE")
	try:
		if action == "delete":
			done = connection.execute(f"DELETE FROM {identifier(table)} WHERE {where}", key)
		else:
			done = connection.execute(f"UPDATE {identifier(table)} SET {', '.join(name + ' = ?' for name in names)} WHERE {where}", [*sent, *key])
		if done.rowcount != 1:
			raise ValueError("The row is not there any more.")
		connection.execute("COMMIT")
	except BaseException:
		if connection.in_transaction:
			connection.execute("ROLLBACK")
		raise
	return {"ok": True, "changed": True}


# ---- SQL
def statements(script):
	"""A script's statements: at each ; that ends one (not one in a text, a comment or a trigger's body)"""
	found, current = [], ""
	for token in TOKEN.findall(script):
		current += token
		if token == ";" and sqlite3.complete_statement(current):
			found.append(current)
			current = ""
	found.append(current)
	return [text.strip() for text in found if any(not blank(token) and token != ";" for token in TOKEN.findall(text))]


def blank(token):
	return token.isspace() or token.startswith(("--", "/*"))


def first_word(sql):
	return next((token.upper() for token in TOKEN.findall(sql) if not blank(token)), "")


def run_script(connection, script):
	"""A script run in one transaction, so one that fails changes nothing, unless it has its own (or what cannot be in
	one: VACUUM, PRAGMA). Its result sets, and how many rows each other statement changed"""
	if not isinstance(script, str) or not script.strip():
		raise ValueError("Write the SQL to run.")
	parts = statements(script)
	own = any(first_word(part) in ("BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE", "VACUUM", "PRAGMA", "ATTACH", "DETACH") for part in parts)
	results, messages, sent = [], [], 0
	started, before = time.monotonic(), connection.total_changes
	schema = connection.execute("PRAGMA schema_version").fetchone()[0]
	if not own:
		connection.execute("BEGIN")
	try:
		for part in parts:
			changes = connection.total_changes
			cursor = connection.execute(part)
			if cursor.description:
				rows, more = [], False
				for row in cursor:
					if len(rows) >= MAX_ROWS or sent > MAX_ANSWER:
						more = True
						break
					rows.append([shown(value, MAX_CELL) for value in row])
					sent += sum(len(value) if isinstance(value, str) else 8 for value in row)
				results.append({"columns": [column[0] for column in cursor.description], "rows": rows, "more": more})
				cursor.close()
			elif connection.total_changes > changes or first_word(part) in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
				count = connection.total_changes - changes
				messages.append(f"{first_word(part)}: {count} row{'' if count == 1 else 's'} changed")
		if not own:
			connection.execute("COMMIT")
		elif connection.in_transaction:
			connection.execute("ROLLBACK")
			messages.append("The script left its transaction open: it was rolled back. End it with COMMIT to keep the change.")
	except BaseException:
		if connection.in_transaction:
			connection.execute("ROLLBACK")
		raise
	changed = connection.total_changes > before or connection.execute("PRAGMA schema_version").fetchone()[0] != schema
	return {"results": results, "messages": messages, "seconds": round(time.monotonic() - started, 2), "changed": changed}


# ---- structure
def default_sql(value):
	"""A default as SQL: a number, one of SQLite's words, an expression in ( ), or else a text"""
	value = str(value or "").strip()
	if not value:
		return ""
	if value.upper() in KEYWORD_DEFAULTS:
		return value.upper()
	if NUMBER.fullmatch(value) or re.fullmatch(r"[xX]?'(?:[^']|'')*'", value):
		return value
	if value.startswith("(") and closes(value):
		return value
	return literal(value)


def closes(text):
	"""Whether a text in ( ) is one whole expression: its first ( closed by its last ), and by no other"""
	depth, tokens = 0, [token for token in TOKEN.findall(text) if not token.isspace()]
	if any(token.startswith(("--", "/*")) or token == ";" for token in tokens):
		return False
	for index, token in enumerate(tokens):
		depth += (token == "(") - (token == ")")
		if depth == 0:
			return index == len(tokens) - 1
	return False


def default_shown(definition):
	"""A default as it is typed: a text without its quotes, where typing it gives the same text again"""
	text = str(definition or "").strip()
	if re.fullmatch(r"'(?:[^']|'')*'", text):
		plain = text[1:-1].replace("''", "'")
		return plain if plain and default_sql(plain) == text else text
	# SQLite tells an expression without its ( )
	return text if not text or default_sql(text) == text or text.upper() in KEYWORD_DEFAULTS else f"({text})"


def check_columns(columns):
	if not isinstance(columns, list) or not columns or not all(isinstance(column, dict) for column in columns):
		raise ValueError("A table has at least one column.")
	seen = set()
	for column in columns:
		column["name"] = checked_name(column.get("name"), "column")
		if column["name"].lower() in seen:
			raise ValueError(f"Two columns are named {column['name']}.")
		seen.add(column["name"].lower())
		column["type"] = " ".join(str(column.get("type") or "").split())
		if not TYPE.fullmatch(column["type"]):
			raise ValueError(f"{column['type']} is not a type.")
	keys = [column for column in columns if column.get("primary")]
	for column in columns:
		if column.get("identity") and (column["type"].upper() != "INTEGER" or keys != [column]):
			raise ValueError(f"{column['name']}: only an INTEGER that is the table's one key is numbered by SQLite.")
	return keys


def column_sql(column, inline_key):
	parts = [identifier(column["name"])] + ([column["type"]] if column["type"] else [])
	if inline_key:
		parts.append("PRIMARY KEY" + (" AUTOINCREMENT" if column.get("identity") else ""))
	if not column.get("nullable") and not (inline_key and column["type"].upper() == "INTEGER"):
		parts.append("NOT NULL")
	if default_sql(column.get("default")):
		parts.append("DEFAULT " + default_sql(column.get("default")))
	return " ".join(parts)


def key_sql(keys):
	return f"PRIMARY KEY ({', '.join(identifier(column['name']) for column in keys)})"


def unquoted(token):
	if token[:1] in ('"', "`", "'"):
		return token[1:-1].replace(token[0] * 2, token[0])
	return token[1:-1] if token[:1] == "[" else token


def table_parts(sql):
	"""A CREATE TABLE taken apart: its columns and constraints, each as its tokens, and what is after the last )"""
	tokens = TOKEN.findall(sql)
	start = tokens.index("(")
	items, current, depth = [], [], 0
	for index in range(start + 1, len(tokens)):
		token = tokens[index]
		if token == ")" and depth == 0:
			items.append(current)
			return items, "".join(tokens[index + 1:])
		if token == "," and depth == 0:
			items.append(current)
			current = []
			continue
		depth += (token == "(") - (token == ")")
		current.append(token)
	raise ValueError("The table's own SQL could not be read: change it with SQL.")


def column_clauses(tokens):
	"""A column's definition taken apart: [(kind, its SQL)], its name and type first as NAME and TYPE"""
	tokens = [" " if blank(token) else token for token in tokens]
	words = [index for index, token in enumerate(tokens) if token != " "]
	starts = {"PRIMARY", "NOT", "NULL", "UNIQUE", "CHECK", "DEFAULT", "COLLATE", "REFERENCES", "GENERATED", "AS"}
	clauses = [["NAME", [tokens[words[0]]]], ["TYPE", []]]
	depth, named, take = 0, None, 0
	last = ""
	for position, index in enumerate(words[1:], 1):
		token, word = tokens[index], tokens[index].upper()
		gap = [" "] if index and tokens[index - 1] == " " else []
		following = tokens[words[position + 1]].upper() if position + 1 < len(words) else ""
		kind = clauses[-1][0]
		inside = depth > 0 or take > 0
		depth += (token == "(") - (token == ")")
		if take:
			take -= 1
			# A signed number is two tokens
			take += word in ("+", "-")
		elif not inside and word == "CONSTRAINT":
			named, take = len(clauses), 1
			clauses.append(["CONSTRAINT", []])
			gap = []
		elif not inside and word in starts and not (kind == "NOT" and last == "NOT" or kind == "GENERATED" and word == "AS"
		                                            or kind == "REFERENCES" and (last == "SET" or word == "NOT" and following == "DEFERRABLE")):
			if named is not None and named == len(clauses) - 1:
				clauses[-1][0] = word
			else:
				clauses.append([word, []])
				gap = []
			named = None
			take = 1 if word == "DEFAULT" and following != "(" else 0
		clauses[-1][1] += gap + [token]
		last = word
	return [(kind, "".join(parts).strip()) for kind, parts in clauses]


def changed_column(tokens, column, now, key_change, inline_key):
	"""A column's own definition with what was changed in the designer, and the rest of it as it was written"""
	clauses = column_clauses(tokens)
	if now["type"].lower() != column["type"].lower():
		clauses = [(kind, column["type"] if kind == "TYPE" else text) for kind, text in clauses]
	if now["nullable"] != bool(column.get("nullable")):
		clauses = [entry for entry in clauses if entry[0] not in ("NOT", "NULL")]
		if not column.get("nullable"):
			clauses.append(("NOT", "NOT NULL"))
	if default_sql(now["default"]) != default_sql(column.get("default")):
		clauses = [entry for entry in clauses if entry[0] != "DEFAULT"]
		if default_sql(column.get("default")):
			clauses.append(("DEFAULT", "DEFAULT " + default_sql(column.get("default"))))
	if key_change:
		clauses = [entry for entry in clauses if entry[0] != "PRIMARY"]
		if inline_key:
			clauses.insert(2, ("PRIMARY", "PRIMARY KEY" + (" AUTOINCREMENT" if column.get("identity") else "")))
	return " ".join(text for _kind, text in clauses if text)


def is_constraint(tokens):
	word = next((token.upper() for token in tokens if not blank(token)), "")
	return word in ("CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "FOREIGN")


def is_table_key(tokens):
	words = [token.upper() for token in tokens if not blank(token)]
	return words[:1] == ["PRIMARY"] or words[:1] == ["CONSTRAINT"] and words[2:3] == ["PRIMARY"]


class Plan:
	"""A change to the structure tried on an empty copy of the database in memory, a statement at a time: what cannot be
	done is said before anything is run, and what SQLite makes of one step (a column renamed in every index, view and
	trigger that has it) is what the next is made from"""

	def __init__(self, connection):
		self.copy = sqlite3.connect(":memory:", isolation_level=None)
		self.sql = []
		self.rebuilds = False
		for (sql,) in connection.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' "
		                                 "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'view' THEN 1 WHEN 'index' THEN 2 ELSE 3 END, rowid").fetchall():
			try:
				self.copy.execute(sql)
			except sqlite3.Error:
				# A virtual table's own tables, made with it, or one whose module is not here
				continue

	def do(self, sql):
		self.copy.execute(sql)
		self.sql.append(sql.rstrip().rstrip(";") + ";")


def plan_create(connection, table, columns):
	table, keys = checked_name(table, "table"), check_columns(columns)
	plan = Plan(connection)
	lines = [column_sql(column, keys == [column]) for column in columns]
	if len(keys) > 1:
		lines.append(key_sql(keys))
	plan.do(f"CREATE TABLE {identifier(table)} (\n\t" + ",\n\t".join(lines) + "\n)")
	return plan


def designed(connection, table):
	found = read_table(connection, table)
	if not found["designed"]:
		raise ValueError(f"{table} is a {'view' if found['type'] == 'view' else 'virtual table'}: change it with SQL.")
	return found


def plan_alter(connection, table, columns):
	current = {column["id"]: column for column in designed(connection, table)["columns"]}
	check_columns(columns)
	ids = [column["id"] for column in columns if column.get("id") is not None]
	if len(set(ids)) != len(ids) or not set(ids) <= set(current):
		raise ValueError("The table has changed since it was opened. Open it again.")
	for column in columns:
		now = current.get(column.get("id"))
		if now and now["generated"] and (now["type"].lower() != column["type"].lower() or now["nullable"] != bool(column.get("nullable")) or column.get("default") or column.get("primary")):
			raise ValueError(f"{now['name']} is computed from other columns: change it with SQL.")
	plan = Plan(connection)
	name = identifier(table)
	for number, now in current.items():
		if number not in ids:
			plan.do(f"ALTER TABLE {name} DROP COLUMN {identifier(now['name'])}")
	for column in columns:
		now = current.get(column.get("id"))
		if now and now["name"] != column["name"]:
			plan.do(f"ALTER TABLE {name} RENAME COLUMN {identifier(now['name'])} TO {identifier(column['name'])}")
	kept = [column for column in columns if column.get("id") is not None]
	added = [column for column in columns if column.get("id") is None]
	keys = [column for column in columns if column.get("primary")]
	key_change = {column.get("id") for column in keys} != {number for number, now in current.items() if now["primary"] and number in ids} \
		or any(column.get("primary") for column in added)
	changed = [column for column in kept if any((
		current[column["id"]]["type"].lower() != column["type"].lower(),
		current[column["id"]]["nullable"] != bool(column.get("nullable")),
		default_sql(current[column["id"]]["default"]) != default_sql(column.get("default"))))]
	empty = connection.execute(f"SELECT NOT EXISTS (SELECT 1 FROM {name})").fetchone()[0]
	for column in added:
		if not column.get("nullable") and not empty and default_sql(column.get("default")) in ("", "NULL") and not column.get("identity"):
			raise ValueError(f"{column['name']}: the table has rows, so a new column takes NULL or has a default.")
	# A default SQLite works out for each row cannot be added to a table with rows by ALTER TABLE
	worked_out = any(re.match(r"\(|CURRENT_", default_sql(column.get("default"))) for column in added)
	if not (changed or key_change or worked_out):
		for column in added:
			plan.do(f"ALTER TABLE {name} ADD COLUMN {column_sql(column, False)}")
		return plan
	rebuild(plan, table, kept, added, keys, key_change, {column["name"].lower(): current[column["id"]] for column in kept})
	return plan


def rebuild(plan, table, kept, added, keys, key_change, before):
	"""The table made anew under another name with its rows, put in the old one's place, and its indexes and triggers after"""
	plan.rebuilds = True
	sql = plan.copy.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]
	again = [row[0] for row in plan.copy.execute("SELECT sql FROM sqlite_master WHERE type IN ('index', 'trigger') AND lower(tbl_name) = lower(?) AND sql IS NOT NULL "
	                                             "ORDER BY type, rowid", (table,))]
	items, tail = table_parts(sql)
	wanted = {column["name"].lower(): column for column in kept}
	inline = keys[0] if len(keys) == 1 else None
	columns, constraints = [], []
	for tokens in items:
		if is_constraint(tokens):
			if not (key_change and is_table_key(tokens)):
				constraints.append("".join(" " if blank(token) else token for token in tokens).strip())
			continue
		column = wanted[unquoted(next(token for token in tokens if not blank(token))).lower()]
		columns.append(changed_column(tokens, column, before[column["name"].lower()], key_change, column is inline))
	columns += [column_sql(column, column is inline) for column in added]
	if key_change and len(keys) > 1:
		constraints.insert(0, key_sql(keys))
	used = {row[0].lower() for row in plan.copy.execute("SELECT name FROM sqlite_master")}
	made = f"harbor_new_{table}"
	while made.lower() in used:
		made += "_"
	numbered = "AUTOINCREMENT" in (token.upper() for token in TOKEN.findall(sql))
	plan.do(f"CREATE TABLE {identifier(made)} (\n\t" + ",\n\t".join(columns + constraints) + "\n)" + (" " + tail.strip() if tail.strip() else ""))
	names = ", ".join(identifier(column["name"]) for column in kept if not before[column["name"].lower()]["generated"])
	plan.do(f"INSERT INTO {identifier(made)} ({names})\nSELECT {names} FROM {identifier(table)}")
	if numbered and any(token.upper() == "AUTOINCREMENT" for line in columns for token in TOKEN.findall(line)):
		# The numbers go on from where they were, also past rows deleted since
		plan.do(f"DELETE FROM sqlite_sequence WHERE name = {literal(made)}")
		plan.do(f"INSERT INTO sqlite_sequence (name, seq) SELECT {literal(made)}, seq FROM sqlite_sequence WHERE name = {literal(table)}")
	# Its name stays the one other tables, views and triggers know
	plan.do("PRAGMA legacy_alter_table = ON")
	plan.do(f"DROP TABLE {identifier(table)}")
	plan.do(f"ALTER TABLE {identifier(made)} RENAME TO {identifier(table)}")
	plan.do("PRAGMA legacy_alter_table = OFF")
	for text in again:
		plan.do(text)


def plan_change(connection, data):
	action, table = data.get("change"), data.get("table")
	if action == "create":
		return plan_create(connection, table, data.get("columns"))
	if action == "alter":
		return plan_alter(connection, table, data.get("columns"))
	if action == "drop" and kind_of(connection, table)[0] == "view":
		plan = Plan(connection)
		plan.do(f"DROP VIEW {identifier(table)}")
		return plan
	if action not in ("rename", "drop", "add_index", "drop_index"):
		raise ValueError("Unknown change")
	if action == "drop":
		if data.get("confirmation") != table:
			raise ValueError("Type the table's name to drop it.")
		kind_of(connection, table)
		plan = Plan(connection)
		# A virtual table is not in the copy when its module is not here
		plan.sql.append(f"DROP TABLE {identifier(table)};")
		return plan
	found = designed(connection, table)
	plan = Plan(connection)
	if action == "rename":
		plan.do(f"ALTER TABLE {identifier(table)} RENAME TO {identifier(checked_name(data.get('new_name'), 'table'))}")
	elif action == "add_index":
		columns = data.get("columns")
		if not isinstance(columns, list) or not columns or not set(columns) <= {column["name"] for column in found["columns"]}:
			raise ValueError("Choose the index's columns.")
		plan.do(f"CREATE {'UNIQUE ' if data.get('unique') else ''}INDEX {identifier(checked_name(data.get('name'), 'index'))} "
		        f"ON {identifier(table)} ({', '.join(identifier(column) for column in columns)})")
	else:
		if not any(index["name"] == data.get("name") and not index["own"] for index in found["indexes"]):
			raise ValueError("The index is not there any more, or is the table's own.")
		plan.do(f"DROP INDEX {identifier(data['name'])}")
	return plan


def apply(connection, plan):
	"""The plan run in one transaction. A table made anew has foreign keys off while it is gone, and is only kept when no
	row then points at one that is not there and did not before"""
	if plan.rebuilds:
		connection.execute("PRAGMA foreign_keys = OFF")
	connection.execute("BEGIN IMMEDIATE")
	try:
		loose = len(connection.execute("PRAGMA foreign_key_check").fetchall()) if plan.rebuilds else 0
		for sql in plan.sql:
			connection.execute(sql)
		if plan.rebuilds and len(connection.execute("PRAGMA foreign_key_check").fetchall()) > loose:
			raise ValueError("Rows in other tables would point at rows that are not there. Nothing is changed.")
		connection.execute("COMMIT")
	except BaseException:
		if connection.in_transaction:
			connection.execute("ROLLBACK")
		raise


# ---- one operation
def handle(path, data):
	op = data.get("op")
	if not os.path.isfile(path):
		raise ValueError("The file is not there.")
	if not is_sqlite(path):
		raise ValueError("The file is not a SQLite database.")
	read_only = bool(data.get("read_only"))
	planning = op == "design" and data.get("run") is not True
	if read_only and op not in READS and op != "query":
		raise ValueError("The database is only read here.")
	connection = connect(path, read_only or op in READS or planning)
	try:
		if op == "open":
			return opened(connection, path)
		if op == "table":
			return read_table(connection, data.get("table"))
		if op == "rows":
			return read_rows(connection, data)
		if op == "row":
			return read_row(connection, data)
		if op in ("insert", "update", "delete"):
			return change_row(connection, data)
		if op == "query":
			return run_script(connection, data.get("sql"))
		if op == "design":
			plan = plan_change(connection, data)
			if not planning and plan.sql:
				apply(connection, plan)
			return {"sql": "\n".join(plan.sql), "ran": not planning, "changed": not planning and bool(plan.sql)}
		raise ValueError("Unknown operation")
	finally:
		connection.close()


def readable(error):
	text = str(error)
	if text == "interrupted":
		return f"It took more than {SECONDS} seconds and was stopped. Nothing is changed."
	if "database is locked" in text or "database table is locked" in text:
		return "The site is writing to the database. Try again in a moment."
	if "not authorized" in text:
		return "Other files (ATTACH, VACUUM INTO) and this PRAGMA are not used from here."
	if "query_only" in text or "readonly database" in text:
		return "The database is only read here."
	return text[:1].upper() + text[1:]


def confined(data):
	"""The file's whole path, never outside the folder this run is for"""
	if os.environ.get("SQLITE_FILE"):
		return os.path.realpath(os.environ["SQLITE_FILE"])
	relative = str(data.get("path") or "").lstrip("/")
	root = Path("/") if os.environ.get("SERVER_ROOT") == "1" else Path("/var/www", os.environ["SITE"])
	path = (root / relative).resolve()
	if root.resolve() != root or not path.is_relative_to(root):
		raise ValueError("Path outside the site's folder")
	return str(path)


def stream_copy(path):
	"""The database as it is now, with what its -wal holds, as a file on stdout: read while the site goes on using it"""
	if not os.path.isfile(path):
		raise ValueError("The file is not there.")
	if not is_sqlite(path):
		raise ValueError("The file is not a SQLite database.")
	as_owner(path)
	# Not in /tmp: that is memory on some servers, and the database may be large
	with tempfile.TemporaryDirectory(prefix="harbor-copy-", dir="/var/tmp" if os.path.isdir("/var/tmp") else None) as folder:
		copy = os.path.join(folder, "copy.db")
		source, target = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=10), sqlite3.connect(copy)
		try:
			source.backup(target)
		finally:
			source.close()
			target.close()
		with open(copy, "rb") as stream:
			shutil.copyfileobj(stream, sys.stdout.buffer)
	sys.stdout.buffer.flush()


def main():
	# Set by harbor site copy-sqlite alone, never by a request
	if os.environ.get("SQLITE_COPY") == "1":
		try:
			stream_copy(confined(json.load(sys.stdin)))
		except (OSError, ValueError, KeyError, sqlite3.Error) as error:
			sys.exit(readable(error))
		return
	try:
		data = json.load(sys.stdin)
		path = confined(data)
		if data.get("op") == "create":
			if data.get("read_only"):
				raise ValueError("The site is locked: nothing is made in it until it is unlocked.")
			answer = create(path, data)
		else:
			if os.path.isfile(path):
				as_owner(path)
			answer = remove(path, data) if data.get("op") == "remove" else handle(path, data)
	except (OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error, sqlite3.Warning) as error:
		answer = {"error": readable(error)}
	print(json.dumps(answer))


if __name__ == "__main__":
	main()
