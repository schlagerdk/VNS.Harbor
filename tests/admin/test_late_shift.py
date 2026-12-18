"""Needs attention is read after the page is drawn: coming in late, it moved the buttons below it as they were aimed at,
and the click hit another. It waits while the pointer moves, keeps the page still when it lands above what is in view,
and a click just after it came is not taken (1.6.33)"""
from pathlib import Path
import shutil
import subprocess
import unittest

APP_JS = Path(__file__).resolve().parents[2] / "admin/static/app.js"


def part(text, start, end):
	at = text.index(start)
	return text[at:text.index(end, at)]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class LateShiftTests(unittest.TestCase):
	def test_what_comes_late_never_moves_what_is_aimed_at(self):
		text = APP_JS.read_text()
		code = part(text, "const LATE_QUIET =", "// What waits on the part open, above its cards")
		harness = r"""
const assert = require("node:assert/strict");
let now = 10000;
const performance = { now: () => now };
const listeners = {};
const addEventListener = (kind, handler) => { listeners[kind] = handler; };
const timers = [];
const setTimeout = (run, wait) => { timers.push({ run, at: now + wait }); return timers.length; };
const clearTimeout = (id) => { if (id) timers[id - 1].run = null; };
const tick = (ms) => { now += ms; for (const timer of timers.filter((item) => item.run && item.at <= now)) { const run = timer.run; timer.run = null; run(); } };
let scrolled = 0;
const window = { scrollBy: (x, y) => { scrolled += y; } };
const cards = (top) => ({ isConnected: true, top, getBoundingClientRect() { return { top: this.top }; } });
const click = () => { let stopped = false; listeners.click({ isTrusted: true, preventDefault() { stopped = true; }, stopPropagation() {} }); return stopped; };
""" + code + r"""
// The pointer moving over the page: it waits, and comes once the pointer has been still
let under = cards(300), drawn = 0;
listeners.pointermove();
withoutShift("a", () => under, () => { drawn += 1; under.top += 60; });
assert.equal(drawn, 0);
tick(400);
listeners.pointermove();
tick(500);
assert.equal(drawn, 0, "still moving");
tick(900);
assert.equal(drawn, 1);
// Just after it came, a click on the page is not taken; a moment later it is
assert.equal(click(), true);
tick(700);
assert.equal(click(), false);
// Caused by a click or a key (a filter chosen): drawn at once
listeners.pointermove();
listeners.pointerdown();
withoutShift("a", () => under, () => { drawn += 1; under.top += 60; });
assert.equal(drawn, 2);
assert.equal(click(), false, "what the user changed takes the next click");
// Landing above what is in view: the page is scrolled by as much, and nothing seen moves, so clicks go on
tick(2000);
listeners.pointermove();
under = cards(-200);
withoutShift("b", () => under, () => { drawn += 1; under.top += 80; });
assert.equal(drawn, 3);
assert.equal(scrolled, 80);
assert.equal(click(), false);
// A pointer that never stops: it comes after LATE_WAIT_MOST
tick(2000);
under = cards(300);
const keepMoving = () => { listeners.pointermove(); withoutShift("c", () => under, () => { drawn += 1; }); };
for (let waited = 0; waited < LATE_WAIT_MOST + 400 && drawn === 3; waited += 200) { keepMoving(); tick(200); }
assert.equal(drawn, 4);
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_both_needs_attention_go_through_it(self):
		text = APP_JS.read_text()
		self.assertIn('withoutShift("site-attention", () => $("#site-attention").nextElementSibling, () => drawSiteAttention(sites));', text)
		self.assertIn('withoutShift("attention-strip", under, drawAttentionStripNow);', text)


if __name__ == "__main__":
	unittest.main()
