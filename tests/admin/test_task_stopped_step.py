"""A task that stops (Add server, its key refused): the step it was on failed, with why under it, not ticked and the
reason a warning step of its own after it (1.0.222)"""
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


class StoppedStepTests(unittest.TestCase):
	def test_the_step_it_stopped_on_failed(self):
		source = APP.read_text()
		parts = []
		for name in ("function reachedStep(", "function stoppedStep("):
			start = source.index(name)
			parts.append(source[start:source.index("\n}\n", start) + 3] if "\n" in source[start:source.index("}", start) + 1] else source[start:source.index("\n", start) + 1])
		# The window's steps are drawn by taskStepItems (each server's of a group too, 1.6.36)
		render = source[source.index("function taskStepItems("):]
		render = render[:render.index("\n}\n")]
		self.assertIn("stopped?.said === index ? ", render.replace("if (stopped?.said === index) return null", "stopped?.said === index ? "))
		self.assertIn("stopped?.at === index ? [stopped.why]", render)
		harness = "".join(parts) + r"""
const assert = require("node:assert/strict");
const steps = [{ type: "step", text: "Put Harbor's key on 10.0.0.1" }, { type: "warning", text: "10.0.0.1 takes SSH keys only" },
	{ type: "step", text: "Log in to 10.0.0.1 with Harbor's key", pending: true }];
assert.deepEqual(stoppedStep(steps, "failed"), { at: 0, why: "10.0.0.1 takes SSH keys only", said: 1 });
assert.equal(stoppedStep(steps, "warning"), null, "finished with a warning: a warning step as before");
assert.equal(stoppedStep(steps.slice(0, 1), "failed"), null, "no word of why: the step failed as before");
assert.equal(stoppedStep([{ type: "warning", text: "no steps" }], "failed"), null, "a warning alone stays");
// A warning along the way, then the step it failed on
assert.equal(stoppedStep([{ type: "step", text: "a" }, { type: "warning", text: "w" }, { type: "step", text: "b" }, { type: "warning", text: "why" }], "failed").at, 2);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
