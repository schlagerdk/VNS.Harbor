"""The admin's Server tools: each action becomes a harbor command, the sa password only in its environment (phase 4)"""
import ast
from pathlib import Path
import re
import unittest

from flask import abort
from werkzeug.exceptions import BadRequest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin"


class ServerToolCommandTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((APP / "app.py").read_text())
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("server_tool_command", "servers_command")
                 or isinstance(node, ast.Assign) and any(getattr(target, "id", "") == "HOSTING_INSTALLS" for target in node.targets)]
        # Not a master: a master installs nothing to host sites with, and adds every server as its member (phase 13)
        self.ns = {"abort": abort, "re": re, "HARBOR_COMMAND": "/vns/bin/harbor", "has_members": lambda: False, "master_hosts_nothing": lambda: False,
                   "SQL_EDITIONS": ("Developer", "Express", "Evaluation", "Standard", "Enterprise")}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "server tools", "exec"), self.ns)

    def command(self, **data):
        return self.ns["server_tool_command"](data)

    def test_install_sql_server(self):
        title, argv, env = self.command(tool="sql_install", edition="Express", sa_password="Secret-123", with_tools=True)
        self.assertEqual(argv[2:], ["sql", "install-server", "--edition", "Express", "--with-tools"])
        self.assertEqual(env["HARBOR_SA_PASSWORD"], "Secret-123")
        self.assertNotIn("Secret-123", " ".join(argv))
        for bad in ({"edition": "Free", "sa_password": "Secret-123"}, {"edition": "Express", "sa_password": "short"}, {"edition": "Express"}):
            with self.assertRaises(BadRequest):
                self.command(tool="sql_install", **bad)

    def test_remove_sql_server_deletes_data_only_when_typed(self):
        self.assertEqual(self.command(tool="sql_uninstall")[1][2:], ["sql", "uninstall-server", "--yes", "--keep-data", "--without-tools"])
        with self.assertRaises(BadRequest):
            self.command(tool="sql_uninstall", delete_data=True, confirmation="delete")
        self.assertIn("--delete-data", self.command(tool="sql_uninstall", delete_data=True, confirmation="DELETE", with_tools=True)[1])

    def test_the_other_tools(self):
        self.assertEqual(self.command(tool="cron_on")[1][2:], ["server", "cron", "on"])
        self.assertEqual(self.command(tool="dotnet_update", channel="10.0")[1][2:], ["server", "dotnet", "update", "10.0"])
        self.assertEqual(self.command(tool="node_install", major="22")[1][2:], ["server", "node", "install", "22"])
        self.assertEqual(self.command(tool="sa_password", sa_password="Secret-123")[1][2:], ["sql", "set-sa-password"])
        # Hardware given in Proxmox, taken in use from Health
        self.assertEqual(self.command(tool="hardware")[1][2:], ["server", "hardware", "--apply"])
        for data in ({"tool": "dotnet_install", "channel": "7.0"}, {"tool": "dotnet_install", "channel": "10.0 x"},
                     {"tool": "node_install", "major": "16"}, {"tool": "node_install", "major": "22;id"}, {"tool": "rm"}):
            with self.assertRaises(BadRequest):
                self.command(**data)

    def test_a_master_installs_only_while_it_hosts_sites_itself(self):
        # One that hosts sites of its own is a server as any other; one with its Web Server off installs nothing to host on
        self.assertEqual(self.command(tool="node_install", major="22")[1][2:], ["server", "node", "install", "22"])
        self.ns["master_hosts_nothing"] = lambda: True
        with self.assertRaises(BadRequest):
            self.command(tool="node_install", major="22")

    def test_run_a_scheduled_job(self):
        # The command as one argument, so a job that starts with - is not taken for an option; harbor checks it is a job
        argv = self.command(tool="cron_run", command=" /root/x.sh >> /var/log/x.log 2>&1 ")[1]
        self.assertEqual(argv[2:], ["server", "crontab", "run", "--command=/root/x.sh >> /var/log/x.log 2>&1"])
        for command in ("", "a\nb", "x" * 4001):
            with self.assertRaises(BadRequest):
                self.command(tool="cron_run", command=command)

    def test_a_share_name_may_have_a_slash(self):
        # As the root share an older server made, [test-01/]
        argv = self.command(tool="samba_save", share={"name": "test-01/var/www", "path": "/var/www"})[1]
        self.assertEqual(argv[2:6], ["server", "samba", "save-share", "test-01/var/www"])
        self.assertEqual(self.command(tool="samba_save", share={"name": "/", "path": "/"})[1][5], "/")
        for name in ("", ".www", "a]b", "a;b"):
            with self.assertRaises(BadRequest):
                self.command(tool="samba_save", share={"name": name, "path": "/var/www"})

    def test_the_masters_own_web_and_sql_server_are_set_here_as_a_members_are(self):
        """Harbor Master could give a user a Web Server on itself: its own card had no Web Server… to turn that off"""
        from types import SimpleNamespace
        self.ns["socket"] = SimpleNamespace(gethostname=lambda: "harbor.example.com")
        me = "harbor"
        self.assertEqual(self.ns["servers_command"]({"action": "web", "name": me, "state": "off"})[1][2:], ["server", "web", "off"])
        self.assertEqual(self.ns["servers_command"]({"action": "sql", "name": me, "state": "closed"})[1][2:], ["server", "sql", "closed"])
        self.assertEqual(self.ns["servers_command"]({"action": "web", "name": "member-a", "state": "off"})[1][2:], ["servers", "web", "member-a", "off"])

    def test_servers(self):
        title, argv, env = self.ns["servers_command"]({"action": "add", "name": "linux-02", "host": "172.23.3.16", "password": "pw 1"})
        self.assertEqual(argv[2:], ["servers", "add", "linux-02", "172.23.3.16", "--user", "root", "--port", "22"])
        self.assertEqual(env, {"HARBOR_SSH_PASSWORD": "pw 1"})
        self.assertEqual(self.ns["servers_command"]({"action": "install", "name": "linux-02"})[1][2:], ["servers", "install", "linux-02"])
        # Update all: each named, once, one after another; nothing else on the command line
        self.assertEqual(self.ns["servers_command"]({"action": "install_all", "name": "all", "names": ["linux-02", "linux-03", "linux-02"]})[1][2:],
                         ["servers", "install", "linux-02", "linux-03"])
        for names in ([], ["x; rm -rf /"], "linux-02"):
            with self.assertRaises(Exception):
                self.ns["servers_command"]({"action": "install_all", "name": "all", "names": names})
        # Harbor's key always goes (not while an environment runs there): no option for it
        self.assertEqual(self.ns["servers_command"]({"action": "remove", "name": "linux-02", "uninstall": True, "revoke_key": True})[1][2:],
                         ["servers", "remove", "linux-02", "--uninstall"])
        self.assertEqual(self.ns["servers_command"]({"action": "remove", "name": "linux-02", "uninstall": "yes"})[1][2:], ["servers", "remove", "linux-02"])
        for data in ({"action": "add", "name": "Linux 02", "host": "x"}, {"action": "add", "name": "a", "host": "x;id"},
                     {"action": "add", "name": "a", "host": "x", "port": "22; id"}, {"action": "explode", "name": "a"}):
            with self.assertRaises(BadRequest):
                self.ns["servers_command"](data)
        # Restart… on a server: a task that restarts it (through Proxmox where it is connected) and waits for it
        self.assertEqual(self.ns["servers_command"]({"action": "reboot", "name": "linux-02"})[1][2:], ["servers", "reboot", "linux-02"])

    def test_set_up_and_move(self):
        """An empty server set up as a Harbor of its own (the password only in the task's environment), or given another"""
        title, argv, env = self.ns["servers_command"]({"action": "setup", "name": "web-03", "binding": "admin.web-03.example.com", "https": "y",
                                                       "user": "admin", "password": "secret pw 1"})
        self.assertEqual(argv[2:], ["servers", "setup", "web-03", "--binding", "admin.web-03.example.com", "--user", "admin", "--https", "y"])
        self.assertEqual(env, {"VNS_ADMIN_PASSWORD": "secret pw 1"})
        self.assertNotIn("secret pw 1", " ".join(argv))
        for bad in ({"binding": "x;id"}, {"password": "short"}, {"https": "maybe"}, {"user": "a b"}):
            with self.assertRaises(BadRequest):
                self.ns["servers_command"]({"action": "setup", "name": "web-03", "binding": "admin.example.com", "https": "y", "user": "admin",
                                            "password": "secret pw 1", **bad})
        self.assertEqual(self.ns["servers_command"]({"action": "move_start", "name": "web-03", "from": "test-01"})[1][2:],
                         ["servers", "move", "web-03", "start", "--from", "test-01"])
        self.assertEqual(self.ns["servers_command"]({"action": "move_start", "name": "web-03", "from": "this"})[1][2:],
                         ["servers", "move", "web-03", "start", "--from", "this"])
        for step in ("sync", "finish", "switch", "cancel"):
            self.assertEqual(self.ns["servers_command"]({"action": f"move_{step}", "name": "web-03"})[1][2:], ["servers", "move", "web-03", step])
        with self.assertRaises(BadRequest):
            self.ns["servers_command"]({"action": "move_start", "name": "web-03", "from": "x; id"})

    def test_new_vm(self):
        """A VM from a Proxmox template: its values checked here, each an option of its own on the command line"""
        data = {"action": "new_vm", "name": "web-03", "template": 9000, "vmid": 205, "node": "pve02", "sockets": 2, "cores": 8, "memory": 16, "disk": 40,
                "address": "10.0.0.15/24", "gateway": "10.0.0.1", "bridge": "vmbr1", "vlan": 3}
        self.assertEqual(self.ns["servers_command"](data)[1][2:], ["servers", "new-vm", "web-03", "--template", "9000", "--vmid", "205", "--node", "pve02",
                                                                  "--sockets", "2", "--cores", "8", "--memory", "16", "--disk", "40", "--address", "10.0.0.15/24",
                                                                  "--gateway", "10.0.0.1", "--bridge", "vmbr1", "--vlan", "3"])
        # An address alone is a /24 (1.0.150)
        self.assertIn("10.0.0.15/24", self.ns["servers_command"]({**data, "address": "10.0.0.15"})[1])
        for bad in ({"address": "10.0.0"}, {"node": "pve02; id"}, {"cores": "many"}, {"gateway": "x"}, {"bridge": "vmbr1 x"}, {"vlan": "-1"}):
            with self.assertRaises(BadRequest):
                self.ns["servers_command"]({**data, **bad})

    def test_proxmox_template(self):
        """A template's disk as small as it goes where none is asked for: the smallest a VM made from it can have"""
        data = {"action": "proxmox_template", "name": "ubuntu", "node": "pve01", "storage": "local", "disk_storage": "local-lvm", "bridge": "vmbr0",
                "vmid": 9000, "address": "10.0.0.15", "gateway": "10.0.0.1", "login": "root@pam", "password": "secret"}
        command = self.ns["servers_command"](data)[1]
        self.assertEqual(command[command.index("--disk") + 1], "4")
        self.assertNotIn("secret", command)
        # A name of its own where one is given; the console's root password only in the task's environment
        self.assertNotIn("--called", command)
        _title, command, environment = self.ns["servers_command"]({**data, "template_name": "ubuntu-web", "console_password": "console-word"})
        self.assertEqual(command[command.index("--called") + 1], "ubuntu-web")
        self.assertNotIn("console-word", command)
        self.assertEqual(environment["HARBOR_TEMPLATE_PASSWORD"], "console-word")
        with self.assertRaises(BadRequest):
            self.ns["servers_command"]({**data, "template_name": "web; id"})

    def test_proxmox_migrate(self):
        self.assertEqual(self.ns["servers_command"]({"action": "proxmox_migrate", "name": "test-01", "node": "pve01"})[1][2:],
                         ["servers", "proxmox-migrate", "test-01", "--node", "pve01"])
        with self.assertRaises(BadRequest):
            self.ns["servers_command"]({"action": "proxmox_migrate", "name": "test-01", "node": "pve01; id"})

    def test_member_hosts(self):
        for state in ("on", "off", "sync"):
            self.assertEqual(self.ns["servers_command"]({"action": "member_hosts", "name": "all", "state": state})[1][2:], ["master", "hosts", state])
        with self.assertRaises(BadRequest):
            self.ns["servers_command"]({"action": "member_hosts", "name": "all", "state": "show; id"})
        # Other names: each line one --name, none given keeps none, and only lines of text
        command = self.ns["servers_command"]({"action": "member_hosts", "name": "all", "state": "sync", "names": ["10.0.0.25 mail.example.com mail"]})[1]
        self.assertEqual(command[2:], ["master", "hosts", "sync", "--name", "10.0.0.25 mail.example.com mail"])
        command = self.ns["servers_command"]({"action": "member_hosts", "name": "all", "state": "on", "names": []})[1]
        self.assertEqual(command[2:], ["master", "hosts", "on", "--name", ""])
        for wrong in ("10.0.0.25 mail", [1], ["10.0.0.25 mail\n10.0.0.26 x"]):
            with self.assertRaises(BadRequest, msg=wrong):
                self.ns["servers_command"]({"action": "member_hosts", "name": "all", "state": "on", "names": wrong})

    def test_the_mail_servers_os(self):
        self.assertEqual(self.ns["servers_command"]({"action": "mail_os_update", "name": "mail-01", "scope": "security"})[1][2:], ["servers", "mail-os-update", "mail-01", "security"])
        self.assertEqual(self.ns["servers_command"]({"action": "mail_reboot", "name": "mail-01"})[1][2:], ["servers", "mail-reboot", "mail-01"])
        with self.assertRaises(BadRequest):
            self.ns["servers_command"]({"action": "mail_os_update", "name": "mail-01", "scope": "everything"})

    def test_the_loop_rule_of_a_relay_domain(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("mailcow_for_loop", ROOT_DIR / "lib/mailcow.py")
        mailcow = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mailcow)
        mailcow.load = lambda: {"server": "mail-01", "host": "mail.example.com"}
        self.ns["_mailcow"] = mailcow
        command = self.ns["servers_command"]
        # Split delivery off: no rule added, one there may still be removed
        with self.assertRaises(BadRequest):
            command({"action": "mail_loop", "name": "mail-01", "domain": "shop.dk", "mode": "add"})
        self.assertEqual(command({"action": "mail_loop", "name": "mail-01", "domain": "shop.dk", "mode": "remove"})[1][-2:], ["--remove", "shop.dk"])
        mailcow.load = lambda: {"server": "mail-01", "host": "mail.example.com", "split_delivery": True}
        self.assertEqual(command({"action": "mail_loop", "name": "mail-01", "domain": "Shop.dk", "mode": "add"})[1][2:], ["servers", "mail-loop", "mail-01", "--add", "shop.dk", "--by", "mx.google.com", "--code", "5.1.1", "--text", "Recipient address does not exist"])
        # The domain's own: its other mail server, code and words
        self.assertEqual(command({"action": "mail_loop", "name": "mail-01", "domain": "shop.dk", "mode": "add", "by": "*.MX.Example.net", "code": "5.7.1",
                                  "text": " No  such user "})[1][-6:], ["--by", "*.mx.example.net", "--code", "5.7.1", "--text", "No such user"])
        self.assertEqual(command({"action": "mail_loop", "name": "mail-01", "domain": "shop.dk", "mode": "remove"})[1][2:], ["servers", "mail-loop", "mail-01", "--remove", "shop.dk"])
        # Split delivery's loop protection on or off on the mail server itself
        self.assertEqual(command({"action": "mail_split", "name": "mail-01", "on": False})[1][2:], ["servers", "mail-loop", "mail-01", "--split", "off"])
        self.assertEqual(command({"action": "mail_split", "name": "mail-01", "on": True})[1][-2:], ["--split", "on"])
        with self.assertRaises(BadRequest):
            command({"action": "mail_split", "name": "web-01", "on": True})
        for wrong in ({"name": "mail-01", "domain": "shop.dk/ REJECT", "mode": "add"}, {"name": "mail-01", "domain": "shop.dk", "mode": "all"},
                      {"name": "web-01", "domain": "shop.dk", "mode": "add"}, {"name": "mail-01", "domain": "shop.dk", "mode": "add", "by": "x/ REJECT"},
                      {"name": "mail-01", "domain": "shop.dk", "mode": "add", "code": "4.1.1"}, {"name": "mail-01", "domain": "shop.dk", "mode": "add", "text": "a/b"}):
            with self.assertRaises(BadRequest, msg=wrong):
                command({"action": "mail_loop", **wrong})

    def test_only_administrators_start_them(self):
        source = (APP / "app.py").read_text()
        self.assertRegex(source, r'ADMIN_TASKS = \{"servers", "server_tool"')
        self.assertIn('require_admin()\n    if not os.path.isfile(HARBOR_COMMAND)', source)


if __name__ == "__main__":
    unittest.main()
