#!/usr/bin/env python3
"""The test modules a change touches, so the ones GitHub runs do not fail after a push: every test that names a function
or class changed (tests lift them out of admin/app.py and app.js by name), that imports a module changed, or that was
changed itself.

  dev/affected_tests.py            the modules, one per line (changes since origin/main, committed or not)
  dev/affected_tests.py --run      and run them (python3 -m unittest)
  dev/affected_tests.py --base REF changes since another ref

What a module tests at module level (a constant changed outside any function) is found by its name too.
"""
import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
# A declaration at the start of a line in JavaScript: what a test lifts out of app.js by name
JS_DECLARATION = re.compile(r"^(?:async\s+)?function\s+(\w+)|^(?:const|let|var|class)\s+(\w+)")
# Names too common to tell tests apart by
COMMON = {"main", "run", "data", "path", "name", "step", "check", "apply", "error", "value", "items", "found", "result"}


def git(*args):
	return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False).stdout


def changed_lines(base):
	"""{file: {line numbers changed or added}} since base, committed or not, and the files not in git yet (every line)"""
	found = {}
	current = None
	for line in git("diff", "-U0", base, "--", ".").splitlines():
		if line.startswith("+++ "):
			current = None if line[4:] == "/dev/null" else line[6:]
			if current:
				found.setdefault(current, set())
		elif line.startswith("@@") and current:
			match = re.search(r"\+(\d+)(?:,(\d+))?", line)
			start, count = int(match[1]), int(match[2] if match[2] is not None else 1)
			# A deletion (count 0) changed the line it was at
			found[current].update(range(start, start + max(count, 1)))
	for name in git("ls-files", "--others", "--exclude-standard").splitlines():
		found[name] = None
	return found


def python_names(path, lines):
	"""The functions and classes (any depth) whose lines were changed; None: the whole file"""
	try:
		tree = ast.parse((ROOT / path).read_text())
	except (OSError, SyntaxError, ValueError):
		return set()
	names = set()
	for node in ast.walk(tree):
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
			span = set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
			if lines is None or span & lines:
				names.add(node.name)
		elif isinstance(node, ast.Assign) and node.col_offset == 0:
			span = set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
			if lines is not None and span & lines:
				names.update(target.id for target in node.targets if isinstance(target, ast.Name))
	return names


def javascript_names(path, lines):
	"""The declarations at the start of a line whose body holds a changed line"""
	try:
		text = (ROOT / path).read_text().splitlines()
	except OSError:
		return set()
	names, current = set(), None
	for number, line in enumerate(text, 1):
		match = JS_DECLARATION.match(line)
		if match:
			current = match[1] or match[2]
		if current and (lines is None or number in lines):
			names.add(current)
	return names


def module_words(path):
	"""How a test names a module it uses: harbor.server.proxmox, from harbor.server import proxmox, lib/x.py"""
	stem = Path(path).stem
	if path.startswith("harbor/") and path.endswith(".py"):
		dotted = path[:-3].replace("/", ".")
		package, _, module = dotted.rpartition(".")
		return [re.escape(dotted), rf"from {re.escape(package)} import [^\n]*\b{re.escape(module)}\b"]
	if path.startswith("lib/"):
		return [re.escape(Path(path).name), rf"lib\.{re.escape(stem)}\b", rf"lib/{re.escape(stem)}\b"]
	return []


def module_of(test):
	return ".".join(test.relative_to(ROOT).with_suffix("").parts)


def affected(base):
	changes = changed_lines(base)
	names, patterns, modules = set(), [], set()
	for path, lines in changes.items():
		if path.startswith("tests/") and path.endswith(".py") and Path(path).name.startswith("test_"):
			modules.add(module_of(ROOT / path))
			continue
		if path.endswith(".py"):
			names |= python_names(path, lines)
			patterns += module_words(path)
		elif path.endswith(".js"):
			names |= javascript_names(path, lines)
		elif path.endswith(".html"):
			# An element's id a test looks for
			text = (ROOT / path).read_text() if (ROOT / path).exists() else ""
			for number, line in enumerate(text.splitlines(), 1):
				if lines is None or number in lines:
					names.update(re.findall(r'\bid="([\w-]+)"', line))
	words = sorted(name for name in names if len(name) >= 4 and name not in COMMON)
	found = re.compile("|".join([*(rf"(?<![\w$]){re.escape(word)}(?![\w$])" for word in words), *patterns])) if words or patterns else None
	if found:
		for test in TESTS.rglob("test_*.py"):
			if found.search(test.read_text(errors="replace")):
				modules.add(module_of(test))
	return sorted(module for module in modules if (ROOT / (module.replace(".", "/") + ".py")).exists())


def main():
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--base", default="origin/main")
	parser.add_argument("--run", action="store_true")
	args = parser.parse_args()
	base = git("merge-base", "HEAD", args.base).strip() or args.base
	modules = affected(base)
	if not args.run:
		print("\n".join(modules))
		return 0
	if not modules:
		print("No test touches the change.")
		return 0
	print(f"{len(modules)} test modules: " + " ".join(modules), flush=True)
	return subprocess.run([sys.executable, "-m", "unittest", *modules], cwd=ROOT).returncode


if __name__ == "__main__":
	sys.exit(main())
