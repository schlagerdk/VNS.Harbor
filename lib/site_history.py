"""A site's history (phase 19): what changed in a site's folder, whoever changed it, and a way back for each file.

Each folder (a site's main folder, an environment's here) has a git repository of its own outside it, in
/var/lib/harbor/history, so the site has no .git, nothing of it is published, and the site cannot change it. Harbor
takes snapshots by itself (no commits, no messages to write): when the history starts, every few minutes when
something changed, before each AI message, after a publish, before a rollback and when the user accepts what is there.
Changes are what differs from the start (the history's start or the last Accept: a publish is a version, not a start): made in Umbraco,
over SFTP, in Files, by AI or by a publish alike. Each file has its versions, one for each snapshot it changed in, and
is rolled back to the one chosen, keeping the owner and mode it had.

Logs, builds, caches, media and databases are left out (EXCLUDE): they are not the site's work, and some are large. The
main site's _publish is kept: Umbraco runs there, so what is changed in its backoffice (templates, views, uSync) is
written there (uSync's own files left out: they are Umbraco's record of it, not the site's work). Its folders are left out at any depth, there as in an environment's own folder.
Snapshots older than the months chosen under Settings (KEEP_CHOICES) go each night: the one at the limit becomes the
history's first, so nothing after it changes (prune). There is a history only once a file Changes lists was
changed: until then whatever else is written (a publish, packages, what is left out) moves its start (fold).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

HISTORY = "/var/lib/harbor/history"
# What every site's history leaves out: written by Harbor into the repository (info/exclude), never into the site. Any
# other file that can be edited is followed wherever it lies (css/, js/, scripts/, any folder of the site's own)
EXCLUDE = """# Written by Harbor: logs, caches, packages, programs, databases and Harbor's own files are not a site's history
*.log
logs/
Logs/
log/
TEMP/
temp/
cache/
node_modules/
__pycache__/
*.pyc
venv/
.venv/
*.key
*.pem
.env
.git/
.vs/
.idea/
.vscode/
*.dll
*.pdb
*.exe
*.so
*.so.*
*.nupkg
*.zip
*.gz
*.tar
*.7z
*.sqlite
*.sqlite-shm
*.sqlite-wal
*.sqlite3
*.sqlite3-*
*.db
*.db-journal
*.db-shm
*.db-wal
*.mdf
*.ldf
*.bak
.vns-publish/
.harbor*
vns-harbor.json
"""
# What a C# or Umbraco site's leaves out besides: what is built, and Umbraco's own folders
EXCLUDE_DOTNET = """# C# and Umbraco
bin/
obj/
refs/
uSync/
**/umbraco/Data/
**/umbraco/Logs/
**/umbraco/mediacache/
**/wwwroot/umbraco/
**/wwwroot/media/
/media/
App_Data/
*.deps.json
*.runtimeconfig.json
*.runtimeconfig.*.json
*.staticwebassets*.json
"""
# The scripts Harbor put in a site's scripts folder, and their settings (harbor/state/migrate.py): the rest there is the
# site's own
HARBOR_SCRIPTS = ("change_env.sh", "check_service.sh", "clear_logs.sh", "clear_logs_local.sh", "clear_logs_prod.sh", "create_prod.sh", "data_sync.json",
                  "edit_conf.sh", "edit_service.sh", "fix_permissions.sh", "issue_certificat.sh", "outdated.sh", "publish.sh", "publish_local.sh",
                  "publish_prod.sh", "restart_apache.sh", "restart_service.sh", "set_password.sh", "sync_prod.sh", "update_packages.sh")
EXCLUDE_SCRIPTS = "# Harbor's scripts\n/scripts/targets/\n" + "".join(f"/scripts/{name}\n" for name in HARBOR_SCRIPTS)
# After it, the folders in the site's that have a history of their own (an environment's)
SKIPPED = "# Folders with a history of their own\n"


def is_dotnet(folder):
	"""A C# or Umbraco site's folder: its project, its build (an environment's), or Umbraco's own folder in it"""
	try:
		names = os.listdir(folder)
	except OSError:
		return False
	return "umbraco" in names or any(name.endswith((".csproj", ".deps.json", ".runtimeconfig.json")) for name in names)


def excludes_for(folder):
	return EXCLUDE + (EXCLUDE_DOTNET if is_dotnet(folder) else "") + EXCLUDE_SCRIPTS + SKIPPED


# A file larger than this is not kept (git would hold every version of it)
MAX_FILE = 5 * 1024 * 1024
# Snapshots listed to compare with
SNAPSHOTS_SHOWN = 60
REASONS = {"start": "History started", "ai": "Before an AI message", "publish-before": "Before a publish",
           "publish-after": "After a publish", "nightly": "Nightly", "accept": "Accepted", "rollback": "Before a rollback",
           "auto": "Changed", "accept-file": "A file accepted", "umbraco": "Saved in Umbraco",
           "publish": "During a publish", "exclude": "Left out by the site", "sync": "Accepted by a sync"}
# Who saved it, after the reason in its snapshot's message ("umbraco:Jane Doe"): said with it, by them
WHO_MAX = 80


def reason_of(subject):
	"""(reason, said) of a snapshot's message: "umbraco:Jane Doe" is umbraco, Saved in Umbraco by Jane Doe"""
	reason, _, who = subject.partition(":")
	said = REASONS.get(reason, reason)
	return reason, f"{said} by {who}" if who else said


def by(reason, who):
	"""A snapshot's message with who it was for after the reason (cleaned: one line), or the reason alone"""
	who = "".join(ch for ch in str(who or "") if ch.isprintable()).strip()[:WHO_MAX]
	return f"{reason}:{who}" if who else reason


def umbraco_reason(who):
	"""The message of a snapshot taken when a file was saved in Umbraco's backoffice, by whom"""
	return by("umbraco", who)


# One snapshot at a time in this Harbor: one taken when Umbraco saves a file, while the watch takes its own, would meet
# in git's index (index.lock) and one of them be lost
SNAPSHOT_LOCK = threading.RLock()
# The snapshots the list of changes starts from: the others are versions between them
STARTS = ("start", "accept")
# A file's versions listed
VERSIONS_SHOWN = 100
# How long snapshots are kept (Settings): months, 0 for all of them
SETTINGS = "/var/lib/harbor/history.json"
KEEP_CHOICES = (0, 1, 3, 6, 9, 12)
KEEP_DEFAULT = 12
MONTH = 30.44 * 86400


def git_dir(folder):
	"""The repository of a folder: by its path under /var/www, readable as a name"""
	real = os.path.realpath(folder)
	name = real.strip("/").replace("/", "%")
	if len(name) > 180:
		name = name[:150] + "-" + hashlib.sha256(real.encode()).hexdigest()[:16]
	return os.path.join(HISTORY, name + ".git")


def git(folder, *args, check=True, text=True, timeout=300, input=None):
	gitdir = git_dir(folder)
	return subprocess.run(["git", f"--git-dir={gitdir}", f"--work-tree={os.path.realpath(folder)}",
                           "-c", "safe.directory=*", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                           "-c", "core.quotepath=off", "-c", "user.name=Harbor", "-c", "user.email=harbor@localhost",
                           "-c", "core.autocrlf=false", "-c", "gc.auto=0", *args],
                          cwd=os.path.realpath(folder), capture_output=True, text=text, check=check, timeout=timeout, input=input)


def started(folder):
	return os.path.isfile(os.path.join(git_dir(folder), "HEAD")) and head(folder) != ""


def head(folder):
	found = git(folder, "rev-parse", "--verify", "-q", "HEAD", check=False)
	return found.stdout.strip() if found.returncode == 0 else ""


def ensure(folder, skip=(), own=None):
	"""The folder's history, started with a first snapshot when it has none. True when it was started now. skip: folders
	in it that are not its own (an environment's in the main site's folder, which has a history of its own). own: what its
	site leaves out besides (site_excludes), followed without starting again; None keeps what it follows"""
	gitdir = git_dir(folder)
	if started(folder):
		write_own_excludes(folder, own)
		follow_excludes(folder, skip)
		return False
	os.makedirs(HISTORY, mode=0o700, exist_ok=True)
	os.chmod(HISTORY, 0o700)
	if not os.path.isfile(os.path.join(gitdir, "HEAD")):
		subprocess.run(["git", "init", "-q", "--bare", gitdir], capture_output=True, text=True, check=True, timeout=60)
		git(folder, "config", "core.bare", "false")
	write_exclude(folder, skip)
	write_own_excludes(folder, own)
	with open(os.path.join(gitdir, "harbor-folder"), "w", encoding="utf-8") as out:
		out.write(os.path.realpath(folder) + "\n")
	snapshot(folder, "start", force=True)
	return True


def write_exclude(folder, skip=()):
	path = os.path.join(git_dir(folder), "info", "exclude")
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w", encoding="utf-8") as out:
		out.write(excludes_for(folder) + "".join(f"/{name.strip('/')}/\n" for name in sorted(skip) if name.strip("/")))


def untracked(folder):
	return set(filter(None, git(folder, "ls-files", "-z", "--others", "--exclude-standard", check=False).stdout.split("\0")))


def follow_excludes(folder, skip=()):
	"""What the history leaves out, brought up to date, and the history goes on: a Harbor update changed the list, or the
	site became a C# one. What it takes in from now on is held by every snapshot as it is now, so it is not listed as
	changed; what it now leaves out goes from every snapshot, with the room it took. The folders skipped alone (an environment added or
	gone) are only written"""
	path = os.path.join(git_dir(folder), "info", "exclude")
	try:
		with open(path, encoding="utf-8") as kept:
			before = kept.read()
	except OSError:
		before = ""
	if before.startswith(excludes_for(folder)):
		write_exclude(folder, skip)
		return
	# A publish puts the files there one by one: what kind of site it is is not asked meanwhile
	if is_publishing(folder):
		return
	with SNAPSHOT_LOCK:
		known_before = untracked(folder)
		write_exclude(folder, skip)
		try:
			held = git(folder, "ls-files", "-z", "--cached", "--ignored", f"--exclude-from={path}", check=False).stdout
			if held.strip("\0"):
				git(folder, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--pathspec-from-file=-", "--pathspec-file-nul", input=held, check=False)
			taken = untracked(folder) - known_before - set(large_files(folder))
			changed = [name for name in (*taken, *held.split("\0")) if name and inside(folder, name)]
			if changed:
				clear_files(folder, changed)
		except (OSError, ValueError, subprocess.SubprocessError):
			# Tried again the next time: not half done, with what is new in it listed as changed
			with open(path, "w", encoding="utf-8") as out:
				out.write(before)
			raise


OWN_EXCLUDE = "harbor-site-exclude"
# Files no one edits, left out of every history (uploads people send a site, its images): pictures, documents, sound,
# video, fonts and archives, in any case (.JPG too). Followed as a site's own list is: what a history held of them goes from its next snapshot on, its earlier ones keep them
UNEDITABLE_KINDS = {
	"Pictures": ("png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "tif", "tiff", "avif", "heic", "heif", "psd", "ai", "eps"),
	"Documents": ("pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "pages", "numbers", "key"),
	"Sound and video": ("mp3", "mp4", "m4a", "m4v", "mov", "avi", "wmv", "mkv", "webm", "wav", "ogg", "flac"),
	"Fonts": ("woff", "woff2", "ttf", "otf", "eot"),
	"Programs": ("pyd", "class", "wasm", "o", "a", "lib", "swf", "bin", "deb", "rpm", "apk"),
	"Archives, installers and certificates": ("rar", "tgz", "bz2", "xz", "jar", "msi", "iso", "dmg", "pfx", "p12"),
}
UNEDITABLE = tuple(ext for kind in UNEDITABLE_KINDS.values() for ext in kind)


def system_excludes(folder=""):
	"""What every history leaves out (a site's, by its folder: what its kind of site does), as Exclude… shows it beside a
	site's own: Harbor's folders and files (EXCLUDE), what a C# or Umbraco site's does besides,
	what Changes never lists (packages' files), and the files no one edits by kind"""
	lines, built = ([line.removeprefix("**/").lstrip("/") for line in text.splitlines() if not line.startswith("#")] for text in (EXCLUDE, EXCLUDE_DOTNET))
	dotnet = not folder or is_dotnet(folder)
	shared = settings()["all_excludes"]
	return [*([{"title": "Every site", "items": shared}] if shared else []),
	        {"title": "Folders", "items": [line for line in lines if line.endswith("/")]},
	        {"title": "Files", "items": [line for line in lines if not line.endswith("/")]},
	        *([{"title": "C# and Umbraco", "items": built}] if dotnet else []),
	        {"title": "Not listed", "items": ["App_Plugins/", "appsettings-schema*.json", "umbraco-package-schema.json", "The site's program"]},
	        *({"title": title, "items": [f"*.{ext}" for ext in kind]} for title, kind in UNEDITABLE_KINDS.items())]
OWN_MARK = "# The site's own\n"


def any_case(ext):
	return "".join(f"[{ch.lower()}{ch.upper()}]" if ch.isalpha() else ch for ch in ext)


def saved_own(folder):
	"""The site's own list as its history follows it now ([] when none)"""
	try:
		with open(os.path.join(git_dir(folder), OWN_EXCLUDE), encoding="utf-8") as kept:
			text = kept.read()
	except OSError:
		return []
	own = text.split(OWN_MARK, 1)[1] if OWN_MARK in text else ""
	return [line[3:] for line in own.splitlines() if line.startswith("**/")]


def write_own_excludes(folder, own=None):
	"""What Harbor leaves out of every history without starting it again (UNEDITABLE), and what the site leaves out
	besides, in a file of their own (git's core.excludesFile): changed, it is followed from now on and the history does not
	start again. Each at any depth (wwwroot/uploads/ in _publish too). What the history held of it is taken out of the next
	snapshots (its earlier ones keep it) as one snapshot of its own. own None: the site's as it is. True when it changed"""
	gitdir = git_dir(folder)
	path = os.path.join(gitdir, OWN_EXCLUDE)
	own = saved_own(folder) if own is None else own
	shared = settings()["all_excludes"]
	wanted = ("".join(f"**/*.{any_case(ext)}\n" for ext in UNEDITABLE) + "".join(f"**/{line}\n" for line in shared)
	          + OWN_MARK + "".join(f"**/{line}\n" for line in own))
	try:
		with open(path, encoding="utf-8") as kept:
			if kept.read() == wanted:
				return False
	except OSError:
		pass
	with open(path, "w", encoding="utf-8") as out:
		out.write(wanted)
	git(folder, "config", "core.excludesFile", path)
	if not head(folder):
		return True
	with SNAPSHOT_LOCK:
		held = git(folder, "ls-files", "-z", "--cached", "--ignored", f"--exclude-from={path}", check=False).stdout
		if held.strip("\0"):
			git(folder, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--pathspec-from-file=-", "--pathspec-file-nul", input=held, check=False)
			git(folder, "commit", "-q", "-m", "exclude", check=False)
	return True


def left_out(folder, paths):
	"""Those of the paths the site leaves out (site_excludes): not listed, though its earlier snapshots hold them"""
	path = os.path.join(git_dir(folder), OWN_EXCLUDE)
	if not paths or not os.path.isfile(path):
		return set()
	found = git(folder, "check-ignore", "--no-index", "-z", "--stdin", input="\0".join(paths) + "\0", check=False)
	return {item for item in found.stdout.split("\0") if item}


def before_left_out(folder, base, paths):
	"""{path: (snapshot, blob)} for those of the paths that were left out (Exclude…) at a snapshot: the newest one before
	they were, which held them. A file left out is not in the snapshots from then on though it stayed on the disk: not
	being there says nothing of it, least of all that it was deleted"""
	listed = "".join(f"{path}\n" for path in paths if "\n" not in path)
	if not listed or not git(folder, "log", "-1", "--format=%H", "--grep=^exclude$", base, check=False).stdout.strip():
		return {}
	found = git(folder, "--literal-pathspecs", "log", "--format=%x01%H%x09%s", "--raw", "--no-abbrev", "-z", "--no-renames", "--stdin",
	            input=f"{base}\n--\n{listed}", check=False)
	wanted, seen, held = set(paths), set(), {}
	for commit, reason, blob, _, path in raw_changes(found.stdout):
		if path in wanted and path not in seen:
			seen.add(path)
			if reason == "exclude" and blob.strip("0"):
				held[path] = (commit + "^", blob)
	return held


def raw_changes(text):
	"""(snapshot, reason, blob before, blob after, path) of each file in a log with --raw -z, its lines begun by
	%x01%H%x09%s: newest first, as the log is"""
	commit = reason = ""
	meta = None
	for word in text.split("\0"):
		word = word.lstrip("\n")
		if meta:
			yield commit, reason, meta[2], meta[3], word
			meta = None
			continue
		for line in word.split("\n"):
			if line.startswith("\x01"):
				commit, _, subject = line[1:].partition("\t")
				reason = reason_of(subject)[0]
			elif line.startswith(":"):
				meta = line[1:].split()


def version_at(folder, base, path):
	"""The snapshot that says what a file was at another: that one, or, when the file was left out then, the newest
	before it was"""
	if git(folder, "cat-file", "-e", f"{base}:{path}", check=False).returncode == 0:
		return base
	return before_left_out(folder, base, [path]).get(path, (base, ""))[0]


def large_files(folder):
	"""Files git would take that are too large to keep (MAX_FILE), by their path in the folder"""
	found = git(folder, "ls-files", "-z", "--others", "--modified", "--exclude-standard", check=False)
	large = []
	for path in filter(None, found.stdout.split("\0")):
		try:
			if os.path.getsize(os.path.join(folder, path)) > MAX_FILE:
				large.append(path)
		except OSError:
			pass
	return large


def snapshot(folder, reason, force=False):
	"""What is in the folder now, kept as a snapshot (when something changed, or force for the first). Its id, or "" """
	if not os.path.isdir(folder):
		return ""
	with SNAPSHOT_LOCK:
		return _snapshot(folder, reason, force)


def stage(folder):
	"""What is in the folder now into git's index, but for files too large to keep"""
	# Found before they are taken: once taken, git no longer lists them as new or changed
	large = large_files(folder)
	git(folder, "add", "-A", "--ignore-errors", check=False)
	for path in large:
		git(folder, "rm", "-q", "--cached", "--ignore-unmatch", "--", path, check=False)


def _snapshot(folder, reason, force):
	stage(folder)
	if head(folder) and git(folder, "diff", "--cached", "--quiet", check=False).returncode == 0:
		if not force:
			return ""
		# A start on a start with nothing changed (Changes turned off and on again): the one there is the start, not a
		# second snapshot that made it look as if it had a history
		if git(folder, "log", "-1", "--format=%s", check=False).stdout.strip() in STARTS:
			return head(folder)
	made = git(folder, "commit", "-q", *(["--allow-empty"] if force else []), "-m", reason, check=False)
	if made.returncode:
		return ""
	fold(folder)
	return head(folder)


def snapshots(folder):
	"""The snapshots, the newest first: id, when (epoch seconds) and why"""
	found = git(folder, "log", f"-{SNAPSHOTS_SHOWN}", "--format=%H%x09%ct%x09%s", check=False)
	listed = []
	for line in found.stdout.splitlines():
		parts = line.split("\t", 2)
		if len(parts) == 3:
			listed.append({"id": parts[0], "at": int(parts[1]), "reason": reason_of(parts[2])[0], "said": reason_of(parts[2])[1]})
	return listed


def start(folder):
	"""The snapshot the changes are listed from: the newest start or Accept, the first kept when none is left after a
	cleanup. A publish is not one: it changes no file edited on the site, so what was changed there stays listed until
	it is accepted"""
	found = git(folder, "log", "-1", "--format=%H", "-E", "--grep=^(" + "|".join(STARTS) + ")$", check=False)
	if found.stdout.strip():
		return found.stdout.strip()
	first = git(folder, "rev-list", "--max-parents=0", "HEAD", check=False).stdout.split()
	return first[-1] if first else head(folder)


def about(folder, snapshot):
	"""A snapshot as snapshots() lists it, or None"""
	found = git(folder, "log", "-1", "--format=%H%x09%ct%x09%s", snapshot, check=False)
	parts = found.stdout.strip().split("\t", 2)
	return {"id": parts[0], "at": int(parts[1]), "reason": reason_of(parts[2])[0], "said": reason_of(parts[2])[1]} if len(parts) == 3 else None


def known(folder, since):
	"""A snapshot of this folder's history by its id (the start when none is given), or "" """
	if not since:
		return start(folder)
	if not all(ch in "0123456789abcdef" for ch in since) or not 7 <= len(since) <= 40:
		return ""
	found = git(folder, "rev-parse", "--verify", "-q", since + "^{commit}", check=False)
	return found.stdout.strip() if found.returncode == 0 else ""


def accepted_file(folder):
	return os.path.join(git_dir(folder), "accepted.json")


def accepted(folder):
	"""The files accepted one by one since the start: path to what it held then (its blob, "" for one deleted). Those
	of an older start are gone with it"""
	try:
		with open(accepted_file(folder)) as handle:
			data = json.load(handle)
	except (OSError, ValueError):
		return {}
	return data.get("files", {}) if data.get("start") == start(folder) else {}


def blob_of(folder, path):
	"""What a file holds now as git would keep it (its blob id), "" when it is not there"""
	full = inside(folder, path)
	if not full or not os.path.lexists(full):
		return ""
	found = git(folder, "hash-object", "--", path, check=False)
	return found.stdout.strip() if found.returncode == 0 else ""


def accept(folder, path="", who=""):
	"""What is there now accepted: the whole folder (a new start: the list is emptied), or one file of it, left out of
	the list while it holds what it holds now. Either way kept first as a snapshot, so it is in the history. who: one
	file accepted in Umbraco, by whom (its snapshot says so)"""
	if not path:
		snapshot(folder, "accept", force=True)
		return
	if not inside(folder, path):
		raise ValueError("Unknown file")
	snapshot(folder, by("accept-file", who))
	mark_accepted(folder, path)


def mark_accepted(folder, path):
	"""A file left out of the list while it holds what it holds now (a rollback's: its snapshot is the one before)"""
	files = accepted(folder)
	files[path] = blob_of(folder, path)
	saved = accepted_file(folder)
	with open(saved + ".tmp", "w") as handle:
		json.dump({"start": start(folder), "files": files}, handle)
	os.replace(saved + ".tmp", saved)


# Files no one changes on the site, which its packages and builds put there: App_Plugins (each package's own), the
# schemas a build writes and the site's program (its apphost, named as the site, an ELF file). Never listed as changed: left out of the list, not out of
# the history
PACKAGES_OWN = re.compile(r"(^|/)(App_Plugins/|(appsettings-schema[^/]*|umbraco-package-schema)\.json$)", re.IGNORECASE)
# The snapshots of what a publish changed (taken while it ran, and when it was done): not changes made on the site
PUBLISHED = ("publish", "publish-after")
# A folder being published (publishing): marked in its history while it runs, for at most this long (one that never
# said it was done does not hide what is changed on the site after it)
PUBLISHING = "harbor-publishing"
PUBLISHING_MAX = 2 * 3600


def publishing(folder, on):
	"""A publish starts (on) or is done with the folder: what changed on the site before it is a version of its own
	(Before a publish), what changes while it runs is the publish's (During a publish) and so is what it left (After a
	publish). Changes lists only what was changed on the site, never what a publish put there"""
	if not started(folder):
		return
	marker = os.path.join(git_dir(folder), PUBLISHING)
	if on:
		# Said already (by the publish itself, and by the admin that runs it): what is there now may be the publish's
		if not is_publishing(folder):
			snapshot(folder, "publish-before")
		with open(marker, "w", encoding="utf-8") as out:
			out.write(str(int(time.time())) + "\n")
		return
	snapshot(folder, "publish-after")
	try:
		os.remove(marker)
	except FileNotFoundError:
		pass
	fold(folder)


def publish_starts(root):
	"""publishing on, by the publish itself, for the history that holds root: its folder, for publishing off when it is
	done, or "" where there is none, it is turned off, or the publish is said by the one that runs it"""
	folder = history_of(root)
	if not folder or is_publishing(folder):
		return ""
	names = set(os.path.realpath(folder).split(os.sep))
	if any(item.partition("|")[0] in names for item in settings()["off_sites"]):
		return ""
	publishing(folder, True)
	return folder


# When a publish last put each file there, {path: epoch seconds}, of the publishes folded into the start: What differs
# still says a file came with a publish (last_changes)
FOLDED = "published.json"


def put_by_publish(folder):
	"""Whether a path changed while a publish ran is the publish's, as a function of it. In a project's folder only its
	build (_publish/) is: the rest is its source, which no publish writes, so what changed there (its project file by a
	package update, a file by AI meanwhile) is a change as any other. An environment's folder is all the publish's"""
	project = any(name.endswith(".csproj") for name in os.listdir(folder))
	return lambda path: not project or path.startswith("_publish/")


def folded(folder):
	try:
		with open(os.path.join(git_dir(folder), FOLDED), encoding="utf-8") as handle:
			return json.load(handle)
	except (OSError, ValueError):
		return {}


def fold(folder):
	"""A history in which no file Changes lists was changed (only builds, packages' files, what else publishes put there
	and what is left out) is none: it starts again from its newest snapshot. After every snapshot, so none comes to be
	before a file has been in Changes. True when it was folded"""
	with SNAPSHOT_LOCK:
		return count(folder) > 1 and not kept_files(folder, out=True) and restart(folder)


def start_with(folder, out):
	"""The newest snapshot as a start of its own, its id. out: files left out since (Exclude…): the start holds them as
	they were then, and a snapshot after it leaves them out, so one taken in again is still compared with what it was"""
	held = before_left_out(folder, "HEAD", sorted(out)) if out else {}
	listed = []
	for path, (commit, _) in held.items():
		entry = git(folder, "--literal-pathspecs", "ls-tree", "-z", commit, "--", path, check=False).stdout
		if entry and git(folder, "cat-file", "-e", f"HEAD:{path}", check=False).returncode:
			listed.append(entry)
	if not listed:
		return git(folder, "commit-tree", "HEAD^{tree}", "-m", "start", check=False).stdout.strip()
	git(folder, "read-tree", "HEAD")
	git(folder, "update-index", "-z", "--index-info", input="".join(listed))
	tree = git(folder, "write-tree").stdout.strip()
	git(folder, "read-tree", "HEAD")
	first = git(folder, "commit-tree", tree, "-m", "start").stdout.strip()
	return git(folder, "commit-tree", "HEAD^{tree}", "-p", first, "-m", "exclude").stdout.strip()


def restart(folder):
	"""The history's newest snapshot made its start, all before it gone, with the room it took"""
	found = git(folder, "-c", "log.showRoot=false", "log", "--format=%x1e%ct%x09%s", "--name-only", "--no-renames", check=False).stdout
	published = {}
	out = set()
	for block in found.split("\x1e")[1:]:
		lines = block.strip("\n").split("\n")
		when, _, subject = lines[0].partition("\t")
		if subject in PUBLISHED:
			for path in filter(None, lines[1:]):
				if not PACKAGES_OWN.search(path):
					published.setdefault(path, int(when))
		elif subject == "exclude":
			out.update(path for path in lines[1:] if path and path.rpartition(".")[2].lower() not in UNEDITABLE)
	gitdir, old_head = git_dir(folder), head(folder)
	made = start_with(folder, out)
	# Only over the history it was read from: a snapshot taken meanwhile (another process) is not lost
	if not made or git(folder, "update-ref", "HEAD", made, old_head, check=False).returncode != 0:
		return False
	if published:
		saved = os.path.join(gitdir, FOLDED)
		with open(saved + ".tmp", "w", encoding="utf-8") as handle:
			json.dump({**folded(folder), **published}, handle)
		os.replace(saved + ".tmp", saved)
	# What an older cleanup cut off, and the files accepted one by one under the start that was: no longer needed
	for name in (os.path.join(gitdir, "shallow"), accepted_file(folder)):
		try:
			os.remove(name)
		except OSError:
			pass
	git(folder, "reflog", "expire", "--expire=now", "--all", check=False)
	git(folder, "gc", "--prune=now", "--quiet", check=False, timeout=1800)
	return True


def is_publishing(folder):
	try:
		return time.time() - os.path.getmtime(os.path.join(git_dir(folder), PUBLISHING)) < PUBLISHING_MAX
	except OSError:
		return False


def changed_on_site(folder, base):
	"""The paths changed on the site since a snapshot: in a snapshot that is not a publish's, or now outside a publish"""
	found = git(folder, "log", "--format=%x1e%s", "--name-only", "--no-renames", f"{base}..HEAD", check=False).stdout
	paths, published = set(), put_by_publish(folder)
	for block in found.split("\x1e")[1:]:
		lines = block.strip("\n").split("\n")
		on_site = lines[0].partition(":")[0] not in PUBLISHED
		paths.update(line for line in lines[1:] if line and (on_site or not published(line)))
	git(folder, "add", "-A", "--intent-to-add", "--ignore-errors", check=False)
	now = git(folder, "diff", "--name-only", "-z", "--no-renames", "HEAD", check=False).stdout
	git(folder, "reset", "-q", check=False)
	on_site = not is_publishing(folder)
	paths.update(path for path in now.split("\0") if path and (on_site or not published(path)))
	return paths


def is_program(full):
	"""A program file (ELF): the site's apphost, built and published, never changed on the site"""
	try:
		with open(full, "rb") as handle:
			return handle.read(4) == b"\x7fELF"
	except OSError:
		return False


def changes(folder, since=""):
	"""The files that differ from a snapshot now: path, state (modified, added, deleted) and when each was last changed
	(its time on the disk; none for one deleted)"""
	base = known(folder, since)
	if not base:
		return []
	# What is new is seen as git would take it (its ignore list, large files left out)
	git(folder, "add", "-A", "--intent-to-add", "--ignore-errors", check=False)
	found = git(folder, "diff", "--name-status", "-z", "--no-renames", base, check=False)
	git(folder, "reset", "-q", check=False)
	large = set(large_files(folder))
	words = found.stdout.split("\0")
	states = {}
	for index in range(0, len(words) - 1, 2):
		code, path = words[index], words[index + 1]
		if path and path not in large and not PACKAGES_OWN.search(path):
			states[path] = {"M": "modified", "A": "added", "D": "deleted", "T": "modified"}.get(code[:1], "modified")
	# One left out at that snapshot and taken in again since is not new: compared with what it was before it was left out
	for path, (_, held) in before_left_out(folder, base, [path for path, state in states.items() if state == "added"]).items():
		if blob_of(folder, path) == held:
			states.pop(path)
		else:
			states[path] = "modified"
	# Since the start: a file accepted on its own (or rolled back) is compared with what it held then, not with the
	# start: listed when it differs from that, also when it went back to what the start had
	for path, held in (accepted(folder) if base == start(folder) else {}).items():
		now = blob_of(folder, path)
		if now == held:
			states.pop(path, None)
		elif path not in large and not PACKAGES_OWN.search(path):
			states[path] = "added" if not held else "deleted" if not now else "modified"
	# What a publish changed and nothing on the site since: not a change made there. Nor the site's program
	site = changed_on_site(folder, base)
	states = {path: state for path, state in states.items() if path in site and not is_program(os.path.join(folder, path))}
	# Nor what the site leaves out (its uploads): the snapshots before it was left out hold it, its files are still there
	for path in left_out(folder, list(states)):
		states.pop(path, None)
	listed, when = [], {}
	for path, state in states.items():
		try:
			when[path] = os.lstat(os.path.join(folder, path)).st_mtime if state != "deleted" else None
		except OSError:
			when[path] = None
		listed.append({"path": path, "state": state, "changed": int(when[path]) if when[path] is not None else None})
	# The newest change first, as its time on the disk says to the part of a second (two saved in one minute in the
	# order they were saved); a deleted file (no time) after them, each by its path
	listed.sort(key=lambda item: (when[item["path"]] is None, -(when[item["path"]] or 0), item["path"].lower()))
	return listed


def versions(folder, path):
	"""A file's versions, the newest first: one for each snapshot it changed in (id, when, why, its state and the lines
	added and removed), and now first when it differs from the newest. Left out (Exclude…) is not one: the history
	stopped following the file, which stayed as it was, so what came after is compared with the version before it"""
	if not inside(folder, path):
		raise ValueError("Unknown file")
	# Lines counted as the diff shows them: a line whose ending alone changed (Windows' CRLF, or the last line's newline
	# when lines after it went) is not counted, as it is not seen there
	found = git(folder, "log", f"-{VERSIONS_SHOWN}", "--format=%x1e%H%x09%ct%x09%s", "--raw", "--numstat", "--ignore-cr-at-eol", "--no-renames", "--", path, check=False)
	listed = []
	for block in found.stdout.split("\x1e")[1:]:
		lines = block.strip("\n").split("\n")
		parts = lines[0].split("\t", 2)
		if len(parts) != 3:
			continue
		item = {"id": parts[0], "at": int(parts[1]), "reason": reason_of(parts[2])[0], "said": reason_of(parts[2])[1],
				"state": "modified", "added": None, "removed": None, "endings": True}
		for line in lines[1:]:
			if line.startswith(":"):
				# Its line endings alone changed: git says nothing of it with them left out
				item["endings"] = False
				code = line.split("\t", 1)[0].split()[-1][:1]
				item["state"] = {"A": "added", "D": "deleted"}.get(code, "modified")
			elif line.count("\t") >= 2:
				plus, minus = line.split("\t")[:2]
				if plus.isdigit() and minus.isdigit():
					item["added"], item["removed"] = int(plus), int(minus)
		listed.append(item)
	listed, out = without_left_out(folder, path, listed)
	full = inside(folder, path)
	exists = os.path.lexists(full)
	if out:
		# Not in the newest snapshot, as it was left out: now is compared with the last version there is
		base = f"{listed[0]['id']}:{path}"
		changed = blob_of(folder, path) != git(folder, "rev-parse", base, check=False).stdout.strip()
	else:
		base = "HEAD"
		changed = git(folder, "status", "--porcelain", "-z", "--untracked-files=all", "--", path, check=False).stdout.strip("\0")
	if changed and path not in set(large_files(folder)):
		known_before = bool(listed) and listed[0]["state"] != "deleted"
		added, removed, endings = now_lines(folder, path, full, tracked=known_before, base=base) if exists or not out else (None, None, False)
		listed.insert(0, {"id": "", "at": int(os.lstat(full).st_mtime) if exists else None, "reason": "now", "said": "Now",
						  "state": "deleted" if not exists else "modified" if known_before else "added",
						  "added": added, "removed": removed, "endings": exists and endings})
	return listed


def without_left_out(folder, path, listed):
	"""(versions, out) of a file's snapshots, the newest first, without those that left it out: the one that took it in
	again says what changed since the version before, and goes when nothing did. out: it is still left out, or was and no
	snapshot has been taken since"""
	kept, out = [], False
	for item in reversed(listed):
		if item["reason"] == "exclude":
			out = bool(kept) and kept[-1]["state"] != "deleted"
			continue
		if out and item["state"] == "added":
			before, after = f"{kept[-1]['id']}:{path}", f"{item['id']}:{path}"
			if git(folder, "rev-parse", before, check=False).stdout == git(folder, "rev-parse", after, check=False).stdout:
				out = False
				continue
			item["state"] = "modified"
			item["added"], item["removed"], item["endings"] = lines_of(
				git(folder, "diff", "--numstat", "--ignore-cr-at-eol", before, after, check=False).stdout, True)
		out = False
		kept.append(item)
	return kept[::-1], out


# What a snapshot says of a file it changed: the snapshot's reason as What differs has it. Any other is a change whose
# origin is not known; the history's start and a list of what is left out say nothing of the file
CHANGED_BY = {"umbraco": "saved", "publish": "publish", "publish-after": "publish", "sync": "synced"}


def last_changes(root, paths):
	"""{path: {who, at, what}} of the files of a site at root (paths in it) by the newest change its history has of each:
	saved in Umbraco (by who), publish, synced, or changed. Those it knows nothing of are left out"""
	folder = history_of(root)
	if not folder or not paths:
		return {}
	at = os.path.relpath(os.path.realpath(root), folder)
	wanted = {os.path.normpath(os.path.join(at, path)): path for path in paths}
	listed = "".join(f"{path}\n" for path in wanted if "\n" not in path)
	found = git(folder, "--literal-pathspecs", "log", "--format=%x1e%ct%x09%s", "--name-only", "--no-renames", "--stdin",
	            input=f"HEAD\n--\n{listed}", check=False)
	seen, changed, published = set(), {}, put_by_publish(folder)
	for block in found.stdout.split("\x1e")[1:]:
		lines = block.split("\n")
		when, _, subject = lines[0].partition("\t")
		reason, _, who = subject.partition(":")
		if not when.isdigit() or reason == "exclude":
			continue
		for path in lines[1:]:
			if path not in wanted or path in seen:
				continue
			seen.add(path)
			if reason != "start":
				changed[wanted[path]] = {"who": who if reason == "umbraco" else "", "at": int(when),
				                           "what": "changed" if reason in PUBLISHED and not published(path) else CHANGED_BY.get(reason, "changed")}
	# Put there by a publish since folded into the history's start
	before = folded(folder)
	for path, asked in wanted.items():
		if asked not in changed and path in before:
			changed[asked] = {"who": "", "at": before[path], "what": "publish"}
	return changed


def now_lines(folder, path, full, tracked, base="HEAD"):
	"""The lines added and removed in a file now, since its newest snapshot, as each version says its own, and whether
	its line endings alone changed: (None, None, False) for a binary file. tracked: it is in the newest snapshot (else all
	its lines are new). base: the version compared with, when it is not the newest snapshot's"""
	if tracked:
		found = git(folder, "diff", "--numstat", "--ignore-cr-at-eol", "--no-renames", base, "--", path, check=False).stdout
	else:
		# Not in the snapshot: compared with nothing (git diff --no-index says 1 when they differ)
		found = git(folder, "diff", "--no-index", "--numstat", "--ignore-cr-at-eol", "--", os.devnull, full, check=False).stdout
	return lines_of(found, tracked)


def lines_of(numstat, tracked):
	"""(added, removed, its line endings alone changed) of a file's numstat"""
	for line in numstat.splitlines():
		plus, minus = (line.split("\t") + ["", ""])[:2]
		if plus.isdigit() and minus.isdigit():
			return int(plus), int(minus), False
		return None, None, False
	return None, None, tracked


def inside(folder, path):
	"""The full path of a file of the folder, or "" when the path leads out of it"""
	root = os.path.realpath(folder)
	full = os.path.normpath(os.path.join(root, path))
	return full if full.startswith(root + os.sep) and ".." not in path.split("/") else ""


def text_of(data):
	if b"\0" in data[:8000]:
		return None
	try:
		return data.decode("utf-8")
	except UnicodeDecodeError:
		return data.decode("latin-1")


def compare(folder, path, since="", until=""):
	"""A file then (at the snapshot) and now, as text; None for a side where it is not (or is not text). until: a later
	snapshot instead of now, so a version is shown with its own change (the one before it beside it)"""
	base = known(folder, since)
	full = inside(folder, path)
	if not base or not full:
		raise ValueError("Unknown file or snapshot")
	base = version_at(folder, base, path)
	then = git(folder, "show", f"{base}:{path}", check=False, text=False)
	before = text_of(then.stdout) if then.returncode == 0 else None
	if until:
		later = known(folder, until)
		if not later:
			raise ValueError("Unknown file or snapshot")
		later = version_at(folder, later, path)
		there = git(folder, "show", f"{later}:{path}", check=False, text=False)
		after = text_of(there.stdout) if there.returncode == 0 else None
		return {"before": before, "after": after, "existed": then.returncode == 0, "exists": there.returncode == 0,
				"binary": (then.returncode == 0 and before is None) or (there.returncode == 0 and after is None)}
	now = None
	if os.path.isfile(full) and not os.path.islink(full):
		with open(full, "rb") as handle:
			now = text_of(handle.read(MAX_FILE + 1)[:MAX_FILE])
	return {"before": before, "after": now, "existed": then.returncode == 0, "exists": os.path.isfile(full),
			"binary": (then.returncode == 0 and before is None) or (os.path.isfile(full) and now is None)}


def rollback(folder, path, since="", who=""):
	"""A file as it was at the snapshot: changed back, made again, or (new since) removed. It keeps the owner and mode
	it had; one made again gets its folder's owner. What it was is kept first as a snapshot (Before a rollback), so a
	rollback can be undone from the file's versions. The version gone back to is chosen, so it is accepted: the file
	leaves the list of changes (the others stay in it). who: rolled back in Umbraco, by whom (its snapshot says so).
	One left out (Exclude…) at that snapshot was not gone then: it is as it was before it was left out, never removed"""
	base = known(folder, since)
	full = inside(folder, path)
	if not base or not full:
		raise ValueError("Unknown file or snapshot")
	if os.path.lexists(full) and left_out(folder, [path]):
		# No snapshot takes it, so what it is now would be lost
		raise ValueError("This file is left out of Changes in Harbor, so it cannot be rolled back.")
	base = version_at(folder, base, path)
	snapshot(folder, by("rollback", who))
	existed = git(folder, "cat-file", "-e", f"{base}:{path}", check=False).returncode == 0
	if not existed:
		if os.path.isfile(full) or os.path.islink(full):
			os.remove(full)
		mark_accepted(folder, path)
		return "removed"
	before = os.lstat(full) if os.path.lexists(full) else None
	parent = os.path.dirname(full)
	made = []
	while not os.path.isdir(parent):
		made.append(parent)
		parent = os.path.dirname(parent)
	owner = os.stat(parent)
	git(folder, "checkout", base, "--", path)
	git(folder, "reset", "-q", check=False)
	for created in reversed(made):
		try:
			os.chown(created, owner.st_uid, owner.st_gid)
		except OSError:
			pass
	try:
		if before is not None:
			os.chown(full, before.st_uid, before.st_gid)
			os.chmod(full, before.st_mode & 0o7777)
		else:
			os.chown(full, owner.st_uid, owner.st_gid)
	except OSError:
		pass
	mark_accepted(folder, path)
	return "restored" if before is not None else "made"


def watch(folders):
	"""Every few minutes: a snapshot of each folder with a history where something changed, so each change is a
	version of its own. folders: the folders"""
	taken = []
	for folder in folders:
		try:
			# While a publish runs, what changes is the publish's
			if started(folder) and snapshot(folder, "publish" if is_publishing(folder) else "auto"):
				taken.append(folder)
		except (OSError, subprocess.SubprocessError):
			continue
	return taken


def nightly(folders, own=None):
	"""Each folder's snapshot for the night, when something changed; histories not started yet are started. folders:
	{folder: the folders in it to skip}; own: {folder: what its site leaves out besides}"""
	taken = []
	for folder, skip in folders.items():
		try:
			if ensure(folder, skip, (own or {}).get(folder)):
				continue
			if snapshot(folder, "nightly"):
				taken.append(folder)
			# One with snapshots from before this was so
			fold(folder)
		except (OSError, subprocess.SubprocessError):
			continue
	return taken


def settings():
	"""How long snapshots are kept, and how the last cleanup went"""
	try:
		with open(SETTINGS, encoding="utf-8") as kept:
			saved = json.load(kept)
	except (OSError, ValueError):
		saved = {}
	months = saved.get("keep_months", KEEP_DEFAULT)
	off = saved.get("off_sites")
	excludes = saved.get("excludes")
	return {"keep_months": months if months in KEEP_CHOICES else KEEP_DEFAULT, "last_cleanup": saved.get("last_cleanup"),
			"off_sites": sorted(name for name in off if isinstance(name, str)) if isinstance(off, list) else [],
			"excludes": {site: [item for item in items if isinstance(item, str)] for site, items in excludes.items()
			             if isinstance(site, str) and isinstance(items, list)} if isinstance(excludes, dict) else {},
			"all_excludes": [item for item in saved.get("all_excludes") or [] if isinstance(item, str)] if isinstance(saved.get("all_excludes"), list) else []}


def site_excludes(site):
	"""What a site's histories leave out besides Harbor's own list (its uploads, say): folders and patterns in each of its
	folders, as the administrator wrote them"""
	return settings()["excludes"].get(site, [])


def clean_excludes(lines):
	"""Folders and patterns as kept: one each, no leading slash, none that leads out or says what not to leave out. A
	ValueError for one that cannot be"""
	kept = []
	# One a line, or several on one by commas
	for line in (part for item in lines for part in str(item).split(",")):
		line = line.strip().lstrip("/")
		if not line or line.startswith("#"):
			continue
		if len(line) > 200 or line.startswith("!") or ".." in line.split("/") or any(ch in line for ch in "\r\n\0\\"):
			raise ValueError(f"Not a folder or pattern to leave out: {line[:60]}")
		if line not in kept:
			kept.append(line)
	if len(kept) > 100:
		raise ValueError("At most 100 folders or patterns.")
	return kept


def set_all_excludes(lines):
	"""What every site's history here leaves out besides Harbor's own (Settings, Changes history): followed by each at
	its next look, as a site's own list is. The list kept"""
	kept = clean_excludes(lines)
	save_settings(all_excludes=kept)
	return kept


def set_site_excludes(site, lines):
	"""A site's own list saved (an empty one removed); its folders follow at their next look (ensure). The list kept"""
	kept = clean_excludes(lines)
	excludes = dict(settings()["excludes"])
	if kept:
		excludes[site] = kept
	else:
		excludes.pop(site, None)
	save_settings(excludes=excludes)
	return kept


def tracked(site, env=None):
	"""Whether a site's history is kept, or one environment's of it (Settings, Changes: an administrator turns it off for
	a whole site, "site", or one environment, "site|env"). Off, no snapshot is taken of its folder; what its history holds
	is kept, and goes on from there when it is turned on again"""
	off = set(settings()["off_sites"])
	return site not in off and not (env and f"{site}|{env}" in off)


def track(site, on, env=None):
	"""A site's history turned on or off, or one environment's (env: its key, "main" for the main site)"""
	off = set(settings()["off_sites"])
	key = f"{site}|{env}" if env else site
	# The whole site: each of its environments with it, so turned on again none stays off by itself
	if not env:
		off = {item for item in off if not item.startswith(site + "|")}
	if on:
		off.discard(key)
	else:
		off.add(key)
	return save_settings(off_sites=sorted(off))


def save_settings(**changes):
	saved = {**settings(), **changes}
	if saved["keep_months"] not in KEEP_CHOICES:
		raise ValueError("Keep the history 1, 3, 6, 9 or 12 months, or all of it.")
	os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
	tmp = SETTINGS + ".tmp"
	with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
		json.dump(saved, out)
	os.replace(tmp, SETTINGS)
	return saved


def prune(folder, months, now=None):
	"""Snapshots older than months gone: the newest one before the limit (the folder as it was then) becomes the first,
	its older ones cut off (git's shallow boundary) and their files packed away. Nothing after it changes: no snapshot is
	rewritten. How many went"""
	if not months or not started(folder):
		return 0
	cutoff = (now or time.time()) - months * MONTH
	found = git(folder, "log", "--format=%H %ct", check=False).stdout.split("\n")
	listed = [line.split() for line in found if len(line.split()) == 2]
	older = [index for index, (_, at) in enumerate(listed) if int(at) < cutoff]
	# The newest before the limit stays (what the folder was at the limit); only those before it go
	if not older or older[0] == len(listed) - 1:
		return 0
	keep = listed[older[0]][0]
	gone = len(listed) - 1 - older[0]
	gitdir = git_dir(folder)
	with open(os.path.join(gitdir, "shallow"), "w", encoding="utf-8") as out:
		out.write(keep + "\n")
	for ref in ("refs/harbor/kept",):
		git(folder, "update-ref", "-d", ref, check=False)
	git(folder, "reflog", "expire", "--expire=now", "--all", check=False)
	git(folder, "gc", "--prune=now", "--quiet", check=False, timeout=1800)
	return gone


def kept_files(folder, out=False):
	"""The files a history holds more than one version of, changed on the site: in a snapshot after its first, or now. Each
	with how many snapshots changed it, by path. Those Changes never lists are left out, as there: packages' files, the
	site's program, and what only a publish changed (a build's appsettings-schema.json); Clear history of all clears them.
	out: with those left out now (Exclude…) that were changed before they were: they have versions to go back to"""
	if not started(folder):
		return []
	found = git(folder, "-c", "log.showRoot=false", "log", "--format=%x01%H%x09%s", "--raw", "--no-abbrev", "-z", "--no-renames", "HEAD", check=False)
	times, newer, published = {}, {}, put_by_publish(folder)
	for _, reason, before, after, path in raw_changes(found.stdout):
		if reason == "exclude":
			# Left out is not a version, nor is being taken in again as it was
			if newer.get(path) == before:
				times[path] -= 1
		elif reason not in PUBLISHED or not published(path):
			times[path] = times.get(path, 0) + 1
			newer[path] = after
			continue
		newer.pop(path, None)
	times = {path: count for path, count in times.items() if count}
	for item in changes(folder):
		times.setdefault(item["path"], 0)
	gone = set() if out else left_out(folder, list(times))
	listed = [{"path": path, "versions": times[path]} for path in times
	          if path not in gone and not PACKAGES_OWN.search(path) and not is_program(os.path.join(folder, path))]
	return sorted(listed, key=lambda item: item["path"].lower())


def clear_files(folder, paths):
	"""Files' history cleared, the rest kept: every snapshot rewritten to hold them as they are now (one not there now: in
	none), so they have no versions and are not listed as changed, and a snapshot that changed nothing else goes. Their
	old contents are packed away, as Clear history does with all. How many snapshots went"""
	paths = sorted(set(paths))
	if not paths or not started(folder) or any(not inside(folder, path) for path in paths):
		raise ValueError("Unknown file")
	with SNAPSHOT_LOCK:
		gitdir = git_dir(folder)
		old_head = head(folder)
		kept_start = start(folder)
		held = accepted(folder)
		# As each is now: its content written into the history, and its mode as git takes it (a link, or one run)
		now = {}
		for path in paths:
			full = inside(folder, path)
			if os.path.islink(full):
				blob = git(folder, "hash-object", "-w", "--", path, check=False).stdout.strip()
				now[path] = ("120000", blob) if blob else None
			elif os.path.isfile(full) and git(folder, "check-ignore", "-q", "--", path, check=False).returncode != 0:
				blob = git(folder, "hash-object", "-w", "--", path, check=False).stdout.strip()
				now[path] = ("100755" if os.access(full, os.X_OK) else "100644", blob) if blob else None
			else:
				now[path] = None
		commits = git(folder, "rev-list", "--reverse", "--topo-order", "HEAD", check=False).stdout.split()
		index = os.path.join(gitdir, "harbor-clear-index")
		env = {**os.environ, "GIT_INDEX_FILE": index}
		entries = "".join(f"{entry[0]} {entry[1]}\t{path}\0" if entry else f"0 {'0' * 40}\t{path}\0" for path, entry in now.items()).encode()
		made, parent, parent_tree, gone = {}, "", "", 0
		try:
			for commit in commits:
				subprocess.run(["git", f"--git-dir={gitdir}", "read-tree", commit], env=env, check=True, capture_output=True, timeout=300)
				subprocess.run(["git", f"--git-dir={gitdir}", "update-index", "-z", "--index-info"], env=env, check=True, capture_output=True, timeout=300, input=entries)
				tree = subprocess.run(["git", f"--git-dir={gitdir}", "write-tree"], env=env, check=True, capture_output=True, text=True, timeout=300).stdout.strip()
				info = git(folder, "log", "-1", "--format=%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd%x00%B", "--date=raw", commit).stdout
				name, email, date, cname, cemail, cdate, message = info.split("\0", 6)
				# One that changed nothing but these: gone, as it is nothing in the history now. A start or Accept stays (what
				# Changes lists from)
				if parent and tree == parent_tree and message.strip() not in STARTS:
					made[commit] = parent
					gone += 1
					continue
				signed = {**os.environ, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date,
				          "GIT_COMMITTER_NAME": cname, "GIT_COMMITTER_EMAIL": cemail, "GIT_COMMITTER_DATE": cdate}
				parent = subprocess.run(["git", f"--git-dir={gitdir}", "commit-tree", tree, *(["-p", parent] if parent else [])],
				                        input=message.rstrip("\n") + "\n", env=signed, check=True, capture_output=True, text=True, timeout=300).stdout.strip()
				parent_tree = tree
				made[commit] = parent
		finally:
			try:
				os.remove(index)
			except OSError:
				pass
		# Only over the history it was read from: a snapshot taken meanwhile (another process) is not lost
		git(folder, "update-ref", "HEAD", parent, old_head)
		# Its first snapshot has no parent now: what an older cleanup cut off is no longer pointed to
		try:
			os.remove(os.path.join(gitdir, "shallow"))
		except OSError:
			pass
		# The files accepted one by one stay accepted, under the start as it is now; those cleared need it no more
		files = {path: blob for path, blob in held.items() if path not in now}
		saved = accepted_file(folder)
		if files or os.path.exists(saved):
			with open(saved + ".tmp", "w") as handle:
				json.dump({"start": made.get(kept_start, start(folder)), "files": files}, handle)
			os.replace(saved + ".tmp", saved)
		git(folder, "reset", "-q", check=False)
		git(folder, "reflog", "expire", "--expire=now", "--all", check=False)
		git(folder, "gc", "--prune=now", "--quiet", check=False, timeout=1800)
		return gone


NOT_EXCLUDE = ("--grep=^exclude$", "--invert-grep")


def count(folder):
	"""How many snapshots a folder's history holds (0 when it has none): one is its start alone, nothing kept since. What
	the site leaves out (Exclude…) is none of them"""
	if not started(folder):
		return 0
	found = git(folder, "rev-list", "--count", *NOT_EXCLUDE, "HEAD", check=False)
	return int(found.stdout.strip() or 0) if found.returncode == 0 else 0


def folder_size(folder):
	"""What one folder's history takes on the disk, in bytes (0 when it has none)"""
	total = 0
	for current, _, files in os.walk(git_dir(folder)):
		for file in files:
			try:
				total += os.lstat(os.path.join(current, file)).st_size
			except OSError:
				pass
	return total


def size():
	"""What the histories take on the disk, in bytes, and how many there are: those with more than their start (one with
	its start alone is no history yet, as Settings, Changes says of it)"""
	total, count = 0, 0
	try:
		names = os.listdir(HISTORY)
	except OSError:
		return 0, 0
	for name in names:
		if not name.endswith(".git"):
			continue
		found = subprocess.run(["git", "--git-dir", os.path.join(HISTORY, name), "rev-list", "--count", *NOT_EXCLUDE, "HEAD"], capture_output=True, text=True, check=False)
		if found.returncode != 0 or int(found.stdout.strip() or 0) <= 1:
			continue
		count += 1
		for current, _, files in os.walk(os.path.join(HISTORY, name)):
			for file in files:
				try:
					total += os.lstat(os.path.join(current, file)).st_size
				except OSError:
					pass
	return total, count


def cleanup(months=None):
	"""Each history's snapshots older than the months kept (Settings) gone; how it went is kept for Settings to show"""
	months = settings()["keep_months"] if months is None else months
	before, _ = size()
	gone = 0
	for folder in known_folders():
		try:
			gone += prune(folder, months)
		except (OSError, subprocess.SubprocessError):
			continue
	after, count = size()
	done = {"at": int(time.time()), "snapshots": gone, "freed": max(0, before - after), "histories": count}
	save_settings(last_cleanup=done)
	return done


def known_folders():
	"""The folders with a history here, as each history names its own"""
	found = []
	try:
		names = os.listdir(HISTORY)
	except OSError:
		return found
	for name in names:
		try:
			with open(os.path.join(HISTORY, name, "harbor-folder"), encoding="utf-8") as kept:
				folder = kept.read().strip()
		except OSError:
			continue
		if folder and os.path.isdir(folder):
			found.append(folder)
	return found


def remove(folder):
	"""A folder's history gone (its site deleted)"""
	shutil.rmtree(git_dir(folder), ignore_errors=True)


def forget_missing():
	"""The histories of folders that are gone (a site deleted or renamed): removed, so they take no room, and a new
	site in the same place starts its own"""
	gone = []
	try:
		names = os.listdir(HISTORY)
	except OSError:
		return gone
	for name in names:
		gitdir = os.path.join(HISTORY, name)
		try:
			with open(os.path.join(gitdir, "harbor-folder"), encoding="utf-8") as kept:
				folder = kept.read().strip()
		except OSError:
			continue
		if folder and not os.path.isdir(folder):
			shutil.rmtree(gitdir, ignore_errors=True)
			gone.append(folder)
	return gone


def history_of(root):
	"""The folder whose history holds a site's files at root: root, or the project folder of its build (_publish), or "" """
	real = os.path.realpath(root)
	for folder in (real, os.path.dirname(real)) if os.path.basename(real) == "_publish" else (real,):
		if started(folder):
			return folder
	return ""


def accept_synced(root, paths):
	"""The files a sync sent (the folders and files of paths, at root) accepted where they were sent from and to: what
	was changed in them was chosen to be synced, so it is no longer listed. Kept first as a snapshot of its own. Those
	accepted"""
	folder = history_of(root)
	if not folder:
		return []
	at = os.path.relpath(os.path.realpath(root), folder)
	wanted = [os.path.normpath(os.path.join(at, path)).strip("/") for path in paths if path and ".." not in path.split("/")]
	if not wanted:
		return []
	sent = [item["path"] for item in changes(folder)
			if any(item["path"] == path or item["path"].startswith(path + "/") for path in wanted)]
	if not sent:
		return []
	snapshot(folder, "sync")
	for path in sent:
		mark_accepted(folder, path)
	return sent


if __name__ == "__main__":
	import sys
	# accept-synced <root> <path>...: run here by a sync, on its source's and destinations' servers
	if len(sys.argv) >= 3 and sys.argv[1] == "accept-synced":
		print(len(accept_synced(sys.argv[2], sys.argv[3:])))
	else:
		sys.exit("Usage: site_history.py accept-synced <root> <path>...")
