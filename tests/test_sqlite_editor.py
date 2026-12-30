"""A SQLite file opened in the admin (lib/sqlite_editor.py): rows, SQL and structure, and what a change must not lose"""
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from harbor.core.names import standalone

LIB = Path(__file__).resolve().parents[1] / "lib/sqlite_editor.py"
spec = importlib.util.spec_from_file_location("sqlite_editor", LIB)
editor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editor)

SCHEMA = """
CREATE TABLE "node" (
	"id" INTEGER NOT NULL CONSTRAINT "PK_node" PRIMARY KEY AUTOINCREMENT, -- the key, numbered
	"parentId" INTEGER NOT NULL CONSTRAINT "FK_parent" REFERENCES "node" ("id") ON DELETE SET NULL NOT DEFERRABLE,
	"key" TEXT COLLATE NOCASE NOT NULL CONSTRAINT "DF_key" DEFAULT 'a,b)',
	"level" INTEGER NULL CHECK ("level" >= 0) DEFAULT -1,
	"made" TEXT DEFAULT (datetime('now')),
	"double" INTEGER GENERATED ALWAYS AS ("id" * 2) VIRTUAL,
	CONSTRAINT "UQ_key" UNIQUE ("key")
);
CREATE TABLE "content" ("nodeId" INTEGER NOT NULL REFERENCES "node" ("id") ON DELETE CASCADE, "lang" TEXT, "data" BLOB, PRIMARY KEY ("nodeId", "lang")) WITHOUT ROWID;
CREATE INDEX "IX_level" ON "node" ("level");
CREATE TABLE "log" ("text" TEXT);
CREATE TRIGGER "T_node" AFTER UPDATE ON "node" BEGIN INSERT INTO "log" VALUES ('changed; ' || new."key"); END;
CREATE VIEW "keys" AS SELECT "id", "key" FROM "node";
INSERT INTO "node" ("id", "parentId", "key", "level") VALUES (1, 1, 'root', 0), (2, 1, 'child', 1), (9, 1, 'gone', 1);
DELETE FROM "node" WHERE "id" = 9;
INSERT INTO "content" VALUES (1, 'da', x'00ff'), (2, 'da', NULL);
"""


class NewDatabaseTests(unittest.TestCase):
	def setUp(self):
		self.directory = tempfile.TemporaryDirectory()
		self.addCleanup(self.directory.cleanup)
		self.root = Path(self.directory.name).resolve()

	def make(self, name="Orders", **data):
		result = subprocess.run([sys.executable, "-c", standalone(LIB.read_text())], input=json.dumps({"op": "create", "name": name, **data}),
		                        capture_output=True, text=True, env={**os.environ, "SQLITE_FILE": str(self.root)})
		return json.loads(result.stdout)

	def test_a_new_one_lies_where_a_publish_leaves_it(self):
		for marker, folder in (("umbraco/config.txt", "umbraco/Data"), ("appsettings.json", "App_Data"), ("app.py", "data"), ("app/app.py", "app/data")):
			with self.subTest(marker), tempfile.TemporaryDirectory() as directory:
				self.root = Path(directory).resolve()
				(self.root / marker).parent.mkdir(parents=True, exist_ok=True)
				(self.root / marker).touch()
				made = self.make()
				self.assertEqual(made, {"path": folder + "/Orders.db", "changed": True})
				path = self.root / made["path"]
				self.assertEqual(path.stat().st_mode & 0o777, 0o640)
				# A database from the start: the card finds it, and it opens with nothing in it
				self.assertTrue(path.read_bytes().startswith(b"SQLite format 3\0"))
				self.assertEqual(editor.handle(str(path), {"op": "open"})["tables"], [])

	@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "as root alone")
	def test_it_is_the_sites_own_when_root_makes_it(self):
		os.chmod(self.root, 0o755)
		site = self.root / "site"
		site.mkdir()
		(site / "appsettings.json").touch()
		os.chown(site, 33, 33)
		path = site / self.make_in(site)["path"]
		for item in (path.parent, path):
			self.assertEqual((item.stat().st_uid, item.stat().st_gid), (33, 33), item)

	def make_in(self, root):
		self.root = root
		return self.make()

	def test_what_is_refused(self):
		self.assertIn("no place", self.make()["error"])
		(self.root / "index.html").touch()
		(self.root / "web.config").touch()
		self.assertIn("no place", self.make()["error"])
		(self.root / "appsettings.json").touch()
		self.assertIn("locked", self.make(read_only=True)["error"])
		for name in ("", "../out.db", ".hidden", "a/b", "a b"):
			self.assertIn("letters", self.make(name)["error"], name)
		self.assertIn("Umbraco's own", self.make("Umbraco.sqlite.db")["error"])
		self.assertEqual(self.make("stock.sqlite")["path"], "App_Data/stock.sqlite")
		self.assertIn("there already", self.make("Stock.sqlite")["error"])
		self.assertEqual([path.name for path in (self.root / "App_Data").iterdir()], ["stock.sqlite"])

	def test_a_copy_is_whole_while_the_site_writes(self):
		(self.root / "app.py").touch()
		path = self.root / self.make()["path"]
		site = sqlite3.connect(path)
		self.addCleanup(site.close)
		site.executescript("CREATE TABLE t (id INTEGER PRIMARY KEY); INSERT INTO t VALUES (1), (2);")
		self.assertTrue(Path(str(path) + "-wal").stat().st_size, "still in the -wal")
		result = subprocess.run([sys.executable, "-c", standalone(LIB.read_text())], input=b'{"path": "x"}', capture_output=True,
		                        env={**os.environ, "SQLITE_FILE": str(path), "SQLITE_COPY": "1"})
		self.assertEqual(result.returncode, 0, result.stderr)
		copy = self.root / "copy.db"
		copy.write_bytes(result.stdout)
		with sqlite3.connect(copy) as connection:
			self.assertEqual(connection.execute("SELECT count(*) FROM t").fetchone()[0], 2)
		connection.close()
		(self.root / "app.py").write_text("no database here")
		result = subprocess.run([sys.executable, str(LIB)], input=b"{}", capture_output=True, env={**os.environ, "SQLITE_FILE": str(self.root / "app.py"), "SQLITE_COPY": "1"})
		self.assertEqual((result.returncode, result.stdout), (1, b""))
		self.assertIn(b"not a SQLite", result.stderr)

	def test_one_is_deleted_with_what_lies_beside_it(self):
		(self.root / "app.py").touch()
		path = self.root / self.make()["path"]
		for end in ("-wal", "-shm"):
			Path(str(path) + end).touch()
		other = path.with_name("notes.db")
		other.write_text("not a database at all")
		umbraco = path.with_name("Umbraco.sqlite.db")
		umbraco.write_bytes(path.read_bytes())

		def remove(file, **data):
			result = subprocess.run([sys.executable, "-c", standalone(LIB.read_text())], input=json.dumps({"op": "remove", **data}),
			                        capture_output=True, text=True, env={**os.environ, "SQLITE_FILE": str(file)})
			return json.loads(result.stdout)
		self.assertIn("locked", remove(path, read_only=True)["error"])
		self.assertIn("not a SQLite", remove(other)["error"])
		self.assertIn("Umbraco's own", remove(umbraco)["error"])
		self.assertEqual(remove(path), {"changed": True})
		self.assertIn("not there", remove(path)["error"])
		self.assertEqual(sorted(item.name for item in path.parent.iterdir()), ["Umbraco.sqlite.db", "notes.db"])

	def test_never_outside_the_folder(self):
		(self.root / "site").mkdir()
		(self.root / "outside").mkdir()
		(self.root / "site/appsettings.json").touch()
		(self.root / "site/App_Data").symlink_to(self.root / "outside")
		outside, self.root = self.root / "outside", self.root / "site"
		self.assertIn("outside", self.make()["error"])
		self.assertEqual(list(outside.iterdir()), [])


class SqliteEditorTests(unittest.TestCase):
	def setUp(self):
		directory = tempfile.TemporaryDirectory()
		self.addCleanup(directory.cleanup)
		self.path = str(Path(directory.name).resolve() / "Umbraco #1.sqlite.db")
		connection = sqlite3.connect(self.path)
		connection.executescript(SCHEMA)
		connection.close()

	def do(self, op, **data):
		return json.loads(json.dumps(editor.handle(self.path, {"op": op, **data})))

	def sql(self, query):
		connection = sqlite3.connect(self.path)
		try:
			return connection.execute(query).fetchall()
		finally:
			connection.close()

	def columns(self, table="node"):
		return self.do("table", table=table)["columns"]

	def design(self, columns, table="node"):
		return self.do("design", change="alter", table=table, columns=columns, run=True)["sql"]

	def test_what_is_in_it(self):
		found = {item["name"]: (item["type"], item["rows"]) for item in self.do("open")["tables"]}
		self.assertEqual(found, {"content": ("table", 2), "log": ("table", 0), "node": ("table", 2), "keys": ("view", None)})
		table = self.do("table", table="node")
		self.assertEqual([column["default"] for column in table["columns"]], ["", "", "a,b)", "-1", "(datetime('now'))", ""])
		self.assertEqual([index["name"] for index in table["indexes"] if not index["own"]], ["IX_level"])
		self.assertEqual(table["triggers"][0]["name"], "T_node")

	def test_rows_are_searched_sorted_and_paged(self):
		rows = self.do("rows", table="node", sort="id", descending=True, limit=1)
		self.assertEqual((rows["total"], rows["rows"][0]["key"], rows["rows"][0]["values"][2]), (2, [{"n": "2"}], "child"))
		self.assertEqual(self.do("rows", table="node", search="ROO")["total"], 1)
		self.assertEqual(self.do("rows", table="node", search="%")["total"], 0)
		self.assertFalse(self.do("rows", table="keys")["editable"])
		self.assertEqual(self.do("rows", table="content")["rows"][0]["values"][2], {"b": 2, "x": "00ff"})

	def test_a_row_is_added_changed_and_deleted(self):
		self.do("insert", table="node", values={"parentId": "1", "key": "new", "level": "1"})
		self.assertEqual(self.sql("SELECT id, typeof(parentId) FROM node WHERE key = 'new'"), [(10, "integer")])
		self.do("update", table="content", key=[{"n": "1"}, "da"], values={"lang": "en"})
		self.assertEqual(self.sql("SELECT lang, data FROM content WHERE nodeId = 1"), [("en", b"\0\xff")])
		self.do("delete", table="node", key=[{"n": "10"}])
		with self.assertRaisesRegex(ValueError, "not there any more"):
			self.do("delete", table="node", key=[{"n": "10"}])
		# Foreign keys are kept, as the site keeps them
		with self.assertRaises(sqlite3.IntegrityError):
			self.do("insert", table="node", values={"parentId": "77", "key": "loose", "level": "1"})

	def test_large_numbers_and_long_texts_are_whole(self):
		self.do("query", sql="CREATE TABLE big (id INTEGER PRIMARY KEY, t TEXT); INSERT INTO big VALUES (9007199254740993, '" + "x" * 5000 + "')")
		row = self.do("rows", table="big")["rows"][0]
		self.assertEqual((row["key"], row["values"][1]["l"]), ([{"n": "9007199254740993"}], 5000))
		self.assertEqual(self.do("row", table="big", key=row["key"])["values"][1], "x" * 5000)

	def test_a_script_that_fails_changes_nothing(self):
		with self.assertRaises(sqlite3.Error):
			self.do("query", sql="DELETE FROM content; SELECT * FROM nowhere;")
		self.assertEqual(self.sql("SELECT count(*) FROM content"), [(2,)])
		done = self.do("query", sql="-- one; two\nUPDATE node SET level = 5 WHERE id = 1; SELECT id FROM node ORDER BY id;")
		self.assertEqual((done["results"][0]["rows"], done["changed"]), ([[{"n": "1"}], [{"n": "2"}]], True))
		self.assertFalse(self.do("query", sql="SELECT 1")["changed"])
		self.assertIn("rolled back", self.do("query", sql="BEGIN; DELETE FROM content;")["messages"][-1])
		self.assertEqual(self.sql("SELECT count(*) FROM content"), [(2,)])

	def test_no_other_file_is_reached(self):
		other = self.path + ".other"
		for script in (f"ATTACH '{other}' AS o", f"VACUUM INTO '{other}'", "PRAGMA writable_schema = ON", "PRAGMA query_only = OFF"):
			with self.assertRaises(sqlite3.DatabaseError, msg=script):
				self.do("query", sql=script)
		self.assertFalse(os.path.exists(other))
		self.do("query", sql="VACUUM")

	def test_read_only_changes_nothing(self):
		for op, data in (("query", {"sql": "DELETE FROM content"}), ("delete", {"table": "node", "key": [{"n": "2"}]}),
		                 ("design", {"change": "drop", "table": "log", "confirmation": "log", "run": True})):
			with self.assertRaises((ValueError, sqlite3.Error)):
				self.do(op, read_only=True, **data)
		self.assertEqual(len(self.do("query", read_only=True, sql="SELECT * FROM content")["results"][0]["rows"]), 2)

	def test_a_column_added_renamed_and_dropped_without_a_new_table(self):
		columns = self.columns()
		columns[3]["name"] = "depth"
		del columns[4]
		sql = self.design([*columns, {"name": "note", "type": "TEXT", "nullable": True, "default": "it's"}])
		self.assertNotIn("CREATE TABLE", sql)
		self.assertIn("""ADD COLUMN "note" TEXT DEFAULT 'it''s'""", sql)
		self.assertEqual(self.sql("SELECT depth, note FROM node WHERE id = 1"), [(0, "it's")])

	def test_a_table_made_anew_keeps_all_that_was_not_changed(self):
		columns = self.columns()
		columns[1]["nullable"] = True
		columns[3].update(name="depth", type="REAL", default="7")
		preview = self.do("design", change="alter", table="node", columns=columns)["sql"]
		self.assertEqual(self.columns()[3]["name"], "level")
		self.assertEqual(self.design(columns), preview)
		made = self.sql("SELECT sql FROM sqlite_master WHERE name = 'node'")[0][0]
		for kept in ('CONSTRAINT "PK_node" PRIMARY KEY AUTOINCREMENT', 'CONSTRAINT "FK_parent" REFERENCES "node" ("id") ON DELETE SET NULL NOT DEFERRABLE',
		             """COLLATE NOCASE NOT NULL CONSTRAINT "DF_key" DEFAULT 'a,b)'""", 'CHECK ("depth" >= 0)', "DEFAULT 7", 'CONSTRAINT "UQ_key" UNIQUE ("key")',
		             "GENERATED ALWAYS AS", "DEFAULT (datetime('now'))"):
			self.assertIn(kept, made)
		self.assertNotIn('"parentId" INTEGER NOT NULL', made)
		self.assertEqual(self.sql("SELECT id, key, depth, double FROM node ORDER BY id"), [(1, "root", 0.0, 2), (2, "child", 1.0, 4)])
		self.assertEqual(self.sql("SELECT count(*) FROM content"), [(2,)])
		self.assertEqual(self.sql("SELECT count(*) FROM sqlite_master WHERE name IN ('IX_level', 'T_node', 'keys')"), [(3,)])
		self.assertIn('REFERENCES "node"', self.sql("SELECT sql FROM sqlite_master WHERE name = 'content'")[0][0])
		self.assertEqual(self.sql("PRAGMA foreign_key_check") + self.sql("PRAGMA integrity_check"), [("ok",)])
		# The numbers go on past the row deleted before
		self.do("insert", table="node", values={"parentId": "1", "key": "next"})
		self.assertEqual(self.sql("SELECT max(id) FROM node"), [(10,)])

	def test_a_change_that_does_not_fit_the_rows_is_undone(self):
		columns = self.columns("content")
		columns[2]["nullable"] = False
		before = self.sql("SELECT name, sql FROM sqlite_master ORDER BY name")
		with self.assertRaisesRegex(sqlite3.IntegrityError, "NOT NULL"):
			self.design(columns, "content")
		self.assertEqual(self.sql("SELECT name, sql FROM sqlite_master ORDER BY name"), before)
		self.assertEqual(self.sql("SELECT count(*) FROM content"), [(2,)])
		with self.assertRaisesRegex(ValueError, "has rows"):
			self.design([*self.columns("content"), {"name": "must", "type": "TEXT", "nullable": False}], "content")

	def test_the_key_is_moved(self):
		columns = self.columns("content")
		columns[1]["primary"] = False
		self.design(columns, "content")
		made = self.sql("SELECT sql FROM sqlite_master WHERE name = 'content'")[0][0]
		self.assertIn('"nodeId" INTEGER PRIMARY KEY NOT NULL REFERENCES', made)
		self.assertTrue(made.endswith("WITHOUT ROWID"))
		self.assertEqual([column["primary"] for column in self.columns("content")], [True, False, False])

	def test_tables_and_indexes_are_made_renamed_and_dropped(self):
		self.do("design", change="create", table="new one", run=True, columns=[
			{"name": "id", "type": "INTEGER", "primary": True, "identity": True}, {"name": "at", "type": "TEXT", "default": "current_timestamp"}])
		self.do("design", change="add_index", table="new one", name="IX_at", columns=["at"], unique=True, run=True)
		self.do("design", change="rename", table="new one", new_name="other", run=True)
		self.assertEqual(self.do("table", table="other")["indexes"][0]["name"], "IX_at")
		self.do("design", change="drop_index", table="other", name="IX_at", run=True)
		with self.assertRaises(ValueError):
			self.do("design", change="drop", table="other", confirmation="othe", run=True)
		self.do("design", change="drop", table="other", confirmation="other", run=True)
		self.assertNotIn("other", [item["name"] for item in self.do("open")["tables"]])
		for bad in ({"name": "a", "type": "TEXT); DROP TABLE node; --"}, {"name": "a", "type": "TEXT", "identity": True, "primary": True}):
			with self.assertRaises(ValueError):
				self.do("design", change="create", table="bad", columns=[bad])

	def test_a_default_stays_one_value(self):
		for typed, sql in (("new", "'new'"), ("5", "5"), ("'5'", "'5'"), ("(1) , x", "'(1) , x'"), ("(1); DROP", "'(1); DROP'"),
		                   ("(1 + (2))", "(1 + (2))"), ("(1) + (2)", "'(1) + (2)'")):
			self.assertEqual(editor.default_sql(typed), sql)

	def test_sent_to_another_server_it_stays_in_the_folder(self):
		folder = os.path.dirname(self.path)
		def run(path, **environment):
			result = subprocess.run([sys.executable, "-c", standalone(LIB.read_text())], input=json.dumps({"op": "open", "path": path}),
			                        capture_output=True, text=True, check=True, env={**os.environ, **environment})
			return json.loads(result.stdout)
		self.assertEqual(len(run(self.path, SERVER_ROOT="1")["tables"]), 4)
		self.assertIn("outside", run("../../etc/x.db", SITE="example.com")["error"])
		Path(folder, "text.db").write_text("only a text, not a database")
		self.assertIn("not a SQLite", run(folder + "/text.db", SERVER_ROOT="1")["error"])
		# An empty file is a database with nothing in it yet
		Path(folder, "new.db").touch()
		self.assertEqual(run(folder + "/new.db", SERVER_ROOT="1")["tables"], [])


if __name__ == "__main__":
	unittest.main()
