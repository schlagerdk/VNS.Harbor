from pathlib import Path
import subprocess
import unittest


APP = Path(__file__).resolve().parents[2] / "admin"


class UsersMemberTests(unittest.TestCase):
	def test_master_with_a_member_chosen_shows_its_own_users(self):
		# On Harbor Master with a member chosen at the top, Users said "Users are made on Harbor Master: this server is
		# its member": the page took member_of from the member, though the users are the master's own
		source = (APP / "static/app.js").read_text()
		line = source[source.index("const usersOnMember = "):]
		line = line[:line.index("\n")]
		harness = line + r"""
const assert = require("node:assert/strict");
var currentUser, serverContext;
currentUser = {member_of: {name: "Harbor Master"}}; serverContext = "test-01";
assert.equal(usersOnMember(), false);
currentUser = {member_of: {name: "Harbor Master"}}; serverContext = "";
assert.equal(usersOnMember(), true);
currentUser = {}; serverContext = "";
assert.equal(usersOnMember(), false);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
