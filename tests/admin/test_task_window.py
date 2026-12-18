"""The window of a running task: only Run in background hides it"""
from pathlib import Path
import shutil
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text()


@unittest.skipUnless(shutil.which("node"), "needs node")
class TaskWindowTests(unittest.TestCase):
	def test_escape_closes_a_finished_task_and_leaves_one_that_runs(self):
		"""Update packages over every site went out of sight while it ran, without Run in background having been clicked"""
		start = SOURCE.index('taskDialog.addEventListener("cancel"')
		code = SOURCE[start:SOURCE.index("function fitActive()", start)]
		script = """
const on = {}, clicked = [];
const taskDialog = { open: true, addEventListener: (name, does) => { on[name] = does; }, showModal() { this.open = true; } };
const $ = (id) => ({ click: () => clicked.push(id) });
let taskShown = { exited: false };
""" + code + """
const assert = require("assert");
let prevented = 0;
on.cancel({ preventDefault: () => prevented++ });
assert.deepStrictEqual(clicked, []);
taskDialog.open = false; on.close();
assert.ok(taskDialog.open, "closed by the browser itself: shown again");
taskShown.exited = true; on.cancel({ preventDefault: () => prevented++ });
assert.deepStrictEqual(clicked, ["#task-close"]);
// Hidden by Run in background: it stays so
taskShown = null; taskDialog.open = false; on.close();
assert.ok(!taskDialog.open);
assert.strictEqual(prevented, 2);
"""
		result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def run_windows(self, steps):
		start = SOURCE.index("function showTaskWindow(")
		if "const waitingTasks" in SOURCE:
			start = SOURCE.index("const waitingTasks")
		code = SOURCE[start:SOURCE.index('taskDialog.addEventListener("cancel"', start)]
		script = """
const assert = require("assert");
const node = () => ({ append() {}, replaceChildren() {}, hidden: false });
const nodes = {}, $ = (id) => nodes[id] ||= node();
const taskDialog = { open: false, showModal() { this.open = true; }, close() { this.open = false; } };
const requestAnimationFrame = () => {}, followTaskStep = () => {}, renderTask = () => {}, updateProcesses = () => {}, refreshAttention = () => {};
const setInterval = () => 0, clearInterval = () => {};
let ticks = [];
const setTimeout = (does) => ticks.push(does), clearTimeout = () => {};
const tick = () => { const now = ticks; ticks = []; now.forEach((does) => does()); };
let taskShown = null, membersAttentionAt = 0;
const syncWaitingAsked = new Map();
const terminals = {};
function setTaskOutput(t, open) { t.outputOpen = open; }
function start(id) {
	const t = { id, pane: {}, taskState: "running", autoClose: true, remove() { delete terminals[id]; } };
	terminals[id] = t;
	showTaskWindow(t);
	return t;
}
function end(t, code) { t.exited = true; t.exitCode = code; finishTask(t, code, false); }
""" + code + steps
		result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_several_servers_are_one_window(self):
		"""Multi action over two servers opened a window a server, one after the other (1.6.36): they are one window,
		each server's steps under its name, that stays until both have ended and closes by itself when both went well"""
		self.run_windows("""
globalThis.el = () => ({});
const group = { tasks: [] };
function startIn(id) {
	const t = { id, pane: {}, taskState: "running", autoClose: true, group, where: id, steps: [], remove() { delete terminals[id]; } };
	group.tasks.push(t);
	terminals[id] = t;
	showTaskWindow(t);
	return t;
}
const a = startIn("a"), b = startIn("b");
assert.strictEqual(taskShown, a, "the second joins the first one's window");
assert.ok(!b.windowWaits, "and does not wait for a window of its own");
end(b, 0); tick();
assert.ok(taskDialog.open && taskShown === a, "open while one still runs");
end(a, 0); tick();
assert.ok(!taskDialog.open && !taskShown, "both went well: closed by itself");
assert.deepStrictEqual(Object.keys(terminals), []);
// One that fails: its output shown in the same window, which stays
const c = startIn("c"), d = startIn("d");
end(d, 1); tick();
assert.ok(taskShown === c && group.output === d && c.outputOpen, "the failed one's output, in the one window");
end(c, 0); tick();
assert.ok(taskDialog.open, "stays to be read");
""")

	def test_a_package_on_several_servers_is_one_window(self):
		"""Updating a package in every site opened a window a server, as Multi action did before (1.6.40)"""
		start = SOURCE.index("async function packageTasks(")
		code = SOURCE[start:SOURCE.index("\n}\n", start) + 3]
		script = """
const assert = require("assert");
const opened = [], read = [];
const ownServerName = () => "harbor.example.com", serverTabOpen = () => true, run = (does) => does();
const loadSites = () => read.push("sites"), openPackages = () => read.push("packages");
const openTask = async (payload, options) => { const t = { payload, ...options }; opened.push(t); if (options.group) options.group.tasks.push(t); return t; };
""" + code + """
(async () => {
	await packageTasks([["", { tool: "auto_packages" }], ["prod-01", { tool: "auto_packages" }]]);
	assert.strictEqual(opened.length, 2);
	assert.ok(opened[0].group && opened[0].group === opened[1].group, "one group: one window");
	assert.deepStrictEqual(opened.map((t) => t.group.where(t.server)), ["harbor.example.com", "prod-01"]);
	assert.ok(opened.every((t) => t.fixed));
	opened.forEach((t) => t.afterTask());
	assert.deepStrictEqual(read, ["sites", "packages"], "read again once");
	opened.length = 0;
	await packageTasks([["", { tool: "auto_packages" }]]);
	assert.strictEqual(opened[0].group, null, "one server: a window of its own, as before");
})().catch((error) => { console.error(error); process.exit(1); });"""
		result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_the_window_stays_until_every_servers_task_is_done(self):
		"""Multi action over several servers is a task a server: the window closed as the last one started went well,
		with the first still running"""
		self.run_windows("""
const a = start("a"), b = start("b");
end(b, 0); tick();
assert.ok(taskDialog.open && taskShown === a, "the one still running is shown");
end(a, 0); tick();
assert.ok(!taskDialog.open && !taskShown);
""")

	def test_one_done_behind_the_window_is_not_shown_again(self):
		self.run_windows("""
const a = start("a"), b = start("b");
end(a, 0); tick();
assert.ok(taskShown === b);
end(b, 0); tick();
assert.ok(!taskDialog.open && !taskShown);
""")

	def test_run_in_background_hides_them_all(self):
		self.run_windows("""
const a = start("a"), b = start("b");
$("#task-background").onclick();
assert.ok(!taskDialog.open && !taskShown);
end(b, 0); tick();
assert.ok(!taskDialog.open && !taskShown);
""")

	def test_failed_ones_are_read_one_after_the_other(self):
		self.run_windows("""
const a = start("a"), b = start("b"), c = start("c");
end(a, 1);
assert.ok(taskShown === a);
end(b, 1);
assert.ok(taskShown === a, "the one being read keeps the window");
$("#task-close").onclick();
assert.ok(taskShown === b && b.outputOpen);
$("#task-close").onclick();
assert.ok(taskShown === c, "the one that runs is back");
""")


if __name__ == "__main__":
	unittest.main()
