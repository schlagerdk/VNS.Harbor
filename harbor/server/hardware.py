"""Hardware given to the server while it runs (a bigger disk, more CPUs or memory from Proxmox) taken in use without a
restart: Health shows a button when there is any.

  harbor server hardware            what there is to take in use, as JSON
  harbor server hardware --apply    take it in use: the disk's partition and file system grown, CPUs and memory online

A disk made bigger is read again first (virtio-scsi waits to be asked). A partition is grown with growpart, an LVM
volume with pvresize and lvextend, then its file system (ext4 or xfs) while mounted. CPUs and memory added to a VM with
hotplug come in offline unless the system brings them online itself: they are set online. A container (LXC) gets all of
it from Proxmox at once and never has anything to take in.

  harbor server hardware --on NAME [--apply]   the same on a server in Servers, also one without Harbor (a mail server):
                                               this module is run there as it is, and nothing is installed or kept
"""
import json
import pathlib
import re

FILESYSTEMS = ("ext4", "xfs")
# Less than this is not worth growing: ext4 keeps some of its partition for itself
SLACK = 64 * 1024 * 1024
GB = 1024 ** 3


def gb(size):
	return round(size / GB, 1)


def devices(system):
	"""lsblk's tree of block devices, sizes in bytes"""
	result = system.run("lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,FSTYPE,MOUNTPOINTS", check=False, capture=True)
	try:
		found = json.loads(result.stdout or "{}")
	except ValueError:
		return []
	return found.get("blockdevices") or [] if isinstance(found, dict) else []


def walk(nodes, parents=()):
	for node in nodes:
		yield node, parents
		yield from walk(node.get("children") or [], (*parents, node))


def rescan(system):
	"""Each disk read again, so one Proxmox made bigger is seen at its new size"""
	for node in devices(system):
		if node.get("type") != "disk":
			continue
		path = system.path(f"/sys/class/block/{node['name']}/device/rescan")
		if path.exists():
			try:
				path.write_text("1")
			except OSError:
				pass


def fs_size(system, node, mount):
	"""The file system's own size in bytes (smaller than its partition when only the partition grew), or None"""
	if node.get("fstype") == "ext4":
		text = system.run("dumpe2fs", "-h", node["path"], check=False, capture=True).stdout or ""
		count, size = re.search(r"^Block count:\s+(\d+)", text, re.M), re.search(r"^Block size:\s+(\d+)", text, re.M)
		return int(count[1]) * int(size[1]) if count and size else None
	text = system.run("xfs_info", mount, check=False, capture=True).stdout or ""
	found = re.search(r"^data\s+=\s+bsize=(\d+)\s+blocks=(\d+)", text, re.M)
	return int(found[1]) * int(found[2]) if found else None


def partition_growth(system, disk, part):
	"""(disk, number, its size after growpart) when the partition can grow to the end of its disk, else None"""
	try:
		number = int(system.path(f"/sys/class/block/{part['name']}/partition").read_text().strip())
	except (OSError, ValueError):
		return None
	result = system.run("growpart", "--dry-run", disk["path"], str(number), check=False, capture=True)
	found = re.search(r"new: size=(\d+)", result.stdout or "")
	return (disk["path"], number, int(found[1]) * 512) if result.ok and found else None


def volume_free(system, lv):
	"""(volume group, its free bytes) of an LVM volume"""
	text = (system.run("lvs", "--noheadings", "--units", "b", "--nosuffix", "-o", "vg_name", lv, check=False, capture=True).stdout or "").strip()
	if not text:
		return "", 0
	free = (system.run("vgs", "--noheadings", "--units", "b", "--nosuffix", "-o", "vg_free", text, check=False, capture=True).stdout or "").strip()
	return text, int(free) if free.isdigit() else 0


def disks(system):
	"""Each mounted file system with room to grow into: [{mount, device, fstype, now_gb, new_gb, partition, pv, lv}]"""
	found, seen = [], set()
	for node, parents in walk(devices(system)):
		mounts = [mount for mount in node.get("mountpoints") or [] if mount]
		if node.get("fstype") not in FILESYSTEMS or not mounts or node["path"] in seen:
			continue
		seen.add(node["path"])
		mount = "/" if "/" in mounts else mounts[0]
		now = fs_size(system, node, mount) or int(node.get("size") or 0)
		entry = {"mount": mount, "device": node["path"], "fstype": node["fstype"], "partition": None, "pv": None, "lv": None}
		if node.get("type") == "part" and parents:
			grow = partition_growth(system, parents[-1], node)
			entry["partition"] = grow[:2] if grow else None
			new = grow[2] if grow else int(node.get("size") or 0)
		elif node.get("type") == "lvm" and parents:
			pv = parents[-1]
			grow = partition_growth(system, parents[-2], pv) if pv.get("type") == "part" and len(parents) > 1 else None
			_, free = volume_free(system, node["path"])
			added = (grow[2] - int(pv.get("size") or 0)) if grow else 0
			entry.update(partition=grow[:2] if grow else None, pv=pv["path"], lv=node["path"])
			new = int(node.get("size") or 0) + free + max(0, added)
		else:
			new = int(node.get("size") or 0)
		if new - now > SLACK:
			found.append({**entry, "now_gb": gb(now), "new_gb": gb(new)})
	return found


def offline_cpus(system):
	"""The CPUs there and offline (added with hotplug), by number"""
	found = []
	for path in system.path("/sys/devices/system/cpu").glob("cpu[0-9]*"):
		try:
			if (path / "online").read_text().strip() == "0":
				found.append(int(path.name[3:]))
		except (OSError, ValueError):
			continue
	return sorted(found)


def offline_memory(system):
	"""The memory blocks there and offline (added with hotplug), and the bytes they hold"""
	root = system.path("/sys/devices/system/memory")
	try:
		size = int(root.joinpath("block_size_bytes").read_text().strip(), 16)
	except (OSError, ValueError):
		return [], 0
	blocks = []
	for path in root.glob("memory[0-9]*"):
		try:
			if (path / "state").read_text().strip() == "offline":
				blocks.append(path.name)
		except OSError:
			continue
	return sorted(blocks), size * len(blocks)


def check(system):
	"""What there is to take in use: {disks, cpus, memory_gb, any}"""
	rescan(system)
	found_disks = disks(system)
	cpus = offline_cpus(system)
	_, memory = offline_memory(system)
	return {"disks": found_disks, "cpus": len(cpus), "memory_gb": gb(memory), "any": bool(found_disks or cpus or memory)}


def apply(system):
	"""Everything there is taken in use, a step each"""
	found = check(system)
	if not found["any"]:
		system.say("There is no new disk space, CPU or memory to take in use.")
		return found
	disk_steps = [f"Grow {item['mount']} from {item['now_gb']:g} to {item['new_gb']:g} GB" for item in found["disks"]]
	cpu_step = f"Take {found['cpus']} new CPU{'' if found['cpus'] == 1 else 's'} in use"
	memory_step = f"Take {found['memory_gb']:g} GB new memory in use"
	system.plan([*disk_steps, *([cpu_step] if found["cpus"] else []), *([memory_step] if found["memory_gb"] else [])])
	if any(item["partition"] for item in found["disks"]) and not system.which("growpart"):
		system.run("apt-get", "install", "-y", "cloud-guest-utils", env={"DEBIAN_FRONTEND": "noninteractive"})
	for step, item in zip(disk_steps, found["disks"]):
		system.step(step)
		if item["partition"]:
			system.run("growpart", item["partition"][0], str(item["partition"][1]))
		if item["lv"]:
			system.run("pvresize", item["pv"])
			system.run("lvextend", "-l", "+100%FREE", item["lv"])
		if item["fstype"] == "ext4":
			system.run("resize2fs", item["device"])
		else:
			system.run("xfs_growfs", item["mount"])
	if found["cpus"]:
		system.step(cpu_step)
		for number in offline_cpus(system):
			system.path(f"/sys/devices/system/cpu/cpu{number}/online").write_text("1")
	if found["memory_gb"]:
		system.step(memory_step)
		for block in offline_memory(system)[0]:
			system.path(f"/sys/devices/system/memory/{block}/state").write_text("online")
	return found


# What this module asks of Harbor's System, on a server that has no Harbor: it is sent before this file's own code
BARE_SYSTEM = r'''
import os, pathlib, shutil, subprocess, sys
class Failed(Exception):
	pass
class System:
	def path(self, absolute):
		return pathlib.Path(absolute)
	def which(self, program):
		return shutil.which(program)
	def run(self, *argv, check=True, capture=False, env=None):
		try:
			result = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, **(env or {})})
		except OSError as error:
			result = subprocess.CompletedProcess(argv, 127, "", str(error))
		result.ok = not result.returncode
		if check and not result.ok:
			raise Failed(f"{argv[0]}: " + ((result.stderr or result.stdout).strip().splitlines() or ["failed"])[-1])
		return result
	def plan(self, steps):
		pass
	def step(self, text):
		print(text, flush=True)
	say = step
'''
BARE_RUN = r'''
try:
	if "--apply" in sys.argv:
		apply(System())
	else:
		print(json.dumps(check(System())))
except (Failed, OSError) as error:
	print(error, file=sys.stderr)
	sys.exit(1)
'''


def on(system, name, applied=False):
	"""check (its answer), or with applied apply, on a server in Servers over SSH, whether Harbor is there or not"""
	from harbor.core.system import Stop
	from harbor.server.servers import remote, server
	entry = server(system, name)
	if applied:
		step = f"Take new hardware in use on {name}"
		system.plan([step])
		system.step(step)
	code = BARE_SYSTEM + pathlib.Path(__file__).read_text(encoding="utf-8") + BARE_RUN
	result = remote(system, entry, "python3 -" + (" --apply" if applied else ""), input=code, check=False)
	lines = (result.stdout or "").strip().splitlines()
	if not result.ok:
		raise Stop(((result.stderr or "").strip().splitlines() or lines or [f"{name} gave no answer"])[-1])
	if applied:
		for line in lines:
			system.say(line)
		return None
	try:
		return json.loads(lines[-1])
	except (ValueError, IndexError):
		raise Stop(f"{name} answered something Harbor does not understand.") from None
