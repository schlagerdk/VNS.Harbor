from pathlib import Path
import subprocess
import unittest


APP = Path(__file__).resolve().parents[2] / "admin"


class DeleteUserWorkingTests(unittest.TestCase):
	def test_the_users_window_shows_it_works_while_it_is_deleted(self):
		# Delete user showed nothing while the members were told: it was clicked again and again, as if it hung
		source = (APP / "static/app.js").read_text()
		helper = source[source.index("function dialogWorking("):source.index("function openFormDialog(")]
		start = source.index("async function deleteUser(")
		delete = source[start:source.index("\n}\n", start) + 3]
		harness = helper + delete + r"""
const assert = require("node:assert/strict");
const added = [];
const userDialog = {scrollTop: 0, clientHeight: 300, classes: new Set(), busy: false, open: true,
	append(node) { added.push(node); }, classList: {add(name) { userDialog.classes.add(name); }, remove(name) { userDialog.classes.delete(name); }},
	setAttribute() { userDialog.busy = true; }, removeAttribute() { userDialog.busy = false; }, close() { userDialog.open = false; }};
const el = (tag, props, ...children) => ({tag, props, children, removed: false, remove() { this.removed = true; }});
const loadingState = (text) => ({text});
let seen = null;
const api = async () => { seen = {working: userDialog.classes.has("working"), busy: userDialog.busy, open: userDialog.open}; return {}; };
const toast = () => {}, openUsers = async () => {}, serverTabOpen = () => false, openUsageSettings = async () => {};
(async () => {
	await deleteUser("u1");
	assert.deepEqual(seen, {working: true, busy: true, open: true});
	assert.equal(added.length, 1);
	assert.equal(added[0].removed, true);
	assert.equal(userDialog.classes.has("working"), false);
	assert.equal(userDialog.open, false);
})().catch((error) => { console.error(error); process.exit(1); });
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
