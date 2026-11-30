"""A site's database converted (phase 11): the site's connection string found and changed in place, the rest of its
settings as they were, and put back when a step fails"""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from harbor.core.system import Stop
from harbor.sites import convert

APPSETTINGS = """{
  // Umbraco's own
  "$schema": "appsettings-schema.json",
  "ConnectionStrings": {
    "umbracoDbDSN": "Data Source=|DataDirectory|/Umbraco.sqlite.db;Cache=Shared;Foreign Keys=True;Pooling=True",
    "umbracoDbDSN_ProviderName": "Microsoft.Data.Sqlite"
  },
  "Umbraco": { "CMS": { "Global": { "Id": "x" } } },
}
"""


class Fake:
	def __init__(self, root):
		self.root = Path(root)
		self.runs, self.steps, self.said = [], [], []

	def path(self, absolute):
		return self.root / str(absolute).lstrip("/")

	def run(self, *argv, check=True, capture=False, **kwargs):
		self.runs.append(argv)
		return mock.Mock(ok=True, stdout="", stderr="")

	def plan(self, steps):
		self.planned = steps

	def step(self, text):
		self.steps.append(text)

	def say(self, text):
		self.said.append(text)

	warn = say

	def sleep(self, seconds):
		pass


class Site(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.system = Fake(self.temp.name)
		self.folder = "/var/www/example.com/_test"
		folder = self.system.path(self.folder)
		(folder / "umbraco/Data").mkdir(parents=True)
		with sqlite3.connect(folder / "umbraco/Data/Umbraco.sqlite.db") as connection:
			connection.execute("PRAGMA journal_mode = WAL")
			connection.execute("CREATE TABLE umbracoNode (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT)")
			connection.execute("INSERT INTO umbracoNode (text) VALUES ('Home')")
		connection.close()
		(folder / "appsettings.json").write_text(APPSETTINGS)
		(folder / "appsettings.Production.json").write_text('{\n\t"Logging": {}\n}\n')
		service = self.system.path("/etc/systemd/system/example.com-test.service")
		service.parent.mkdir(parents=True)
		service.write_text(f"[Service]\nWorkingDirectory={self.folder}\nExecStart=/usr/bin/dotnet Site.dll --urls http://localhost:5123\n")

	def tearDown(self):
		self.temp.cleanup()


class FindTests(Site):
	def test_the_sites_sqlite_connection_and_file(self):
		folder, text = convert.working_folder(self.system, "example.com-test")
		self.assertEqual(folder, self.folder)
		self.assertEqual(convert.port_of(text), 5123)
		self.assertTrue(convert.is_umbraco(self.system, folder))
		entry = convert.site_connection(self.system, folder)
		self.assertEqual((entry["key"], entry["engine"], entry["files"]), ("umbracoDbDSN", "sqlite", ["appsettings.json"]))
		self.assertEqual(convert.sqlite_file(self.system, folder, entry["value"], True), self.folder + "/umbraco/Data/Umbraco.sqlite.db")

	def test_a_service_that_sets_its_own_connection_is_left_alone(self):
		service = self.system.path("/etc/systemd/system/example.com-test.service")
		service.write_text(service.read_text() + "Environment=ConnectionStrings__umbracoDbDSN=Server=x\n")
		with self.assertRaisesRegex(Stop, "sets a connection string itself"):
			convert.working_folder(self.system, "example.com-test")

	def test_a_file_outside_the_site_is_refused(self):
		with self.assertRaisesRegex(Stop, "outside"):
			convert.sqlite_file(self.system, self.folder, "Data Source=../../other/site.db", False)

	def test_describe(self):
		found = convert.describe(self.system, "example.com-test")
		self.assertEqual({key: found[key] for key in ("engine", "file", "umbraco", "convertible")},
		                 {"engine": "sqlite", "file": "umbraco/Data/Umbraco.sqlite.db", "umbraco": True, "convertible": True})


class ChangeTests(Site):
	def test_changed_in_place_with_the_provider(self):
		text = self.system.path(self.folder + "/appsettings.json").read_text()
		changed = convert.change_text(text, "umbracoDbDSN", 'Server=localhost,1433;Database=site;User Id=site;Password="a;b";', "Microsoft.Data.SqlClient")
		self.assertIn("// Umbraco's own", changed)
		self.assertIn('"umbracoDbDSN": "Server=localhost,1433;Database=site;User Id=site;Password=\\"a;b\\";"', changed)
		self.assertIn('"umbracoDbDSN_ProviderName": "Microsoft.Data.SqlClient"', changed)
		self.assertTrue(changed.endswith('"Umbraco": { "CMS": { "Global": { "Id": "x" } } },\n}\n'))

	def test_a_provider_is_added_after_its_connection(self):
		text = '{\n\t"ConnectionStrings": {\n\t\t"Default": "Data Source=app.db",\n\t\t"Other": "x"\n\t}\n}\n'
		changed = convert.change_text(text, "Default", "Host=db;Database=app", "Npgsql")
		self.assertEqual(changed, '{\n\t"ConnectionStrings": {\n\t\t"Default": "Host=db;Database=app",\n\t\t"Default_ProviderName": "Npgsql",\n'
		                          '\t\t"Other": "x"\n\t}\n}\n')

	def test_change_and_put_back(self):
		path = self.system.path(self.folder + "/appsettings.json")
		os.chmod(path, 0o640)
		entry = convert.site_connection(self.system, self.folder)
		before = convert.change_settings(self.system, self.folder, entry, "Server=x;Database=y", lambda old: "Microsoft.Data.SqlClient")
		self.assertIn('"umbracoDbDSN": "Server=x;Database=y"', path.read_text())
		self.assertEqual(path.stat().st_mode & 0o777, 0o640)
		convert.put_back(self.system, self.folder, before)
		self.assertEqual(path.read_text(), APPSETTINGS)

	def test_connection_strings(self):
		settings = {"host": ".", "port": 1433, "trust_certificate": True}
		self.assertEqual(convert.mssql_string(settings, "site", "site_user", "p;w"),
		                 'Server=localhost,1433;Database=site;User Id=site_user;Password="p;w";TrustServerCertificate=True;')
		self.assertEqual(convert.postgres_string({"host": "db.example.com", "port": 5432}, "app", "app", "pw"),
		                 "Host=db.example.com;Port=5432;Database=app;Username=app;Password=pw;SSL Mode=Prefer")
		self.assertEqual(convert.sqlite_string(self.folder, self.folder + "/umbraco/Data/Umbraco-2.sqlite.db", True),
		                 "Data Source=|DataDirectory|/Umbraco-2.sqlite.db;Cache=Shared;Foreign Keys=True;Pooling=True")
		self.assertEqual(convert.sqlite_string(self.folder, self.folder + "/App_Data/app.sqlite.db", False), "Data Source=App_Data/app.sqlite.db")


class ConvertTests(Site):
	def run_convert(self, failing=None, **kwargs):
		environment = {"VNS_CONVERT_CONNECTION": json.dumps({"id": "c1", "host": ".", "port": 1433, "username": "sa", "password": "x"}),
		               "VNS_CONVERT_LOGIN_PASSWORD": "a long password"}
		fake_sql = mock.Mock(query_json=mock.Mock(return_value=[]), literal=lambda text: "'" + text + "'", identifier=lambda text: "[" + text + "]")
		self.fake_sql = fake_sql
		fake_convert = mock.Mock(sql_admin=mock.Mock(return_value=fake_sql))
		fake_convert.from_sqlite.side_effect = failing or (lambda *args, **kw: {"tables": 3, "rows": 9})
		with mock.patch.dict(os.environ, environment), mock.patch.object(convert, "converter", return_value=fake_convert), \
				mock.patch.object(convert, "responds", return_value=(True, "")):
			convert.convert_site(self.system, "example.com-test", "mssql", database="site", login="site_user", **kwargs)
		return fake_sql

	def test_to_sql_server(self):
		fake_sql = self.run_convert()
		self.assertEqual(self.system.steps, ["Create the database site and its login site_user on Microsoft SQL Server", "Stop example.com-test",
		                                     "Convert Umbraco.sqlite.db to site", "Change the connection string",
		                                     "Start example.com-test on Microsoft SQL Server"])
		fake_sql.create_restore_login.assert_called_once_with(mock.ANY, "site", "site_user", "a long password")
		text = self.system.path(self.folder + "/appsettings.json").read_text()
		self.assertIn('"umbracoDbDSN": "Server=localhost,1433;Database=site;User Id=site_user;Password=\\"a long password\\";TrustServerCertificate=True;"', text)
		self.assertIn('"umbracoDbDSN_ProviderName": "Microsoft.Data.SqlClient"', text)
		# Kept whole as .bak, so a conversion back has its name free and Roll back takes it again
		data = self.system.path(self.folder + "/umbraco/Data")
		names = sorted(path.name for path in data.iterdir())
		self.assertEqual(len(names), 1)
		self.assertRegex(names[0], r"^Umbraco\.sqlite\.db\.\d{8}-\d{6}\.bak$")
		with sqlite3.connect(data / names[0]) as connection:
			self.assertEqual(connection.execute("SELECT text FROM umbracoNode").fetchall(), [("Home",)])
		connection.close()
		kept = convert.records(self.system)
		self.assertEqual(kept[0]["from"], {"engine": "sqlite", "path": self.folder + "/umbraco/Data/Umbraco.sqlite.db",
		                                   "backup": self.folder + "/umbraco/Data/" + names[0]})
		self.assertEqual(kept[0]["to"]["database"], "site")
		self.assertNotIn("password", json.dumps(kept))

	def test_a_failed_conversion_puts_the_site_back(self):
		def fail(*args, **kwargs):
			raise RuntimeError("umbracoNode has 2 rows in SQLite and 0 in site")
		with self.assertRaisesRegex(Stop, "umbracoNode"):
			self.run_convert(failing=fail)
		self.assertEqual(self.system.path(self.folder + "/appsettings.json").read_text(), APPSETTINGS)
		self.assertTrue(self.system.path(self.folder + "/umbraco/Data/Umbraco.sqlite.db").is_file())
		self.assertIn(("systemctl", "start", "example.com-test.service"), self.system.runs)
		self.assertIn("DROP DATABASE [site]", self.fake_sql.execute.call_args_list[-1][0][1])
		self.assertIn("DROP LOGIN [site_user]", self.fake_sql.execute.call_args_list[-1][0][1])
		self.assertEqual(convert.records(self.system), [])

	def test_umbraco_never_to_postgresql(self):
		environment = {"VNS_CONVERT_CONNECTION": json.dumps({"engine": "postgres", "host": ".", "username": "postgres", "password": "x"}),
		               "VNS_CONVERT_LOGIN_PASSWORD": "a long password"}
		with mock.patch.dict(os.environ, environment), self.assertRaisesRegex(Stop, "Umbraco does not run on PostgreSQL"):
			convert.convert_site(self.system, "example.com-test", "postgres", database="site", login="site_user")

	def rollback(self):
		fake_convert = mock.Mock(sql_admin=mock.Mock(return_value=self.fake_sql))
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTION": json.dumps({"host": ".", "port": 1433, "username": "sa", "password": "x"})}), \
				mock.patch.object(convert, "converter", return_value=fake_convert), mock.patch.object(convert, "responds", return_value=(True, "")):
			convert.rollback_to(self.system, convert.records(self.system)[0]["id"])

	def test_roll_back(self):
		"""The site back on its SQLite file with the settings it had, the new database and login deleted"""
		self.run_convert()
		self.rollback()
		self.assertEqual(self.system.path(self.folder + "/appsettings.json").read_text(), APPSETTINGS)
		self.assertEqual(sorted(path.name for path in self.system.path(self.folder + "/umbraco/Data").iterdir()), ["Umbraco.sqlite.db"])
		dropped = self.fake_sql.execute.call_args_list[-1][0][1]
		self.assertIn("DROP DATABASE [site]", dropped)
		self.assertIn("DROP LOGIN [site_user]", dropped)
		self.assertEqual(convert.records(self.system), [])
		self.assertEqual(self.system.steps[-4], "Put the connection string back")
		self.assertRegex(self.system.steps[-3], r"^Umbraco\.sqlite\.db\.\d{8}-\d{6}\.bak is Umbraco\.sqlite\.db again$")
		self.assertEqual(self.system.steps[-2:], ["Start example.com-test on Umbraco.sqlite.db", "Delete site"])

	def test_roll_back_a_conversion_from_before_the_settings_were_kept(self):
		self.run_convert()
		items = convert.records(self.system)
		del items[0]["previous"]
		# Nor was the file set aside then
		del items[0]["from"]["backup"]
		os.rename(self.system.path(items[0]["from"]["path"] + ".bak").parent / next(
			path.name for path in self.system.path(self.folder + "/umbraco/Data").iterdir()), self.system.path(items[0]["from"]["path"]))
		convert.write_json(self.system.path(convert.RECORD), items)
		self.rollback()
		text = self.system.path(self.folder + "/appsettings.json").read_text()
		self.assertIn('"umbracoDbDSN": "Data Source=|DataDirectory|/Umbraco.sqlite.db;Cache=Shared;Foreign Keys=True;Pooling=True"', text)
		self.assertIn('"umbracoDbDSN_ProviderName": "Microsoft.Data.Sqlite"', text)

	def test_nothing_to_roll_back_when_the_site_moved_on(self):
		self.run_convert()
		convert.put_back(self.system, self.folder, {"appsettings.json": APPSETTINGS.encode()})
		with self.assertRaisesRegex(Stop, "nothing to roll back"):
			self.rollback()

	def test_each_conversion_keeps_its_own_file(self):
		"""SQLite to SQL Server and back, twice: two files kept, each by when, and rolled back one after the other to the first"""
		data = self.system.path(self.folder + "/umbraco/Data")
		with mock.patch.object(convert.time, "strftime", return_value="20261125-120000"):
			self.run_convert()
			self.assertTrue((data / "Umbraco.sqlite.db.20261125-120000.bak").is_file())
			# As a conversion back makes it: a new file of the same name, the site on it again
			(data / "Umbraco.sqlite.db").write_bytes((data / "Umbraco.sqlite.db.20261125-120000.bak").read_bytes())
			convert.put_back(self.system, self.folder, {"appsettings.json": APPSETTINGS.encode()})
			items = convert.records(self.system)
			convert.write_json(self.system.path(convert.RECORD), items)
			self.run_convert()
		self.assertEqual(sorted(path.name for path in data.iterdir()), ["Umbraco.sqlite.db.20261125-120000-2.bak", "Umbraco.sqlite.db.20261125-120000.bak"])
		self.assertEqual(len(convert.records(self.system)), 2)

	def three_conversions(self):
		"""SQLite to SQL Server (site), back to SQLite, to SQL Server again (site1): the site on site1, the original
		kept as A.bak and the SQLite of the second as C.bak"""
		data = self.system.path(self.folder + "/umbraco/Data")
		original = data / "Umbraco.sqlite.db"
		os.rename(original, data / "Umbraco.sqlite.db.A.bak")
		(data / "Umbraco.sqlite.db.C.bak").write_bytes(b"second")
		sqlite_path, server = self.folder + "/umbraco/Data/Umbraco.sqlite.db", 'Server=localhost,1433;Database=site;User Id=site;Password=pw;TrustServerCertificate=True;'
		self.system.path(self.folder + "/appsettings.json").write_text(APPSETTINGS.replace(
			"Data Source=|DataDirectory|/Umbraco.sqlite.db;Cache=Shared;Foreign Keys=True;Pooling=True", server.replace("site;", "site1;", 1)).replace(
			"Microsoft.Data.Sqlite", "Microsoft.Data.SqlClient"))
		sqlite_value = {"appsettings.json": {"value": "Data Source=|DataDirectory|/Umbraco.sqlite.db;Cache=Shared;Foreign Keys=True;Pooling=True", "provider": "Microsoft.Data.Sqlite"}}
		items = [
			{"id": "one", "at": 1, "from": {"engine": "sqlite", "path": sqlite_path, "backup": sqlite_path + ".A.bak"}, "previous": sqlite_value,
			 "to": {"engine": "mssql", "database": "site", "login": "site", "connection": "c"}},
			{"id": "two", "at": 2, "from": {"engine": "mssql", "database": "site", "connection": "c"},
			 "previous": {"appsettings.json": {"value": server, "provider": "Microsoft.Data.SqlClient"}}, "to": {"engine": "sqlite", "path": sqlite_path}},
			{"id": "three", "at": 3, "from": {"engine": "sqlite", "path": sqlite_path, "backup": sqlite_path + ".C.bak"}, "previous": sqlite_value,
			 "to": {"engine": "mssql", "database": "site1", "login": "site1", "connection": "c"}}]
		convert.write_json(self.system.path(convert.RECORD), [{**item, "unit": "example.com-test", "folder": self.folder, "key": "umbracoDbDSN"} for item in items])
		self.fake_sql = mock.Mock(literal=lambda text: "'" + text + "'", identifier=lambda text: "[" + text + "]")
		return data

	def test_roll_back_to_an_older_conversion_in_one_go(self):
		"""Back to the first SQL Server: nothing converted, the second's SQLite and site1 deleted, the original kept"""
		data = self.three_conversions()
		self.assertEqual([item["id"] for item in convert.chain(self.system, "two")], ["three", "two"])
		fake_convert = mock.Mock(sql_admin=mock.Mock(return_value=self.fake_sql))
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTIONS": json.dumps({"c": {"host": ".", "port": 1433, "username": "sa", "password": "x"}})}), \
				mock.patch.object(convert, "converter", return_value=fake_convert), mock.patch.object(convert, "responds", return_value=(True, "")):
			convert.rollback_to(self.system, "two")
		fake_convert.from_sqlite.assert_not_called()
		fake_convert.to_sqlite.assert_not_called()
		self.assertIn('"umbracoDbDSN": "Server=localhost,1433;Database=site;', self.system.path(self.folder + "/appsettings.json").read_text())
		self.assertEqual(sorted(path.name for path in data.iterdir()), ["Umbraco.sqlite.db.A.bak"])
		dropped = [call[0][1] for call in self.fake_sql.execute.call_args_list]
		self.assertEqual(len(dropped), 1)
		self.assertIn("DROP DATABASE [site1]", dropped[0])
		self.assertEqual([item["id"] for item in convert.records(self.system)], ["one"])
		self.assertEqual(self.system.steps, ["Stop example.com-test", "Put the connection string back", "Start example.com-test on site",
		                                     "Delete Umbraco.sqlite.db.C.bak", "Delete site1"])

	def test_roll_back_to_the_original_in_one_go(self):
		data = self.three_conversions()
		fake_convert = mock.Mock(sql_admin=mock.Mock(return_value=self.fake_sql))
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTIONS": json.dumps({"c": {"host": ".", "port": 1433, "username": "sa", "password": "x"}})}), \
				mock.patch.object(convert, "converter", return_value=fake_convert), mock.patch.object(convert, "responds", return_value=(True, "")):
			convert.rollback_to(self.system, "one")
		self.assertIn("Umbraco.sqlite.db;Cache=Shared", self.system.path(self.folder + "/appsettings.json").read_text())
		self.assertEqual(sorted(path.name for path in data.iterdir()), ["Umbraco.sqlite.db"])
		with sqlite3.connect(data / "Umbraco.sqlite.db") as connection:
			self.assertEqual(connection.execute("SELECT text FROM umbracoNode").fetchall(), [("Home",)])
		connection.close()
		dropped = " ".join(call[0][1] for call in self.fake_sql.execute.call_args_list)
		self.assertIn("DROP DATABASE [site1]", dropped)
		self.assertIn("DROP DATABASE [site]", dropped)
		self.assertEqual(len(self.fake_sql.execute.call_args_list), 2)
		self.assertEqual(convert.records(self.system), [])

	def test_roll_back_two_from_sqlite_to_the_original(self):
		"""SQLite to SQL Server and back: the site on a new Umbraco.sqlite.db, which goes for the original to take its name"""
		data = self.three_conversions()
		items = [item for item in convert.records(self.system) if item["id"] != "three"]
		convert.write_json(self.system.path(convert.RECORD), items)
		(data / "Umbraco.sqlite.db.C.bak").rename(data / "Umbraco.sqlite.db")
		convert.put_back(self.system, self.folder, {"appsettings.json": APPSETTINGS.encode()})
		fake_convert = mock.Mock(sql_admin=mock.Mock(return_value=self.fake_sql))
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTIONS": json.dumps({"c": {"host": ".", "port": 1433, "username": "sa", "password": "x"}})}), \
				mock.patch.object(convert, "converter", return_value=fake_convert), mock.patch.object(convert, "responds", return_value=(True, "")):
			convert.rollback_to(self.system, "one")
		self.assertEqual(sorted(path.name for path in data.iterdir()), ["Umbraco.sqlite.db"])
		with sqlite3.connect(data / "Umbraco.sqlite.db") as connection:
			self.assertEqual(connection.execute("SELECT text FROM umbracoNode").fetchall(), [("Home",)])
		connection.close()
		self.assertEqual(convert.records(self.system), [])

	def test_a_failed_start_deletes_nothing(self):
		data = self.three_conversions()
		before = self.system.path(self.folder + "/appsettings.json").read_text()
		fake_convert = mock.Mock(sql_admin=mock.Mock(return_value=self.fake_sql))
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTIONS": json.dumps({"c": {"host": ".", "port": 1433, "username": "sa", "password": "x"}})}), \
				mock.patch.object(convert, "converter", return_value=fake_convert), mock.patch.object(convert, "responds", return_value=(False, "HTTP 500")), \
				self.assertRaisesRegex(Stop, "HTTP 500"):
			convert.rollback_to(self.system, "one")
		self.assertEqual(self.system.path(self.folder + "/appsettings.json").read_text(), before)
		self.assertEqual(sorted(path.name for path in data.iterdir()), ["Umbraco.sqlite.db.A.bak", "Umbraco.sqlite.db.C.bak"])
		self.fake_sql.execute.assert_not_called()
		self.assertEqual(len(convert.records(self.system)), 3)

	def test_a_name_taken_again_stops_the_roll_back(self):
		self.run_convert()
		self.system.path(self.folder + "/umbraco/Data/Umbraco.sqlite.db").write_bytes(b"another")
		with self.assertRaisesRegex(Stop, "cannot take its name back"):
			self.rollback()
		self.assertEqual(self.system.path(self.folder + "/umbraco/Data/Umbraco.sqlite.db").read_bytes(), b"another")

	def test_the_old_sqlite_file_is_deleted_only_when_asked_and_not_in_use(self):
		self.run_convert()
		identifier = convert.records(self.system)[0]["id"]
		convert.delete_old(self.system, identifier)
		self.assertEqual(list(self.system.path(self.folder + "/umbraco/Data").iterdir()), [])
		self.assertEqual(convert.records(self.system), [])

	def test_kept_says_what_each_needs_and_which_server(self):
		self.run_convert()
		found = convert.kept(self.system)
		self.assertEqual(len(found), 1)
		item = found[0]
		self.assertTrue(item["rollback"] and item["exists"] and item["original"])
		self.assertEqual(item["deletes"], ["site"])
		# The server a rollback deletes from, by its host and port too: another server's Harbor matches its own connection
		self.assertEqual(item["servers"], [{"engine": "mssql", "connection": "c1", "host": ".", "port": 1433,
		                                    "database": "site", "login": "site_user"}])
		self.assertIsNone(item["server"])
		self.assertEqual(convert.kept(self.system, {"other.example.com"}), [])
		overview = convert.overview(self.system, ["example.com-test"])
		self.assertEqual(overview["sites"][0]["engine"], "mssql")
		self.assertNotIn("folder", overview["sites"][0])
		self.assertEqual(len(overview["kept"]), 1)

	def test_a_deleted_sites_conversions_are_forgotten(self):
		self.run_convert()
		self.assertEqual(convert.forget_gone(self.system), 0)
		import shutil
		shutil.rmtree(self.system.path(self.folder))
		self.system.path("/etc/systemd/system/example.com-test.service").unlink()
		self.assertEqual(convert.kept(self.system), [])
		self.assertEqual(convert.records(self.system), [])

	def test_a_site_made_again_in_the_same_folder_has_not_the_old_ones_conversions(self):
		self.run_convert()
		# Deleted and made again (its folder and service there again), without the file the old one kept
		for path in self.system.path(self.folder + "/umbraco/Data").glob("*.bak"):
			path.unlink()
		self.assertEqual(convert.kept(self.system), [])


MSSQL_SETTINGS = """{
  "ConnectionStrings": {
    "umbracoDbDSN": "Server=old.example.com,1433;Database=site;User Id=site_user;Password=old secret;TrustServerCertificate=True;",
    "umbracoDbDSN_ProviderName": "Microsoft.Data.SqlClient"
  },
  "Umbraco": { "CMS": { "Global": { "Id": "x" } } }
}
"""


class MoveTests(Site):
	"""A site's database moved to another server of its kind: the connection string follows, the old one is kept"""
	def setUp(self):
		super().setUp()
		self.system.path(self.folder + "/appsettings.json").write_text(MSSQL_SETTINGS)

	def move(self, failing=None, **kwargs):
		environment = {"VNS_CONVERT_CONNECTION": json.dumps({"id": "new", "host": "new.example.com", "port": 1433, "username": "sa", "password": "x"}),
		               "VNS_CONVERT_SOURCE": json.dumps({"id": "old", "host": "old.example.com", "port": 1433, "username": "sa", "password": "y"}),
		               "VNS_CONVERT_LOGIN_PASSWORD": "a long password"}
		with mock.patch.dict(os.environ, environment), mock.patch.object(convert, "move_database", side_effect=failing) as moved, \
				mock.patch.object(convert, "need_tools"), mock.patch.object(convert, "drop_server") as drop, \
				mock.patch.object(convert, "drop_old") as old, mock.patch.object(convert, "responds", return_value=(True, "")):
			try:
				convert.move_site(self.system, "example.com-test", "site", **kwargs)
			finally:
				self.moved, self.dropped, self.old_dropped = moved, drop, old
		return moved

	def test_its_login_goes_along_by_its_name_and_password(self):
		moved = self.move(keep_login=True)
		self.assertEqual(moved.call_args.args[4:], ("site", "site", "site_user", "old secret"))
		text = self.system.path(self.folder + "/appsettings.json").read_text()
		self.assertIn("Server=new.example.com,1433;Database=site;User Id=site_user;Password=\\\"old secret\\\"", text)
		# Nothing kept: the old one is deleted once the site runs on the new one (a move back is a move)
		self.assertEqual(convert.records(self.system), [])
		self.assertEqual(self.old_dropped.call_args.args[2:], ({"id": "old", "host": "old.example.com", "port": 1433, "username": "sa", "password": "y"}, "site"))
		# Nothing of it is left there: its backups go too
		self.assertEqual(self.old_dropped.call_args.kwargs, {"backups": True})

	def test_its_conversions_find_it_where_it_is_now(self):
		# Converted from SQLite before, onto the old server: a roll back to that deletes the database where it is now
		convert.record(self.system, {"id": "a" * 32, "unit": "example.com-test", "folder": self.folder, "key": "umbracoDbDSN", "at": 1,
		                             "from": {"engine": "sqlite", "path": self.folder + "/umbraco/Data/Umbraco.sqlite.db"},
		                             "to": {"engine": "mssql", "connection": "old", "host": "old.example.com", "port": 1433, "database": "site", "login": "site_user"}})
		self.move(keep_login=True)
		moved = convert.records(self.system)[0]["to"]
		self.assertEqual((moved["host"], moved["connection"], moved["database"]), ("new.example.com", "new", "site"))

	def test_a_new_login(self):
		moved = self.move(login="site_new")
		self.assertEqual(moved.call_args.args[6:], ("site_new", "a long password"))

	def test_a_failed_start_puts_it_back_and_deletes_the_new_one(self):
		with mock.patch.object(convert, "start_and_check", side_effect=Stop("did not start")), self.assertRaises(Stop):
			self.move(keep_login=True)
		self.assertEqual(self.system.path(self.folder + "/appsettings.json").read_text(), MSSQL_SETTINGS)
		self.assertTrue(self.dropped.called)
		self.assertFalse(self.old_dropped.called)
		self.assertEqual(convert.records(self.system), [])

	def test_never_to_another_kind(self):
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTION": json.dumps({"host": "pg.example.com", "username": "a", "password": "b", "engine": "postgres"}),
		                                  "VNS_CONVERT_SOURCE": json.dumps({"host": "old.example.com", "username": "a", "password": "b"})}), \
				self.assertRaisesRegex(Stop, "Convert changes its kind"):
			convert.move_site(self.system, "example.com-test", "site", keep_login=True)


class RemoteTests(unittest.TestCase):
	"""A site's environment on another server: converted there by its own Harbor, the secrets on its stdin"""
	def test_secrets_go_on_stdin_never_on_the_command_line(self):
		system = mock.Mock()
		system.run.return_value = mock.Mock(ok=True)
		environment = mock.Mock(LOCAL_PATH="", windows=False, PASSWORD="", USER="root", IP="prod.example.com", SSH_PORT="22")
		secrets = {"VNS_CONVERT_CONNECTION": json.dumps({"host": "sql.example.com", "password": "server secret"}),
		           "VNS_CONVERT_LOGIN_PASSWORD": "login secret", "HARBOR_PROGRESS": "json"}
		with mock.patch.dict(os.environ, secrets), \
				mock.patch("harbor.environments.remote.remote_environment", return_value=(None, environment)), \
				mock.patch.object(convert, "_relay", return_value=False):
			convert.remote(system, "example.com", "prod", "convert", ["example.com", "mssql", "--by", "Jane Doe", "--database", "site"])
			self.assertNotIn("VNS_CONVERT_LOGIN_PASSWORD", os.environ)
		argv, kwargs = system.run.call_args.args, system.run.call_args.kwargs
		self.assertEqual(argv[-2], "root@prod.example.com")
		self.assertNotIn("secret", " ".join(argv))
		self.assertIn("'Jane Doe'", argv[-1])
		self.assertIn("HARBOR_PROGRESS=json", argv[-1])
		lines = kwargs["input"].split("\n")
		self.assertEqual(json.loads(lines[0])["password"], "server secret")
		self.assertEqual(lines[1:3], ["", "login secret"])

	def relay(self, tools_there, failing=None):
		"""A conversion to Microsoft SQL Server of a site on a server without its tools: what runs where"""
		environment = mock.Mock(LOCAL_PATH="", windows=False, PASSWORD="", USER="root", IP="prod.example.com", SSH_PORT="22")
		system = mock.Mock()
		calls = self.calls = []
		info = {"sites": [{"unit": "example.com", "engine": "sqlite", "umbraco": True, "file": "umbraco/Data/Umbraco.sqlite.db"}],
		        "kept": [], "tools": {"mssql": tools_there}}
		def remote_json(system, environment, parts, values=("", "", "")):
			calls.append(("json", parts[1:3]))
			return info if parts[1] == "convert-info" else {"path": "/var/www/example.com/umbraco/Data/Umbraco.sqlite.db", "running": True, "umbraco": True, "key": "umbracoDbDSN"}
		def remote_run(system, environment, parts, values=("", "", ""), progress=True, capture=False):
			calls.append(("run", parts[1:3], values))
			return mock.Mock(ok=True, returncode=0)
		fake = mock.Mock()
		fake.from_sqlite.side_effect = failing or (lambda *args, **kwargs: {"tables": 3, "rows": 9})
		secrets = {"VNS_CONVERT_CONNECTION": json.dumps({"id": "c1", "host": "10.0.0.1", "port": 1433, "username": "sa", "password": "server secret"}),
		           "VNS_CONVERT_LOGIN_PASSWORD": "login secret"}
		with mock.patch.dict(os.environ, secrets), \
				mock.patch("harbor.environments.remote.remote_environment", return_value=(None, environment)), \
				mock.patch.object(convert, "_remote_json", side_effect=remote_json), mock.patch.object(convert, "_remote_run", side_effect=remote_run), \
				mock.patch.object(convert, "_fetch") as fetch, mock.patch.object(convert, "_here", return_value=True), \
				mock.patch.object(convert, "create_database", return_value={"host": "10.0.0.1"}) as create, \
				mock.patch.object(convert, "drop_server") as drop, mock.patch.object(convert, "converter", return_value=fake):
			try:
				convert.remote(system, "example.com", "prod", "convert",
				               ["example.com", "mssql", "--by", "Jane", "--database", "site", "--login", "site", "--key", "umbracoDbDSN"])
			finally:
				self.created, self.dropped, self.fetched, self.loaded = create.called, drop.called, fetch.called, fake.from_sqlite.called
		return calls

	def test_converted_there_when_it_has_the_tools(self):
		calls = self.relay(True)
		self.assertEqual([call[1] for call in calls], [("convert-info", "example.com"), ("convert", "example.com")])
		self.assertFalse(self.created)

	def test_the_data_converted_here_when_that_server_has_not_the_tools(self):
		calls = self.relay(False)
		self.assertEqual([call[1] for call in calls], [("convert-info", "example.com"), ("convert-relay", "prepare"), ("convert-relay", "finish")])
		self.assertTrue(self.created and self.fetched and self.loaded)
		self.assertFalse(self.dropped)
		# The login's password goes there on stdin, to be in its connection string
		self.assertEqual(calls[-1][2][2], "login secret")

	def test_a_failed_relay_deletes_the_new_database_and_starts_the_site_again(self):
		def fail(*args, **kwargs):
			raise RuntimeError("umbracoNode has 2 rows in SQLite and 0 in site")
		with self.assertRaises(Stop):
			self.relay(False, failing=fail)
		self.assertTrue(self.dropped)
		self.assertEqual(self.calls[-1][1], ("convert-relay", "resume"))

	def test_to_sqlite_converted_here_when_that_server_has_not_the_tools(self):
		environment = mock.Mock(LOCAL_PATH="", windows=False, PASSWORD="", USER="root", IP="prod.example.com", SSH_PORT="22")
		calls = []
		info = {"sites": [{"unit": "example.com", "engine": "mssql", "database": "site"}], "kept": [], "tools": {"mssql": False}}
		def remote_json(system, environment, parts, values=("", "", "")):
			calls.append(parts[1:3])
			return info if parts[1] == "convert-info" else {"running": True, "key": "umbracoDbDSN", "engine": "mssql", "database": "site"}
		def remote_run(system, environment, parts, values=("", "", ""), progress=True, capture=False):
			calls.append(parts[1:3])
			return mock.Mock(ok=True, returncode=0)
		fake = mock.Mock()
		fake.to_sqlite.return_value = {"tables": 3, "rows": 9}
		with mock.patch.dict(os.environ, {"VNS_CONVERT_CONNECTION": json.dumps({"host": "10.0.0.1", "username": "sa", "password": "x"})}), \
				mock.patch("harbor.environments.remote.remote_environment", return_value=(None, environment)), \
				mock.patch.object(convert, "_remote_json", side_effect=remote_json), mock.patch.object(convert, "_remote_run", side_effect=remote_run), \
				mock.patch.object(convert, "_send") as send, mock.patch.object(convert, "_here", return_value=True), \
				mock.patch.object(convert, "converter", return_value=fake):
			convert.remote(mock.Mock(), "example.com", "prod", "convert", ["example.com", "sqlite", "--by", "Jane"])
		self.assertEqual(calls, [("convert-info", "example.com"), ("convert-relay", "stop"), ("convert-relay", "sqlite")])
		self.assertTrue(send.called and fake.to_sqlite.called)

	def test_only_convert_actions(self):
		with self.assertRaises(Stop):
			convert.remote(mock.Mock(), "example.com", "prod", "delete", [])



class CarryBackupsTests(unittest.TestCase):
	"""Move's Take its backups along: a moved database's earlier backups to the new server's backup folder, by their names"""

	def test_its_backups_go_to_the_new_servers_folder_and_one_there_is_left(self):
		source = {"host": "10.0.0.21", "backup_directory": "/var/opt/mssql/backup"}
		target = {"host": "10.0.0.22", "backup_directory": "/var/opt/mssql/backup"}
		sql = mock.Mock()
		sql.backup_files_for_deletion.return_value = {"/var/opt/mssql/backup/shop_20261130.bak": [1, 2], "/var/opt/mssql/backup/shop_20261201.bak": [3, 4]}
		# The newer one is on the new server already
		sql.file_operation.side_effect = lambda settings, operation, files, skip_missing=False: {
			path: [5, 6] for path in files if path.endswith("20261201.bak")}
		system = mock.Mock()
		with mock.patch.object(convert, "converter", return_value=mock.Mock(sql_admin=mock.Mock(return_value=sql))), \
				mock.patch.object(convert, "_copy_backup") as copied:
			convert.carry_backups(system, "mssql", source, target, "shop")
		copied.assert_called_once_with(sql, source, "/var/opt/mssql/backup/shop_20261130.bak", target, "/var/opt/mssql/backup/shop_20261130.bak")
		# Given to SQL Server once it is there (it was root's, and its backup job could not write over it)
		self.assertIn(mock.call(target, "prepare_read", {"/var/opt/mssql/backup/shop_20261130.bak": []}), sql.file_operation.call_args_list)
		said = [call.args[0] for call in system.say.call_args_list]
		self.assertIn("shop_20261201.bak is on 10.0.0.22 already: left as it is", said)
		self.assertEqual(said[-1], "1 backup of shop on 10.0.0.22 now")

	def test_only_when_asked_and_its_step_says_so(self):
		source, target = {"host": "10.0.0.21"}, {"host": "10.0.0.22"}
		with mock.patch.dict(os.environ, {}, clear=False):
			os.environ.pop(convert.WITH_BACKUPS, None)
			self.assertFalse(convert.with_backups())
			self.assertEqual(convert._delete_step("shop", source, target), "Delete shop and its backups on 10.0.0.21")
		with mock.patch.dict(os.environ, {convert.WITH_BACKUPS: "1"}):
			self.assertTrue(convert.with_backups())
			self.assertEqual(convert._delete_step("shop", source, target), "Take shop's backups to 10.0.0.22 and delete shop on 10.0.0.21")

	def test_postgres_backups_are_not_taken(self):
		system = mock.Mock()
		with mock.patch.object(convert, "_copy_backup") as copied:
			convert.carry_backups(system, "postgres", {"host": "a"}, {"host": "b"}, "shop")
		copied.assert_not_called()
		self.assertIn("Microsoft SQL Server's only", system.warn.call_args.args[0])

if __name__ == "__main__":
	unittest.main()
