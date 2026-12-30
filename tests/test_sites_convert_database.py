"""A database no site runs on converted as it is (the SQL Server page's Convert…, a Windows site's database too): to
SQLite in a zip kept for its download, or to the other kind of server with a login of its own; the database itself is
never changed, and a new database that could not be loaded is deleted again"""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock
import zipfile

from harbor.core.system import Stop
from harbor.sites import convert

SOURCE = {"id": "a", "host": "sql.example.com", "username": "sa", "password": "secret", "engine": "mssql"}
TARGET = {"id": "b", "host": "pg.example.com", "username": "postgres", "password": "secret", "engine": "postgres"}


class Fake:
	def __init__(self, root):
		self.root = Path(root)
		self.steps, self.said = [], []

	def path(self, absolute):
		return self.root / str(absolute).lstrip("/")

	def plan(self, steps):
		self.planned = steps

	def step(self, text):
		self.steps.append(text)

	def say(self, text):
		self.said.append(text)

	warn = say


def written(umbraco=False):
	"""to_sqlite as the converter does it: a SQLite file at the path, with Umbraco's table where asked"""
	def to_sqlite(engine, settings, database, path, log=None):
		with sqlite3.connect(path) as connection:
			connection.execute("CREATE TABLE umbracoNode (id INTEGER)" if umbraco else "CREATE TABLE orders (id INTEGER)")
		connection.close()
		return {"tables": 1, "rows": 0}
	return to_sqlite


class ConvertDatabase(unittest.TestCase):
	# The real one, put back over setUp's stand-in where a test asks what it says
	need_tools = staticmethod(convert.need_tools)

	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.system = Fake(self.temp.name)
		self.converter = mock.Mock(to_sqlite=written(), from_sqlite=mock.Mock(return_value={"tables": 1, "rows": 0}))
		for patch in (mock.patch.object(convert, "converter", return_value=self.converter), mock.patch.object(convert, "need_tools")):
			patch.start()
			self.addCleanup(patch.stop)

	def test_to_sqlite_is_a_zip_kept_by_its_id(self):
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE)}):
			convert.convert_database(self.system, "shop", "sqlite", "shop.sqlite.db", identifier="0123456789abcdef", by="Anna")
		# What it was made from, when and by whom: listed under that database on the SQL Server page
		meta = json.loads(self.system.path("/var/lib/harbor/sql-converted/0123456789abcdef/meta.json").read_text())
		self.assertEqual({key: meta[key] for key in ("connection", "database", "file", "sqlite", "by")},
		                 {"connection": "a", "database": "shop", "file": "shop.sqlite.db.zip", "sqlite": "shop.sqlite.db", "by": "Anna"})
		archive = self.system.path("/var/lib/harbor/sql-converted/0123456789abcdef/shop.sqlite.db.zip")
		with zipfile.ZipFile(archive) as found:
			self.assertEqual(found.namelist(), ["shop.sqlite.db"])
		self.assertFalse(list(archive.parent.glob("*.part")))
		self.converter.from_sqlite.assert_not_called()

	def test_its_own_folder_apart_from_convert_kind_s(self):
		self.assertEqual(convert.CONVERTED, "/var/lib/harbor/sql-converted")

	def copy(self, tables="CREATE TABLE orders (id INTEGER PRIMARY KEY); INSERT INTO orders VALUES (1);", target=SOURCE, login="orders", password="long enough"):
		"""harbor site copy-sqlite of a real file, up to the server, which is a stand-in"""
		self.file = self.system.path("/var/www/shop/umbraco/Data/orders.db")
		self.file.parent.mkdir(parents=True, exist_ok=True)
		self.file.unlink(missing_ok=True)
		connection = sqlite3.connect(self.file)
		connection.executescript(tables)
		connection.close()
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTION": json.dumps(target), "VNS_CONVERT_LOGIN_PASSWORD": password}), \
				mock.patch.object(convert, "create_database", return_value={"loaded": True}) as self.created, mock.patch.object(convert, "drop_server") as self.dropped:
			convert.copy_sqlite(self.system, "/var/www/shop/umbraco/Data/orders.db", "orders", login)

	def test_a_sites_own_sqlite_file_is_copied_and_left(self):
		self.copy()
		self.assertEqual(self.created.call_args.args[1:], ("mssql", SOURCE, "orders", "orders", "long enough"))
		self.assertEqual(self.converter.from_sqlite.call_args.args[1:4], ("mssql", {"loaded": True}, "orders"))
		self.assertTrue(self.converter.from_sqlite.call_args.kwargs["numbered"])
		self.assertTrue(self.file.is_file())
		self.assertNotIn("long enough", " ".join(self.system.said))

	def test_a_copy_needs_no_login(self):
		self.copy(login="", password="")
		self.assertEqual(self.created.call_args.args[1:], ("mssql", SOURCE, "orders", "", ""))
		self.assertIn("no login of its own yet", " ".join(self.system.said))
		for half in ({"login": ""}, {"password": ""}):
			with self.subTest(half), self.assertRaises(Stop):
				self.copy(**half)
			self.created.assert_not_called()

	def test_a_copy_with_nothing_in_it_or_that_fails_leaves_no_database(self):
		with self.assertRaises(Stop) as said:
			self.copy(tables="PRAGMA user_version = 1;")
		self.assertIn("no tables", str(said.exception))
		self.created.assert_not_called()
		with self.assertRaises(Stop):
			self.copy(tables="CREATE TABLE umbracoNode (id INTEGER);", target=TARGET)
		self.created.assert_not_called()
		self.converter.from_sqlite.side_effect = RuntimeError("the server said no")
		with self.assertRaises(Stop):
			self.copy()
		self.dropped.assert_called_once()

	def test_missing_tools_are_said_for_this_server_not_a_site(self):
		with mock.patch.object(convert, "need_tools", self.need_tools), \
				mock.patch.object(convert, "tools", return_value={"mssql": True, "postgres": False}), \
				mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE), "VNS_CONVERT_CONNECTION": json.dumps(TARGET)}), \
				self.assertRaises(Stop) as said:
			convert.convert_database(self.system, "shop", "server", "shop2")
		self.assertIn("which converts it", str(said.exception))
		self.assertNotIn("site", str(said.exception))

	def test_an_id_that_is_not_one_is_refused(self):
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE)}), self.assertRaises(Stop):
			convert.convert_database(self.system, "shop", "sqlite", "shop.sqlite.db", identifier="../../etc")

	def test_to_the_other_kind_of_server_with_its_own_login(self):
		created = {}
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE), "VNS_CONVERT_CONNECTION": json.dumps(TARGET),
		                                  "VNS_CONVERT_LOGIN_PASSWORD": "long enough"}), \
				mock.patch.object(convert, "create_database", side_effect=lambda system, engine, settings, database, login, password: created.update(
					engine=engine, database=database, login=login) or {"loaded": True}):
			convert.convert_database(self.system, "shop", "server", "shop2", "shop2")
		self.assertEqual(created, {"engine": "postgres", "database": "shop2", "login": "shop2"})
		args = self.converter.from_sqlite.call_args
		self.assertEqual(args.args[1:4], ("postgres", {"loaded": True}, "shop2"))
		self.assertNotIn("VNS_CONVERT_LOGIN_PASSWORD", os.environ)

	def test_a_login_of_its_own_is_a_choice(self):
		created = {}
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE), "VNS_CONVERT_CONNECTION": json.dumps(TARGET)}), \
				mock.patch.object(convert, "create_database", side_effect=lambda system, engine, settings, database, login, password: created.update(
					login=login, password=password) or {}):
			convert.convert_database(self.system, "shop", "server", "shop2")
		self.assertEqual(created, {"login": "", "password": ""})
		self.assertEqual(self.system.planned[1], "Create the database shop2 on pg.example.com")

	def test_postgresql_with_no_login_is_the_connection_s_own(self):
		pg = mock.Mock(query_json=mock.Mock(return_value=[]))
		self.converter.pg_admin.return_value = pg
		self.assertEqual(convert.create_database(self.system, "postgres", TARGET, "shop2", "", ""), TARGET)
		pg.create_database.assert_called_once_with(TARGET, "shop2")
		pg.create_login.assert_not_called()

	def test_microsoft_sql_server_with_no_login_makes_none(self):
		sql = mock.Mock(query_json=mock.Mock(return_value=[]), identifier=lambda name: f"[{name}]", literal=lambda text: f"'{text}'")
		self.converter.sql_admin.return_value = sql
		self.assertEqual(convert.create_database(self.system, "mssql", SOURCE, "shop2", "", ""), SOURCE)
		sql.create_restore_login.assert_not_called()
		self.assertEqual(sql.query_json.call_count, 1)

	def test_umbraco_is_not_put_on_postgresql(self):
		self.converter.to_sqlite = written(umbraco=True)
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE), "VNS_CONVERT_CONNECTION": json.dumps(TARGET),
		                                  "VNS_CONVERT_LOGIN_PASSWORD": "long enough"}), \
				mock.patch.object(convert, "create_database") as create, self.assertRaisesRegex(Stop, "Umbraco"):
			convert.convert_database(self.system, "shop", "server", "shop2", "shop2")
		create.assert_not_called()

	def test_a_load_that_fails_deletes_the_new_database(self):
		self.converter.from_sqlite.side_effect = RuntimeError("orders has 3 rows in SQLite and 2 in shop2")
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE), "VNS_CONVERT_CONNECTION": json.dumps(TARGET),
		                                  "VNS_CONVERT_LOGIN_PASSWORD": "long enough"}), \
				mock.patch.object(convert, "create_database", return_value={}), mock.patch.object(convert, "drop_server") as drop, \
				self.assertRaisesRegex(Stop, "orders has"):
			convert.convert_database(self.system, "shop", "server", "shop2", "shop2")
		self.assertEqual(drop.call_args.args[1:], ("postgres", TARGET, "shop2", "shop2"))

	def test_to_its_own_kind_is_copy(self):
		with mock.patch.dict(os.environ, {"VNS_CONVERT_SOURCE": json.dumps(SOURCE), "VNS_CONVERT_CONNECTION": json.dumps({**TARGET, "engine": "mssql"}),
		                                  "VNS_CONVERT_LOGIN_PASSWORD": "long enough"}), self.assertRaisesRegex(Stop, "Copy"):
			convert.convert_database(self.system, "shop", "server", "shop2", "shop2")


if __name__ == "__main__":
	unittest.main()


class ConvertAcross(unittest.TestCase):
	"""Convert on Harbor Master: each side by that server's Harbor with its own tools, the SQLite file carried between"""
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.system = Fake(self.temp.name)
		self.system.runs = []
		self.system.run = lambda *argv, **kwargs: self.system.runs.append((argv, kwargs)) or mock.Mock(ok=True)

	def test_read_on_one_carried_loaded_on_the_other(self):
		from harbor.server import servers
		remote, carried = [], []
		entries = {"linux-02": {"host": "10.0.0.16", "user": "root", "port": 22}, "linux-01": {"host": "10.0.0.17", "user": "root", "port": 22}}

		def ssh_run(argv, stdout=None, stdin=None, stderr=None):
			# The fetch writes the file it got; the send reads the file it carries
			if stdout is not None:
				stdout.write(b"sqlite bytes")
			if stdin is not None:
				carried.append(stdin.read())
			return mock.Mock(returncode=0, stderr=b"")
		with mock.patch.object(servers, "server", side_effect=lambda system, name: entries[name]), \
				mock.patch.object(servers, "remote", side_effect=lambda system, entry, command, input=None, check=True, capture=True: remote.append((entry["host"], command, input)) or mock.Mock(ok=True)), \
				mock.patch.object(servers, "ssh", return_value=["ssh"]), mock.patch("subprocess.run", side_effect=ssh_run), \
				mock.patch.dict(os.environ, {"VNS_CONVERT_LOGIN_PASSWORD": "long enough"}):
			convert.convert_across(self.system, "posttest", "linux-02", "abc123", "linux-01", "", "mssql", "1433", "posttest", "posttest")
		self.assertEqual(self.system.planned, ["Read posttest on linux-02", "Carry it to linux-01", "Load it into posttest on linux-01"])
		read, load = remote[0], remote[1]
		self.assertEqual(read[0], "10.0.0.16")
		self.assertIn("convert-side read", read[1].replace("'", ""))
		self.assertIn("--connection abc123", read[1].replace("'", ""))
		self.assertEqual(load[0], "10.0.0.17")
		self.assertIn("--engine mssql --port 1433", load[1].replace("'", ""))
		# The password on its stdin there, never on its command line
		self.assertEqual(load[2], "long enough\n")
		self.assertNotIn("long enough", load[1])
		self.assertEqual(carried, [b"sqlite bytes"])
		# Its file deleted on both servers after
		self.assertEqual([host for host, command, _ in remote[2:] if command.startswith("rm -f /var/lib/harbor/convert-incoming/")], ["10.0.0.16", "10.0.0.17"])

	def test_a_side_that_fails_stops_it(self):
		from harbor.server import servers
		with mock.patch.object(servers, "server", return_value={"host": "10.0.0.16", "user": "root", "port": 22}), \
				mock.patch.object(servers, "remote", return_value=mock.Mock(ok=False)), self.assertRaisesRegex(Stop, "could not be read on linux-02"):
			convert.convert_across(self.system, "posttest", "linux-02", "abc123", "linux-01", "", "mssql", "1433", "posttest")


class ConvertSide(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		self.system = Fake(self.temp.name)
		self.converter = mock.Mock(to_sqlite=written(), from_sqlite=mock.Mock(return_value={"tables": 1, "rows": 0}))
		for patch in (mock.patch.object(convert, "converter", return_value=self.converter), mock.patch.object(convert, "need_tools"),
		              mock.patch.object(convert, "side_connection", return_value={"engine": "mssql", "host": "localhost"})):
			patch.start()
			self.addCleanup(patch.stop)
		self.path = "/var/lib/harbor/convert-incoming/0123.sqlite.db"

	def test_only_a_conversion_s_file(self):
		with self.assertRaises(Stop):
			convert.convert_side(self.system, "read", "/etc/passwd", "shop", "abc")

	def test_load_makes_it_and_deletes_the_file(self):
		convert.convert_side(self.system, "read", self.path, "shop", "abc")
		# What SQLite leaves beside it goes too (it was left on linux-01)
		self.system.path(self.path + "-wal").write_text("")
		with mock.patch.object(convert, "create_database", return_value={"loaded": True}) as create:
			convert.convert_side(self.system, "load", self.path, "shop2", engine="mssql", port="1433")
		self.assertEqual(create.call_args.args[3:5], ("shop2", ""))
		self.assertFalse(self.system.path(self.path).exists())
		self.assertFalse(self.system.path(self.path + "-wal").exists())

	def test_its_own_server_by_engine_and_port(self):
		mock.patch.stopall()
		with mock.patch("harbor.sql.server.own_connection_items", return_value=[{"engine": "postgres", "port": 5432, "password": "x", "host": "localhost"}]):
			self.assertEqual(convert.side_connection(self.system, engine="postgres", port="5432")["engine"], "postgres")
			with self.assertRaises(Stop):
				convert.side_connection(self.system, engine="mssql", port="1433")
