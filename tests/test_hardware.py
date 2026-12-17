"""Hardware given to a server while it runs, taken in use (harbor/server/hardware.py): a disk Proxmox made bigger read
again and grown into, CPUs and memory added with hotplug set online"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harbor.core.system import RecordingSystem, Result, Stop  # noqa: E402
from harbor.server import hardware  # noqa: E402

GiB = 1024 ** 3
# A cloud image's disk: its root the first partition, at the end of the disk
LSBLK = {"blockdevices": [{"name": "sda", "path": "/dev/sda", "type": "disk", "size": 60 * GiB, "fstype": None, "mountpoints": [None], "children": [
	{"name": "sda1", "path": "/dev/sda1", "type": "part", "size": 39 * GiB, "fstype": "ext4", "mountpoints": ["/"]},
	{"name": "sda13", "path": "/dev/sda13", "type": "part", "size": GiB, "fstype": "ext4", "mountpoints": ["/boot"]},
	{"name": "sda15", "path": "/dev/sda15", "type": "part", "size": 106 * 1024 ** 2, "fstype": "vfat", "mountpoints": ["/boot/efi"]}]},
	{"name": "sr0", "path": "/dev/sr0", "type": "rom", "size": 4096, "fstype": "iso9660", "mountpoints": [None]}]}
# growpart's dry run: the root can grow to the end of the disk, /boot cannot
GROW = "CHANGE: partition=1 start=227328 old: size=81788895 end=82016223 new: size=125601759 end=125829087"


def dumpe2fs(blocks):
	return f"Block count:              {blocks}\nBlock size:               4096\n"


class HardwareTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		(self.root / "sys/class/block/sda/device").mkdir(parents=True)
		(self.root / "sys/class/block/sda/device/rescan").write_text("")
		for name, number in (("sda1", 1), ("sda13", 13)):
			(self.root / f"sys/class/block/{name}").mkdir(parents=True)
			(self.root / f"sys/class/block/{name}/partition").write_text(f"{number}\n")
		cpus = self.root / "sys/devices/system/cpu"
		for number, online in ((0, None), (1, "1"), (2, "0"), (3, "0")):
			(cpus / f"cpu{number}").mkdir(parents=True)
			if online is not None:
				(cpus / f"cpu{number}/online").write_text(online + "\n")
		memory = self.root / "sys/devices/system/memory"
		memory.mkdir(parents=True)
		(memory / "block_size_bytes").write_text("8000000\n")
		for number, state in ((0, "online"), (1, "offline"), (2, "offline")):
			(memory / f"memory{number}").mkdir()
			(memory / f"memory{number}/state").write_text(state + "\n")

	def system(self, **answers):
		return RecordingSystem(root=self.root, programs={"growpart"}, answers={
			"lsblk": json.dumps(LSBLK),
			"dumpe2fs -h /dev/sda1": dumpe2fs(39 * GiB // 4096), "dumpe2fs -h /dev/sda13": dumpe2fs(GiB // 4096),
			"growpart --dry-run /dev/sda 1": GROW, "growpart --dry-run /dev/sda 13": Result(1, "NOCHANGE: partition 13 is size 2095104. it cannot be grown\n", ""),
			**answers})

	def test_what_there_is_to_take_in_use(self):
		found = hardware.check(self.system())
		# The disk read again first: Proxmox made it bigger, virtio-scsi waits to be asked
		self.assertEqual((self.root / "sys/class/block/sda/device/rescan").read_text(), "1")
		self.assertEqual(found["disks"], [{"mount": "/", "device": "/dev/sda1", "fstype": "ext4", "partition": ("/dev/sda", 1), "pv": None, "lv": None,
			"now_gb": 39.0, "new_gb": 59.9}])
		self.assertEqual((found["cpus"], found["memory_gb"], found["any"]), (2, 0.2, True))

	def test_taken_in_use_a_step_each(self):
		system = self.system()
		hardware.apply(system)
		self.assertEqual(system.events[0], ("plan", ["Grow / from 39 to 59.9 GB", "Take 2 new CPUs in use", "Take 0.2 GB new memory in use"]))
		self.assertIn("growpart /dev/sda 1", system.commands)
		self.assertIn("resize2fs /dev/sda1", system.commands)
		self.assertLess(system.commands.index("growpart /dev/sda 1"), system.commands.index("resize2fs /dev/sda1"))
		cpus = self.root / "sys/devices/system/cpu"
		self.assertEqual([(cpus / f"cpu{number}/online").read_text().strip() for number in (2, 3)], ["1", "1"])
		memory = self.root / "sys/devices/system/memory"
		self.assertEqual([(memory / f"memory{number}/state").read_text().strip() for number in (1, 2)], ["online", "online"])

	def test_a_partition_grown_by_hand_gets_its_file_system_grown(self):
		"""growpart has nothing to do, but the file system is smaller than its partition"""
		system = self.system(**{"growpart --dry-run /dev/sda 1": Result(1, "NOCHANGE: partition 1 is size 81788895\n", ""),
			"dumpe2fs -h /dev/sda1": dumpe2fs(30 * GiB // 4096)})
		found = hardware.check(system)
		self.assertEqual([(item["mount"], item["partition"], item["now_gb"], item["new_gb"]) for item in found["disks"]], [("/", None, 30.0, 39.0)])

	def test_nothing_new(self):
		for path in (self.root / "sys/devices/system/cpu").glob("cpu*/online"):
			path.write_text("1\n")
		for path in (self.root / "sys/devices/system/memory").glob("memory*/state"):
			path.write_text("online\n")
		system = self.system(**{"growpart --dry-run /dev/sda 1": Result(1, "NOCHANGE\n", "")})
		self.assertFalse(hardware.check(system)["any"])
		system = self.system(**{"growpart --dry-run /dev/sda 1": Result(1, "NOCHANGE\n", "")})
		hardware.apply(system)
		self.assertFalse(any(line.startswith(("growpart /dev", "resize2fs")) for line in system.commands), system.commands)

	def test_an_lvm_volume_grows_into_its_group_and_its_partition(self):
		lsblk = {"blockdevices": [{"name": "sda", "path": "/dev/sda", "type": "disk", "size": 60 * GiB, "fstype": None, "mountpoints": [None], "children": [
			{"name": "sda3", "path": "/dev/sda3", "type": "part", "size": 38 * GiB, "fstype": "LVM2_member", "mountpoints": [None], "children": [
				{"name": "ubuntu--vg-ubuntu--lv", "path": "/dev/mapper/ubuntu--vg-ubuntu--lv", "type": "lvm", "size": 19 * GiB, "fstype": "ext4", "mountpoints": ["/"]}]}]}]}
		(self.root / "sys/class/block/sda3").mkdir(parents=True)
		(self.root / "sys/class/block/sda3/partition").write_text("3\n")
		system = self.system(lsblk=json.dumps(lsblk), **{
			"dumpe2fs -h /dev/mapper/ubuntu--vg-ubuntu--lv": dumpe2fs(19 * GiB // 4096),
			"growpart --dry-run /dev/sda 3": f"CHANGE: partition=3 start=4198400 old: size={38 * GiB // 512} end=1 new: size={60 * GiB // 512 - 4198400} end=2",
			"lvs": "  ubuntu-vg", "vgs": f"  {19 * GiB}"})
		found = hardware.check(system)["disks"]
		self.assertEqual([(item["pv"], item["lv"], item["partition"]) for item in found], [("/dev/sda3", "/dev/mapper/ubuntu--vg-ubuntu--lv", ("/dev/sda", 3))])
		hardware.apply(system)
		order = [line for line in system.commands if line.startswith(("growpart /dev", "pvresize", "lvextend", "resize2fs"))]
		self.assertEqual(order, ["growpart /dev/sda 3", "pvresize /dev/sda3", "lvextend -l +100%FREE /dev/mapper/ubuntu--vg-ubuntu--lv",
			"resize2fs /dev/mapper/ubuntu--vg-ubuntu--lv"])


class WithoutHarborTests(unittest.TestCase):
	"""A mail server has no harbor command: the module is sent there and run with its python3 (1.6.29)"""

	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		(self.root / "var/lib/harbor").mkdir(parents=True)
		(self.root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail": {"host": "192.0.2.25", "user": "root", "port": 22}}))
		programs = self.root / "bin"
		programs.mkdir()
		# A disk of 15 GB whose root partition is 10 GB, until growpart has run
		tree = {"blockdevices": [{"name": "hbtest", "path": "/dev/hbtest", "type": "disk", "size": 15 * GiB, "children": [
			{"name": "hbtest1", "path": "/dev/hbtest1", "type": "part", "size": 15 * GiB, "fstype": "ext4", "mountpoints": ["/"]}]}]}
		for name, code in (("lsblk", f"echo '{json.dumps(tree)}'"), ("dumpe2fs", f"printf 'Block count: {10 * GiB // 4096}\\nBlock size: 4096\\n'"),
				("resize2fs", f'echo "$@" > {self.root}/grown')):
			(programs / name).write_text(f"#!/bin/sh\n{code}\n")
			(programs / name).chmod(0o755)
		self.commands = []

	def ssh(self, argv, given):
		self.commands.append(argv[-1])
		result = subprocess.run([sys.executable, *argv[-1].split()[1:]], input=given, capture_output=True, text=True,
			env={**os.environ, "PATH": f"{self.root}/bin:{os.environ['PATH']}"})
		return Result(result.returncode, result.stdout, result.stderr)

	def system(self):
		return RecordingSystem(root=self.root, answers={"ssh": self.ssh})

	def test_what_there_is_and_it_taken_in_use(self):
		found = hardware.on(self.system(), "mail")
		self.assertEqual([(item["mount"], item["now_gb"], item["new_gb"]) for item in found["disks"]], [("/", 10.0, 15.0)])
		self.assertFalse((self.root / "grown").exists())
		hardware.on(self.system(), "mail", True)
		self.assertEqual((self.root / "grown").read_text().strip(), "/dev/hbtest1")
		self.assertFalse(any("harbor" in command for command in self.commands), self.commands)

	def test_why_it_failed_is_said(self):
		(self.root / "bin/resize2fs").write_text("#!/bin/sh\necho 'no room' >&2\nexit 1\n")
		with self.assertRaisesRegex(Stop, "resize2fs: no room"):
			hardware.on(self.system(), "mail", True)


if __name__ == "__main__":
	unittest.main()
