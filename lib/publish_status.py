"""Track .NET project configuration for publishes and package update checks."""
from contextlib import contextmanager
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request


def _build_as():
    """lib/build_as.py, also when this file is loaded by the admin from another folder"""
    spec = importlib.util.spec_from_file_location("vns_build_as", Path(__file__).with_name("build_as.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _csproj_packages():
    """lib/csproj_packages.py, as _build_as"""
    spec = importlib.util.spec_from_file_location("vns_csproj_packages", Path(__file__).with_name("csproj_packages.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fingerprint(root):
    root = Path(root).resolve()
    projects = sorted(root.glob("*.csproj"))
    if not projects:
        raise ValueError("Publish tracking requires a C# project")
    files = list(projects)
    for folder in (root, *root.parents):
        for name in ("Directory.Packages.props", "Directory.Build.props", "Directory.Build.targets"):
            path = folder / name
            if path.is_file():
                files.append(path)
    digest = hashlib.sha256()
    for path in files:
        digest.update(str(path.relative_to(root) if path.is_relative_to(root) else path).encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


HARBOR_STATE = Path("/var/lib/harbor/sites")


def migrated(site_root):
    """A site migrated (harbor migrate, phase 6): Harbor's copy is its truth, its folder has no scripts or .vns-publish"""
    return (HARBOR_STATE / Path(site_root).name / "migrated.json").is_file()


def mirror(site_root, relative, data, strict=False):
    """The same in Harbor's copy (harbor/state), where there is one. Not there or not writable: the next
    harbor state sync makes it equal, so nothing stops for it. Strict (a migrated site, where the copy is the truth):
    an error stops it."""
    if not HARBOR_STATE.is_dir() and not strict:
        return
    target = HARBOR_STATE / Path(site_root).name / relative
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=".mirror-", suffix=".json")
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, sort_keys=True, ensure_ascii=False)
            stream.write("\n")
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    except OSError:
        if strict:
            raise


def status_path(root, name):
    """Where a status is read: the site folder while it is there, else Harbor's copy (harbor/state)"""
    path = Path(root) / ".vns-publish" / name
    copy = HARBOR_STATE / Path(root).name / "publish" / name
    return copy if migrated(root) or (not path.exists() and copy.is_file()) else path


def status(root, scope, current):
    path = status_path(root, scope + ".json")
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return "unknown"
    if not isinstance(data, dict) or not isinstance(data.get("fingerprint"), str):
        raise ValueError("Invalid publish status: " + str(path))
    return "current" if data["fingerprint"] == current else "pending"


def record(root, scope, value, **metadata):
    if migrated(root):
        mirror(root, f"publish/{scope}.json", {"fingerprint": value, **metadata}, strict=True)
        return
    folder = Path(root) / ".vns-publish"
    folder.mkdir(mode=0o700, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=scope + "-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump({"fingerprint": value, **metadata}, stream)
            stream.write("\n")
        os.replace(temporary, folder / (scope + ".json"))
        mirror(root, f"publish/{scope}.json", {"fingerprint": value, **metadata})
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def updates_details(root, current):
    try:
        data = json.loads(status_path(root, "updates.json").read_text())
    except FileNotFoundError:
        return {"status": "", "packages": []}
    if not isinstance(data, dict) or not isinstance(data.get("fingerprint"), str) or data.get("status") not in ("current", "available", "error"):
        raise ValueError("Invalid package update status")
    packages = data.get("packages", [])
    if not isinstance(packages, list) or any(
        not isinstance(item, dict) or any(not isinstance(item.get(key), str) or not item[key]
                                         for key in ("name", "current", "latest"))
        for item in packages
    ):
        raise ValueError("Invalid package update details")
    return {"status": data["status"], "packages": packages} if data["fingerprint"] == current else {"status": "", "packages": []}


def updates_status(root, current):
    return updates_details(root, current)["status"]


def parse_updates(output):
    data = json.loads(output)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("projects"), list) or not data["projects"]:
        raise ValueError("Invalid package update response")
    packages = {}
    for project in data["projects"]:
        if not isinstance(project, dict) or not isinstance(project.get("frameworks", []), list):
            raise ValueError("Invalid package update project")
        for framework in project.get("frameworks", []):
            if not isinstance(framework, dict) or not isinstance(framework.get("topLevelPackages", []), list):
                raise ValueError("Invalid package update framework")
            for item in framework.get("topLevelPackages", []):
                if not isinstance(item, dict) or any(
                    not isinstance(item.get(key), str) or not item[key]
                    for key in ("id", "resolvedVersion", "latestVersion")
                ):
                    raise ValueError("Invalid package update entry")
                name = item["id"]
                entry = {"name": name, "current": item["resolvedVersion"], "latest": item["latestVersion"]}
                if name.lower() in packages and packages[name.lower()] != entry:
                    raise ValueError("Conflicting package versions across target frameworks: " + name)
                packages[name.lower()] = entry
    return sorted(packages.values(), key=lambda item: item["name"].lower())


# dotnet list package --outdated names the newest version of a package, also when it is built for a newer .NET than
# the project's, like Microsoft.AspNetCore.* 11.0.0 for a net10.0 project: adding that fails with NU1202.
# The check asks NuGet which frameworks each version supports and offers the newest one the project can use.
NUGET_REGISTRATION = "https://api.nuget.org/v3/registration5-gz-semver2/{}/index.json"


def _local_packages():
    """lib/local_packages.py, as _build_as: the packages kept on this server itself"""
    spec = importlib.util.spec_from_file_location("vns_local_packages", Path(__file__).with_name("local_packages.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def version_key(version):
    """Sort key for a NuGet version: numbers first, and a release after its pre-releases"""
    base, _, pre = version.split("+")[0].partition("-")
    numbers = [int(part) for part in re.findall(r"\d+", base)][:4]
    return (tuple(numbers + [0] * (4 - len(numbers))), not pre, pre.lower())


def _core_framework(name):
    """(major, minor, platform) of a .NET (Core) framework name such as net10.0, .NETCoreApp3.1 or net8.0-windows"""
    match = re.fullmatch(r"(?:\.netcoreapp|netcoreapp|net)(\d+)\.(\d+)(?:-([a-z]+)[\d.]*)?", (name or "").strip().lower())
    return (int(match.group(1)), int(match.group(2)), match.group(3) or "") if match else None


def framework_supports(group, project):
    """Whether a package built for the framework group can be used by a project for the framework project"""
    name = (group or "").strip().lower()
    if not name or name in ("any", "agnostic") or name.startswith((".netstandard", "netstandard")):
        return True
    built, used = _core_framework(name), _core_framework(project)
    if not built or not used:
        return False
    return built[:2] <= used[:2] and (not built[2] or built[2] == used[2])


def _nuget_json(url):
    request = urllib.request.Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": "vns-package-check"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read()
    return json.loads(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)


def compatible_latest(name, current, frameworks):
    """The newest listed version of a package above current that every one of the project's frameworks can use,
    or None. Pre-releases only when the current version is one."""
    index = _nuget_json(NUGET_REGISTRATION.format(urllib.parse.quote(name.lower())))
    best = None
    for page in index.get("items", []):
        items = page.get("items")
        if items is None:
            items = _nuget_json(page["@id"]).get("items", [])
        for item in items:
            entry = item.get("catalogEntry", {})
            version = entry.get("version", "")
            if not version or entry.get("listed") is False or version_key(version) <= version_key(current):
                continue
            if "-" in version.split("+")[0] and "-" not in current:
                continue
            groups = [group.get("targetFramework", "") for group in entry.get("dependencyGroups") or []]
            if groups and not all(any(framework_supports(group, framework) for group in groups) for framework in frameworks):
                continue
            if best is None or version_key(version) > version_key(best):
                best = version
    return best


def project_frameworks(output):
    """The frameworks the project targets, as dotnet list package names them"""
    data = json.loads(output)
    return sorted({framework["framework"] for project in data.get("projects", []) for framework in project.get("frameworks", [])
                   if isinstance(framework, dict) and isinstance(framework.get("framework"), str)})


def fit_to_frameworks(found, frameworks, show_output=False, project=None):
    """The updates the project can use: each package's newest version for the project's frameworks. VNS.Harbor, which
    comes with Harbor, is never asked of nuget.org: it has none of the newer ones, or one for a newer Harbor. One
    uploaded to this server is offered at the newest of the two"""
    local = _local_packages() if project else None
    fitted = []
    for item in found:
        if local and local.has(item["name"]):
            umbraco, framework = local.project_needs(project)
            latest = local.newest(item["name"], umbraco, framework)
            if not local.belongs(item["name"]):
                try:
                    latest = max(latest, compatible_latest(item["name"], item["current"], frameworks) or "", key=version_key)
                except (OSError, ValueError, KeyError):
                    # Not on nuget.org, or it could not be asked: the one here
                    pass
            if latest and version_key(latest) > version_key(item["current"]):
                fitted.append({**item, "latest": latest})
            elif show_output:
                print(f'{item["name"]} {item["latest"]} is not for this {"Harbor or this Umbraco" if local.belongs(item["name"]) else "project"}: {item["current"]} is kept', flush=True)
            continue
        if not frameworks:
            fitted.append(item)
            continue
        try:
            latest = compatible_latest(item["name"], item["current"], frameworks)
        except (OSError, ValueError, KeyError) as exc:
            # NuGet could not be asked: the version dotnet named is kept
            if show_output:
                print(f'{item["name"]}: could not check which versions support {", ".join(frameworks)} ({exc})', file=sys.stderr, flush=True)
            fitted.append(item)
            continue
        if latest is None:
            if show_output:
                print(f'{item["name"]} {item["latest"]} needs a newer .NET than {", ".join(frameworks)}: no update for this project', flush=True)
            continue
        if latest != item["latest"] and show_output:
            print(f'{item["name"]} {item["latest"]} needs a newer .NET than {", ".join(frameworks)}: {latest} is offered instead', flush=True)
        fitted.append({**item, "latest": latest})
    return fitted


def progress(data):
    """A step for the admin's window, as harbor's own commands report them (harbor/core/system.py PROGRESS)"""
    if os.environ.get("HARBOR_PROGRESS") == "1":
        sys.stdout.write("\x1b]7777;harbor;" + json.dumps(data) + "\x07")
        sys.stdout.flush()


@contextmanager
def fresh_http_cache():
    """NuGet keeps nuget.org's answers up to 30 minutes (its http cache): a version just published was not seen (VNS.Harbor
    18.3.3). A check has an empty http cache of its own (NUGET_HTTP_CACHE_PATH), so it asks nuget.org as it is now,
    removed after. The build user's shared cache was cleared at each check instead, and four checks at once (Multi
    action) cleared it under each other: "Could not find file …http-cache…dat-new" (1.0.149)"""
    if os.geteuid() == 0:
        import pwd
        account = pwd.getpwnam(_build_as().USER)
        base = _build_as().HOME / "nuget-check-caches"
        base.mkdir(exist_ok=True)
        os.chown(base, account.pw_uid, account.pw_gid)
        folder = Path(tempfile.mkdtemp(dir=base))
        os.chown(folder, account.pw_uid, account.pw_gid)
    else:
        folder = Path(tempfile.mkdtemp(prefix="nuget-http-cache-"))
    try:
        yield str(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def check_updates(root, show_output=False, planned=False):
    if show_output:
        # The window shows the check as a step at once, before the project is read, and what it found as the next.
        # planned: the step is in a plan made already (after Update packages)
        name = Path(root).name
        if not planned:
            progress({"type": "plan", "steps": [f"Check the NuGet packages of {name}"]})
        progress({"type": "step", "text": f"Check the NuGet packages of {name}"})
    value = fingerprint(root)
    available = False
    packages = {}
    try:
        with fresh_http_cache() as cache:
            for project in sorted(Path(root).glob("*.csproj")):
                # Listing restores the project, which can run its build steps: as the build user, never as root
                # A package on a development version (dev/nuget-dev.sh: 18.3.3.1-dev.…) is skipped by --outdated unless
                # prereleases are asked for: then they are, and a stable package is still only offered a stable version
                prerelease = bool(re.search(r'Version="[^"]*-[^"]*"', project.read_text(errors="replace")))
                argv, env = _build_as().command_for(
                    ["dotnet", "list", str(project), "package", "--outdated", "--format", "json", "--output-version", "1",
                     *(["--include-prerelease"] if prerelease else [])], root)
                result = subprocess.run(argv, cwd=root, env=(env or os.environ) | {"DOTNET_CLI_UI_LANGUAGE": "en-US", "VSLANG": "1033", "NUGET_HTTP_CACHE_PATH": cache},
                                        capture_output=True, text=True, timeout=180, check=True)
                found = [item for item in parse_updates(result.stdout) if "-" in item["current"] or "-" not in item["latest"]]
                found = fit_to_frameworks(found, project_frameworks(result.stdout), show_output, project)
                for item in found:
                    key = item["name"].lower()
                    if key in packages and packages[key] != item:
                        raise ValueError("Conflicting package versions across projects: " + item["name"])
                    packages[key] = item
                available |= bool(found)
                if show_output:
                    print(f"{project.name}: " + ("Updates available" if found else "No updates available"), flush=True)
                    for item in found:
                        print(f'{item["name"]}: {item["current"]} -> {item["latest"]}', flush=True)
                    if result.stderr:
                        print(result.stderr, end="", file=sys.stderr, flush=True)
        state = "available" if available else "current"
        if show_output:
            count = len(packages)
            progress({"type": "step", "text": f"{count} update{'' if count == 1 else 's'} available" if count else "Every package is up to date"})
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if show_output and isinstance(exc, subprocess.CalledProcessError):
            if exc.stdout:
                print(exc.stdout, end="", flush=True)
            if exc.stderr:
                print(exc.stderr, end="", file=sys.stderr, flush=True)
        record(root, "updates", value, status="error")
        raise RuntimeError("Package update check failed for " + Path(root).name + ": " + str(exc)) from exc
    record(root, "updates", value, status=state, packages=list(packages.values()))
    return state


def upgrade_packages(root, name=None):
    projects = sorted(Path(root).glob("*.csproj"))
    if len(projects) != 1:
        raise ValueError("Expected exactly one C# project")
    details = updates_details(root, fingerprint(root))
    packages = details["packages"]
    if details["status"] != "available" or not packages:
        raise ValueError("Run Check before updating packages")
    if name:
        packages = [item for item in packages if item["name"].lower() == name.lower()]
        if not packages:
            raise ValueError("Package has no checked update: " + name)
    # The window shows a step for each package, the restore, and the check after; dotnet's own output only when it fails
    name = Path(root).name
    steps = [f'Update {item["name"]} to {item["latest"]}' for item in packages] + ["Restore the project", f"Check the NuGet packages of {name}"]
    progress({"type": "plan", "steps": steps})

    def failed(result):
        told = "".join(text for text in (result.stdout, result.stderr) if isinstance(text, str))
        print(told, end="", flush=True)
        return result.returncode if result.returncode > 0 else 128 - result.returncode

    for item in packages:
        progress({"type": "step", "text": f'Update {item["name"]} to {item["latest"]}'})
        print(f'Update {item["name"]}: {item["current"]} -> {item["latest"]}', flush=True)
        # Written in the project file as text, never with dotnet add: dotnet reads the project with MSBuild, which can
        # run code, and this runs as root (csproj_packages.py). The restore, which can run build steps, is the build user's
        _csproj_packages().set_package(projects[0], item["name"], item["latest"])
    progress({"type": "step", "text": "Restore the project"})
    argv, env = _build_as().command_for(["dotnet", "restore", str(projects[0])], root)
    result = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True)
    if result.returncode:
        return failed(result)
    check_updates(root, show_output=True, planned=True)
    return 0


def script_scope(script):
    """The publish status of a script: test, prod, or target-<id> for scripts/targets/<id>/publish_prod.sh."""
    path = Path(script)
    if path.parent.parent.name == "targets" and path.parent.parent.parent.name == "scripts":
        return "target-" + path.parent.name
    return "prod" if path.name == "publish_prod.sh" else "test"


def with_harbor_package(root):
    """VNS.Harbor is a part of Harbor: an Umbraco site's project that lacks it (taken out by hand) gets it before it is
    built. Not one that is locked. What goes wrong is said, and the site is published as it is"""
    projects = sorted(Path(root).glob("*.csproj"))
    if len(projects) != 1 or projects[0].is_symlink():
        return
    try:
        local = _local_packages()
        version = local.missing(projects[0])
        if version and not local.locked(Path(root).name):
            _csproj_packages().set_package(projects[0], local.HARBOR_PACKAGE, version)
            print(f"{local.HARBOR_PACKAGE} {version} is put in the project: it is a part of Harbor", flush=True)
    except (OSError, ValueError) as exc:
        print(f"VNS.Harbor was not put in the project: {exc}", file=sys.stderr, flush=True)


def run_publish(root, scope, command):
    # Before its state is read, so the publish is recorded with it
    with_harbor_package(root)
    value = fingerprint(root)
    result = subprocess.run(command, cwd=root, env=os.environ | {"VNS_PUBLISH_TRACKED": scope})
    if result.returncode == 0:
        record(root, scope, value)
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


def main(args):
    if len(args) in (2, 3) and args[0] == "upgrade":
        return upgrade_packages(args[1], args[2] if len(args) == 3 else None)
    # Check, and update every package with a newer version (Multi action's Update outdated)
    if len(args) == 2 and args[0] == "update":
        return upgrade_packages(args[1]) if check_updates(args[1], show_output=True) == "available" else 0
    if len(args) == 2 and args[0] == "check":
        check_updates(args[1], show_output=True)
        return 0
    if len(args) < (3 if args[:1] == ["both"] else 4) or args[0] not in ("run", "both"):
        raise ValueError("Usage: publish_status.py check ROOT | update ROOT | upgrade ROOT [PACKAGE] | run ROOT test|prod COMMAND... | both ROOT LOCAL_SCRIPT PROD_SCRIPT")
    action, root = args[:2]
    if action == "both":
        # The scripts run one at a time, and the first failure stops the rest
        for script in args[2:]:
            if script.startswith("harbor:"):
                # A migrated site (phase 6) has no publish scripts: harbor publishes, as they would
                scope = script[len("harbor:"):]
                if not re.fullmatch(r"test|prod|target-[a-z0-9][a-z0-9-]{0,62}", scope):
                    raise ValueError("Invalid publish scope")
                harbor = str(Path(__file__).resolve().parents[1] / "bin/harbor")
                site = Path(root).name
                command = (["/usr/bin/python3", harbor, "site", "publish", site] if scope == "test" else
                           ["/usr/bin/env", "VNS_TARGET=" + (scope[len("target-"):] if scope != "prod" else "prod"),
                            "/usr/bin/python3", harbor, "env", "publish", site])
                result = run_publish(root, scope, command)
            else:
                result = run_publish(root, script_scope(script), ["/bin/bash", script])
            if result:
                return result
        return 0
    scope = args[2]
    if not re.fullmatch(r"test|prod|target-[a-z0-9][a-z0-9-]{0,62}", scope):
        raise ValueError("Invalid publish scope")
    return run_publish(root, scope, args[3:])


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, RuntimeError) as exc:
        print("ERROR: Publish tracking failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
