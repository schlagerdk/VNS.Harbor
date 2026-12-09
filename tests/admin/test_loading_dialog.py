"""New VM… opened its dialog only once Proxmox had answered: for a long while the click seemed not to be taken. Now the
dialog opens at once with a spinner, and is filled when the answer comes (1.0.232)"""
import json
from pathlib import Path
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"

HARNESS = """
const events = [];
const formDialog = { open: false, dataset: {}, listeners: {}, addEventListener(kind, fn) { this.listeners[kind] = fn; },
	close() { this.open = false; this.listeners.close?.(); } };
const fields = { replaceChildren: () => events.push("emptied") };
const $ = (selector) => fields;
const loadingState = (text) => "spinner:" + text;
const showFormError = (text) => events.push("error:" + text);
function openFormDialog({ title, fields }) { formDialog.open = true; events.push("opened:" + title + ":" + fields.join()); }
%s
(async () => {
	let answer;
	const asked = openLoadingDialog({ icon: "cloud", title: "New VM", waiting: "Asking Proxmox…" }, () => new Promise((resolve) => { answer = resolve; }));
	events.push("open before the answer: " + formDialog.open);
	answer({ templates: [] });
	events.push("got: " + JSON.stringify(await asked));
	// Closed while it waits: nothing comes of the answer
	const closed = openLoadingDialog({ icon: "cloud", title: "New VM", waiting: "Asking Proxmox…" }, () => new Promise((resolve) => { answer = resolve; }));
	formDialog.close();
	answer({ templates: [] });
	events.push("after close: " + JSON.stringify(await closed));
	// A failure is said in the dialog
	const failed = await openLoadingDialog({ icon: "cloud", title: "New VM", waiting: "Asking Proxmox…" }, async () => { throw new Error("Proxmox did not answer"); });
	events.push("failed: " + JSON.stringify(failed));
	console.log(JSON.stringify(events));
})();
"""


class LoadingDialogTests(unittest.TestCase):
	def test_the_dialog_opens_before_proxmox_answers(self):
		source = APP_JS.read_text()
		start = source.index("let formDialogLoads = 0;")
		helper = source[start:source.index("// A field kept read only", start)]
		result = subprocess.run(["node", "-e", HARNESS % helper], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		events = json.loads(result.stdout)
		self.assertEqual(events[:3], ["opened:New VM:spinner:Asking Proxmox…", "open before the answer: true", 'got: {"templates":[]}'])
		self.assertIn("after close: null", events)
		self.assertEqual(events[-3:], ["emptied", "error:Proxmox did not answer", "failed: null"])

	def test_new_vm_asks_proxmox_with_its_dialog_open(self):
		source = APP_JS.read_text()
		body = source[source.index("async function askNewVm() {"):]
		body = body[:body.index("\n}\n")]
		self.assertLess(body.index("openLoadingDialog("), body.index('api("/api/proxmox/choices")'))


if __name__ == "__main__":
	unittest.main()
