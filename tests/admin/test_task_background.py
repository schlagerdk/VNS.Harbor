"""A task that goes well in the background does what it does after at once: Update all, its window closed while it ran,
left its button and the badges until a reload, as there was no window to close (1.0.174)"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[2] / "admin/static/app.js"


@unittest.skipUnless(shutil.which("node"), "Needs node")
class TaskBackgroundTests(unittest.TestCase):
	def test_what_comes_after_runs_without_a_window(self):
		source = APP.read_text()
		start = source.index("function finishTask(")
		code = source[start:source.index("\n}\n", start) + 3]
		harness = """
const assert = require("node:assert/strict");
const KEEP_OPEN_EXIT = 10;
let taskShown = null, membersAttentionAt = 1, shown = [];
const syncWaitingAsked = new Map([["", 1]]);
const updateProcesses = () => {}, refreshAttention = () => {}, renderTask = () => {}, setTaskOutput = () => {}, hideTaskWindow = () => {};
const showTaskWindow = (t) => shown.push(t);
const terminals = {};
(async () => {
	let ran = 0;
	// Its window closed while it ran: done, it is drawn again at once
	finishTask({ afterTask: () => { ran += 1; } }, 0);
	await new Promise((resolve) => setTimeout(resolve, 10));
	assert.equal(ran, 1);
	// It may have been a sync: what waits is asked anew
	assert.equal(syncWaitingAsked.size, 0);
	// Its window open: it runs as the window closes, not twice
	const open = { afterTask: () => { ran += 1; }, autoClose: true };
	taskShown = open;
	finishTask(open, 0);
	await new Promise((resolve) => setTimeout(resolve, 10));
	assert.equal(ran, 1);
	assert.ok(open.afterTask);
	// Failed in the background: its window shown, closed by the one reading it
	taskShown = null;
	finishTask({ afterTask: () => { ran += 1; } }, 1);
	await new Promise((resolve) => setTimeout(resolve, 10));
	assert.equal(ran, 1);
	assert.equal(shown.length, 1);
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
