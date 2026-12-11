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


	def test_new_vms_address_said_free_or_taken_and_its_vlan_filled_in(self):
		"""New VM took an address another server had and asked for its VLAN by hand: the address is asked as it is typed, and its
		network's VLAN and gateway filled in, never over what was typed"""
		source = APP_JS.read_text()
		code = source[source.index("// A field Harbor fills in, while it is the one filled in"):source.index("async function askNewVm() {")]
		harness = """
const check = (got, wanted) => { if (JSON.stringify(got) !== JSON.stringify(wanted)) throw new Error(JSON.stringify(got) + " != " + JSON.stringify(wanted)); };
const vlan = { value: "", dataset: {} };
fillSuggested(vlan, "3");
check([vlan.value, vlan.dataset.filled], ["3", "3"]);
fillSuggested(vlan, "10");
check(vlan.value, "10");
// Typed by hand: kept
vlan.value = "7"; vlan.dataset = {};
fillSuggested(vlan, "3");
check(vlan.value, "7");
check(addressState({ taken: "10.0.3.20 is web-01's.", vlan: "3" }), { tone: "bad", icon: "alert", text: "10.0.3.20 is web-01's." });
check(addressState({ taken: "", vlan: "3", network: { name: "VLAN3", cidr: "10.0.3.0/24" } }).text,
	"Free: nothing Harbor or Proxmox knows uses it, and nothing answers at it · VLAN3, VLAN 3");
check(addressState({ taken: "", vlan: "", network: null }).tone, "ok");
check(addressState(null), null);
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


	def test_an_internal_server_is_set_up_without_a_public_address(self):
		"""Set up asked every new Harbor for its public address and DNS, also a SQL Server reached only inside: it is chosen
		Internal or Public first, and HTTPS is offered only to a public one whose address points to it"""
		source = APP_JS.read_text()
		start = source.index("function setupHttpsAllowed(")
		code = source[start:source.index("\n}\n", start) + 3]
		harness = """
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
check(setupHttpsAllowed("public", "here"), true);
check(setupHttpsAllowed("public", "elsewhere"), false);
check(setupHttpsAllowed("internal", "here"), false);
check(setupHttpsAllowed("", "here"), false);
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		body = source[source.index("function askSetupServer(item) {"):source.index("async function askMemberHosts()")]
		self.assertIn('option("setup_reach", "internal", "Internal"', body)
		self.assertIn('option("setup_reach", "public", "Public"', body)
		self.assertIn("publicLabel.hidden = dns.hidden = internal;", body)
		self.assertIn('throw new Error("Choose Internal or Public.")', body)


if __name__ == "__main__":
	unittest.main()
