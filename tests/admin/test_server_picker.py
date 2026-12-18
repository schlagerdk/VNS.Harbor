"""The server picker on Harbor Master: what waits on the master stays the master's while a member is chosen"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "Needs node")
class ServerPickerTests(unittest.TestCase):
    def test_the_masters_own_attention_while_a_member_is_chosen(self):
        """With sql-02 chosen, Harbor Master showed sql-02's badge: /api/attention went to the member chosen"""
        source = APP.read_text()
        master = source[source.index("const MASTER_PATHS = "):source.index("// The SQL connection and engine chosen")]
        paths = source[source.index("const viaPath = "):source.index("const PAGE_AS_LOADED")]
        harness = """
let serverContext = "sql-02", actionServer = "", serverFilesOn = null;
const ACTION_PATHS = [], userServerOf = () => "";
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
check(apiPath("/api/attention"), "/api/attention");
check(apiPath(viaPath("sql-02", "/api/attention")), "/api/via/sql-02/attention");
check(apiPath("/api/server/tools"), "/api/via/sql-02/server/tools");
"""
        result = subprocess.run(["node", "-e", master + paths + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_headers_files_and_terminal_are_the_masters_on_the_sql_page(self):
        """With a SQL connection on a member chosen on the SQL page, the header's Files and Terminal opened that member's:
        they are the master's, or the server chosen in Settings"""
        source = APP.read_text()
        master = source[source.index("const MASTER_PATHS = "):source.index("// The SQL connection and engine chosen")]
        paths = source[source.index("const viaPath = "):source.index("const PAGE_AS_LOADED")]
        harness = """
let serverContext = "test-01", actionServer = "", serverFilesOn = null;
const ACTION_PATHS = [], userServerOf = () => "";
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
// The page's own calls go where it is
check(apiPath("/api/server-fs/list"), "/api/via/test-01/server-fs/list");
// The header's Files open on the master, then on the server chosen in Settings
serverFilesOn = "";
check(apiPath("/api/server-fs/list?path=%2F"), "/api/server-fs/list?path=%2F");
serverFilesOn = "sql-02";
check(apiPath("/api/server-fs/upload"), "/api/via/sql-02/server-fs/upload");
check(apiPath(apiPath("/api/server-fs/list")), "/api/via/sql-02/server-fs/list");
// A terminal's calls go to its own server
check(apiPath("/api/term", { server: "" }), "/api/term");
check(apiPath("/api/term/7/close", { server: "sql-02" }), "/api/via/sql-02/term/7/close");
check(apiPath("/api/via/x/term", { server: "" }), "/api/via/x/term");
"""
        result = subprocess.run(["node", "-e", master + paths + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_headers_files_on_any_server_in_servers(self):
        """The header's Files chose their server at the top: a member through its own Harbor, any other server in Servers
        (Linux or Windows) through this one's, wherever the page is"""
        source = APP.read_text()
        master = source[source.index("const MASTER_PATHS = "):source.index("// The SQL connection and engine chosen")]
        paths = source[source.index("const viaPath = "):source.index("const PAGE_AS_LOADED")]
        urls = source[source.index("const fsUrl = "):source.index("// Where a remote folder's files are")]
        choices = source[source.index("const SERVER_KIND_LABELS"):source.index("async function showFilesServer")]
        harness = """
let serverContext = "test-01", actionServer = "", serverFilesOn = "", serverFilesOther = "", remoteFilesSite = "", serverFiles = true, localFilesRoot = "";
let currentUser = { master: true, members: ["sql-02"] };
const joinedMembers = () => currentUser.members;
const ACTION_PATHS = [], userServerOf = () => "";
const check = (got, wanted) => { if (JSON.stringify(got) !== JSON.stringify(wanted)) throw new Error(JSON.stringify(got) + " != " + JSON.stringify(wanted)); };
check(fsUrl("list"), "/api/server-fs/list");
serverFilesOn = "sql-02";
check(fsUrl("list"), "/api/via/sql-02/server-fs/list");
serverFilesOn = ""; serverFilesOther = "win-01";
check(fsUrl("upload"), "/api/servers-fs/win-01/upload");
check(apiPath("/api/servers-fs", { server: "" }), "/api/servers-fs");
const servers = [{ name: "sql-02", kind: "linux", member: true, label: "10.0.0.2" }, { name: "mail", kind: "linux", member: false, label: "10.0.0.3" },
	{ name: "win-01", kind: "windows", member: false, label: "//win/sites" }];
check(serverChoices(servers, "harbor").map((item) => [item.value, item.label, item.sub]),
	[["", "harbor", "Harbor Master"], ["sql-02", "sql-02", "Member · 10.0.0.2"], ["mail", "mail", "Linux · 10.0.0.3"], ["win-01", "win-01", "Windows · //win/sites"]]);
// A shell is never a Windows server's
check(serverChoices(servers, "harbor", { windows: false }).map((item) => item.value), ["", "sql-02", "mail"]);
// In Servers' order: the members as ordered there, the other Linux servers by name, Windows last
currentUser.members = ["prod-01", "kikayo", "sql-02"];
const many = [{ name: "win-01", kind: "windows" }, { name: "kikayo", kind: "linux", member: true }, { name: "mail", kind: "linux" },
	{ name: "sql-02", kind: "linux", member: true }, { name: "alpha", kind: "linux" }, { name: "prod-01", kind: "linux", member: true }];
check(serverChoices(many, "harbor").map((item) => item.value), ["", "prod-01", "kikayo", "sql-02", "alpha", "mail", "win-01"]);
"""
        result = subprocess.run(["node", "-e", master + paths + urls + choices + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_server_chosen_for_a_shell_finds_its_open_tab(self):
        """Choosing a server in the terminals opened a new shell each time, though one was open there: its tab is found"""
        source = APP.read_text()
        tabs = source[source.index("// The server a shell tab is of"):source.index("function openDockShell")]
        harness = """
const found = { name: "harbor", servers: [{ name: "sql-02", kind: "linux", member: true }, { name: "linux-02", kind: "linux", member: false },
	{ name: "win-01", kind: "windows", member: false }] };
let tabs = [];
const terminalTabs = () => tabs;
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
const here = { id: 1, taskTitle: "Shell: harbor", server: "" }, member = { id: 2, taskTitle: "Shell: sql-02", server: "sql-02" },
	other = { id: 3, taskTitle: "Shell: linux-02", server: "" }, site = { id: 4, taskTitle: "Shell: example", server: "" },
	gone = { id: 5, taskTitle: "Shell: linux-02", server: "", exited: true };
check(shellServerOf(here, found), "");
check(shellServerOf(member, found), "sql-02");
check(shellServerOf(other, found), "linux-02");
check(shellServerOf(site, found), null);
check(shellServerOf({ taskTitle: "Remote shell: x", server: "" }, found), null);
tabs = [site, gone];
check(shellTabOf("linux-02", found), null);
tabs = [site, gone, other, member, here];
check(shellTabOf("linux-02", found).id, 3);
check(shellTabOf("sql-02", found).id, 2);
check(shellTabOf("", found).id, 1);
"""
        result = subprocess.run(["node", "-e", tabs + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_health_is_read_again_when_new_hardware_is_taken_in_use(self):
        """Take in use ran and closed its window, and Health showed the disk as it was until the page was reloaded"""
        source = APP.read_text()
        start = source.index("function healthHardware(")
        hardware = source[start:source.index("\n}\n", start) + 3]
        harness = """
const healthMail = null;
const el = (tag, props = {}, ...children) => ({ tag, ...props, children, append(...more) { children.push(...more); }, replaceChildren() { children.length = 0; },
	get childElementCount() { return children.length; }, classList: { add() {} } });
const svgIcon = () => null, hardwareText = () => "/ 48.9 → 53.9 GB", loadingState = () => null;
let clicked, task, healthRead = 0;
const tonedButton = (text, icon, tone, onclick) => { if (text === "Take in use") clicked = onclick; return { text }; };
const run = async (action) => action();
const openTask = async () => (task = {});
const serverTabOpen = (tab) => tab === "health";
const openHealth = async () => { healthRead++; };
const healthHardwareOf = () => ({ done: true, found: { any: true }, vm: null });
(async () => {
	healthHardware("test-01");
	await clicked();
	if (!task.afterTask) throw new Error("nothing done when it ends");
	await task.afterTask();
	if (healthRead !== 1) throw new Error("Health not read again");
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run(["node", "-e", hardware + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_new_hardware_and_what_waits_for_a_restart_said_in_words(self):
        source = APP.read_text()
        words = source[source.index("function hardwareText("):source.index("function healthHardware(")] + source[source.index("const loadLevel = "):source.index("\n", source.index("const loadLevel = "))] + "\n" + source[source.index("function healthDiskOrder("):source.index("function healthTiles(")] + source[source.index("function proxmoxCpus("):source.index("async function askResize(")]
        harness = """
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
check(hardwareText({ disks: [{ mount: "/", now_gb: 39, new_gb: 59.9 }], cpus: 2, memory_gb: 16 }), "/ 39 → 59.9 GB · 2 CPUs · 16 GB memory");
check(hardwareText({ disks: [], cpus: 1, memory_gb: 0 }), "1 CPU");
check(waitingText({ waiting: { memory: { now: "32768", then: "49152" } }, vcpus: 20, vcpus_then: 24, max_cpus: 20, max_cpus_then: 24 }),
	"memory 32 GB → 48 GB · CPUs 20 → 24");
// Hotplug of CPUs turned off (its vcpus taken away, its cores those in use): no change of CPUs to say
check(waitingText({ waiting: { vcpus: { now: "24", then: null }, cores: { now: "48", then: "24" } }, vcpus: 24, vcpus_then: 24, max_cpus: 48, max_cpus_then: 24 }), "");
check(waitingText({ vcpus: 2, vcpus_then: 2, max_cpus: 2, max_cpus_then: 2 }), "");
// CPU, memory, boot, data: the disks boot first, then /, then the rest
check(healthDiskOrder(["/srv", "/", "/boot/efi", "/boot"]).join(" "), "/boot /boot/efi / /srv");
// The CPU in % as the other tiles, not a load of 0.74 with no unit
check(cpuPercent(0.74, 128), 0.6);
check(cpuPercent(6, 8), 75);
check(cpuPercent(12, 8), 150);
// A container's figure is the CPUs it keeps busy itself, not its node's load
check(cpuDetail({ load: 0.02, cpus: 2, load_kind: "busy" }), "0.02 of 2 CPUs in use: room to spare");
check(cpuDetail({ load: 0.74, cpus: 128 }), "Load 0.74 on 128 CPUs: room to spare");
// Measured by the time its CPUs worked, as Proxmox: not its load over its CPUs (0.18 on 2 said 9 %); an older Harbor's by its load
check(cpuNow({ load: 0.18, cpus: 2, cpu: 1.2 }), 1.2);
check(cpuNow({ load: 0.18, cpus: 2 }), 9);
check(cpuLevel({ load: 3, cpus: 2, cpu: 20 }), "ok");
check(cpuLevel({ load: 0.1, cpus: 2, cpu: 95 }), "over");
check(cpuDetail({ load: 0.18, cpus: 2, cpu: 1.2 }), "Load 0.18 on 2 CPUs: room to spare");
// The page cache Proxmox counts as used, beside the memory
check(memoryDetail({ memory_mb: 32087, cache_mb: 12977 }), "of 31.3 GB · + 12.7 GB page cache");
check(memoryDetail({ memory_mb: 1946, cache_mb: 412 }), "of 1.9 GB · + 412 MB page cache");
check(memoryDetail({ memory_mb: 1946 }), "of 1.9 GB");
// Change… on Health: its size said, and what Proxmox would refuse said by its field as it is typed
const sized = { kind: "qemu", vcpus: 4, max_cpus: 4, memory_mb: 8192, node_cpus: 128, disks: [{ key: "scsi0", size_gb: 40 }] };
check(proxmoxSizeText(sized), "4 CPUs · 8 GB memory · disk 40 GB");
check(proxmoxSizeText({ kind: "lxc", cores: 0, memory_mb: 2048, disks: [] }), "all CPUs · 2 GB memory");
// A container that sees all its node's CPUs, held to 24 by its CPU limit: not "all CPUs", and 24 offered, not its node's 128
check(proxmoxSizeText({ kind: "lxc", cores: 0, cpulimit: 24, memory_mb: 32768, disks: [{ key: "rootfs", size_gb: 40 }] }), "limited to 24 CPUs · 32 GB memory · disk 40 GB");
check(proxmoxCpus({ kind: "lxc", cores: 0, cpulimit: 24, node_cpus: 128 }), 24);
check(proxmoxCpus({ kind: "lxc", cores: 8, cpulimit: 24 }), 8);
// Disks said as disks, not by Proxmox's keys: rootfs first, then its mount points
check(proxmoxSizeText({ kind: "lxc", cores: 2, memory_mb: 2048, disks: [{ key: "mp0", size_gb: 100 }, { key: "rootfs", size_gb: 8 }] }), "2 CPUs · 2 GB memory · disk 1 8 GB · disk 2 100 GB");
// A container's swap said and asked beside its memory
check(proxmoxSizeText({ kind: "lxc", cores: 4, memory_mb: 32768, swap_mb: 8192, disks: [] }), "4 CPUs · 32 GB memory · 8 GB swap");
const box = { kind: "lxc", cores: 4, memory_mb: 32768, swap_mb: 8192, node_cpus: 128, disks: [] };
check(JSON.stringify(resizeProblems({ cpus: "4", memory: "32", swap: "0", disks: {} }, box)), "{}");
check(resizeProblems({ cpus: "4", memory: "32", swap: "", disks: {} }, box).swap, "Give whole GB, 0 for none.");
check(JSON.stringify(resizeProblems({ cpus: "6", memory: "12", disks: { scsi0: "60" } }, sized)), "{}");
// More CPUs and less memory: not refused, said to change at its reboot (no hotplug: 1.0.267); disks only grow
check(JSON.stringify(resizeProblems({ cpus: "9", memory: "4", disks: { scsi0: "30" } }, sized)),
	JSON.stringify({ scsi0: "The total size, 40 GB now: type 45 for 5 GB more." }));
check(resizeWaits({ cpus: "9", memory: "8" }, sized), "Its CPUs change at its reboot: Health offers it.");
check(resizeWaits({ cpus: "4", memory: "4" }, sized), "Its memory changes at its reboot: Health offers it.");
check(resizeWaits({ cpus: "8", memory: "16" }, sized), "Its CPUs and memory change at its reboot: Health offers it.");
check(resizeWaits({ cpus: "4", memory: "8" }, sized), "");
// Any size of memory: 64 GB is 64 GB without memory hotplug
check(resizeProblems({ cpus: "4", memory: "64", disks: { scsi0: "40" } }, sized).memory, undefined);
// Memory given back in the background is not said to wait for the reboot
check(waitingText({ ...sized, vcpus_then: 4, max_cpus_then: 8, changing: true, waiting: { memory: { now: "8192", then: "4096" } } }), "");
check(waitingText({ ...sized, vcpus_then: 4, max_cpus_then: 8, waiting: { memory: { now: "8192", then: "4096" } } }), "memory 8 GB → 4 GB");
check(resizeProblems({ cpus: "200", memory: "4", disks: {} }, { ...sized, disks: [] }).cpus, "Its node has 128.");
"""
        result = subprocess.run(["node", "-e", words + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_one_more_templates_id_is_the_first_free_from_9000(self):
        source = APP.read_text()
        code = source[source.index("function templateId("):source.index("// A template made where Proxmox has none")]
        harness = "console.log(templateId(new Set([101])), templateId(new Set([9000, 9001, 9003])));"
        result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), "9000 9002", result.stderr)

    def test_a_new_vms_disk_has_no_smallest_but_its_templates(self):
        source = APP.read_text()
        words = source[source.index("function newVmDiskProblem("):source.index("async function askNewVm(")]
        harness = """
const check = (is, want) => { if (is !== want) throw new Error(`${is} is not ${want}`); };
check(newVmDiskProblem("5", { disk_gb: 3.5 }), "");
check(newVmDiskProblem("5", { disk_gb: 8 }), "The template's disk is 8 GB, and it only grows: 8 or more.");
check(newVmDiskProblem("8", { disk_gb: 8 }), "");
check(newVmDiskProblem("1", undefined), "");
check(newVmDiskProblem("", { disk_gb: 8 }), "Give whole GB.");
check(newVmDiskProblem("0", undefined), "Give whole GB.");
"""
        result = subprocess.run(["node", "-e", words + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_moved_server_says_in_full_what_is_next(self):
        """Switch over through Proxmox, also from the server Harbor runs on; without Proxmox what to do by hand. What is next
        stands in a row that is never cut to one line"""
        source = APP.read_text()
        words = source[source.index("function movingServerCard("):source.index("async function askSwitchOver(")]
        harness = """
const serversListed = [{ this: true, name: "web-01" }], formatDate = String, proxmoxReached = () => reached;
let reached = true;
const toolRow = (name, detail, options = {}) => ({ name, detail, full: Boolean(options.full), classList: { add: () => {} }, querySelector: () => true });
const tonedButton = (label) => label, toolButton = tonedButton, toolCard = (card) => card;
const check = (is, want) => { if (is !== want) throw new Error(`${is} is not ${want}`); };
const card = (from) => movingServerCard({ name: "web-01-new", user: "root", host: "192.0.2.30", port: 22, move: { state: "finished", from, finished: "now" } });
check(card("this").actions.join(), "Switch over…,Remove…");
check(card("web-02").actions.join(), "Switch over…,Remove…");
check(card("this").rows[1].full, true);
reached = false;
check(card("this").actions.join(), "Remove…");
check(card("this").rows[1].detail.startsWith("In Proxmox: shut web-01 down"), true);
check(card("this").rows[1].full, true);
"""
        result = subprocess.run(["node", "-e", words + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        style = (APP.parent / "style.css").read_text()
        self.assertRegex(style, r"#servers-list\.servers-as-list [^{]*\.tool-row\.full \.tool-row-detail \{ max-width: none; overflow: visible; white-space: normal; \}")

    def test_what_a_badge_is_about_keeps_whose_it_is(self):
        """On the master's Health and Usage every server is shown: what a badge is about is found in its server's section"""
        source = APP.read_text()
        merge = source[source.index("function withMembers("):source.index("// A badge in Settings' menu clicked")]
        harness = """
const MEMBER_PARTS = ["health", "usage"];
const merged = withMembers({ health: { count: 1, tone: "amber", title: "x", focus: ["health"] }, updates: { count: 1, tone: "amber", title: "y", focus: ["harbor"] } },
	{ "sql-02": { health: { count: 2, tone: "red", title: "z", focus: ["health"] }, jobs: { count: 1, tone: "red", title: "j", focus: ["job:a"] } } });
const check = (got, wanted) => { if (JSON.stringify(got) !== JSON.stringify(wanted)) throw new Error(JSON.stringify(got) + " != " + JSON.stringify(wanted)); };
check(merged.health.focus, ["health@", "health@sql-02"]);
check(merged.health.count, 3);
check(merged.updates.focus, ["harbor"]);
check(merged.jobs, undefined);
// Settings in the top menu: a member's OS updates count too, though they are on its own Updates
const all = withMembersOs(merged, { "linux-02": { updates: { count: 2, os: 1, tone: "amber", title: "Harbor v9 is out\\n4 security updates for the OS" } } });
check(Object.values(all).reduce((sum, item) => sum + item.count, 0), 3 + 1 + 1);
check(all["os-updates@linux-02"].count, 1);
"""
        result = subprocess.run(["node", "-e", merge + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_mail_server_is_in_health_under_the_servers(self):
        """Health on Harbor Master showed every Harbor server but not the mail server, which Servers shows under its own
        heading: it is measured as Mail measures it, what is past this Harbor's limits said as for a server"""
        source = APP.read_text()
        data = source[source.index("function mailHealthData("):source.index("async function readMailHealth(")]
        harness = """
const check = (got, wanted) => { if (JSON.stringify(got) !== JSON.stringify(wanted)) throw new Error(JSON.stringify(got) + " != " + JSON.stringify(wanted)); };
const now = { memory: 95, swap: null, disks: { "/": { used: 40 } }, load: 0.1, cpus: 4, memory_mb: 16384 };
const found = mailHealthData({ server: "mail", now, limits: { memory: 90, disk: 90 }, updates: { reboot: true, security: 2 } });
check(Object.keys(found.open), ["memory", "reboot"]);
check(found.settings, { memory: 90, disk: 90 });
check(mailHealthData({ now: { ...now, memory: 20 }, limits: { memory: 90 }, updates: null }).open, {});
"""
        result = subprocess.run(["node", "-e", data + harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        draw = source[source.index("function drawHealth() {"):source.index("function mailHealthPane(")]
        self.assertIn('healthGroup("mail", "Mail"', draw)
        self.assertIn("mailHealthPane(healthMail)", draw)


if __name__ == "__main__":
    unittest.main()
