"""A name with no colour of its own (one only Network, Mail or Cloudflare knows) never gets a server's own colour, and
gets the same one wherever it is shown: old-prod-01 came round to linux-01's blue as the ninth name seen (1.0.289)"""
import json
from pathlib import Path
import re
import subprocess
import unittest

ADMIN = Path(__file__).resolve().parents[2] / "admin"


class ServerToneTests(unittest.TestCase):
	def run_tones(self, body):
		source = (ADMIN / "static/app.js").read_text()
		start = source.index("const SERVER_TONES = [")
		tones = source[start:source.index("\n", start) + 1]
		tone = re.search(r"\n(function serverTone\(.*?\n\}\n)", source, re.S).group(1)
		harness = "let currentUser = { server_me: \"linux-01\", server_tones: { \"linux-01\": 0, \"linux-02\": 1, mail: 2 } };\n" + tones + tone + body
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return json.loads(result.stdout)

	def test_an_unknown_name_never_takes_a_server_s_colour(self):
		out = self.run_tones("""
const names = ["harbor", "kikayo", "test-01", "prod-01", "pve01", "pve02", "pve03", "pve04", "old-prod-01", "Gateway", "sql-01", "sql-02"];
const own = ["", "linux-02", "mail"].map(serverTone);
const first = names.map(serverTone);
// Seen in another order (another page): the same colours
const again = [...names].reverse().map(serverTone).reverse();
console.log(JSON.stringify({ own, clash: first.filter((tone) => own.includes(tone)), same: JSON.stringify(first) === JSON.stringify(again),
	known: own.join() === [SERVER_TONES[0], SERVER_TONES[1], SERVER_TONES[2]].join() }));
""")
		self.assertEqual(out["clash"], [])
		self.assertTrue(out["same"])
		self.assertTrue(out["known"])


	def test_mail_colours_only_this_harbor_s_servers(self):
		"""Mail's senders as Network: a server with a colour of its own coloured, one known only by name grey"""
		source = (ADMIN / "static/app.js").read_text()
		start = source.index("const hasServerTone = ")
		has = source[start:source.index("\n", start) + 1]
		out = self.run_tones(has + "console.log(JSON.stringify(['', 'linux-01', 'linux-02', 'mail', 'old-prod-01', 'prod-01'].map(hasServerTone)));")
		self.assertEqual(out, [True, True, True, True, False, False])
		sender = source[source.index("function rspamdSender("):]
		sender = sender[:sender.index("\n}\n")]
		self.assertIn("return own ? toneServer(chip, item.server) : chip;", sender)


if __name__ == "__main__":
	unittest.main()
