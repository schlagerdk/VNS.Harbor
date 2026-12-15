"""Sync settings from the main site, or from one environment, to one or all of the site's other environments; or
data (content and media) from one site to another. From sync_env.sh.

Only settings are synced: in each uSync version folder (v9, v17, v18, Root ...) the folders in SETTINGS_FOLDERS and
usync.config, plus Views, wwwroot/css and wwwroot/scripts. Each is mirrored on its own. Content, Media, Dictionary,
Domains and any folder not listed are never touched, so data on a destination is kept. A source folder that does not
exist is skipped: it never empties the destination.

With data it syncs data instead: in each uSync version folder Content and Dictionary for content, Media and
wwwroot/media for media. Data is merged: files are added and updated, never deleted. data_sync checks first that the
two sites may sync data, and it is what the admin runs.

Every path given to rsync and rclone is the server's own (system.path), so the tests can run them on a fake server.
"""
from pathlib import Path
import re
import shlex
import shutil
import tempfile

from harbor.core.names import display_dns_name
from harbor.core.system import CommandFailed, Stop
from harbor.environments import settings
from harbor.environments.windows import Share
from harbor.sites.actions import site_named
from harbor.core.paths import LIB

SETTINGS_FOLDERS = ("ContentTypes", "DataTypes", "Languages", "MediaTypes", "MemberTypes", "RelationTypes", "Templates")
CODE_FOLDERS = ("Views", "wwwroot/css", "wwwroot/scripts")
USAGE = "Usage: sync_env.sh <site> <main|environment> <environment|all> [--data <content,media>] [--dry-run]"


class Failed(Exception):
    """A step that failed in one environment: the sync goes on with the next"""


class Sync:
    def __init__(self, system, site, data, dry_run):
        self.system = system
        self.site = site
        self.data = data
        self.dry_run = ["--dry-run"] if dry_run else []
        self.what = f"data ({data.replace(',', ' and ')})" if data else "settings"
        # What is copied from an environment: uSync, plus the code folders for settings or the media files for data
        self.pull_folders = ["uSync", *CODE_FOLDERS]
        if data:
            self.pull_folders = ["uSync"] + (["wwwroot/media"] if "media" in data else [])

    def main_folder(self):
        """The main site's files are in the folder its service runs from"""
        service = self.system.path(self.site.service_path)
        text = service.read_text() if service.is_file() else ""
        working = next((line[len("WorkingDirectory="):] for line in text.splitlines() if line.startswith("WorkingDirectory=")), "")
        working = working[:-1] if working.endswith("/") else working
        if working:
            return working
        if self.system.path(f"{self.site.site_root}/_publish").is_dir():
            return f"{self.site.site_root}/_publish"
        return self.site.site_root

    def local(self, path):
        return str(self.system.path(path))

    @staticmethod
    def ssh(environment):
        """ssh as the script's sync used it: its own options, the password in SSHPASS"""
        argv = ["ssh", "-p", environment.SSH_PORT, "-o", "StrictHostKeyChecking=accept-new"]
        env = {}
        if environment.PASSWORD:
            env["SSHPASS"] = environment.PASSWORD
            argv = ["sshpass", "-e", *argv]
        else:
            argv += settings.harbor_key()
        sudo = "" if environment.USER == "root" else "sudo -n"
        return argv, env, sudo

    def share(self, environment):
        try:
            return Share(self.system, environment).connect()
        except RuntimeError as error:
            self.system.warn(str(error))
            raise Failed() from None

    # ---- copy an environment's folders here. Any error stops the sync: a partial copy must not be mirrored.
    def pull(self, target, source):
        system = self.system
        environment = settings.load(system, self.site.site_root, target)
        if environment.windows:
            share = self.share(environment)
            for folder in self.pull_folders:
                if not share.rclone("lsf", f"{share.target}/{folder}", "--max-depth", "1", check=False, capture=True).ok:
                    continue
                share.rclone("copy", f"{share.target}/{folder}", f"{source}/{folder}", "--create-empty-src-dirs", "--modify-window", "2s", "--stats", "0")
        elif environment.LOCAL_PATH:
            for folder in self.pull_folders:
                if not self.system.path(f"{environment.root}/{folder}").is_dir():
                    continue
                Path(source, folder).mkdir(parents=True, exist_ok=True)
                system.run("rsync", "-a", f"{self.local(environment.root)}/{folder}/", f"{source}/{folder}/")
        else:
            ssh, env, sudo = self.ssh(environment)
            host = f"{environment.USER}@{environment.IP}"
            for folder in self.pull_folders:
                if not system.run(*ssh, host, f"{sudo} test -d '{environment.root}/{folder}'", env=env, check=False).ok:
                    continue
                Path(source, folder).mkdir(parents=True, exist_ok=True)
                system.run("rsync", "-az", "-e", " ".join(ssh), f"--rsync-path={sudo + ' ' if sudo else ''}rsync",
                           f"{host}:{environment.root}/{folder}/", f"{source}/{folder}/", env=env)

    # ---- mirror each listed folder on its own, so nothing outside them is deleted
    def push(self, target, source, mirror, files):
        system = self.system
        if target == "main":
            # The main site is on this server, in the folder its service runs from
            environment = settings.Environment(LOCAL_PATH=self.main_folder())
        else:
            environment = settings.load(system, self.site.site_root, target)
        root = environment.root
        mode, delete = ("copy", []) if self.data else ("sync", ["--delete"])

        def run(*argv, env=None):
            if not system.run(*argv, env=env, check=False).ok:
                raise Failed()
        if environment.windows:
            share = self.share(environment)
            for path in mirror:
                system.say(path)
                if not share.rclone(mode, f"{source}/{path}", f"{share.target}/{path}", "--create-empty-src-dirs", "--modify-window", "2s",
                                    "--stats", "0", *self.dry_run, check=False).ok:
                    raise Failed()
            for path in files:
                if not share.rclone("copyto", f"{source}/{path}", f"{share.target}/{path}", "--modify-window", "2s", "--stats", "0",
                                    *self.dry_run, check=False).ok:
                    raise Failed()
        elif environment.LOCAL_PATH:
            for path in mirror:
                system.say(path)
                if not self.dry_run:
                    system.path(f"{root}/{path}").mkdir(parents=True, exist_ok=True)
                run("rsync", "-a", *delete, *self.dry_run, f"{source}/{path}/", f"{self.local(root)}/{path}/")
            for path in files:
                run("rsync", "-a", *self.dry_run, f"{source}/{path}", f"{self.local(root)}/{path}")
            system.run("chown", "-R", "www-data:www-data", *(f"{self.local(root)}/{folder}" for folder in ("uSync", "Views", "wwwroot")),
                       check=False, capture=True)
        else:
            ssh, env, sudo = self.ssh(environment)
            host = f"{environment.USER}@{environment.IP}"
            rsync = ["rsync", "-az", "-e", " ".join(ssh), f"--rsync-path={sudo + ' ' if sudo else ''}rsync", *self.dry_run]
            for path in mirror:
                system.say(path)
                run(*ssh, host, f"{sudo} mkdir -p {shlex.quote(f'{root}/{path}')}", env=env)
                run(*rsync, *delete, f"{source}/{path}/", f"{host}:{root}/{path}/", env=env)
            for path in files:
                run(*rsync, f"{source}/{path}", f"{host}:{root}/{path}", env=env)
            folders = " ".join(shlex.quote(f"{root}/{folder}") for folder in ("uSync", "Views", "wwwroot"))
            run(*ssh, host, f"{sudo} chown -R www-data:www-data {folders} 2>/dev/null || true", env=env)

    def accept_synced(self, target, paths):
        """The files sent accepted in the history of target's folder (Changes no longer lists them), on its server: a
        sync is a choice of what the sites hold. Never in the way of the sync: a history that cannot be reached, or a
        Harbor there from before this, is left as it is"""
        script = "/opt/harbor/current/lib/site_history.py"
        command = lambda root: f"test -f {script} && python3 {script} accept-synced {shlex.join([root, *paths])}"  # noqa: E731
        try:
            if target == "main":
                return self.system.run("bash", "-c", command(self.local(self.main_folder())), check=False, capture=True).ok
            environment = settings.load(self.system, self.site.site_root, target)
            if environment.windows:
                return False
            return settings.remote_exec(self.system, environment, command(environment.root), check=False, capture=True).ok
        except Exception:  # noqa: BLE001 - its Changes keeps listing them, as before
            return False

    def missing(self, target):
        """True only when the server answers that the folder is gone. An unreachable server fails in the sync instead."""
        if target == "main":
            return False
        environment = settings.load(self.system, self.site.site_root, target)
        if environment.LOCAL_PATH or environment.windows:
            return False
        return settings.remote_exec(self.system, environment, f"test -d {shlex.quote(environment.root)}", check=False).returncode == 1


def synced_paths(source, data=""):
    """What a sync takes from source, only what exists there: the folders mirrored (each on its own, so nothing outside
    them is deleted) and the files copied, by their paths in it"""
    version_folders = list(SETTINGS_FOLDERS)
    code_folders = list(CODE_FOLDERS)
    if data:
        version_folders = (["Content", "Dictionary"] if "content" in data else []) + (["Media"] if "media" in data else [])
        code_folders = ["wwwroot/media"] if "media" in data else []
    mirror, files = [], []
    usync = Path(source, "uSync")
    for version in sorted(path.name for path in usync.iterdir() if path.is_dir()) if usync.is_dir() else []:
        if not re.fullmatch(r"v[0-9]+|Root", version):
            continue
        mirror += [f"uSync/{version}/{folder}" for folder in version_folders if Path(source, "uSync", version, folder).is_dir()]
        if not data and Path(source, "uSync", version, "usync.config").is_file():
            files.append(f"uSync/{version}/usync.config")
    mirror += [folder for folder in code_folders if Path(source, folder).is_dir()]
    return mirror, files


ORDER = ("main", "development", "test", "staging", "production")


def shown_name(value):
    """A binding as people read it: tømrerentreprisen.dk, not its xn-- form"""
    try:
        return display_dns_name(value)
    except UnicodeError:
        return value


def danish(text):
    """A name sorted as the admin sorts it (Danish): æ, ø and å after z, aa as å"""
    return text.lower().replace("aa", "å").translate(str.maketrans({"æ": "{", "ø": "|", "å": "}"}))


def in_environment_order(system, site, ids):
    """Environments in the order the site's page lists them: the main site, Development, Test, Staging, Production,
    then the rest; within each by the binding, alphabetically"""
    def rank(target_id):
        if target_id == "main":
            return 0, "", target_id
        try:
            found = settings.load(system, site.site_root, target_id)
        except settings.SettingsError:
            return len(ORDER), "", target_id
        environment = (found.other.get("ENVIRONMENT") or "").lower()
        return (ORDER.index(environment) if environment in ORDER else len(ORDER)), danish(shown_name(found.BINDING or found.FOLDER)), target_id
    return sorted(ids, key=rank)


def display_name(system, site, site_id):
    """A site by its address and the environment it is, as the admin's cards name it: help.kikayo.dk (Production), so
    several Production sites tell apart. The main site by its name and the environment its service runs as."""
    if site_id == "main":
        from harbor.sites.tools import service_environment
        environment = service_environment(system, site)
        return f"{site.name} ({environment})" if environment else site.name
    try:
        found = settings.load(system, site.site_root, site_id)
    except settings.SettingsError:
        return site_id
    environment = found.other.get("ENVIRONMENT") or site_id
    return f"{shown_name(found.BINDING)} ({environment})" if found.BINDING else environment


def sync_environments(system, name, source_id, to, data="", dry_run=False, restart=True, lanes=True):
    """lanes: the destinations at once, each in a lane of its own. A data sync, which sends the settings within its own
    steps, has them in its steps instead (lanes=False)."""
    if dry_run:
        system.say("DRY RUN: nothing is changed on the destinations.")
    if data and not re.fullmatch(r"(content|media)(,(content|media))?", data):
        raise Stop("--data takes content, media or content,media")
    site = site_named(system, name)
    if not source_id or not to:
        raise Stop("Usage: sync_env.sh <site> <main|environment> <environment|all>")
    if source_id == to:
        raise Stop("The source and destination are the same.")
    targets = settings.target_ids(system, site.site_root)
    known = ["main", *targets]
    if source_id not in known:
        raise Stop(f"Unknown source: {source_id}")
    if data:
        # Data goes to one site at a time, and may also go to the main site
        if to == "all":
            raise Stop("Data is synced to one site at a time.")
        if to not in known:
            raise Stop(f"Unknown destination: {to}")
        destinations = [to]
    else:
        named = [item for item in to.split(",") if item]
        destinations = [target for target in targets if target != source_id and (to == "all" or target in named)]
        if to != "all":
            for item in named:
                if item == "main" or item not in known:
                    raise Stop(f"Unknown destination: {item}")
    if not destinations:
        raise Stop("No environment to sync to.")
    destinations = in_environment_order(system, site, destinations)

    # Who may send and receive settings is set in Sync setup. With all, a site that may not is skipped. A site named on
    # its own that may not stops the sync before anything changes.
    if not data:
        allowed = []
        for target in destinations:
            check = system.run("python3", str(LIB / "data_sync.py"), "settings", str(system.path(site.site_root)), source_id, target,
                               check=False, capture=True)
            reason = (check.stdout + check.stderr).rstrip("\n")
            if check.ok:
                allowed.append(target)
            elif to == "all":
                system.say(f"{display_name(system, site, target)}: skipped, {reason}")
            else:
                raise Stop(f"{reason}. Change it in Sync setup.")
        if not allowed:
            raise Stop(f"No environment may receive settings from {source_id}. Change it in Sync setup.")
        destinations = allowed

    sync = Sync(system, site, data, dry_run)
    work = None
    copy = f"Copy {sync.what} from {display_name(system, site, source_id)}"
    # Each destination is a lane of its own: several are synced at once, each with its steps under it
    names = {target: display_name(system, site, target) for target in destinations}
    steps = {names[target]: [f"Sync {sync.what} to {names[target]}"] for target in destinations}
    if lanes:
        system.plan_lanes({**({"": [copy]} if source_id != "main" else {}), **steps})
    else:
        system.plan([*([] if source_id == "main" else [copy]), *(step for found in steps.values() for step in found)])
    try:
        if source_id == "main":
            source = sync.local(sync.main_folder())
        else:
            work = tempfile.mkdtemp()
            source = work
            system.step(copy)
            try:
                sync.pull(source_id, source)
            except CommandFailed as error:
                raise Stop("", error.result.returncode or 1) from None
            except Failed:
                raise Stop("", 1) from None

        mirror, files = synced_paths(source, data)
        if not mirror:
            raise Stop(f"Nothing to sync in {source}.")

        # What is sent, kept with each sync, so the dashboard can tell whether the source has changed since
        from harbor.environments import dependencies, history, saved
        kinds = history.kinds_of(data)
        prints = history.fingerprints(source, kinds) if not dry_run else {}
        sent_files = dependencies.manifest(source, kinds) if not dry_run else {}
        failed = 0
        # uSync on each destination imports the settings it got while it runs, asked through the VNS.Harbor package
        # (no import at startup since 1.0.92); one whose package is older is told. A site without the package (Umbraco
        # 13) is restarted when Sync setup has it import at startup, as before; any other imports them from the
        # backoffice. A data sync imports at its destination itself, after the data (restart=False).
        importer = None
        if not data and restart and not dry_run:
            from harbor.environments.data import DataSync
            importer = DataSync(system, site)
            try:
                setup = importer.rules.load(str(system.path(site.site_root)))
            except ValueError as error:
                system.warn(str(error))
                setup = {}
            imports = lambda target: importer.rules.clean(setup.get(target), target)["settings_import"] is True
        pushed = set()
        changes = {}

        def changing(target):
            """The files this sync changes there, as What differs lists them and with who made each, for the history: asked just
            before, as after it they are the same. None when it cannot be told (Windows); never in the way of the sync"""
            from harbor.environments import compare
            try:
                return saved.by(system, site, source_id, compare.differences(system, site, source_id, target, data, folder=str(source)))
            except Exception:  # noqa: BLE001
                return None

        def one(name, target):
            """One destination: its settings or data, then its restart when it imports at startup. True when all went
            well, False when not, "missing" when the site is gone; pushed has it when what was sent got there."""
            if sync.missing(target):
                system.say(f"{name}: SKIPPED (the site no longer exists on the server)")
                system.skip(f"Sync {sync.what} to {name}")
                return "missing"
            system.step(f"Sync {sync.what} to {name}")
            if not dry_run:
                changes[target] = changing(target)
            try:
                sync.push(target, source, mirror, files)
            except (Failed, Stop):
                system.warn(f"{name}: FAILED")
                return False
            pushed.add(target)
            if data or not restart or dry_run:
                return True
            # uSync there imports them now, while the site runs (the VNS.Harbor package): no restart
            from harbor.umbraco.backoffice import usync_import
            done = usync_import(system, site.name, target, ("Settings",), label=name)
            if done is not None:
                return done
            if importer.package():
                # Its package there is from before that: said plainly, as the settings are not in use until imported
                system.warn(f"{name}: the settings are there, but NOT imported yet: import them in uSync in its backoffice "
                            "(the VNS.Harbor package 18.3.3.1 or newer there imports them by itself)")
                return True
            # A site without the package (Umbraco 13): restarted when it imports at startup, as before
            if imports(target):
                from harbor.environments.data import Failed as RestartFailed
                try:
                    importer.apply_settings(target, force=True)
                except (RestartFailed, CommandFailed, Stop):
                    system.warn(f"{name}: the settings are there, but it could not be restarted to import them")
                    return False
            else:
                system.warn(f"{name}: the settings are there, but not imported: import them in uSync in its backoffice, "
                            "or turn on Import at startup for it in Sync setup")
            return True

        def plain(name, target):
            try:
                return one(name, target)
            except Exception as error:  # noqa: BLE001  (told below, as from a lane)
                return error
        outcomes = (system.lanes(one, [(names[target], target) for target in destinations]) if lanes
                    else [plain(names[target], target) for target in destinations])
        # What was sent is kept here, one after the other: the lanes are done
        for target, outcome in zip(destinations, outcomes):
            if isinstance(outcome, BaseException):
                system.warn(f"{names[target]}: FAILED: {outcome}")
                outcome = False
            if outcome == "missing":
                continue
            failed += outcome is not True
            if not dry_run:
                history.record(system, site.name, source_id, target, kinds, target in pushed, prints, files=changes.get(target))
                if target in pushed:
                    # Each file as it was sent: what changes after it is compared with this (dependencies.py)
                    dependencies.keep(system, site.name, source_id, target, kinds, sent_files)
                    # Who made what was sent goes along, for What differs from there on
                    try:
                        saved.synced(system, site.name, source_id, target, kinds, source)
                    except OSError as error:
                        system.say(f"Who changed what was not kept for {names[target]}: {error}")
        # What was sent is accepted in Changes, there and here: syncing it was the choice of what the sites hold
        if pushed and not dry_run:
            sent = [*mirror, *files]
            for target in [source_id, *(target for target in destinations if target in pushed)]:
                sync.accept_synced(target, sent)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    if failed:
        raise Stop(f"Sync finished with errors in {failed} environment(s).")
    if not data:
        system.say("Sync completed.")
