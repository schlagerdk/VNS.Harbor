"""A window that asks for a name to be typed keeps its button off until the name is typed as it is, and shows the
name as the other confirmations do: Delete database's and Delete user's were on at once and set the name apart (1.0.71).
One with a choice to make keeps it off until one is chosen (1.0.164)."""
from pathlib import Path
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/static/app.js"


class ConfirmFieldTests(unittest.TestCase):
    def test_the_button_waits_for_the_name(self):
        source = APP.read_text()
        start = source.index("function openFormDialog(")
        dialog = source[start:source.index("\n}\n", start)]
        self.assertIn('form.querySelector("input[data-match]")', dialog)
        self.assertIn("confirm.value !== confirm.dataset.match", dialog)
        # After a failed try the button follows the field again, not simply on
        self.assertNotIn("button.disabled = false", dialog)
        field = source[source.index("function confirmField("):]
        self.assertIn("field.dataset.match = match", field[:field.index("\n}\n")])
        # The dialog's own lines, run: off until the name is typed as it is, and until a required choice is made
        lines = dialog[dialog.index("\tconst choiceOpen = "):dialog.index("\tif (confirm) confirm.addEventListener")]
        harness = r"""
const assert = require("node:assert/strict");
const ok = { disabled: false };
const $ = () => ok;
const CSS = { escape: (text) => text };
let radios = [];
const form = {
	querySelectorAll: () => radios,
	querySelector: (selector) => radios.find((radio) => radio.checked && selector.includes(`"${radio.name}"`)) || null,
};
let confirm = { value: "", dataset: { match: "testtest" } };
""" + lines + r"""
for (const [typed, off] of [["", true], ["testtes", true], ["testtest ", true], ["testtest", false]]) {
	confirm.value = typed;
	syncConfirm();
	assert.equal(ok.disabled, off, typed);
}
// A choice to make, no name: off until one card is chosen
confirm = null;
radios = [{ name: "root_files", checked: false }, { name: "root_files", checked: false }];
syncConfirm();
assert.equal(ok.disabled, true, "nothing chosen");
radios[1].checked = true;
syncConfirm();
assert.equal(ok.disabled, false, "chosen");
"""
        result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_name_looks_as_in_the_other_confirmations(self):
        css = (ROOT_DIR / "admin/static/style.css").read_text()
        self.assertNotIn(".confirm-field .confirmation-copy {", css)


if __name__ == "__main__":
    unittest.main()
