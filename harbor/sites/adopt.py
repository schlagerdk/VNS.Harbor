"""Make a published site an environment of its main site, or a separate site again. From adopt_site.sh.

Only the production scripts are created or removed. The site's files, service and Apache config stay where they are
and it keeps running. Later publishes to the environment come from the main site's project.
"""
import os
import re
import shlex
import shutil

from harbor.core.system import Stop
from harbor.core.templates import Site
from harbor.environments import settings
from harbor.environments.register import run_create_prod, site_name


def restore_test_scripts(system, site):
    """With no environments left, the site is a site without environments again"""
    if settings.target_ids(system, site.site_root):
        return
    for script in ("publish", "clear_logs"):
        local = system.path(f"{site.site_root}/scripts/{script}_local.sh")
        if local.is_file() and not os.path.lexists(system.path(f"{site.site_root}/scripts/{script}.sh")):
            local.rename(local.with_name(f"{script}.sh"))


REMOTE_HARBOR = "/usr/local/bin/harbor"


def remote_harbor_help(system, environment):
    found = settings.remote_exec(system, environment, f"{REMOTE_HARBOR} site to-environment --help", check=False, capture=True)
    return found.stdout if found.ok else ""


def remote_main_site(system, site, environment):
    """An environment on another server, let go, made a main site there: this site's project sent to a folder there, and
    its Harbor makes it one (harbor site to-environment --back --project-from), the folder removed again"""
    from harbor.core.system import CommandFailed
    from harbor.sites.to_environment import project_source
    # As an export of this one environment takes the project (harbor/sites/export.py), sent there as it fetches one
    staged, folder = project_source(system, site.name)
    incoming = f"/var/lib/vns-incoming/{environment.FOLDER}-project-{os.getpid()}"
    options, env, there = settings.rsync_ssh(environment)
    system.say(f"Send {site.name}'s project to {environment.IP}")
    try:
        settings.remote_exec(system, environment, f"mkdir -p {shlex.quote(incoming)}")
        system.run("rsync", "-a", *options, f"{system.path(staged)}/", f"{there}:{incoming}/", env=env)
        settings.remote_exec(system, environment, " ".join([REMOTE_HARBOR, "site", "to-environment", shlex.quote(environment.FOLDER), "--back",
                                                             "--project-from", shlex.quote(incoming), "--publish-folder", shlex.quote(folder),
                                                             "--made-from", shlex.quote(site.name)]))
    except CommandFailed as error:
        said = (error.result.stderr or error.result.stdout or "").strip().splitlines()
        raise Stop(f"{environment.FOLDER} is a site of its own on {environment.IP}, but it was not made a main site there"
                   + (f": {said[-1]}" if said else ".")) from None
    finally:
        shutil.rmtree(system.path(staged), ignore_errors=True)
        settings.remote_exec(system, environment, f"rm -rf {shlex.quote(incoming)}", check=False)


def moved_out(system, site, target, environment):
    """An environment in the main site's folder moved to /var/www/<its name> (harbor env move, to this server)"""
    from harbor.environments.move import move_environment
    folder = f"{site.root_path}/{environment.FOLDER}"
    if os.path.lexists(system.path(folder)):
        raise Stop(f"{folder} already exists, so {environment.FOLDER} cannot be moved out of {site.site_root}. Nothing was changed.")
    saved = {key: os.environ.get(key) for key in ("VNS_PROD_TARGET", "VNS_PROD_LOCAL_PATH", "VNS_PROD_FOLDER", "VNS_PROD_BINDING")}
    os.environ.update(VNS_PROD_TARGET="local", VNS_PROD_LOCAL_PATH=folder, VNS_PROD_FOLDER=environment.FOLDER, VNS_PROD_BINDING="")
    try:
        move_environment(system, site.name, target)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def release_site(system, name, target="", main_site=False):
    """The environment becomes a separate site again, in the folder it has. main_site (one here): a main site of its own
    too, with this site's project (harbor/sites/to_environment.py from_main)"""
    site = Site(site_name(name))
    # Its first environment too (prod): the one Move under main site and Add environment make (1.0.196)
    if not target:
        raise Stop("Choose the environment to move out.")
    environment = settings.load(system, site.site_root, target)
    if main_site and not environment.LOCAL_PATH and not environment.windows:
        # Its server's Harbor makes it one, with the project sent there: before anything changes, whether it can
        harbor = remote_harbor_help(system, environment)
        if "--project-from" not in harbor:
            raise Stop(f"Harbor on {environment.IP} cannot make it a main site yet: update Harbor there first. Nothing was changed.")
        from harbor.sites.to_environment import project_source
        shutil.rmtree(system.path(project_source(system, site.name)[0]), ignore_errors=True)
    if environment.windows:
        raise Stop("Delete this environment instead: on a Windows server that only removes its scripts here.")
    if not environment.LOCAL_PATH:
        # Without the note the admin on the server can copy the site again
        if not settings.remote_exec(system, environment, f"rm -f {shlex.quote(f'/var/lib/vns-managed/{environment.FOLDER}')}", check=False).ok:
            raise Stop(f"Could not reach {environment.IP}. Nothing was changed.")
    elif f"{environment.root}/".startswith(f"{site.site_root}/"):
        # In a folder of the main site's (_staging): moved to a folder of its own first, /var/www/<its name>, its name,
        # service, Apache config and binding as they are (1.0.196). A site of its own is never in another site's folder
        moved_out(system, site, target, environment)
        environment = settings.load(system, site.site_root, target)
    if target == "prod":
        for script in ("publish_prod.sh", "sync_prod.sh", "clear_logs_prod.sh"):
            system.path(f"{site.site_root}/scripts/{script}").unlink(missing_ok=True)
    else:
        shutil.rmtree(system.path(f"{site.site_root}/scripts/targets/{target}"), ignore_errors=True)
    system.path(f"{site.site_root}/.vns-publish/target-{target}.json").unlink(missing_ok=True)
    if settings.migrated(system, site.site_root):
        settings.remove(system, site.site_root, target)
        system.path(f"/var/lib/harbor/sites/{site.name}/publish/target-{target}.json").unlink(missing_ok=True)
    restore_test_scripts(system, site)
    system.say(f"{environment.FOLDER} is a separate site again. Its files and service were not touched.")
    if main_site and environment.LOCAL_PATH:
        from harbor.sites.to_environment import from_main
        from_main(system, environment.FOLDER, site.name)
    elif main_site:
        remote_main_site(system, site, environment)


def adopt_site(system, adopted, main_name, environment_given=""):
    adopted, main_name = site_name(adopted), site_name(main_name)
    if adopted == main_name:
        raise Stop("A site cannot be moved under itself.")

    # ---- the site that is moved
    moved = Site(adopted)
    root = system.path(moved.site_root)
    if not root.is_dir():
        raise Stop(f"Site not found: {adopted}")
    if any(root.glob("*.csproj")):
        raise Stop(f"{adopted} has its own project, so it is a main site.")
    if settings.target_ids(system, moved.site_root):
        raise Stop(f"{adopted} has environments of its own.")
    service, config = system.path(moved.service_path), system.path(moved.config_path)
    if not service.is_file():
        raise Stop(f"{adopted} has no service.")
    if not config.is_file():
        raise Stop(f"{adopted} has no Apache config.")
    service_text, config_text = service.read_text(), config.read_text()
    started = [line[len("ExecStart="):] for line in service_text.splitlines() if line.startswith("ExecStart=")]
    dll = next((match for line in started for match in re.findall(r'[^ "]+\.dll', line)), "")
    if not dll:
        raise Stop(f"Could not find the dll that {adopted} runs.")
    dll = os.path.basename(dll)[:-len(".dll")]
    working = next((line[len("WorkingDirectory="):] for line in service_text.splitlines() if line.startswith("WorkingDirectory=")), "")
    working = (working[:-1] if working.endswith("/") else working) or moved.site_root
    if working != moved.site_root and not working.startswith(f"{moved.site_root}/"):
        raise Stop(f"{adopted} runs from {working}, outside its own folder.")
    binding = next((line.split()[1] for line in config_text.splitlines() if line.split()[:1] == ["ServerName"] and len(line.split()) > 1), "")
    if not binding:
        raise Stop(f"{adopted} has no ServerName.")
    https = "y" if re.search(r"(?m)^[ \t]*SSLEngine[ \t]+On([ \t]|$)", config_text) else "n"
    environment = next((line[len("Environment=ASPNETCORE_ENVIRONMENT="):] for line in service_text.splitlines()
                        if line.startswith("Environment=ASPNETCORE_ENVIRONMENT=")), "")
    if environment not in ("Development", "Test", "Staging", "Production"):
        environment = "Production"
    # Chosen in Add environment: its service runs as that from its next start (a restart or a publish)
    if environment_given and environment_given != environment:
        if environment_given not in ("Development", "Test", "Staging", "Production"):
            raise Stop(f"Not an environment: {environment_given}")
        from harbor.sites.actions import ENVIRONMENT_LINE
        service.write_text(ENVIRONMENT_LINE.sub(lambda match: match[1] + environment_given, service_text))
        system.run("systemctl", "daemon-reload")
        system.say(f"{adopted} runs as {environment_given} from its next start (Restart, or a publish).")
        environment = environment_given

    # ---- the main site. These are also the values create_prod.sh is rendered with.
    site = Site(main_name)
    main = settings.load_main_site(system, site)
    site.project_name, site.binding, site.admin_mail = main.project_name, main.binding, main.admin_mail
    site.publish_folder, site.csharp_kind = main.publish_folder, main.csharp_kind
    project = system.path(f"{site.site_root}/{main.project_name}.csproj").read_text(errors="replace")
    assembly = next((match[1] for match in re.finditer(r"<AssemblyName>(.*)</AssemblyName>", project)), "") or main.project_name
    if assembly != dll:
        raise Stop(f"{adopted} runs {dll}.dll, but {main_name} builds {assembly}.dll. A publish would break the site.")
    system.plan([f"Make {adopted} an environment of {main_name}"])
    system.step(f"Make {adopted} an environment of {main_name}")
    created = run_create_prod(system, site, {"VNS_PROD_MODAL": "1", "VNS_PROD_NO_PUBLISH": "1", "VNS_PROD_TARGET": "local",
                                             "VNS_PROD_LOCAL_PATH": working, "VNS_PROD_FOLDER": adopted, "VNS_PROD_BINDING": binding,
                                             "VNS_PROD_ENVIRONMENT": environment, "VNS_PROD_HTTPS": https})
    if not created.ok:
        raise Stop("", created.returncode)
    system.say(f"{adopted} is now an environment of {main_name}. Its files and service were not touched, and nothing was published.")
