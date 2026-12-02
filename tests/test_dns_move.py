"""harbor dns move: a domain's DNS moved between Simply.com and Cloudflare, its steps as it planned them"""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from harbor.core.system import RecordingSystem, Stop
from harbor.server import dns_move

ROOT_DIR = Path(__file__).resolve().parents[1]


def load(name):
	spec = importlib.util.spec_from_file_location(f"dns_move_test_{name}", ROOT_DIR / "lib" / f"{name}.py")
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


ZONE = {"id": "0" * 31 + "1", "name": "example.dk", "status": "pending", "name_servers": ["sofia.ns.cloudflare.com", "woz.ns.cloudflare.com"]}
PRODUCT = {"object": "example.dk", "name": "example.dk", "name_idn": "example.dk", "managed": True, "name_servers": ["ns1.simply.com"]}


class DnsMoveTests(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.addCleanup(self.folder.cleanup)
		self.system = RecordingSystem(root=Path(self.folder.name))
		self.simply, self.cloudflare = load("simply"), load("cloudflare")
		self.simply.load = lambda: {"key": "k" * 40}
		self.simply.product_of = lambda settings, name: PRODUCT
		self.simply.records = lambda settings, product: [{"record_id": 1, "type": "A", "name": "@", "data": "192.0.2.10", "ttl": 3600},
			{"record_id": 2, "type": "NS", "name": "@", "data": "ns1.simply.com", "ttl": 3600}]
		self.simply.remove_dnssec = mock.Mock()
		self.simply.set_name_servers = mock.Mock()
		self.simply.create_record = mock.Mock()
		self.cloudflare.load = lambda: {"token": "t" * 40}
		self.cloudflare.records = lambda settings, zone: []
		self.cloudflare.create = mock.Mock()
		self.cloudflare.activation_check = mock.Mock()
		self.cloudflare.add_zone = mock.Mock(return_value=ZONE)
		patcher = mock.patch.object(dns_move, "_lib", lambda name: self.simply if name == "simply" else self.cloudflare)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_to_cloudflare_adds_it_makes_its_records_and_sets_the_name_servers(self):
		self.cloudflare.zones = lambda settings: []
		# Its keys at the registry until DNSSEC is taken off, and one look more while the registry is at it
		keys = [[{"type": "ds", "data": "1 13 2 AB"}], [{"type": "ds", "data": "1 13 2 AB"}], []]
		self.simply.dnssec_keys = lambda settings, product: keys.pop(0) if len(keys) > 1 else keys[0]
		dns_move.move(self.system, "example.dk", "cloudflare", "a" * 32)
		self.system.finished()
		self.cloudflare.add_zone.assert_called_once()
		self.assertEqual([call.args[2]["type"] for call in self.cloudflare.create.call_args_list], ["A"])
		self.simply.remove_dnssec.assert_called_once()
		self.assertEqual(self.system.slept, [dns_move.WAIT])
		self.simply.set_name_servers.assert_called_once_with({"key": "k" * 40}, "example.dk", ZONE["name_servers"])
		self.assertEqual([event for event in self.system.events if event[0] == "skip"], [])

	def test_a_domain_in_cloudflare_already_and_no_dnssec_skips_those_steps(self):
		self.cloudflare.zones = lambda settings: [ZONE]
		self.simply.dnssec_keys = lambda settings, product: []
		dns_move.move(self.system, "example.dk", "cloudflare")
		self.system.finished()
		self.cloudflare.add_zone.assert_not_called()
		self.simply.remove_dnssec.assert_not_called()
		self.assertEqual([text for kind, text in self.system.events if kind == "skip"], ["Add example.dk to Cloudflare", "Take DNSSEC off at the registry"])

	def test_dnssec_never_gone_at_the_registry_leaves_the_name_servers(self):
		self.cloudflare.zones = lambda settings: [ZONE]
		self.simply.dnssec_keys = lambda settings, product: [{"type": "ds", "data": "1 13 2 AB"}]
		with self.assertRaisesRegex(Stop, "not taken DNSSEC off yet"):
			dns_move.move(self.system, "example.dk", "cloudflare")
		self.simply.set_name_servers.assert_not_called()

	def test_a_busy_registry_is_asked_again(self):
		self.cloudflare.zones = lambda settings: [ZONE]
		self.simply.dnssec_keys = lambda settings, product: []
		self.simply.set_name_servers = mock.Mock(side_effect=[self.simply.SimplyError("Simply.com answered 409: locked"), None])
		dns_move.move(self.system, "example.dk", "cloudflare")
		self.system.finished()
		self.assertEqual(self.simply.set_name_servers.call_count, 2)

	def test_the_name_servers_stay_while_a_record_is_missing(self):
		self.cloudflare.zones = lambda settings: [ZONE]
		self.simply.dnssec_keys = lambda settings, product: []
		self.cloudflare.create = mock.Mock(side_effect=self.cloudflare.CloudflareError("no"))
		with self.assertRaisesRegex(Stop, "name servers are not moved"):
			dns_move.move(self.system, "example.dk", "cloudflare")
		self.simply.set_name_servers.assert_not_called()

	def test_back_to_simply_makes_cloudflare_s_records_there_then_its_name_servers(self):
		self.cloudflare.zones = lambda settings: [ZONE]
		self.cloudflare.records = lambda settings, zone: [{"type": "A", "name": "www.example.dk", "content": "192.0.2.20", "ttl": 1}]
		self.simply.dnssec_keys = lambda settings, product: []
		dns_move.move(self.system, "example.dk", "simply")
		self.system.finished()
		self.assertEqual(self.simply.create_record.call_args.args[2]["name"], "www")
		self.simply.set_name_servers.assert_called_once_with({"key": "k" * 40}, "example.dk", self.simply.SIMPLY_NAME_SERVERS)

	def test_back_to_simply_needs_it_in_cloudflare(self):
		self.cloudflare.zones = lambda settings: []
		with self.assertRaisesRegex(Stop, "not in Cloudflare"):
			dns_move.move(self.system, "example.dk", "simply")


if __name__ == "__main__":
	unittest.main()
