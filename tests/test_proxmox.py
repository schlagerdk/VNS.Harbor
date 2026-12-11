"""Proxmox in Harbor: the API token kept, a VM cloned from a cloud-init template, started and added as an empty server"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.cli import main  # noqa: E402
from harbor.core.system import RecordingSystem, Result  # noqa: E402
from harbor.server import proxmox  # noqa: E402

SETTINGS = {"host": "pve01.example.com", "port": 8006, "token_id": "harbor@pve!harbor", "secret": "0b9e3c1a-1111-2222-3333-444455556666",
	"fingerprint": "AA:" * 31 + "AA", "pool": "harbor"}
TEMPLATE = {"name": "ubuntu-2604-template", "boot": "order=scsi0", "scsi0": "ceph-vm:base-9000-disk-0,discard=on,size=10G",
	"ide2": "ceph-vm:vm-9000-cloudinit,media=cdrom", "sshkeys": urllib.parse.quote("ssh-rsa AAAAnode root@pve01\nssh-ed25519 AAAAme me@mac\n", safe="")}


class FakeProxmox:
	"""Proxmox's API as Harbor calls it: each call recorded, the answers kept to what a cluster would say"""

	def __init__(self, template=TEMPLATE):
		self.calls = []
		self.template = template

	def request(self, method, path, body=None):
		self.calls.append((method, path, body))
		data = None
		if path == "/version":
			data = {"version": "9.1.2"}
		elif path == "/cluster/resources?type=vm":
			data = [{"type": "qemu", "vmid": 9000, "name": "ubuntu-2604-template", "node": "pve01", "template": 1},
				{"type": "qemu", "vmid": 201, "name": "web-01", "node": "pve03", "template": 0}, {"type": "lxc", "vmid": 300, "node": "pve02"}]
		elif path == "/nodes":
			data = [{"node": "pve02", "status": "online"}, {"node": "pve01", "status": "online"}, {"node": "pve04", "status": "offline"}]
		elif path == "/cluster/options":
			data = {"keyboard": "da"}
		elif path == "/cluster/nextid":
			data = "205"
		elif path == "/nodes/pve01/qemu/9000/config":
			data = self.template
		elif path == "/nodes/pve02/qemu/205/config" and method == "GET":
			# The clone: its own MAC address, on the template's bridge
			data = {"net0": "virtio=BC:24:11:00:00:05,bridge=vmbr0,firewall=1"}
		elif path.endswith("/network?type=any_bridge"):
			data = [{"iface": "vmbr0"}, {"iface": "vmbr1"}]
		elif path.endswith("/clone") or path.endswith("/status/start") or path.endswith("/status/reboot"):
			data = "UPID:pve01:0001:clone"
		elif "/tasks/" in path:
			data = {"status": "stopped", "exitstatus": "OK"}
		elif path == "/nodes/pve02/status":
			data = {"cpuinfo": {"cpus": 48}}
		elif path == "/nodes/pve03/qemu/201/config":
			data = {"sockets": 2, "cores": 10, "memory": "32768", "numa": 0, "cpu": "host"}
		elif path == "/nodes/pve03/qemu/201/pending":
			data = [{"key": "cores", "value": 10}, {"key": "memory", "value": "32768", "pending": "49152"}, {"key": "name", "value": "web-01"}]
		elif path == "/nodes/pve03/status":
			data = {"cpuinfo": {"cpus": 32}}
		elif path == "/denied":
			return 403, "Permission check failed", json.dumps({"data": None, "message": "Permission check failed (/vms/9000, VM.Clone)\n"})
		return 200, "OK", json.dumps({"data": data})


VALUES = {"name": "web-03", "template": 9000, "vmid": 205, "node": "pve02", "sockets": 2, "cores": 8, "memory": 16, "disk": 40,
	"address": "10.0.0.15/24", "gateway": "10.0.0.1", "bridge": "vmbr1", "vlan": 3}


class ProxmoxTests(unittest.TestCase):
	def test_settings_are_checked_and_the_secret_is_kept_when_left_empty(self):
		kept = proxmox.validate({"host": "PVE01.example.com", "token_id": "harbor@pve!harbor", "secret": SETTINGS["secret"], "pool": "harbor"})
		self.assertEqual(kept["host"], "pve01.example.com")
		self.assertEqual(kept["port"], 8006)
		again = proxmox.validate({"host": "pve01.example.com", "token_id": "harbor@pve!harbor", "secret": ""}, kept)
		self.assertEqual(again["secret"], SETTINGS["secret"])
		for bad in ({"token_id": "harbor"}, {"host": "pve;id"}, {"secret": "x"}, {"pool": "a b"}):
			with self.assertRaises(ValueError):
				proxmox.validate({"host": "pve01", "token_id": "harbor@pve!harbor", "secret": SETTINGS["secret"], **bad})
		self.assertNotIn("secret", proxmox.shown(kept))

	def test_what_proxmox_refuses_is_said_as_it_said_it(self):
		with self.assertRaises(proxmox.ProxmoxError) as said:
			proxmox.call(SETTINGS, "GET", "/denied", connection=FakeProxmox())
		self.assertIn("VM.Clone", str(said.exception))

	def test_the_choices(self):
		fake = FakeProxmox()
		self.assertEqual(proxmox.templates(SETTINGS, fake), [{"vmid": 9000, "name": "ubuntu-2604-template", "node": "pve01"}])
		self.assertEqual(proxmox.nodes(SETTINGS, fake), ["pve01", "pve02"])
		self.assertEqual(proxmox.next_id(SETTINGS, fake), 205)
		self.assertEqual(proxmox.bridges(SETTINGS, fake), ["vmbr0", "vmbr1"])
		self.assertEqual(proxmox.network("virtio=AA,bridge=vmbr1,tag=3", "vmbr0", 0), "virtio=AA,bridge=vmbr0")

	def test_a_vm_is_cloned_given_its_address_and_keys_grown_and_started(self):
		fake = FakeProxmox()
		proxmox.create(SETTINGS, VALUES, ["ssh-ed25519 AAAAharbor harbor@one", "ssh-ed25519 AAAAme me@mac"], connection=fake, sleep=lambda seconds: None)
		clone = next(body for method, path, body in fake.calls if path.endswith("/clone"))
		self.assertEqual(clone, {"newid": 205, "name": "web-03", "full": 1, "target": "pve02", "pool": "harbor"})
		config = next(body for method, path, body in fake.calls if method == "PUT" and path == "/nodes/pve02/qemu/205/config")
		self.assertEqual(config["ipconfig0"], "ip=10.0.0.15/24,gw=10.0.0.1")
		self.assertEqual(config["memory"], 16384)
		self.assertEqual(config["sockets"], 2)
		# Its hotplug is its template's, which has none: nothing of it set, its cores those chosen
		self.assertEqual(config["cores"], 8)
		self.assertNotIn("vcpus", config)
		self.assertFalse(any("hotplug" in (body or {}) for _, _, body in fake.calls))
		# Its own MAC address kept, on the bridge and VLAN chosen
		self.assertEqual(config["net0"], "virtio=BC:24:11:00:00:05,bridge=vmbr1,tag=3,firewall=1")
		keys = urllib.parse.unquote(config["sshkeys"]).splitlines()
		# The template's keys, Harbor's added once
		self.assertEqual(keys, ["ssh-rsa AAAAnode root@pve01", "ssh-ed25519 AAAAme me@mac", "ssh-ed25519 AAAAharbor harbor@one"])
		self.assertIn(("PUT", "/nodes/pve02/qemu/205/resize", {"disk": "scsi0", "size": "40G"}), fake.calls)
		# Its cloud-init drive made again after its address is set, before it starts: else it boots with the template's
		order = [path for _, path, _ in fake.calls]
		self.assertLess(order.index("/nodes/pve02/qemu/205/cloudinit"), order.index("/nodes/pve02/qemu/205/status/start"))
		self.assertLess([i for i, (m, path, _) in enumerate(fake.calls) if m == "PUT" and path == "/nodes/pve02/qemu/205/config"][0],
			order.index("/nodes/pve02/qemu/205/cloudinit"))
		self.assertEqual(fake.calls[-2][1], "/nodes/pve02/qemu/205/status/start")
		# A template that adds CPUs while they run: room for twice those chosen (not all its node's 48), those chosen in use
		fake = FakeProxmox({**TEMPLATE, "hotplug": "network,disk,usb,cpu,memory", "numa": 1})
		proxmox.create(SETTINGS, VALUES, [], connection=fake, sleep=lambda seconds: None)
		config = next(body for method, path, body in fake.calls if method == "PUT" and path == "/nodes/pve02/qemu/205/config")
		self.assertEqual((config["sockets"], config["cores"], config["vcpus"]), (1, 32, 16))
		self.assertNotIn("hotplug", config)
		# Turned off on the template (or on without NUMA, which adds nothing): its clones none
		for template in ({**TEMPLATE, "hotplug": "network,disk,usb", "numa": 1}, {**TEMPLATE, "hotplug": "cpu,memory"}):
			fake = FakeProxmox(template)
			proxmox.create(SETTINGS, VALUES, [], connection=fake, sleep=lambda seconds: None)
			config = next(body for method, path, body in fake.calls if method == "PUT" and path == "/nodes/pve02/qemu/205/config")
			self.assertEqual(config["cores"], 8)

	def test_a_role_that_may_not_set_hotplug_says_what_to_do(self):
		"""Proxmox wants VM.Config.HWType for hotplug: a role made before 1.0.249 has it once set up again with root's login"""
		class Refusing(FakeProxmox):
			def request(self, method, path, body=None):
				if method == "PUT" and path.endswith("/config") and "hotplug" in (body or {}):
					self.calls.append((method, path, body))
					return 403, "Permission check failed", json.dumps({"data": None, "message": "Permission check failed (/vms/201, VM.Config.HWType)\n"})
				return super().request(method, path, body)
		self.assertIn("VM.Config.HWType", proxmox.PRIVILEGES)
		with self.assertRaisesRegex(proxmox.ProxmoxError, "Root login"):
			proxmox.enable_hotplug(SETTINGS, {"kind": "qemu", "node": "pve03", "vmid": 201}, Refusing())

	def test_memory_hotplug_only_at_sizes_proxmox_starts_with(self):
		"""prod-01 (64 GB) did not start after Turn on hotplug: "memory size (65536) must be aligned to 2048 for
		hotplugging". 1 GB, then DIMMs of 512 MB, 1 GB, 2 GB … 32 of each: above 49 GB odd GB only"""
		self.assertEqual([proxmox.hotplug_memory(gb * 1024) // 1024 for gb in (1, 2, 16, 17, 32, 49, 50, 51, 64, 65, 113, 114)],
			[1, 2, 16, 17, 32, 49, 51, 51, 65, 65, 113, 117])
		self.assertEqual(proxmox.hotplug_memory_problem(32768), "")
		self.assertEqual(proxmox.hotplug_memory_problem(65536), "With memory hotplug Proxmox starts it with 63 or 65 GB, not 64.")
		# Turned on for a VM of 64 GB: its memory raised to 65, which it starts with, and said
		fake = FakeProxmox()
		guest = {"kind": "qemu", "node": "pve03", "vmid": 201}
		original = fake.request
		fake.request = lambda method, path, body=None: (200, "OK", json.dumps({"data": {"sockets": 1, "cores": 24, "memory": "65536", "numa": 0}})) \
			if method == "GET" and path == "/nodes/pve03/qemu/201/config" else original(method, path, body)
		found = proxmox.enable_hotplug(SETTINGS, guest, fake, max_cpus=24)
		put = next(body for method, path, body in fake.calls if method == "PUT")
		self.assertEqual((put["memory"], put["numa"]), (66560, 1))
		self.assertEqual(found["memory_raised_to"], 66560)
		# Changed to 64 GB with memory hotplug on: refused, nothing changed
		plugged = {"sockets": 1, "cores": 8, "vcpus": 4, "memory": "32768", "numa": 1, "hotplug": "network,disk,usb,cpu,memory"}
		fake = FakeProxmox()
		fake.request = lambda method, path, body=None: (200, "OK", json.dumps({"data": plugged})) if path == "/nodes/pve03/qemu/201/config" \
			else (200, "OK", json.dumps({"data": []})) if path.endswith("/pending") else original(method, path, body)
		with self.assertRaisesRegex(proxmox.ProxmoxError, "63 or 65 GB, not 64"):
			proxmox.resize(SETTINGS, guest, memory_mb=65536, connection=fake)

	def test_a_vms_hardware_and_what_waits_for_its_restart(self):
		"""More memory given in Proxmox to a VM without hotplug waits for its restart: said so, and hotplug turned on"""
		guest = {"kind": "qemu", "node": "pve03", "vmid": 201, "name": "web-01"}
		found = proxmox.hardware(SETTINGS, guest, FakeProxmox())
		self.assertEqual((found["cpu_hotplug"], found["memory_hotplug"], found["vcpus"], found["max_cpus"]), (False, False, 20, 20))
		self.assertEqual(found["waiting"], {"memory": {"now": "32768", "then": "49152"}})
		fake = FakeProxmox()
		proxmox.enable_hotplug(SETTINGS, guest, fake)
		self.assertIn(("PUT", "/nodes/pve03/qemu/201/config", {"hotplug": "network,disk,usb,cpu,memory", "numa": 1, "sockets": 1, "cores": 32, "vcpus": 20}), fake.calls)
		# Its room for CPUs as chosen: a VM with 4 got room for its node's 128 (cores 128), not chosen and not wanted
		fake = FakeProxmox()
		proxmox.enable_hotplug(SETTINGS, guest, fake, max_cpus=24)
		self.assertIn(("PUT", "/nodes/pve03/qemu/201/config", {"hotplug": "network,disk,usb,cpu,memory", "numa": 1, "sockets": 1, "cores": 24, "vcpus": 20}), fake.calls)
		for wrong in (33, 19):
			with self.assertRaises(proxmox.ProxmoxError):
				proxmox.enable_hotplug(SETTINGS, guest, FakeProxmox(), max_cpus=wrong)
		self.assertEqual((proxmox.suggested_room(4, 128), proxmox.suggested_room(20, 32), proxmox.suggested_room(4, 0)), (8, 32, 8))
		# Laid out as its node's CPUs: in one socket while they fit in one of its, else over its sockets (2 × 64 for 128)
		node = {"cpus": 128, "sockets": 2}
		self.assertEqual(proxmox.cpu_room(4, 128, node), {"sockets": 2, "cores": 64, "vcpus": 4})
		self.assertEqual(proxmox.cpu_room(4, 8, node), {"sockets": 1, "cores": 8, "vcpus": 4})
		self.assertEqual(proxmox.cpu_room(4, 64, node), {"sockets": 1, "cores": 64, "vcpus": 4})
		self.assertEqual(proxmox.cpu_room(4, 96, node), {"sockets": 2, "cores": 48, "vcpus": 4})
		self.assertEqual(proxmox.cpu_room(4, 96, {"cpus": 0, "sockets": 0}), {"sockets": 1, "cores": 96, "vcpus": 4})
		self.assertEqual((found["node_cpus"], found["vcpus_then"], found["max_cpus_then"]), (32, 20, 20))
		# Hotplug without NUMA adds nothing while it runs; "1" is Proxmox's default, "0" none
		self.assertEqual(proxmox.hotplugged({"hotplug": "cpu,memory"}), set())
		self.assertEqual(proxmox.hotplugged({"hotplug": "1", "numa": 1}), {"network", "disk", "usb"})
		self.assertEqual(proxmox.hotplugged({"hotplug": "0", "numa": 1}), set())
		# A container takes it all while it runs
		self.assertEqual(proxmox.hardware(SETTINGS, {"kind": "lxc", "node": "pve02", "vmid": 300}, FakeProxmox())["kind"], "lxc")
		with self.assertRaises(proxmox.ProxmoxError):
			proxmox.enable_hotplug(SETTINGS, {"kind": "lxc", "node": "pve02", "vmid": 300}, FakeProxmox())

	def test_an_addresss_vlan_from_the_guests_in_its_network(self):
		"""New VM's address typed: the VLAN, bridge and gateway most guests in its network have, and the one that has it"""
		configs = {"/nodes/pve03/qemu/201/config": {"ipconfig0": "ip=10.3.0.19/24,gw=10.3.0.1", "net0": "virtio=AA,bridge=vmbr0,tag=3"},
			"/nodes/pve02/lxc/300/config": {"net0": "name=eth0,bridge=vmbr0,ip=10.3.0.17/24,gw=10.3.0.1,tag=3,type=veth"},
			"/nodes/pve02/lxc/301/config": {"net0": "name=eth0,bridge=vmbr1,ip=10.10.10.100/24,gw=10.10.10.1,type=veth"}}

		class Guests(FakeProxmox):
			def request(self, method, path, body=None):
				if path == "/cluster/resources?type=vm":
					self.calls.append((method, path, body))
					return 200, "OK", json.dumps({"data": [{"type": "qemu", "vmid": 9000, "node": "pve01", "template": 1},
						{"type": "qemu", "vmid": 201, "name": "web-01", "node": "pve03"}, {"type": "lxc", "vmid": 300, "name": "web-02", "node": "pve02"},
						{"type": "lxc", "vmid": 301, "name": "mail", "node": "pve02"}]})
				if path in configs:
					return 200, "OK", json.dumps({"data": configs[path]})
				return super().request(method, path, body)
		found = proxmox.address_neighbours(SETTINGS, "10.3.0.40", connection=Guests())
		self.assertEqual(found, {"holder": None, "vlan": "3", "bridge": "vmbr0", "gateway": "10.3.0.1"})
		found = proxmox.address_neighbours(SETTINGS, "10.3.0.17", connection=Guests())
		self.assertEqual(found["holder"], {"kind": "lxc", "vmid": 300, "name": "web-02", "node": "pve02"})
		# A network with no VLAN tag on its guests: none
		self.assertEqual(proxmox.address_neighbours(SETTINGS, "10.10.10.5", connection=Guests())["vlan"], "")
		self.assertEqual(proxmox.address_neighbours(SETTINGS, "172.16.0.5", connection=Guests()), {"holder": None, "vlan": "", "bridge": "", "gateway": ""})

	def test_a_vms_size_changed_from_harbor(self):
		"""CPUs, memory and disks changed from Harbor, not in Proxmox: within its room while hotplug is on, disks only grown"""
		class Sized(FakeProxmox):
			def __init__(self, config):
				super().__init__()
				self.config = config

			def request(self, method, path, body=None):
				if method == "GET" and path == "/nodes/pve03/qemu/201/config":
					self.calls.append((method, path, body))
					return 200, "OK", json.dumps({"data": self.config})
				if path == "/nodes/pve03/qemu/201/pending":
					self.calls.append((method, path, body))
					return 200, "OK", json.dumps({"data": []})
				return super().request(method, path, body)
		guest = {"kind": "qemu", "node": "pve03", "vmid": 201}
		plugged = {"sockets": 1, "cores": 8, "vcpus": 4, "memory": "8192", "numa": 1, "hotplug": "network,disk,usb,cpu,memory",
			"boot": "order=scsi0", "scsi0": "ceph-vm:vm-201-disk-0,size=40G", "ide2": "ceph-vm:vm-201-cloudinit,media=cdrom"}
		fake = Sized(plugged)
		proxmox.resize(SETTINGS, guest, cpus=6, memory_mb=12288, disks={"scsi0": 60}, connection=fake)
		self.assertIn(("POST", "/nodes/pve03/qemu/201/config", {"vcpus": 6, "memory": 12288}), fake.calls)
		self.assertIn(("PUT", "/nodes/pve03/qemu/201/resize", {"disk": "scsi0", "size": "60G"}), fake.calls)
		self.assertEqual(proxmox.guest_disks(plugged), [{"key": "scsi0", "size_gb": 40.0}])
		# Past its room (8): room made for them, as its node's (pve03: 32 CPUs, sockets not known), at its restart
		fake = Sized(plugged)
		proxmox.resize(SETTINGS, guest, cpus=12, connection=fake)
		self.assertIn(("POST", "/nodes/pve03/qemu/201/config", {"sockets": 1, "cores": 12, "vcpus": 12}), fake.calls)

		# Proxmox keeps what it could not hotplug in its pending config, and says a hotplug problem: CPUs past its room
		# (min-test could not take 32 on a VM of 16: "vcpus: hotplug problem - you can't add more vcpus than maxcpus").
		# It waits for its reboot, not refused
		class Pending(Sized):
			def __init__(self, config, keeps=True, running=False):
				super().__init__(config)
				self.keeps, self.running, self.waiting = keeps, running, []

			def request(self, method, path, body=None):
				if method == "POST" and path == "/nodes/pve03/qemu/201/config":
					self.calls.append((method, path, body))
					if self.keeps:
						self.waiting = [{"key": key, "value": self.config.get(key), "pending": value} for key, value in body.items()]
					return 200, "OK", json.dumps({"data": "UPID:pve03:0001:qmconfig"})
				if "/tasks/" in path:
					return 200, "OK", json.dumps({"data": {"status": "running"} if self.running
						else {"status": "stopped", "exitstatus": "vcpus: hotplug problem - you can't add more vcpus than maxcpus"}})
				if path == "/nodes/pve03/qemu/201/pending":
					return 200, "OK", json.dumps({"data": self.waiting})
				return super().request(method, path, body)
		fake = Pending(plugged)
		found = proxmox.resize(SETTINGS, guest, cpus=12, connection=fake)
		self.assertTrue(fake.waiting)
		self.assertNotIn("busy", found)
		# Not kept: said as Proxmox says it
		with self.assertRaisesRegex(proxmox.ProxmoxError, "hotplug problem"):
			proxmox.resize(SETTINGS, guest, cpus=12, connection=Pending(plugged, keeps=False))
		# Less memory while it runs: Proxmox empties it out of the VM first, which takes a while. Left to it in the
		# background (busy), and its memory not changed again until that is done
		class Emptying(Pending):
			def request(self, method, path, body=None):
				if path == "/nodes/pve03/tasks?vmid=201&source=active":
					return 200, "OK", json.dumps({"data": [{"type": "qmconfig", "id": "201"}] if self.waiting else []})
				return super().request(method, path, body)
		fake = Emptying(plugged, running=True)
		found = proxmox.resize(SETTINGS, guest, memory_mb=4096, connection=fake, patience=0, sleep=lambda seconds: None)
		self.assertIn(("POST", "/nodes/pve03/qemu/201/config", {"memory": 4096}), fake.calls)
		self.assertTrue(found["busy"])
		self.assertTrue(found["changing"])
		with self.assertRaisesRegex(proxmox.ProxmoxError, "still giving its memory back"):
			proxmox.resize(SETTINGS, guest, memory_mb=2048, connection=fake)
		# Its CPUs still changed meanwhile
		proxmox.resize(SETTINGS, guest, cpus=6, connection=fake, patience=0, sleep=lambda seconds: None)
		self.assertIn(("POST", "/nodes/pve03/qemu/201/config", {"vcpus": 6}), fake.calls)
		# Past its node, a disk shrunk or unknown: refused, nothing changed
		for wrong in ({"cpus": 33}, {"disks": {"scsi0": 30}}, {"disks": {"scsi1": 30}}):
			fake = Sized(plugged)
			with self.assertRaises(proxmox.ProxmoxError):
				proxmox.resize(SETTINGS, guest, connection=fake, **wrong)
			self.assertFalse([call for call in fake.calls if call[0] in ("PUT", "POST")])
		# A container that sees all its node's CPUs, held to 24 by its CPU limit: 24 is what it has, and 16 its limit alone
		# (its cores left unlimited, as they were: 16 set them too)
		class Container(FakeProxmox):
			def request(self, method, path, body=None):
				if method == "GET" and path == "/nodes/pve02/lxc/300/config":
					self.calls.append((method, path, body))
					return 200, "OK", json.dumps({"data": {"cpulimit": "24", "memory": 32768, "rootfs": "local:300/vm-300-disk-0.raw,size=40G"}})
				return super().request(method, path, body)
		container = {"kind": "lxc", "node": "pve02", "vmid": 300}
		found = proxmox.hardware(SETTINGS, container, Container())
		self.assertEqual((found["cores"], found["cpulimit"], found["disks"]), (0, 24.0, [{"key": "rootfs", "size_gb": 40.0}]))
		fake = Container()
		proxmox.resize(SETTINGS, container, cpus=24, connection=fake)
		self.assertFalse([call for call in fake.calls if call[0] == "PUT"])
		fake = Container()
		proxmox.resize(SETTINGS, container, cpus=16, connection=fake)
		self.assertIn(("PUT", "/nodes/pve02/lxc/300/config", {"cpulimit": 16}), fake.calls)
		# Its swap, as Proxmox keeps it beside its memory: 0 none
		self.assertEqual(found["swap_mb"], 0)
		fake = Container()
		proxmox.resize(SETTINGS, container, swap_mb=8192, connection=fake)
		self.assertIn(("PUT", "/nodes/pve02/lxc/300/config", {"swap": 8192}), fake.calls)
		# Without hotplug: cores, at its restart; shared evenly over its sockets
		fake = Sized({"sockets": 2, "cores": 2, "memory": "8192", "scsi0": "ceph-vm:vm-201-disk-0,size=40G"})
		proxmox.resize(SETTINGS, guest, cpus=8, memory_mb=4096, connection=fake)
		self.assertIn(("POST", "/nodes/pve03/qemu/201/config", {"cores": 4, "memory": 4096}), fake.calls)
		with self.assertRaises(proxmox.ProxmoxError):
			proxmox.resize(SETTINGS, guest, cpus=5, connection=Sized({"sockets": 2, "cores": 2, "memory": "8192"}))

	def test_a_template_without_cloud_init_is_refused(self):
		fake = FakeProxmox({**TEMPLATE, "ide2": "none,media=cdrom"})
		with self.assertRaises(proxmox.ProxmoxError) as said:
			proxmox.create(SETTINGS, VALUES, [], connection=fake, sleep=lambda seconds: None)
		self.assertIn("no cloud-init drive", str(said.exception))
		self.assertFalse(any(path.endswith("/clone") for _, path, _ in fake.calls))

	def test_values_are_checked(self):
		self.assertEqual(proxmox.checked(VALUES)["address"], "10.0.0.15/24")
		# An address alone is a /24, as most are; one with another prefix keeps it (1.0.150)
		self.assertEqual(proxmox.checked({**VALUES, "address": "10.0.0.15"})["address"], "10.0.0.15/24")
		self.assertEqual(proxmox.checked({**VALUES, "address": "10.0.0.15/16"})["address"], "10.0.0.15/16")
		for bad in ({"name": "Web 03"}, {"address": "10.0.0"}, {"gateway": "x"}, {"memory": 0}, {"vmid": 5}, {"bridge": ""}, {"bridge": "vmbr1;x"},
				{"vlan": 5000}, {"sockets": 9}):
			with self.assertRaises(ValueError):
				proxmox.checked({**VALUES, **bad})

	def test_new_vm_restarts_once_when_its_first_boot_did_not_take_its_address(self):
		"""Ubuntu 26.04's cloud image: DHCP before cloud-init names the card, at the first boot only. Restarted once, it answers"""
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			(root / "etc/harbor/secrets").mkdir(parents=True)
			(root / "etc/harbor/secrets/proxmox.json").write_text(json.dumps(SETTINGS))
			(root / "etc/harbor/ssh").mkdir(parents=True)
			(root / "etc/harbor/ssh/id_ed25519").write_text("private")
			(root / "etc/harbor/ssh/id_ed25519.pub").write_text("ssh-ed25519 AAAAharbor harbor@one\n")
			fake = FakeProxmox()
			restarted = []
			original = fake.request

			def request(method, path, body=None):
				if path.endswith("/status/reboot"):
					restarted.append(path)
				return original(method, path, body)
			fake.request = request

			def ssh(argv):
				if argv[-1].startswith("test -f /var/lib/cloud/instance/boot-finished"):
					return "" if restarted else Result(255, "", "No route to host")
				return json.dumps({"python": "3.14.0", "os_id": "ubuntu", "harbor": None, "admin": "", "own_sites": []}) if argv[-1] == "python3 -" else ""
			system = RecordingSystem(root=root, answers={"ssh": ssh, "hostname": "one"})
			with mock.patch.object(proxmox, "Connection", lambda settings, timeout=30: fake):
				code = main(["servers", "new-vm", "web-03", "--template", "9000", "--vmid", "205", "--node", "pve02", "--address", "10.0.0.15/24",
					"--gateway", "10.0.0.1", "--bridge", "vmbr1"], system)
			self.assertEqual(code, 0, system.said)
			self.assertEqual(restarted, ["/nodes/pve02/qemu/205/status/reboot"])

	def test_new_vm_waits_for_its_first_boot_and_adds_it_as_an_empty_server(self):
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			(root / "etc/harbor/secrets").mkdir(parents=True)
			(root / "etc/harbor/secrets/proxmox.json").write_text(json.dumps(SETTINGS))
			(root / "etc/harbor/ssh").mkdir(parents=True)
			(root / "etc/harbor/ssh/id_ed25519").write_text("private")
			(root / "etc/harbor/ssh/id_ed25519.pub").write_text("ssh-ed25519 AAAAharbor harbor@one\n")
			os.symlink("/usr/share/zoneinfo/Europe/Copenhagen", root / "etc/localtime")
			booted = []

			def ssh(argv):
				if argv[-1].startswith("test -f /var/lib/cloud/instance/boot-finished"):
					booted.append(True)
					return "" if len(booted) > 2 else Result(255, "", "Connection refused")
				return json.dumps({"python": "3.14.0", "os_id": "ubuntu", "harbor": None, "admin": "", "own_sites": []}) if argv[-1] == "python3 -" else ""
			system = RecordingSystem(root=root, answers={"ssh": ssh, "hostname": "one"})
			fake = FakeProxmox()
			with mock.patch.object(proxmox, "Connection", lambda settings, timeout=30: fake):
				code = main(["servers", "new-vm", "web-03", "--template", "9000", "--vmid", "205", "--node", "pve02", "--cores", "8",
					"--memory", "16", "--disk", "40", "--address", "10.0.0.15/24", "--gateway", "10.0.0.1", "--bridge", "vmbr1", "--vlan", "3"], system)
			self.assertEqual(code, 0, system.said)
			self.assertEqual(len(booted), 3)
			saved = json.loads((root / "var/lib/harbor/servers.json").read_text())
			self.assertEqual(saved["web-03"]["host"], "10.0.0.15")
			self.assertIn("It is empty: set it up from its card", system.said[-1])
			# No password: Harbor's key went in through cloud-init
			self.assertFalse(any(command.startswith("sshpass") for command in system.commands))
			# The guest agent, which the cloud image has not
			self.assertTrue(any("apt-get install -y -q qemu-guest-agent" in command for command in system.commands))
			# This server's time zone, where the cloud image is in UTC
			self.assertTrue(any(command.endswith("timedatectl set-timezone Europe/Copenhagen") for command in system.commands))
			# The keyboard Proxmox is set to (da), on its console
			self.assertTrue(any("XKBLAYOUT=\\\"dk\\\"" in command or 'XKBLAYOUT="dk"' in command for command in system.commands), system.commands)
			# No network in its initrd, so cloud-init gives it its address at once; the agent's package lists read first
			self.assertTrue(any("90-harbor-no-network.conf" in command for command in system.commands))
			# Up to date from the start, with the guest agent where the template has it not (its package lists read first)
			self.assertTrue(any("apt-get update -q" in command and "full-upgrade" in command and "dpkg -s qemu-guest-agent" in command
				for command in system.commands))


	def test_the_update_succeeds_when_no_restart_is_asked_for(self):
		"""new-prod-01 was updated and its agent ran, yet New VM warned: the command ended in the failed test for a restart"""
		import subprocess
		with tempfile.TemporaryDirectory() as folder:
			for tool, code in (("apt-get", 0), ("dpkg", 0), ("systemctl", 0)):
				Path(folder, tool).write_text(f"#!/bin/sh\nexit {code}\n")
				os.chmod(Path(folder, tool), 0o755)
			run = lambda: subprocess.run(["bash", "-c", proxmox.UPDATE], capture_output=True, text=True,
				env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"})
			done = run()
			if not Path("/var/run/reboot-required").exists():
				self.assertEqual((done.returncode, done.stdout.strip()), (0, ""))
			# A failed update is still one
			Path(folder, "apt-get").write_text("#!/bin/sh\nexit 100\n")
			self.assertNotEqual(run().returncode, 0)

	def test_a_taken_id_name_or_address_is_said_before_anything_is_made(self):
		"""New VM with an ID Proxmox has, a name in Servers or Proxmox, or another's address: said at once, nothing cloned"""
		fake = FakeProxmox()
		found = proxmox.conflicts(SETTINGS, {"vmid": 201, "name": "web-01", "address": "10.0.0.9/24"}, {"db-01": {"host": "10.0.0.9"}}, fake)
		self.assertEqual(found["vmid"], "VM ID 201 is taken: web-01, a VM on pve03.")
		self.assertEqual(found["vm_name"], "Proxmox has web-01 already: a VM, 201 on pve03.")
		self.assertEqual(found["address"], "10.0.0.9 is db-01's in Servers.")
		self.assertEqual(proxmox.conflicts(SETTINGS, {"vmid": 205, "name": "web-03", "address": "10.0.0.15/24"}, {"web-01": {"host": "10.0.0.9"}}, fake), {})
		self.assertEqual(proxmox.conflicts(SETTINGS, {"vmid": 205, "name": "web-01", "address": ""}, {"web-01": {"host": "10.0.0.9"}}, fake),
			{"vm_name": "There is a server web-01 in Servers already."})
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			(root / "etc/harbor/secrets").mkdir(parents=True)
			(root / "etc/harbor/secrets/proxmox.json").write_text(json.dumps(SETTINGS))
			system = RecordingSystem(root=root)
			with mock.patch.object(proxmox, "Connection", lambda settings, timeout=30: fake):
				code = main(["servers", "new-vm", "web-03", "--template", "9000", "--vmid", "201", "--node", "pve02", "--cores", "8",
					"--memory", "16", "--disk", "40", "--address", "10.0.0.15/24", "--gateway", "10.0.0.1", "--bridge", "vmbr1", "--vlan", "3"], system)
			self.assertNotEqual(code, 0)
			self.assertIn("VM ID 201 is taken", "\n".join(system.said))
			self.assertFalse(any(path.endswith("/clone") for _, path, _ in fake.calls))

	def test_a_server_s_health_and_its_move_to_another_node(self):
		calls = []

		class Fake(FakeProxmox):
			def request(self, method, path, body=None):
				calls.append((method, path, body))
				data = None
				if path == "/cluster/resources?type=vm":
					data = [{"type": "qemu", "vmid": 201, "node": "pve03", "name": "test-01", "status": "running"}]
				elif path == "/nodes/pve03/qemu/201/config":
					data = {"ipconfig0": "ip=10.0.0.19/24,gw=10.0.0.1"}
				elif path == "/nodes/pve03/qemu/201/status/current":
					data = {"status": "running", "uptime": 3600, "cpu": 0.125, "cpus": 8, "mem": 4 * 2**30, "maxmem": 16 * 2**30}
				elif path == "/nodes/pve03/status":
					data = {"cpu": 0.3, "memory": {"used": 100, "total": 400}, "loadavg": ["1.0", "0.9", "0.8"]}
				elif path.startswith("/nodes/pve03/rrddata"):
					data = [{"cpu": 0.3}, {"cpu": 0.35}]
				elif path.startswith("/nodes/pve03/qemu/201/rrddata"):
					data = [{"cpu": 0.1, "mem": 2**30, "maxmem": 2**32}, {"cpu": None}, {"cpu": 0.2, "mem": 2**31, "maxmem": 2**32}]
				elif path == "/nodes":
					data = [{"node": "pve01", "status": "online"}, {"node": "pve03", "status": "online"}]
				elif path.endswith("/migrate"):
					data = "UPID:migrate"
				elif "/tasks/" in path:
					data = {"status": "stopped", "exitstatus": "OK"}
				return 200, "OK", json.dumps({"data": data})
		fake = Fake()
		guest = proxmox.find_guest(SETTINGS, "10.0.0.19", fake)
		self.assertEqual((guest["kind"], guest["node"], guest["vmid"]), ("qemu", "pve03", 201))
		# A server in Servers by its name (kikayo, not its address) is found by the address the name has
		with mock.patch.object(proxmox.socket, "getaddrinfo", lambda host, *args: [(2, 1, 6, "", ("10.0.0.19", 0))] if host == "test-01" else []):
			self.assertEqual(proxmox.find_guest(SETTINGS, "test-01", fake)["vmid"], 201)
		found = proxmox.health(SETTINGS, guest, fake)
		self.assertEqual(found["now"]["cpu"], 12.5)
		# A VM's disk is inside it: no line for it; the node's CPU has one
		self.assertEqual(found["history"], {"cpu": [10.0, 20.0], "memory": [25.0, 50.0], "disk": [], "node": [30.0, 35.0]})
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			(root / "etc/harbor/secrets").mkdir(parents=True)
			(root / "etc/harbor/secrets/proxmox.json").write_text(json.dumps(SETTINGS))
			(root / "var/lib/harbor").mkdir(parents=True)
			(root / "var/lib/harbor/servers.json").write_text(json.dumps({"test-01": {"host": "10.0.0.19", "user": "root", "port": 22}}))
			system = RecordingSystem(root=root)
			with mock.patch.object(proxmox, "Connection", lambda settings, timeout=30: fake):
				self.assertEqual(main(["servers", "proxmox-migrate", "test-01", "--node", "pve01"], system), 0, system.said)
				# Live, as a VM that runs; not to the node it is on
				self.assertIn(("POST", "/nodes/pve03/qemu/201/migrate", {"target": "pve01", "online": 1}), calls)
				system = RecordingSystem(root=root)
				self.assertEqual(main(["servers", "proxmox-migrate", "test-01", "--node", "pve03"], system), 1)
				self.assertIn("runs on pve03 already", system.said[-1])


class PutKeyTests(unittest.TestCase):
	"""Harbor's key put on a VM that takes no password over SSH, through its QEMU guest agent (1.0.149)"""

	class Agent(FakeProxmox):
		def __init__(self, status="running", exitcode=0):
			super().__init__()
			self.status, self.exitcode = status, exitcode

		def request(self, method, path, body=None):
			self.calls.append((method, path, body))
			answers = {"/cluster/resources?type=vm": [{"type": "qemu", "vmid": 9000, "node": "pve01", "template": 1},
			                                          {"type": "qemu", "vmid": 215, "name": "mail", "node": "pve02", "template": 0, "status": self.status}],
			           "/nodes/pve02/qemu/215/config": {"ipconfig0": "ip=10.0.0.2/24,gw=10.0.0.1"},
			           "/nodes/pve02/qemu/215/agent/exec": {"pid": 7},
			           "/nodes/pve02/qemu/215/agent/exec-status?pid=7": {"exited": 1, "exitcode": self.exitcode}}
			return 200, "OK", json.dumps({"data": answers.get(path)})

	SETTINGS = {"host": "pve.example.com", "token_id": "harbor@pve!harbor", "secret": "s", "fingerprint": "x"}
	KEY = "ssh-ed25519 AAAAharbor harbor@one"

	def test_added_through_the_agent_never_written_over(self):
		agent = self.Agent()
		self.assertTrue(proxmox.put_key(self.SETTINGS, "10.0.0.2", self.KEY, connection=agent, sleep=lambda seconds: None))
		method, path, body = next(call for call in agent.calls if call[1].endswith("/agent/exec"))
		self.assertEqual((method, body["command"][:2]), ("POST", ["sh", "-c"]))
		script = body["command"][2]
		self.assertIn(f"grep -qxF '{self.KEY}'", script)
		self.assertIn(">> \"$f\"", script, "added to the file, never written over")
		self.assertIn("getent passwd root", script)
		# The command as Proxmox takes an array: the same name again for each part
		self.assertEqual(urllib.parse.urlencode(body, doseq=True).count("command="), 3)

	def test_not_where_it_cannot_be(self):
		self.assertFalse(proxmox.put_key(self.SETTINGS, "10.0.0.9", self.KEY, connection=self.Agent()), "no VM has the address")
		self.assertFalse(proxmox.put_key(self.SETTINGS, "10.0.0.2", self.KEY, connection=self.Agent(status="stopped")), "not running")
		self.assertFalse(proxmox.put_key(self.SETTINGS, "10.0.0.2", self.KEY, connection=self.Agent(exitcode=1), sleep=lambda seconds: None), "it failed there")
		agent = self.Agent()
		self.assertFalse(proxmox.put_key(self.SETTINGS, "10.0.0.2", "ssh-ed25519 AAAA x' ; rm -rf /", connection=agent), "not a key")
		self.assertEqual(agent.calls, [])


class SetUpFromRootTests(unittest.TestCase):
	"""Root's login given once: Harbor's own role, user and token made, only the token kept"""

	class Fake:
		def __init__(self, roles=(), users=(), pools=(), tfa=False):
			self.calls = []
			self.roles, self.users, self.pools, self.tfa = roles, users, pools, tfa

		def request(self, method, path, body=None):
			self.calls.append((method, path, body))
			data = None
			if path == "/access/ticket":
				data = {"ticket": "PVE:!tfa!x" if self.tfa else "PVE:root@pam:abc", "CSRFPreventionToken": "csrf", "username": "root@pam"}
			elif path == "/access/roles" and method == "GET":
				data = [{"roleid": name} for name in self.roles]
			elif path == "/access/users" and method == "GET":
				data = [{"userid": name} for name in self.users]
			elif path == "/pools" and method == "GET":
				data = [{"poolid": name} for name in self.pools]
			elif "/token/" in path and method == "DELETE":
				return 500, "no such token", json.dumps({"data": None, "message": "no such token"})
			elif "/token/" in path and method == "POST":
				data = {"full-tokenid": "harbor@pve!" + path.rsplit("/", 1)[1], "value": "0b9e3c1a-aaaa-bbbb-cccc-ddddeeeeffff"}
			return 200, "OK", json.dumps({"data": data})

	def test_a_first_set_up_makes_the_role_user_pool_acl_and_token(self):
		fake = self.Fake()
		settings, done = proxmox.set_up({"host": "pve01.example.com", "user": "root@pam", "password": "s3cret", "pool": "harbor", "fingerprint": "AA:" * 31 + "AA"},
			connection=fake, host_name="linux-01.example.com")
		calls = [(method, path) for method, path, _body in fake.calls]
		self.assertIn(("POST", "/access/roles"), calls)
		self.assertIn(("POST", "/access/users"), calls)
		self.assertIn(("POST", "/pools"), calls)
		acl = next(body for method, path, body in fake.calls if path == "/access/acl")
		self.assertEqual(acl, {"path": "/", "users": "harbor@pve", "roles": "Harbor", "propagate": 1})
		role = next(body for method, path, body in fake.calls if path == "/access/roles" and method == "POST")
		self.assertIn("VM.Migrate", role["privs"].split(","))
		# A token of this server's own, its secret kept, root's password not
		self.assertEqual(settings["token_id"], "harbor@pve!harbor-linux-01")
		self.assertEqual(settings["secret"], "0b9e3c1a-aaaa-bbbb-cccc-ddddeeeeffff")
		self.assertNotIn("s3cret", json.dumps(settings))
		self.assertEqual(next(body for method, path, body in fake.calls if "/token/" in path and method == "POST")["privsep"], 0)
		self.assertEqual(len(done), 5)

	def test_run_again_brings_the_role_up_to_date_and_makes_the_token_anew(self):
		fake = self.Fake(roles=("Harbor",), users=("harbor@pve",), pools=("harbor",))
		proxmox.set_up({"host": "pve01.example.com", "password": "s3cret", "pool": "harbor"}, connection=fake, host_name="linux-01")
		calls = [(method, path) for method, path, _body in fake.calls]
		self.assertIn(("PUT", "/access/roles/Harbor"), calls)
		self.assertNotIn(("POST", "/access/users"), calls)
		self.assertNotIn(("POST", "/pools"), calls)
		self.assertLess(calls.index(("DELETE", "/access/users/harbor@pve/token/harbor-linux-01")), calls.index(("POST", "/access/users/harbor@pve/token/harbor-linux-01")))

	def test_without_a_pool_given_harbor_s_own_is_made_and_kept(self):
		fake = self.Fake()
		settings, _done = proxmox.set_up({"host": "pve01.example.com", "password": "s3cret"}, connection=fake, host_name="linux-01")
		self.assertEqual(next(body for method, path, body in fake.calls if path == "/pools" and method == "POST")["poolid"], "harbor")
		self.assertEqual(settings["pool"], "harbor")

	def test_only_a_token_harbor_made_goes_with_it(self):
		self.assertTrue(proxmox.made_by_harbor({"token_id": "harbor@pve!harbor-linux-02"}))
		self.assertFalse(proxmox.made_by_harbor({"token_id": "harbor@pve!harbor"}))
		self.assertFalse(proxmox.made_by_harbor({"token_id": "ops@pve!harbor-x"}))
		# With root's login: a token may not take itself out
		fake = self.CleanFake()
		self.assertEqual(proxmox.remove_token({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=fake),
			["Removed the API token harbor@pve!harbor-linux-02"])
		self.assertEqual(fake.calls[0][:2], ("POST", "/access/ticket"))
		self.assertEqual(fake.calls[-1][:2], ("DELETE", "/access/users/harbor@pve/token/harbor-linux-02"))
		with self.assertRaises(ValueError):
			proxmox.remove_token({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": ""}, connection=fake)

	class CleanFake(Fake):
		def __init__(self, tokens=("harbor-linux-02",), members=(), users=("harbor@pve",)):
			super().__init__(roles=("Harbor",), users=users, pools=("harbor",))
			self.tokens, self.members = tokens, members

		def request(self, method, path, body=None):
			if path == "/access/users/harbor@pve/token" and method == "GET":
				self.calls.append((method, path, body))
				return 200, "OK", json.dumps({"data": [{"tokenid": name} for name in self.tokens]})
			if "/token/" in path and method == "DELETE":
				# The token there, taken out
				self.calls.append((method, path, body))
				return 200, "OK", json.dumps({"data": None})
			if path == "/pools/harbor" and method == "GET":
				self.calls.append((method, path, body))
				return 200, "OK", json.dumps({"data": {"members": [{"vmid": vmid} for vmid in self.members]}})
			return super().request(method, path, body)

	def test_the_last_server_cleans_up_user_role_and_an_empty_pool(self):
		fake = self.CleanFake()
		done = proxmox.clean_up({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=fake)
		calls = [(method, path) for method, path, _body in fake.calls]
		self.assertIn(("DELETE", "/access/users/harbor@pve"), calls)
		self.assertIn(("DELETE", "/access/roles/Harbor"), calls)
		self.assertIn(("DELETE", "/pools/harbor"), calls)
		self.assertEqual(len(done), 3)

	def test_a_pool_with_vms_is_kept(self):
		fake = self.CleanFake(members=(201,))
		done = proxmox.clean_up({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=fake)
		self.assertNotIn(("DELETE", "/pools/harbor"), [(method, path) for method, path, _body in fake.calls])
		self.assertIn("Kept the pool harbor", done[-1])

	def test_refused_while_another_harbor_server_uses_the_user(self):
		fake = self.CleanFake(tokens=("harbor-linux-02", "harbor-linux-01"))
		with self.assertRaisesRegex(proxmox.ProxmoxError, "harbor@pve!harbor-linux-01"):
			proxmox.clean_up({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=fake)
		self.assertFalse([path for method, path, _body in fake.calls if method == "DELETE"])

	def test_other_tokens_chosen_go_with_the_user(self):
		fake = self.CleanFake(tokens=("harbor-linux-02", "harbor"))
		with self.assertRaises(proxmox.TokensLeft) as refused:
			proxmox.clean_up({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=fake)
		self.assertEqual(refused.exception.others, ["harbor"])
		done = proxmox.clean_up({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret", "also_tokens": ["harbor"]}, connection=fake)
		self.assertIn(("DELETE", "/access/users/harbor@pve"), [(method, path) for method, path, _body in fake.calls])
		self.assertEqual(done[0], "Removed the user harbor@pve and its tokens")

	def test_what_another_server_cleaned_up_is_passed_by(self):
		fake = self.CleanFake(users=())
		fake.roles = ()
		done = proxmox.clean_up({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=fake)
		self.assertEqual(done[0], "The user harbor@pve was gone already")
		self.assertNotIn(("DELETE", "/access/users/harbor@pve"), [(method, path) for method, path, _body in fake.calls])

	def test_a_token_gone_already_is_not_an_error(self):
		gone = self.Fake()
		self.assertEqual(proxmox.remove_token({**SETTINGS, "token_id": "harbor@pve!harbor-linux-02"}, {"password": "s3cret"}, connection=gone),
			["The API token harbor@pve!harbor-linux-02 was gone already"])

	def test_a_second_factor_is_said(self):
		with self.assertRaisesRegex(proxmox.ProxmoxError, "second factor"):
			proxmox.set_up({"host": "pve01.example.com", "password": "s3cret"}, connection=self.Fake(tfa=True), host_name="linux-01")

	def test_the_login_is_checked(self):
		with self.assertRaises(ValueError):
			proxmox.set_up({"host": "pve01.example.com", "user": "root", "password": "x"}, connection=self.Fake())
		with self.assertRaises(ValueError):
			proxmox.set_up({"host": "pve01.example.com", "password": ""}, connection=self.Fake())


class TemplateTests(unittest.TestCase):
	"""A template made where there is none, as template 9000 was: Ubuntu's newest image fetched and made a VM (the image
	deleted at once), started once at a passing address, made ready, cleared for its clones, shut down, a template"""
	LISTING = '<a href="24.04/">24.04/</a> <a href="25.10/">25.10/</a> <a href="26.04/">26.04/</a> <a href="server/">server/</a>'
	SUMS = "a" * 64 + " *ubuntu-26.04-server-cloudimg-amd64.img\n" + "b" * 64 + " *ubuntu-26.04-server-cloudimg-arm64.img\n"

	def fetch(self, url):
		if url == proxmox.UBUNTU:
			return self.LISTING
		if url.endswith("26.04/release/SHA256SUMS"):
			return self.SUMS
		raise OSError("not there")

	class Fake:
		def __init__(self, content="iso,vztmpl,backup", fail=None):
			self.calls = []
			self.content, self.fail = content, fail

		def request(self, method, path, body=None):
			self.calls.append((method, path, body))
			data = None
			if path == "/access/ticket":
				data = {"ticket": "PVE:root@pam:abc", "CSRFPreventionToken": "csrf"}
			elif path == "/storage/local" and method == "GET":
				data = {"content": self.content}
			elif path == "/cluster/options":
				data = {"keyboard": "da"}
			elif self.fail and self.fail in path and method == "POST":
				return 500, "failed", json.dumps({"data": None, "message": "no room"})
			elif "/tasks/" in path:
				data = {"status": "stopped", "exitstatus": "OK"}
			elif path.endswith("/status/current"):
				data = {"status": "stopped"}
			elif path == "/cluster/resources?type=vm":
				data = [{"type": "qemu", "vmid": 9000, "node": "pve01", "template": 1}]
			elif method in ("POST", "DELETE") and ("download-url" in path or path.endswith("/qemu") or "/content/" in path or path.endswith("/template")
					or path.endswith("/status/start")):
				data = "UPID:pve01:0001:task"
			return 200, "OK", json.dumps({"data": data})

	VALUES = {"node": "pve01", "storage": "local", "disk_storage": "local-lvm", "vmid": 9000, "bridge": "vmbr0", "disk": 8,
		"address": "192.168.0.11", "gateway": "192.168.0.1"}

	def setUp(self):
		from harbor.server import servers
		self.commands = []
		for name, value in (("key", lambda system: "ssh-ed25519 AAAAharbor harbor@here"), ("forget_host_key", lambda system, host, port=22: None),
				("remote", lambda system, entry, command, input=None, check=True, capture=True: self.commands.append(command) or Result(0, "", ""))):
			patcher = mock.patch.object(servers, name, value)
			patcher.start()
			self.addCleanup(patcher.stop)
		patcher = mock.patch.object(proxmox, "time_zone", lambda system: "Europe/Copenhagen")
		patcher.start()
		self.addCleanup(patcher.stop)

	def make(self, fake):
		system = RecordingSystem(root=Path(tempfile.mkdtemp()))
		proxmox.make_template(system, SETTINGS, self.VALUES, "root@pam", "s3cret", connection=fake, fetch=self.fetch, sleep=lambda seconds: None)
		system.finished()
		return [(method, path) for method, path, _body in fake.calls]

	def test_the_newest_release_with_a_server_image(self):
		found = proxmox.newest_ubuntu(self.fetch)
		self.assertEqual(found["version"], "26.04")
		self.assertEqual(found["sha256"], "a" * 64)
		self.assertEqual(proxmox.template_name(found["version"]), "ubuntu-2604-template")

	def test_a_template_made_ready_as_9000_was(self):
		fake = self.Fake()
		calls = self.make(fake)
		storage = next(body for method, path, body in fake.calls if path == "/storage/local" and method == "PUT")
		self.assertEqual(storage, {"content": "iso,vztmpl,backup,import"})
		fetched = next(body for method, path, body in fake.calls if path.endswith("/download-url"))
		self.assertEqual((fetched["content"], fetched["filename"], fetched["checksum"]), ("import", "ubuntu-26.04-server-cloudimg-amd64.qcow2", "a" * 64))
		made = next(body for method, path, body in fake.calls if path == "/nodes/pve01/qemu" and method == "POST")
		self.assertEqual(made["scsi0"], "local-lvm:0,import-from=local:import/ubuntu-26.04-server-cloudimg-amd64.qcow2,discard=on")
		# Its standard display (no serial console), root's login with Harbor's key, its passing address
		self.assertNotIn("vga", made)
		self.assertEqual((made["ciuser"], made["ipconfig0"], made["pool"]), ("root", "ip=192.168.0.11/24,gw=192.168.0.1", "harbor"))
		self.assertIn("AAAAharbor", urllib.parse.unquote(made["sshkeys"]))
		self.assertNotIn("cipassword", made, "no console password unless one is given")
		# Its clones can be given CPUs and memory while they run: Harbor's own template has hotplug
		self.assertEqual((made["hotplug"], made["numa"]), ("network,disk,usb,cpu,memory", 1))
		# The image deleted once the VM is made, before it is started
		deleted = next(index for index, (method, path) in enumerate(calls) if method == "DELETE" and "/content/" in path)
		self.assertLess(deleted, calls.index(("POST", "/nodes/pve01/qemu/9000/status/start")))
		# Made ready as New VM makes a clone, then cleared for its clones
		joined = "\n".join(self.commands)
		for part in ("timedatectl set-timezone Europe/Copenhagen", "XKBLAYOUT", "90-harbor-no-network.conf", "qemu-guest-agent", "cloud-init clean"):
			self.assertIn(part, joined)
		cleared = next(body for method, path, body in fake.calls if path == "/nodes/pve01/qemu/9000/config" and method == "PUT")
		self.assertEqual(cleared, {"delete": "ipconfig0,sshkeys"})
		self.assertLess(calls.index(("PUT", "/nodes/pve01/qemu/9000/config")), calls.index(("POST", "/nodes/pve01/qemu/9000/template")))

	def test_a_console_password_given_is_the_template_s(self):
		fake = self.Fake()
		system = RecordingSystem(root=Path(tempfile.mkdtemp()))
		proxmox.make_template(system, SETTINGS, {**self.VALUES, "cipassword": "s3cret-console"}, "root@pam", "s3cret", connection=fake, fetch=self.fetch,
			sleep=lambda seconds: None)
		made = next(body for method, path, body in fake.calls if path == "/nodes/pve01/qemu" and method == "POST")
		self.assertEqual(made["cipassword"], "s3cret-console")

	def test_a_storage_that_holds_images_already_is_left(self):
		self.assertNotIn(("PUT", "/storage/local"), self.make(self.Fake(content="iso,import")))

	def test_the_image_is_deleted_when_the_vm_is_not_made(self):
		from harbor.core.system import Stop
		fake = self.Fake(fail="/nodes/pve01/qemu")
		with self.assertRaisesRegex(Stop, "no room"):
			proxmox.make_template(RecordingSystem(root=Path(tempfile.mkdtemp())), SETTINGS, self.VALUES, "root@pam", "s3cret", connection=fake,
				fetch=self.fetch, sleep=lambda seconds: None)
		self.assertTrue(any(method == "DELETE" and "/content/" in path for method, path, _body in fake.calls))


class BridgeNetworkTests(unittest.TestCase):
	def test_each_bridge_with_its_nodes_address_and_gateway(self):
		class Fake(FakeProxmox):
			def request(self, method, path, body=None):
				if path.endswith("/network?type=any_bridge"):
					self.calls.append((method, path, body))
					return 200, "OK", json.dumps({"data": [{"iface": "vmbr0", "cidr": "192.168.0.10/24", "gateway": "192.168.0.1"}, {"iface": "vmbr1"}]})
				return super().request(method, path, body)
		found = proxmox.bridge_networks(SETTINGS, connection=Fake())
		self.assertEqual(found, {"vmbr0": {"cidr": "192.168.0.10/24", "gateway": "192.168.0.1"}})


if __name__ == "__main__":
	unittest.main()
