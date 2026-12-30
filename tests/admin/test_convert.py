"""Settings, Convert (phase 11): the task the admin starts for a site's database. The connection's password and the
new login's go in the task's environment, never on its command line, and only a site here is converted"""
import ast
import json
from pathlib import Path
import re
import unittest
from unittest import mock

import flask
from werkzeug.exceptions import BadRequest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "admin/app.py"


FUNCTIONS = ("convert_command", "convert_move_command", "convert_remote_unit", "convert_kept_item", "convert_connection", "convert_host",
             "same_host", "host_addresses", "borrowed_connection", "convert_settings", "keeps_its_databases", "refuse_closed")
# What a name resolves to in these tests: sql-01 is 10.0.0.21, sql-03 (a server in Servers) 10.0.0.23
RESOLVED = {"sql-01": "10.0.0.21", "sql-03": "10.0.0.23"}
# sql-03's own connection, lent by its admin: this admin has none to it
LENT = {"id": "lent:sql-03:mssql:1433", "name": "SQL-03", "host": "10.0.0.23", "port": 1433, "username": "sa", "password": "lent secret",
        "engine": "mssql", "lent_by": "sql-03"}
def fake_resolve(host, *args, **kwargs):
	if host not in RESOLVED:
		raise OSError("not found")
	return [(2, 1, 6, "", (RESOLVED[host], 0))]
SOCKET = mock.Mock(getaddrinfo=fake_resolve, SOCK_STREAM=1)
KEPT = {"id": "a" * 32, "unit": "example.com", "database": "", "file": "umbraco/Data/Umbraco.sqlite.db.bak",
        "servers": [{"engine": "mssql", "connection": "made-on-test", "host": "sql.example.com", "port": 1433}], "server": None}


def lifted(remote_kept=None):
	tree = ast.parse(APP.read_text())
	nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS
	         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("CONVERT_NAME", "CONVERT_LOCAL_HOSTS", "_HOST_ADDRESSES")]
	connection = {"id": "c1", "name": "Local", "host": ".", "port": 1433, "username": "sa", "password": "server secret", "engine": "mssql"}
	remote = {"id": "c2", "name": "SQL", "host": "SQL.example.com", "port": 1433, "username": "sa", "password": "other secret", "engine": "mssql"}
	by_address = {"id": "c3", "name": "SQL-01", "host": "10.0.0.21", "port": 1433, "username": "sa", "password": "third secret", "engine": "mssql"}
	found = {"c1": connection, "c2": remote, "c3": by_address}
	sql = mock.Mock(connection=mock.Mock(side_effect=lambda store, identifier: found[identifier] if identifier in found else (_ for _ in ()).throw(ValueError("Unknown"))),
	                connections=lambda store: [connection, remote, by_address], engine=lambda item: item.get("engine", "mssql"),
	                own_addresses=lambda: {"10.0.0.1"})
	ns = {"re": re, "json": json, "os": __import__("os"), "time": __import__("time"), "socket": SOCKET, "abort": flask.abort, "HARBOR_COMMAND": "/opt/harbor/current/bin/harbor",
	      "SQL_LOCK": mock.MagicMock(), "SQL_CONNECTIONS": "/x/sql-connections.json", "_sql_module": sql,
	      "convert_units": lambda: [("example.com", "example.com", "Production", "example.com"), ("example.com", "test-example.com", "Test", "test.example.com")],
	      "convert_remote_units": lambda: [("example.com", "prod", "example.com", "Production", "example.com", "prod-host", ("prod.example.com", "root", "22"))],
	      "convert_remote_info": lambda site, target, units: ({"sites": [], "kept": remote_kept or []}, ""),
	      "convert_address_for": lambda host: "10.0.0.1", "convert_own_addresses": lambda: {"10.0.0.1"},
	      "convert_source": lambda data, remote: ({"engine": "mssql", "database": "site"}, {"id": "c1", "host": "."}, ".", ""),
	      "me": lambda: {"name": "Admin"}, "borrowed_connections": lambda: [LENT], "SQL_CLOSED": "/nonexistent/no-new-databases"}
	exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
	lifted.ns = ns
	return ns["convert_command"]


class ConvertCommandTests(unittest.TestCase):
	def setUp(self):
		self.command = lifted()

	def test_to_a_server_with_the_passwords_in_its_environment(self):
		title, argv, env = self.command({"kind": "convert_site", "unit": "test-example.com", "to": "mssql", "connection": "c1",
		                                 "database": "example_test", "login": "example_test", "password": "login secret"})
		self.assertEqual(title, "Convert test-example.com to Microsoft SQL Server")
		self.assertEqual(argv, ["/usr/bin/python3", "/opt/harbor/current/bin/harbor", "site", "convert", "test-example.com", "mssql", "--by", "Admin",
		                        "--database", "example_test", "--login", "example_test"])
		self.assertNotIn("secret", " ".join(argv))
		self.assertEqual(env["VNS_CONVERT_LOGIN_PASSWORD"], "login secret")
		self.assertEqual(json.loads(env["VNS_CONVERT_CONNECTION"])["password"], "server secret")

	def test_to_sqlite(self):
		title, argv, env = self.command({"kind": "convert_site", "unit": "example.com", "to": "sqlite", "connection": "c1", "file": "Umbraco-2.sqlite.db"})
		self.assertEqual(argv[-2:], ["--file", "Umbraco-2.sqlite.db"])
		self.assertNotIn("VNS_CONVERT_LOGIN_PASSWORD", env)

	def test_a_name_with_dots_as_the_sites(self):
		_title, argv, _env = self.command({"kind": "convert_site", "unit": "test-example.com", "to": "mssql", "connection": "c1",
		                                   "database": "test.example.com", "login": "test.example.com", "password": "long enough"})
		self.assertEqual(argv[-4:], ["--database", "test.example.com", "--login", "test.example.com"])

	def test_refused(self):
		with flask.Flask(__name__).app_context():
			for payload in ({"unit": "other.example.com", "to": "mssql"},
			                {"unit": "example.com", "to": "oracle", "connection": "c1"},
			                {"unit": "example.com", "to": "postgres", "connection": "c1", "database": "a", "login": "a", "password": "long enough"},
			                {"unit": "example.com", "to": "mssql", "connection": "c1", "database": ".bad", "login": "a", "password": "long enough"},
			                {"unit": "example.com", "to": "mssql", "connection": "c1", "database": "a", "login": "a", "password": "short"},
			                {"unit": "example.com", "to": "sqlite", "connection": "c1", "file": "../../etc/passwd"},
			                {"unit": "example.com", "to": "mssql", "connection": "gone", "database": "a", "login": "a", "password": "long enough"}):
				with self.subTest(payload=payload), self.assertRaises(BadRequest):
					self.command({"kind": "convert_site", **payload})


class RemoteTests(unittest.TestCase):
	"""An environment on another server: converted, rolled back and deleted by the Harbor there"""
	def test_converted_by_the_harbor_where_it_runs(self):
		title, argv, env = lifted()({"kind": "convert_site", "where": "prod-host", "unit": "example.com", "to": "mssql", "connection": "c2",
		                             "database": "site", "login": "site", "password": "login secret"})
		self.assertEqual(title, "Convert example.com on prod-host to Microsoft SQL Server")
		self.assertEqual(argv[2:9], ["site", "convert-remote", "example.com", "prod", "convert", "example.com", "mssql"])
		self.assertNotIn("secret", " ".join(argv))
		self.assertEqual(env["VNS_CONVERT_LOGIN_PASSWORD"], "login secret")

	def test_this_servers_own_sql_server_by_its_address(self):
		# localhost there is the other server itself: it is given this server's address instead
		_title, _argv, env = lifted()({"kind": "convert_site", "where": "prod-host", "unit": "example.com", "to": "mssql", "connection": "c1",
		                               "database": "site", "login": "site", "password": "long enough"})
		self.assertEqual(json.loads(env["VNS_CONVERT_CONNECTION"])["host"], "10.0.0.1")

	def test_rolled_back_here_on_this_servers_own_by_its_address(self):
		own = {**KEPT, "servers": [{"engine": "mssql", "connection": "made-elsewhere", "host": "10.0.0.1", "port": 1433}]}
		_title, _argv, env = lifted([own])({"kind": "convert_rollback", "where": "prod-host", "unit": "example.com", "id": "a" * 32})
		sent = json.loads(env["VNS_CONVERT_CONNECTIONS"])["made-elsewhere"]
		self.assertEqual((sent["id"], sent["host"]), ("c1", "10.0.0.1"))

	def test_rolled_back_from_either_server_with_this_ones_connection(self):
		# Made from the other Harbor: its connection's id is unknown here, so the one to the same host and port is sent
		title, argv, env = lifted([KEPT])({"kind": "convert_rollback", "where": "prod-host", "unit": "example.com", "id": "a" * 32})
		self.assertEqual(argv[-5:], ["convert-remote", "example.com", "prod", "convert-rollback", "a" * 32])
		self.assertEqual(json.loads(env["VNS_CONVERT_CONNECTIONS"])["made-on-test"]["id"], "c2")

	def test_no_rollback_without_a_connection_to_its_server(self):
		gone = {**KEPT, "servers": [{"engine": "mssql", "connection": "x", "host": "localhost", "port": 1433}]}
		with flask.Flask(__name__).app_context(), self.assertRaises(BadRequest):
			lifted([gone])({"kind": "convert_rollback", "where": "prod-host", "unit": "example.com", "id": "a" * 32})


class MoveTests(unittest.TestCase):
	def test_its_login_along_and_both_servers_in_its_environment(self):
		title, argv, env = lifted()({"kind": "convert_move", "unit": "example.com", "connection": "c2", "database": "site", "keep_login": True})
		self.assertEqual(argv[3:], ["convert-move", "example.com", "--database", "site", "--by", "Admin", "--keep-login"])
		self.assertEqual((json.loads(env["VNS_CONVERT_CONNECTION"])["id"], json.loads(env["VNS_CONVERT_SOURCE"])["id"]), ("c2", "c1"))
		self.assertNotIn("VNS_CONVERT_LOGIN_PASSWORD", env)
		self.assertNotIn("secret", " ".join(argv))

	def test_to_a_server_another_server_lends_with_its_backups_when_asked(self):
		"""Move to sql-02's own connection, lent by sql-02: found as Convert finds it (it said to choose a server before)"""
		title, argv, env = lifted()({"kind": "convert_move", "unit": "example.com", "connection": LENT["id"], "database": "site", "keep_login": True,
		                             "with_backups": True})
		self.assertEqual(json.loads(env["VNS_CONVERT_CONNECTION"])["id"], LENT["id"])
		self.assertEqual(env["VNS_CONVERT_WITH_BACKUPS"], "1")
		title, argv, env = lifted()({"kind": "convert_move", "unit": "example.com", "connection": LENT["id"], "database": "site", "keep_login": True})
		self.assertNotIn("VNS_CONVERT_WITH_BACKUPS", env)

	def test_never_to_the_server_it_is_on(self):
		with flask.Flask(__name__).app_context(), self.assertRaises(BadRequest):
			lifted()({"kind": "convert_move", "unit": "example.com", "connection": "c1", "database": "site", "keep_login": True})


class KeptDatabasesTests(unittest.TestCase):
	def test_no_database_is_put_on_a_server_that_keeps_its_own(self):
		"""A server whose SQL Server keeps its databases (sql_closed in Servers) is no place to convert one to; one is
		still read from it, to convert it to SQLite"""
		command = lifted()
		known = {"sql-03": {"host": "10.0.0.23", "sql_closed": True}, "other": {"host": "10.0.0.50"}}
		with mock.patch("harbor.server.servers.servers", return_value=known):
			self.assertTrue(lifted.ns["keeps_its_databases"](LENT))
			self.assertTrue(lifted.ns["keeps_its_databases"]({"host": "sql-03"}))
			self.assertFalse(lifted.ns["keeps_its_databases"]({"host": "SQL.example.com"}))
			with self.assertRaises(BadRequest):
				command({"kind": "convert_site", "where": "prod-host", "unit": "example.com", "to": "mssql", "connection": LENT["id"],
				         "database": "site", "login": "site", "password": "login secret"})
			_title, _argv, env = command({"kind": "convert_site", "where": "prod-host", "unit": "example.com", "to": "sqlite", "connection": LENT["id"]})
			self.assertIn("VNS_CONVERT_CONNECTION", env)


class ConnectionTests(unittest.TestCase):
	def test_a_server_named_in_a_connection_string_is_the_connection_to_its_address(self):
		"""A site's Server=sql-01 and a connection saved as 10.0.0.21 are the same server: Convert and Move use it, never
		Add connection (found on a server, 1.0.84)"""
		lifted()
		connection = lifted.ns["convert_connection"]
		self.assertEqual(connection({"engine": "mssql", "host": "sql-01", "port": 1433}, False)["id"], "c3")
		self.assertEqual(connection({"engine": "mssql", "host": "sql-01", "port": ""}, True)["id"], "c3")
		# A name that does not resolve is only itself
		self.assertIsNone(connection({"engine": "mssql", "host": "sql-02", "port": 1433}, False))

	def test_a_database_servers_own_connection_is_lent(self):
		"""A site's database on a server in Servers this admin has no connection to: that server's own connection is
		used, at its address, and no second connection is made to it here"""
		command = lifted()
		connection = lifted.ns["convert_connection"]
		self.assertEqual(connection({"engine": "mssql", "host": "sql-03", "port": 1433}, True)["id"], LENT["id"])
		self.assertIsNone(connection({"engine": "postgres", "host": "sql-03", "port": 5432}, True))
		_title, _argv, env = command({"kind": "convert_site", "where": "prod-host", "unit": "example.com", "to": "sqlite", "connection": LENT["id"]})
		sent = json.loads(env["VNS_CONVERT_CONNECTION"])
		self.assertEqual((sent["host"], sent["password"]), ("10.0.0.23", "lent secret"))
		with self.assertRaises(BadRequest):
			command({"kind": "convert_site", "where": "prod-host", "unit": "example.com", "to": "sqlite", "connection": "lent:sql-09:mssql:1433"})


class SqlUsageTests(unittest.TestCase):
	def test_a_server_by_any_of_its_names(self):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("sql_server_key", "convert_host", "host_addresses")
		         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("CONVERT_LOCAL_HOSTS", "SQL_DEFAULT_PORTS", "_HOST_ADDRESSES")]
		ns = {"_sql_module": mock.Mock(own_addresses=lambda: {"10.0.0.1"}), "re": re, "time": __import__("time"), "socket": SOCKET}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		key = ns["sql_server_key"]
		# This server's own, as localhost, . or its address, with the engine's port when none is named
		self.assertEqual(key("localhost", 1433, "mssql"), key(".", "", "mssql"))
		self.assertEqual(key("localhost", 1433, "mssql"), key("10.0.0.1", "1433", "mssql"))
		# Another server's own (localhost there) is that server
		self.assertEqual(key("localhost", "", "mssql", "10.0.0.2"), key("10.0.0.2", 1433, "mssql"))
		self.assertNotEqual(key("10.0.0.2", 1433, "mssql"), key("10.0.0.2", 1434, "mssql"))
		# A site's sql-01 is the connection's 10.0.0.21: Used by shows on it
		self.assertEqual(key("sql-01", 1433, "mssql"), key("10.0.0.21", "", "mssql"))


class SqlTransferTests(unittest.TestCase):
	def lifted(self, usage=None):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("sql_transfer_command", "convert_settings", "borrowed_connection")
		         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CONVERT_NAME"]
		found = {"a": {"id": "a", "name": "Here", "host": "localhost", "username": "sa", "password": "one secret"},
		         "b": {"id": "b", "name": "Other", "host": "10.0.0.2", "username": "sa", "password": "other secret", "ssh_enabled": True}}
		sql = mock.Mock(connection=lambda store, identifier: found[identifier] if identifier in found else (_ for _ in ()).throw(ValueError("Unknown")),
		                engine=lambda item: item.get("engine", "mssql"), identifier=lambda name: name, backup_file_access=lambda item: True)
		ns = {"re": re, "json": json, "abort": flask.abort, "HARBOR_COMMAND": "/opt/harbor/current/bin/harbor", "SQL_LOCK": mock.MagicMock(),
		      "SQL_CONNECTIONS": "/x", "_sql_module": sql, "sql_database_usage": lambda identifier: usage or {}, "refuse_closed": lambda connection, what: self.refused.append(connection),
		      "borrowed_connections": lambda: [LENT], "CONVERT_LOCAL_HOSTS": ("localhost", "127.0.0.1", ".")}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		return ns["sql_transfer_command"]

	def setUp(self):
		# What was checked for a server that keeps its databases: the target, never the source
		self.refused = []

	def test_both_servers_and_the_password_in_its_environment(self):
		title, argv, env = self.lifted()({"connection": "a", "target": "b", "database": "shop", "name": "shop", "login": "shop", "password": "long enough", "move": True})
		self.assertEqual(title, "Move shop to Other")
		self.assertEqual([item["id"] for item in self.refused], ["b"])
		self.assertEqual(argv[2:], ["site", "convert-transfer", "shop", "--name", "shop", "--login", "shop", "--move"])
		self.assertNotIn("secret", " ".join(argv))
		self.assertEqual((json.loads(env["VNS_CONVERT_SOURCE"])["id"], json.loads(env["VNS_CONVERT_CONNECTION"])["id"]), ("a", "b"))

	def test_to_a_server_another_server_lends(self):
		title, argv, env = self.lifted()({"connection": "a", "target": LENT["id"], "database": "shop", "name": "shop", "login": "shop", "password": "long enough",
		                                  "move": True, "with_backups": True})
		self.assertEqual(title, "Move shop to SQL-03")
		self.assertEqual(env["VNS_CONVERT_WITH_BACKUPS"], "1")

	def test_one_a_site_runs_on_is_moved_with_its_site(self):
		with flask.Flask(__name__).app_context(), self.assertRaises(BadRequest):
			self.lifted({"shop": [{"label": "shop.example.com (Production)"}]})({"connection": "a", "target": "b", "database": "shop", "name": "shop",
			                                                                     "login": "shop", "password": "long enough", "move": True})


class SqlConvertTests(unittest.TestCase):
	"""The SQL Server page's Convert…: a database as it is, to SQLite or the other kind of server, passwords never on its command line"""
	def lifted(self):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("sql_convert_command", "convert_settings", "borrowed_connection")
		         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("CONVERT_NAME", "CONVERT_FILE")]
		found = {"a": {"id": "a", "name": "Here", "host": "localhost", "username": "sa", "password": "one secret"},
		         "p": {"id": "p", "name": "Postgres", "host": "10.0.0.3", "username": "postgres", "password": "pg secret", "engine": "postgres"}}
		sql = mock.Mock(connection=lambda store, identifier: found[identifier] if identifier in found else (_ for _ in ()).throw(ValueError("Unknown")),
		                engine=lambda item: item.get("engine", "mssql"), identifier=lambda name: name)
		ns = {"re": re, "json": json, "abort": flask.abort, "HARBOR_COMMAND": "/opt/harbor/current/bin/harbor", "SQL_LOCK": mock.MagicMock(),
		      "SQL_CONNECTIONS": "/x", "_sql_module": sql, "refuse_closed": lambda connection, what: None,
		      "borrowed_connections": lambda: [], "CONVERT_LOCAL_HOSTS": ("localhost", "127.0.0.1", "."), "me": lambda: {"name": "Anna"}}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		return ns["sql_convert_command"]

	def test_to_sqlite_by_its_id(self):
		title, argv, env = self.lifted()({"connection": "a", "database": "shop", "to": "sqlite", "name": "shop.sqlite.db", "id": "0123456789abcdef"})
		self.assertEqual(title, "Convert shop to SQLite")
		self.assertEqual(argv[2:], ["site", "convert-database", "shop", "--to", "sqlite", "--name", "shop.sqlite.db", "--id", "0123456789abcdef", "--by", "Anna"])
		self.assertEqual(json.loads(env["VNS_CONVERT_SOURCE"])["id"], "a")
		self.assertNotIn("secret", " ".join(argv))

	def test_to_the_other_kind_of_server(self):
		title, argv, env = self.lifted()({"connection": "a", "target": "p", "database": "shop", "to": "server", "name": "shop", "login": "shop", "password": "long enough"})
		self.assertEqual(title, "Convert shop to Postgres")
		self.assertEqual(argv[2:], ["site", "convert-database", "shop", "--to", "server", "--name", "shop", "--login", "shop"])
		self.assertEqual(env["VNS_CONVERT_LOGIN_PASSWORD"], "long enough")
		self.assertNotIn("long enough", " ".join(argv))

	def test_in_the_database_s_more_menu_for_an_administrator(self):
		text = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('["Convert", "convert", "admin", "sync", "pink"]', text)
		# Each its own icon: Copy two sheets, Convert the arrows Convert DB has (both had the arrows)
		# Copy as the other Copy buttons, Delete with no … (anywhere)
		self.assertIn('["Copy", "copy", "copy", "copy", "pink"], ["Convert", "convert", "admin", "sync", "pink"], ["Delete", "drop", "delete", "trash", "red"]]', text)
		self.assertIn('need === "admin" ? currentUser.admin : canSql(id, database.name, need)', text)
		self.assertIn('if (action === "convert") return askSqlConvert(database);', text)
		self.assertIn('kind: "sql_convert"', text)
		# Listed under the database, not downloaded by itself as well
		self.assertNotIn('el("a", { href, download: `${name}.zip` }).click()', text)
		# The tools it needs on this server are said in the dialog, with Install, and Convert waits for them (it failed as a task)
		# Read from the server that converts it, not the page's own word (it said nothing and the task failed)
		self.assertIn('const missing = [engine, ...(to === "server" && !viaMaster ? [other] : [])].filter((kind) => !sqlConvertTools[kind]);', text)
		self.assertIn('sqlConvertTools = found.tools || { older: true };', text)
		self.assertIn('tools={kind: bool(_sql_module.tools_path(kind)) for kind in _sql_module.ENGINES})', APP.read_text())
		# Held back by the form dialog's own check, which runs on every change (a click on the login card set Convert on again)
		self.assertIn('if (toolsNote) toolsNote.dataset.blocked = "";', text)
		# Without them, only what it becomes and the note with Install: no fields to fill in that cannot be used yet
		self.assertIn('fields: [el("div", { className: "convert-form" }, modes, ...(used ? [used] : []), toolsNote)] });', text)
		self.assertIn('if (chosen.value) delete chosen.dataset.blocked; else chosen.dataset.blocked = "";', text)
		self.assertIn('{ kind: "server_tool", tool: "pg_tools_install" } : { kind: "install_sql_tools" }', text)

	def test_without_a_login_of_its_own(self):
		title, argv, env = self.lifted()({"connection": "a", "target": "p", "database": "shop", "to": "server", "name": "shop"})
		self.assertEqual(argv[2:], ["site", "convert-database", "shop", "--to", "server", "--name", "shop"])
		self.assertNotIn("VNS_CONVERT_LOGIN_PASSWORD", env)

	def test_a_sites_own_sqlite_database_to_a_server(self):
		import os
		import tempfile
		with tempfile.TemporaryDirectory() as folder:
			web = os.path.realpath(folder)
			os.makedirs(web + "/shop.com/_publish/App_Data")
			for name in ("shop.com/_publish/App_Data/orders.db", "other.db"):
				Path(web, name).touch()
			tree = ast.parse(APP.read_text())
			nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("sqlite_copy_command", "refuse_locked")
			         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CONVERT_NAME"]
			ns = {"re": re, "os": os, "json": json, "abort": flask.abort, "HARBOR_COMMAND": "/harbor", "WEB_ROOT": web, "ADMIN_SITE": "admin", "site_dirs": lambda: ["shop.com"],
			      "convert_settings": lambda identifier: {"id": "c", "name": "SQL", "host": "localhost", "password": "server secret"} if identifier == "c" else None,
			      "refuse_closed": lambda *args: None, "target_arg": lambda site, data: data["target"], "remote_site": lambda site, target: None, "is_admin": lambda: True,
			      "file_env": lambda full: ("shop.com", "main") if full.startswith(web + "/shop.com") else (None, None), "site_lock": lambda name: {"by": "x"}}
			exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
			command = ns["sqlite_copy_command"]
			data = {"kind": "sqlite_copy", "site": "shop.com", "root": "shop.com/_publish", "path": "App_Data/orders.db", "connection": "c", "database": "orders", "login": "orders", "password": "long enough"}
			title, argv, env = command(data)
			self.assertEqual(title, "Copy orders.db to SQL")
			self.assertEqual(argv[2:], ["site", "copy-sqlite", "--name", "orders", "--login", "orders", "--", web + "/shop.com/_publish/App_Data/orders.db"])
			self.assertNotIn("long enough", " ".join(argv))
			self.assertNotIn("server secret", " ".join(argv))
			self.assertEqual(env["VNS_CONVERT_LOGIN_PASSWORD"], "long enough")
			# On another server: its path there, read over the environment's SSH
			argv = command({**data, "target": "prod"})[1]
			self.assertEqual(argv[:2] + argv[4:8], ["/usr/bin/env", "VNS_TARGET=prod", "site", "copy-sqlite", "--site", "shop.com"])
			self.assertEqual(argv[-1], "App_Data/orders.db")
			for change in ({"path": "../../other.db"}, {"root": ".."}, {"site": "other"}, {"connection": "x"}, {"database": "a b"}, {"password": "short"}, {"password": ""}, {"login": ""}):
				with self.subTest(change), flask.Flask(__name__).app_context(), self.assertRaises(BadRequest):
					command({**data, **change})
			# The login is optional: it can be added later
			argv, env = command({**data, "login": "", "password": ""})[1:]
			self.assertNotIn("--login", argv)
			self.assertEqual(env["VNS_CONVERT_LOGIN_PASSWORD"], "")
			# It only reads the site: a locked one's too
			self.assertIsNone(ns["refuse_locked"](data))

	def test_delete_has_no_ellipsis_anywhere(self):
		import re as pattern
		text = (ROOT / "admin/static/app.js").read_text() + (ROOT / "admin/templates/index.html").read_text()
		self.assertEqual(pattern.findall(r'["`>]Delete[^"`<]{0,40}…["`<]', text), [])

	def test_refused(self):
		command = self.lifted()
		for data in ({"connection": "a", "database": "shop", "to": "sqlite", "name": "shop.sqlite.db", "id": "../x"},
		             {"connection": "a", "database": "shop", "to": "sqlite", "name": "../shop.db", "id": "0123456789abcdef"},
		             {"connection": "a", "target": "a", "database": "shop", "to": "server", "name": "shop", "login": "shop", "password": "long enough"}):
			with self.subTest(data=data), flask.Flask(__name__).app_context(), self.assertRaises(BadRequest):
				command(data)


class SqlConvertedTests(unittest.TestCase):
	"""A database converted to SQLite is listed under its connection's database, downloaded, and kept until it is deleted"""
	def setUp(self):
		import tempfile
		self.temp = tempfile.TemporaryDirectory()
		self.addCleanup(self.temp.cleanup)
		root = Path(self.temp.name)
		for identifier, connection, at in (("0123456789abcdef", "c1", 2), ("00000000000000aa", "c2", 1)):
			(root / identifier).mkdir()
			(root / identifier / "shop.sqlite.db.zip").write_bytes(b"zip")
			(root / identifier / "meta.json").write_text(json.dumps({"connection": connection, "database": "shop", "file": "shop.sqlite.db.zip", "at": at}))
		# A folder that is not a conversion's, and one whose zip is gone: not listed
		(root / "shop.example.com").mkdir()
		(root / "shop.example.com" / "meta.json").write_text(json.dumps({"connection": "c1", "file": "x.zip"}))
		(root / "0000000000000bad").mkdir()
		(root / "0000000000000bad" / "meta.json").write_text(json.dumps({"connection": "c1", "file": "gone.zip"}))
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("api_sql_converted", "sql_converted_items")]
		for node in nodes:
			node.decorator_list = []
		import glob, os, shutil
		self.request = mock.Mock(method="GET")
		ns = {"re": re, "os": os, "glob": glob, "shutil": shutil, "json": json, "abort": flask.abort, "jsonify": lambda **kwargs: kwargs,
		      "send_file": lambda path, **kwargs: path, "request": self.request, "require_admin": lambda: None, "SQL_CONVERTED": self.temp.name}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		self.ns, self.root = ns, root

	def test_listed_by_its_connection(self):
		self.assertEqual([item["id"] for item in self.ns["sql_converted_items"]("c1")], ["0123456789abcdef"])

	def test_kept_when_downloaded(self):
		self.assertTrue(self.ns["api_sql_converted"]("0123456789abcdef").endswith("shop.sqlite.db.zip"))
		self.assertTrue((self.root / "0123456789abcdef").exists())

	def test_deleted(self):
		self.request.method = "DELETE"
		self.assertEqual(self.ns["api_sql_converted"]("0123456789abcdef"), {"ok": True})
		self.assertFalse((self.root / "0123456789abcdef").exists())
		self.assertTrue((self.root / "00000000000000aa").exists())

	def test_an_id_that_is_not_one(self):
		with flask.Flask(__name__).app_context(), self.assertRaises(BadRequest):
			self.ns["api_sql_converted"]("../shop.example.com")

	def test_drawn_under_its_database(self):
		text = (ROOT / "admin/static/app.js").read_text()
		# All of a database's in one box under it, a line each (a box each, with lines between, looked wrong)
		self.assertIn('...[(data.converted || []).filter((item) => item.database === database.name)].filter((items) => items.length).map((items) => sqlConvertedRow(items, database))', text)
		self.assertIn('converted=sql_converted_items(connection_id) if is_admin() else []', APP.read_text())


class SqlConvertAcrossTests(unittest.TestCase):
	"""Harbor Master's Convert of a member's database to another server: each side named, the master's task runs it"""
	def lifted(self):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "sql_convert_across_command"
		         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CONVERT_NAME"]
		members = {"linux-01", "linux-02"}
		ns = {"re": re, "abort": flask.abort, "HARBOR_COMMAND": "/opt/harbor/current/bin/harbor", "_sql_module": mock.Mock(identifier=lambda name: name),
		      "member_entry": lambda name: {} if name in members else flask.abort(404, "Not a member")}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		return ns["sql_convert_across_command"]

	def test_from_a_member_to_another_s_own_server(self):
		title, argv, env = self.lifted()({"database": "posttest", "source": {"server": "linux-02", "connection": "abc123"},
		                                  "target": {"server": "linux-01", "engine": "mssql", "port": "1433"}, "name": "posttest", "login": "posttest", "password": "long enough"})
		self.assertEqual(title, "Convert posttest to linux-01")
		self.assertEqual(argv[2:], ["site", "convert-across", "posttest", "--source-connection", "abc123", "--source-server", "linux-02", "--target-server", "linux-01",
		                            "--target-engine", "mssql", "--target-port", "1433", "--name", "posttest", "--login", "posttest"])
		self.assertEqual(env, {"VNS_CONVERT_LOGIN_PASSWORD": "long enough"})

	def test_to_the_master_s_own_connection_without_a_login(self):
		title, argv, env = self.lifted()({"database": "posttest", "source": {"server": "linux-02", "connection": "abc123"},
		                                  "target": {"server": "", "connection": "def456"}, "name": "posttest"})
		self.assertEqual(argv[-4:], ["--target-connection", "def456", "--name", "posttest"])
		self.assertEqual(env, {})

	def test_refused(self):
		command = self.lifted()
		for data in ({"database": "x", "source": {"server": "elsewhere", "connection": "abc"}, "target": {"server": "", "connection": "d"}, "name": "x"},
		             {"database": "x", "source": {"server": "linux-02", "connection": "../a"}, "target": {"server": "", "connection": "d"}, "name": "x"},
		             {"database": "x", "source": {"server": "linux-02", "connection": "abc"}, "target": {"server": "linux-01"}, "name": "x"}):
			with self.subTest(data=data), flask.Flask(__name__).app_context(), self.assertRaises(Exception):
				command(data)

	def test_the_dialog_runs_it_on_the_master(self):
		text = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('kind: "sql_convert_across", database: database.name, source: { server: here, connection }, target: target.side', text)
		self.assertIn('{ server: "", fixed: true })', text)
		# On the master's own page too (linux-01 is a master: its own SQL Server to a member's PostgreSQL)
		self.assertIn('const viaMaster = Boolean(currentUser?.master);', text)
		# The new database's tools are the chosen server's, said with Install there
		self.assertIn('`The ${DATABASE_ENGINES[other]} tools are not on ${server || "Harbor Master"}`', text)
		# A member's own database server the master also has a connection to is loaded by that member, not the master
		self.assertIn("const of = item.lent_by || item.server_of;", text)
		# Also on the master's own page, where the members' own are among its connections
		self.assertIn("map((item) => ({ ...item, side: sideOf(item, here) }))", text)

	def test_the_master_s_connection_to_a_member_s_own_server_is_named_by_it(self):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "convert_connections_public"]
		ns = {"sql_connections_public": lambda: [{"id": "abc123", "name": "linux-02", "host": "10.0.0.16", "port": 5432, "engine": "postgres"}],
		      "_sql_module": mock.Mock(), "keeps_its_databases": lambda item: False, "same_host": lambda one, two: one == two,
		      "borrowed_connections": lambda: [{"id": "lent:linux-02:postgres:5432", "name": "PostgreSQL", "host": "10.0.0.16", "port": 5432,
		                                        "engine": "postgres", "lent_by": "linux-02"}]}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		found = ns["convert_connections_public"]()
		self.assertEqual([item["id"] for item in found], ["abc123"])
		self.assertEqual(found[0]["server_of"], "linux-02")


class SqlConvertDialogTests(unittest.TestCase):
	"""The dialog opens at once while a member answers through the master, and a member with an older Harbor is said as
	that, not as missing tools (sql-02 on 1.0.290 said its SQL Server tools were missing though it had them)"""
	def setUp(self):
		self.text = (ROOT / "admin/static/app.js").read_text()

	def test_it_opens_with_a_spinner_before_it_reads(self):
		self.assertIn('className: "convert-form convert-reading", "data-blocked": "" }, loadingState(`Reading ', self.text)
		self.assertIn("if (sqlConvertAsk !== ask || !formDialog.open) return;", self.text)

	def test_an_older_harbor_is_said(self):
		self.assertIn("sqlConvertTools = found.tools || { older: true };", self.text)
		self.assertIn('`${here || "This server"} runs an older Harbor`', self.text)
		self.assertIn("sqlConvertMaster.toolsOf[server] = found.tools || { older: true };", self.text)
		self.assertIn("if (lacking && !tools.older) targetTools.append(", self.text)


class DeleteSiteDatabaseTests(unittest.TestCase):
	def test_the_server_a_connection_string_names(self):
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "database_server"]
		ns = {}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
		self.assertEqual(ns["database_server"]({"server": "10.0.0.1,1433"}), ("10.0.0.1", "1433"))
		self.assertEqual(ns["database_server"]({"server": "tcp:sql.example.com"}), ("sql.example.com", ""))
		self.assertEqual(ns["database_server"]({"server": "sql\\EXPRESS"}), ("sql", ""))


if __name__ == "__main__":
	unittest.main()
