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


if __name__ == "__main__":
	unittest.main()
