"""Other servers Harbor works with (phase 5 of dev/HARBOR.md): added once, then reached with Harbor's own SSH key.

  /etc/harbor/ssh/id_ed25519      Harbor's key (root only); its .pub is put on each server when it is added
  /etc/harbor/ssh/known_hosts     the servers' host keys, as first seen
  /var/lib/harbor/servers.json    {name: {host, user, port, added}}; a Windows server {kind: windows, share, user, domain, added}
  /etc/harbor/secrets/servers/<name>.json   a Windows server's password (root only)

A Windows server is only kept with its share and login, so Import from Windows can choose it: Harbor runs nothing there.

A password is used once, to put the key on the server, and is never stored. status() is the version handshake: what the
server runs, and whether this Harbor can work with it.
"""
from datetime import datetime, timezone
import json
import re
import shlex
import time

from harbor.core.system import Stop
from harbor.state.store import read_json, write_json

SERVERS = "/var/lib/harbor/servers.json"
SSH_DIR = "/etc/harbor/ssh"
KEY = f"{SSH_DIR}/id_ed25519"
KNOWN_HOSTS = f"{SSH_DIR}/known_hosts"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}")
USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
# What the other server tells about itself: read there with its own python3, sent back as JSON
STATUS = r'''
import json, os, platform, re, subprocess
found = {"python": platform.python_version()}
try:
    release = dict(line.rstrip("\n").split("=", 1) for line in open("/etc/os-release") if "=" in line)
    found["os"] = release.get("PRETTY_NAME", "").strip('"')
    found["os_id"] = release.get("ID", "").strip('"')
except OSError:
    pass
try:
    found["harbor"] = json.load(open("/opt/harbor/current/release.json"))
    found["harbor"]["name"] = os.path.basename(os.path.realpath("/opt/harbor/current"))
except (OSError, ValueError):
    found["harbor"] = None
# The releases a rollback there can go back to (rollbacks, newest first): those installed before the one in use and kept
# there, from the same repository; rollback the one before it, which it goes back to by itself
def release(name):
    folder = os.path.join("/opt/harbor/releases", name)
    try:
        info = json.load(open(os.path.join(folder, "release.json")))
    except (OSError, ValueError):
        info = {}
    try:
        repository = open(os.path.join(folder, "REPOSITORY")).read().strip()
    except OSError:
        repository = ""
    return {"name": name, "version": info.get("version", ""), "installed": info.get("installed", ""), "repository": repository}
try:
    names = [name for name in os.listdir("/opt/harbor/releases") if not name.startswith(".")]
except OSError:
    names = []
found_releases = sorted((release(name) for name in names), key=lambda item: (item["installed"], item["name"]), reverse=True)
found["rollback"] = None
found["rollbacks"] = []
if found["harbor"]:
    index = next((index for index, item in enumerate(found_releases) if item["name"] == found["harbor"]["name"]), None)
    for before in found_releases[index + 1:] if index is not None else []:
        if before["repository"] != found_releases[index]["repository"]:
            break
        # A test build (its folder ends in -dev) said with -dev, so it is not taken for the release it was made from
        found["rollbacks"].append({"name": before["name"], "version": before["version"] + ("-dev" if before["name"].endswith("-dev") else ""),
                                   "installed": before["installed"]})
    found["rollback"] = {key: found["rollbacks"][0][key] for key in ("name", "version")} if found["rollbacks"] else None
try:
    found["vns"] = open("/vns/VERSION").read().strip()
except OSError:
    found["vns"] = ""
admin = ""
for name in sorted(os.listdir("/etc/systemd/system")) if os.path.isdir("/etc/systemd/system") else []:
    try:
        text = open(os.path.join("/etc/systemd/system", name)).read()
    except OSError:
        continue
    # The admin site: its code in its folder (VNS 1.x), or its data there and its code in the release (Harbor)
    match = re.search(r"(?m)^(?:WorkingDirectory|Environment=HARBOR_ADMIN_DATA)=/var/www/([^/\n]+)/app$", text)
    # A Python site runs from its app folder too: the admin's holds its login (config.json with a secret key)
    try:
        login = json.load(open(f"/var/www/{match.group(1)}/app/config.json")) if match else {}
    except (OSError, ValueError):
        login = {}
    if isinstance(login, dict) and login.get("secret_key"):
        admin = match.group(1)
found["admin"] = admin
# mailcow (mailcow-dockerized), and the version it runs: a mail server, set up by Harbor or found on one added
try:
    info = open("/opt/mailcow-dockerized/data/web/inc/app_info.inc.php").read() if os.path.isfile("/opt/mailcow-dockerized/mailcow.conf") else None
    found["mailcow"] = (re.search(r'MAILCOW_GIT_VERSION\s*=\s*"([^"]*)"', info or "") or [None, ""])[1] or "yes" if info is not None else ""
except OSError:
    found["mailcow"] = "yes"
# Whether it has a SQL Server of its own (Microsoft SQL Server, PostgreSQL): its card in Servers says what it keeps only then
import glob
found["sql_server"] = os.path.exists("/opt/mssql/bin/sqlservr") or bool(glob.glob("/usr/lib/postgresql/*/bin/postgres"))
# Its own sites: the folders in /var/www that are not the admin, nor an environment managed from another server (a
# note in /var/lib/vns-managed). While it has any, Harbor is needed there.
try:
    managed = set(os.listdir("/var/lib/vns-managed"))
except OSError:
    managed = set()
own, environments = [], []
for name in sorted(os.listdir("/var/www")) if os.path.isdir("/var/www") else []:
    path = os.path.join("/var/www", name)
    if name in (admin, "html") or name.startswith(".") or os.path.islink(path) or not os.path.isdir(path):
        continue
    (environments if name in managed else own).append(name)
found["own_sites"] = own
# The environments it runs for other servers: a move takes them along as well
found["environments"] = environments
# The names the admin is reached by (its ServerName and aliases): a site's temporary alias goes under the one that
# reaches the server now
found["admin_names"] = []
found["admin_url"] = ""
try:
    text = open(f"/etc/apache2/sites-available/{admin}.conf").read() if admin else ""
    # Where its admin is opened: the name Apache serves it by, over HTTPS where it has a certificate (the folder's
    # name need not be one: admin.sql01 answers as sql-01)
    served = re.search(r"(?mi)^\s*ServerName\s+(\S+)", text)
    if served:
        found["admin_url"] = ("https://" if re.search(r"<VirtualHost[^>]*:443>", text) else "http://") + served.group(1).split(":")[0].lower() + "/"
    for line in re.findall(r"(?mi)^\s*Server(?:Name|Alias)\s+(.+)$", text):
        for item in line.split():
            item = item.lower().split(":")[0]
            if item.startswith("admin.") and item not in found["admin_names"]:
                found["admin_names"].append(item)
except OSError:
    pass
# Its address as the internet sees it: a server behind a router knows only its internal one
found["public"] = ""
try:
    import urllib.request
    text = urllib.request.urlopen("https://1.1.1.1/cdn-cgi/trace", timeout=4).read(4096).decode("ascii", "replace")
    match = re.search(r"(?m)^ip=([0-9.]+)$", text)
    found["public"] = match.group(1) if match else ""
except Exception:
    pass
# Its full name: a temporary alias for a site moved there is named under it ({binding}.<name>)
import socket
found["fqdn"] = socket.getfqdn().lower().rstrip(".")
print(json.dumps(found))
'''


SECRETS = "/etc/harbor/secrets/servers"
SHARE = re.compile(r"//[A-Za-z0-9][A-Za-z0-9.-]{0,252}/[^\x00-\x1f\"<>|]{1,400}")
WINDOWS_USER = re.compile(r"[A-Za-z0-9._@\\-]{1,128}")
DOMAIN = re.compile(r"[A-Za-z0-9._-]{0,128}")


def servers(system, kind=""):
    """Every server Harbor knows; with kind, only the Linux ones (linux) or the Windows ones (windows)"""
    found = read_json(system.path(SERVERS))
    found = found if isinstance(found, dict) else {}
    if kind:
        found = {name: entry for name, entry in found.items() if (entry.get("kind") or "linux") == kind}
    return found


def server(system, name):
    found = servers(system).get(name)
    if not found:
        raise Stop(f"No server {name}. Add it with: harbor servers add {name} <host>")
    if found.get("kind") == "windows":
        raise Stop(f"{name} is a Windows server: Harbor only keeps its share and login.")
    return found


def add_windows(system, name, share, user, password, domain=""):
    """A Windows server's share and login, kept for Import from Windows. The login is tried first."""
    from harbor.sites.windows_import import share as open_share
    share = (share or "").strip().replace("\\", "/").rstrip("/")
    if not NAME.fullmatch(name or ""):
        raise Stop("A server's name is lower case letters, digits and -, such as windows-01.")
    if name in servers(system):
        raise Stop(f"There is a server {name} already.")
    if not SHARE.fullmatch(share) or not WINDOWS_USER.fullmatch(user or "") or not DOMAIN.fullmatch(domain or "") or not password:
        raise Stop("Give the share as //server/share/folder, the login and its password.")
    # rclone reaches the share: a server set up before harbor server init installed it has none, and a member the
    # master shares its Windows servers with could not log in to them (1.0.230)
    rclone = system.which("rclone")
    system.plan([*([] if rclone else ["Install rclone"]), f"Log in to {share}"])
    if not rclone:
        system.step("Install rclone")
        system.run("bash", "-c", "curl -fsSL https://rclone.org/install.sh | bash")
    system.step(f"Log in to {share}")
    open_share(system, share, user, password, domain)
    found = servers(system)
    found[name] = {"kind": "windows", "share": share, "user": user, "domain": domain,
                   "added": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    secrets = system.path(SECRETS)
    secrets.mkdir(parents=True, exist_ok=True)
    secrets.chmod(0o700)
    write_json(secrets / f"{name}.json", {"password": password}, private=True)
    write_json(system.path(SERVERS), found)
    system.say(f"{name} ({share}) is added. Import from Windows can choose it; its password is kept for root only.")


def windows_login(system, name):
    """A Windows server's share and login, with its password: (share, user, password, domain)"""
    entry = servers(system).get(name)
    if not entry or entry.get("kind") != "windows":
        raise Stop(f"No Windows server {name}.")
    secret = read_json(system.path(f"{SECRETS}/{name}.json")) or {}
    return entry["share"], entry["user"], secret.get("password", ""), entry.get("domain", "")


def key(system):
    """Harbor's own SSH key, made the first time"""
    folder = system.path(SSH_DIR)
    if not system.path(KEY).is_file():
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
        hostname = system.output("hostname", check=False) or "harbor"
        system.run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"harbor@{hostname}", "-f", KEY, capture=True)
    return system.path(f"{KEY}.pub").read_text().strip()


def ssh(entry, *, password=False):
    """The ssh to a server: with Harbor's key, or (adding it) the password in SSHPASS"""
    argv = ["ssh", "-p", str(entry["port"]), "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={KNOWN_HOSTS}",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2"]
    if password:
        return ["sshpass", "-e", *argv, "-o", "PubkeyAuthentication=no"]
    return [*argv, "-i", KEY, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes"]


def login_methods(system, entry):
    """How the server lets one log in, as it says when nothing is offered (publickey, password, keyboard-interactive):
    a set, or None when it did not say (not reached)"""
    argv = [item for item in ssh(entry) if item not in ("-i", KEY)]
    result = system.run(*argv, "-o", "PreferredAuthentications=none", "-o", "PubkeyAuthentication=no", f"{entry['user']}@{entry['host']}", "true",
                        check=False, capture=True)
    found = re.search(r"Permission denied \(([^)]*)\)", (result.stderr or "") + (result.stdout or ""))
    return {item.strip() for item in found[1].split(",") if item.strip()} if found else None


def proxmox_guest(system, host, connection=None):
    """The VM or container Proxmox has at host, with Proxmox's settings: (settings, guest), or (None, None) where no
    cluster is connected, it is not found, or Proxmox does not answer"""
    from harbor.server import proxmox
    settings = proxmox.load(system.path(str(proxmox.SETTINGS)))
    if not settings:
        return None, None
    try:
        guest = proxmox.find_guest(settings, host, connection)
    except proxmox.ProxmoxError:
        return None, None
    return (settings, guest) if guest else (None, None)


def reboot(system, name, sleep=time.sleep, connection=None):
    """harbor servers reboot NAME: the server restarted (Servers, Restart…), and waited for until it answers again. Its
    sites start again by themselves. Through Proxmox where it is a VM or container there, as Proxmox's Reboot: what
    waits in its config for a restart (CPUs, sockets, hotplug) is taken in, which a restart inside it does not do"""
    from harbor.server import proxmox
    entry = server(system, name)
    settings, guest = proxmox_guest(system, entry["host"], connection)
    system.plan([f"Reboot {name}", "Wait for it to answer"])
    system.step(f"Reboot {name}")
    if guest:
        try:
            proxmox.restart(settings, guest, connection)
        except proxmox.ProxmoxError as error:
            raise Stop(f"Proxmox: {error}") from None
        system.say(f"Rebooted by Proxmox ({'VM' if guest['kind'] == 'qemu' else 'container'} {guest['vmid']} on {guest['node']}): what waited for a restart is taken in.")
    else:
        # A moment later, so the SSH session ends before the server goes
        remote(system, entry, "systemd-run --on-active=2 systemctl reboot >/dev/null", check=False)
    system.step("Wait for it to answer")
    sleep(20)
    for _ in range(108):
        if remote(system, entry, "true", check=False).ok:
            system.say(f"{name} is back.")
            return
        sleep(5)
    raise Stop(f"{name} did not answer within ten minutes of its reboot: look at it in Proxmox.")


def remote(system, entry, command, input=None, check=True, capture=True):
    """A command as root on the server (with sudo -n when the login is not root)"""
    sudo = "" if entry["user"] == "root" else "sudo -n "
    return system.run(*ssh(entry), f"{entry['user']}@{entry['host']}", f"{sudo}{command}", input=input, check=check, capture=capture)


# The environments reach their servers as root does (its known_hosts), the servers Harbor knows with Harbor's own
ROOT_KNOWN_HOSTS = "/root/.ssh/known_hosts"


def forget_host_key(system, host, port=22):
    """The host key seen for a server, forgotten (ssh-keygen -R) in Harbor's known_hosts and root's: it is learnt again
    at the next login. Else a server set up again at the address stops every environment on it"""
    for path in (KNOWN_HOSTS, ROOT_KNOWN_HOSTS):
        if not system.path(path).is_file():
            continue
        for known in (host, f"[{host}]:{port}"):
            system.run("ssh-keygen", "-f", path, "-R", known, check=False, capture=True)


def add(system, name, host, user="root", port="22", password=""):
    if not NAME.fullmatch(name or ""):
        raise Stop("A server's name is lower case letters, digits and -, such as linux-02.")
    if not HOST.fullmatch(host or "") or not USER.fullmatch(user or "") or not str(port).isdigit():
        raise Stop("Give the server's address, login and SSH port.")
    entry = {"host": host, "user": user, "port": int(port)}
    public = key(system)
    system.path(SSH_DIR).mkdir(parents=True, exist_ok=True)
    # A server none of Harbor's servers is at: a key seen there before belongs to what was there then (a server set up
    # again has a new one), and this one is learnt as it logs in now
    if not any(other["host"] == host and int(other["port"]) == int(port) for other in servers(system, "linux").values()):
        forget_host_key(system, host, port)
    # Harbor's key there already (put there by cloud-init, say): the password is not needed, and is not tried, since a
    # server that takes keys only would refuse it
    if password and remote(system, entry, "true", check=False).ok:
        password = ""
    # A server that takes keys only (password logins off, as cloud-init leaves a VM): the password typed cannot help and
    # is not tried; Harbor's key is put there through Proxmox, or said where to put it
    keys_only = False
    if password:
        methods = login_methods(system, entry)
        if methods is not None and not methods & {"password", "keyboard-interactive"}:
            password, keys_only = "", True
    system.plan([*([f"Put Harbor's key on {host}"] if password else []), f"Log in to {host} with Harbor's key"])
    if password:
        system.step(f"Put Harbor's key on {host}")
        command = ("umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && "
                   f"(grep -qxF '{public}' ~/.ssh/authorized_keys || echo '{public}' >> ~/.ssh/authorized_keys)")
        result = system.run(*ssh(entry, password=True), f"{user}@{host}", command, env={"SSHPASS": password}, check=False, capture=True)
        if not result.ok:
            said = (result.stderr or result.stdout).strip()
            # Password logins off there (a VM from a cloud-init template): no password can help. A VM in the Proxmox
            # cluster Harbor knows gets the key through its guest agent instead; anything else, the key put there by hand
            if re.search(r"Permission denied \(publickey\)", said) and key_through_proxmox(system, host, user, public):
                system.say(f"{host} takes SSH keys only: Harbor's key was put there through Proxmox (its QEMU guest agent).")
            elif re.search(r"Permission denied \(publickey\)", said):
                hint = proxmox_hint(system)
                raise Stop(f"{host} takes SSH keys only: password logins are off there. {hint}{'put' if hint else 'Put'} Harbor's key "
                           f"{key_place(user)}, and add the server again. {password_way(user)}Harbor's key: {public}")
            else:
                raise Stop(f"Could not log in to {user}@{host}: {said.splitlines()[-1] if said else 'the password was not accepted'}")
    system.step(f"Log in to {host} with Harbor's key")
    # Added without a password to a VM that has not Harbor's key: put there through Proxmox, as above
    if not remote(system, entry, "true", check=False).ok and not (key_through_proxmox(system, host, user, public) and remote(system, entry, "true", check=False).ok):
        if keys_only:
            hint = proxmox_hint(system)
            raise Stop(f"{host} takes SSH keys only, so the password is not needed: password logins are off there. {hint}{'put' if hint else 'Put'} "
                       f"Harbor's key {key_place(user)}, and add the server again. {password_way(user)}Harbor's key: {public}")
        raise Stop(f"Harbor's key does not let it in as root on {user}@{host} (a login other than root needs passwordless "
                   f"sudo). Add the server with its password, or put Harbor's key {key_place(user)}: {public}")
    entry["added"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    found = servers(system)
    found[name] = entry
    write_json(system.path(SERVERS), found)
    try:
        status(system, name)
    except Stop:
        pass
    system.say(f"{name} ({user}@{host}) is added. Harbor reaches it with its own key; no password is kept.")


def password_way(user):
    """The other way in on a server that takes keys only and has Harbor itself: root's password let in from its Settings"""
    return "If Harbor runs there, Root login under its Settings, Access can let the password in instead. " if user == "root" else ""


def key_place(user):
    """Where Harbor's key is put for the login it is added with. Proxmox's Cloud-Init puts it on the VM's own user
    (such as ubuntu), never on root: a server added as root with the key put there so is still refused"""
    if user == "root":
        return ("in /root/.ssh/authorized_keys there (Proxmox's Cloud-Init puts it on the VM's own user, such as ubuntu, not on "
                "root: then add the server with that login, which needs passwordless sudo)")
    return (f"in ~{user}/.ssh/authorized_keys there (Proxmox: the VM's Cloud-Init, SSH public key, then Regenerate Image and "
            "restart it)")


def proxmox_hint(system):
    """Why Harbor could not put its key there through Proxmox, with a cluster connected: its token may not use a VM's
    guest agent (Proxmox 9: VM.GuestAgent.Unrestricted; 8: VM.Monitor), or the VM's agent does not run"""
    from harbor.server import proxmox
    if not proxmox.load(system.path(str(proxmox.SETTINGS))):
        return ""
    return ("Harbor could not put its key there through Proxmox either: give its API token the privilege VM.GuestAgent.Unrestricted "
            "(Proxmox 8: VM.Monitor) on the VMs, and see that the VM's QEMU guest agent runs. Or ")


def key_through_proxmox(system, host, user, public):
    """Harbor's key put on a VM through Proxmox (harbor/server/proxmox.py put_key), where a cluster is connected: True
    when it is there"""
    from harbor.server import proxmox
    settings = proxmox.load(system.path(str(proxmox.SETTINGS)))
    if not settings:
        return False
    try:
        return proxmox.put_key(settings, host, public, user)
    except proxmox.ProxmoxError:
        return False


def rename(system, name, new):
    """A server given another name in Servers: its password goes with it (a Windows server), and the environments copied
    from Windows that name it follow. Nothing changes on the server, and its environments are reached by address."""
    found = servers(system)
    if name not in found:
        raise Stop(f"No server {name}.")
    if not NAME.fullmatch(new or ""):
        raise Stop("A server's name is lower case letters, digits and -, such as linux-02.")
    if new == name:
        return
    if new in found:
        raise Stop(f"There is a server called {new} already.")
    found = {new if key == name else key: value for key, value in found.items()}
    write_json(system.path(SERVERS), found)
    secret = system.path(f"{SECRETS}/{name}.json")
    if secret.is_file():
        secret.rename(system.path(f"{SECRETS}/{new}.json"))
    # Copy from Windows keeps the server's name with each copy (harbor/environments/windows_move.py)
    from harbor.environments.settings import STATE
    state = system.path(STATE)
    for path in sorted(state.glob("*/windows-move.json")) if state.is_dir() else []:
        links = read_json(path)
        if isinstance(links, dict) and any(isinstance(entry, dict) and entry.get("server") == name for entry in links.values()):
            write_json(path, {key: {**entry, "server": new} if isinstance(entry, dict) and entry.get("server") == name else entry
                              for key, entry in links.items()})
    if found.get(new, {}).get("member"):
        from harbor.server.master import keep_hosts
        keep_hosts(system)
    system.say(f"{name} is called {new} now.")


def set_host(system, name, host):
    """The server has a new address (it was given another IP): kept in Servers, and in every environment here that was
    on the old one, so publish, refresh and take over reach it there. Nothing changes on the server itself."""
    entry = server(system, name)
    if not HOST.fullmatch(host or ""):
        raise Stop("Give the server's new address.")
    old = entry["host"]
    if host == old:
        system.say(f"{name} is at {host} already.")
        return []
    trial = {**entry, "host": host}
    # A key seen at the new address belongs to what was there before (such as the server it takes over from)
    if not any(other["host"] == host and int(other["port"]) == int(entry["port"]) for other in servers(system, "linux").values()):
        forget_host_key(system, host, entry["port"])
    system.plan([f"Log in to {host} with Harbor's key"])
    system.step(f"Log in to {host} with Harbor's key")
    if not remote(system, trial, "true", check=False).ok:
        raise Stop(f"Harbor cannot log in to {entry['user']}@{host}. Has the server got its new address yet?")
    found = servers(system)
    found[name] = {key: value for key, value in {**found[name], "host": host}.items() if key not in ("public", "fqdn")}
    write_json(system.path(SERVERS), found)
    moved = environments_at(system, old, entry["port"], host)
    for site, target in moved:
        system.say(f"{site} ({target}): {old} -> {host}")
    try:
        status(system, name)
    except Stop:
        pass
    if entry.get("member"):
        # Its new address in the members' /etc/hosts, where that is kept
        from harbor.server.master import keep_hosts
        keep_hosts(system)
    system.say(f"{name} is at {host} now, with {len(moved)} environment(s).")
    return moved


def environments_at(system, old, port, host):
    """Every environment here on the server at old (and its SSH port): its address changed to host"""
    from harbor.core.templates import Site
    from harbor.environments import settings
    from harbor.install.admin import web_root
    root = system.path(web_root())
    moved = []
    for folder in sorted(path.name for path in root.iterdir() if path.is_dir() and not path.name.startswith(".")) if root.is_dir() else []:
        site = Site(folder)
        try:
            targets = settings.target_ids(system, site.site_root)
        except (settings.SettingsError, OSError):
            continue
        for target in targets:
            try:
                environment = settings.load(system, site.site_root, target)
            except settings.SettingsError:
                continue
            if environment.windows or environment.IP != old or str(environment.SSH_PORT or "22") != str(port):
                continue
            settings.update(system, site.site_root, target, {"IP": host})
            moved.append((folder, target))
    return moved


# Only what Harbor installed: its releases and its command when it points there. The sites and the admin stay.
UNINSTALL = """set -e
rm -rf /opt/harbor
if [ -L /usr/local/bin/harbor ] && [ "$(readlink /usr/local/bin/harbor)" = /opt/harbor/current/bin/harbor ]; then
	rm -f /usr/local/bin/harbor
fi
echo "Harbor is uninstalled. The sites are not touched."
"""


def same_share(share, under):
    """Whether a folder in a Windows share is in another share (//host/share$/sites/shop in //host/share$/sites)"""
    norm = lambda text: str(text or "").replace("\\", "/").strip().rstrip("/").lower()
    return bool(norm(under)) and (norm(share) == norm(under) or norm(share).startswith(norm(under) + "/"))


def environments_on(system, host, share=""):
    """The environments of sites here that run on a server: a Linux one by its address (they publish and sync with
    Harbor's key, so it stays there while they are), a Windows one by its share (each its folder in it)"""
    import glob
    import json
    import re as _re
    from harbor.environments.settings import parse
    found = []
    for path in sorted(glob.glob(str(system.path("/var/lib/harbor/sites")) + "/*/environments/*.json")):
        try:
            data = json.loads(open(path, encoding="utf-8").read())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and ((host and data.get("IP") == host) or (share and same_share(data.get("WINDOWS_SHARE"), share))):
            parts = path.split("/")
            found.append(f"{parts[-3]} ({parts[-1][:-len('.json')]})")
    # Sites not migrated yet: the settings in their publish script
    for path in sorted(glob.glob(str(system.path("/var/www")) + "/*/scripts/publish_prod.sh") + glob.glob(str(system.path("/var/www")) + "/*/scripts/targets/*/publish_prod.sh")):
        try:
            values = parse(open(path, encoding="utf-8", errors="replace").read())
        except (OSError, ValueError):
            continue
        if (host and values.get("IP") == host) or (share and same_share(values.get("WINDOWS_SHARE"), share)):
            site = _re.search(r"/var/www/([^/]+)/scripts", path.replace(str(system.path("/")), "/", 1))
            label = site.group(1) if site else path
            if not any(item.startswith(label + " ") for item in found):
                found.append(label)
    return found


def sql_connections_to(system, entry, name):
    """The SQL connections of the admin here that reach a server (by its address, names or SSH): they use it"""
    import glob
    addresses = {value.lower() for value in (entry.get("host"), entry.get("public"), entry.get("fqdn"), name, *(entry.get("names") or [])) if value}
    found = []
    for path in glob.glob(str(system.path("/var/www")) + "/*/app/sql-connections.json"):
        try:
            items = json.loads(open(path, encoding="utf-8").read())
        except (OSError, ValueError):
            continue
        for item in items if isinstance(items, list) else []:
            hosts = {str(item.get(key, "")).lower().split(",")[0].split("\\")[0] for key in ("host", "ssh_host") if item.get(key)}
            if hosts & addresses:
                found.append(item.get("name") or item.get("host"))
    return found


def uninstall_blockers(system, name, entry, found):
    """Why Harbor must stay on a server: sites of its own (not environments managed from another server), or an SQL
    connection here that reaches it"""
    reasons = []
    own = found.get("own_sites") or []
    if own:
        reasons.append(f"it has sites of its own: {', '.join(own[:5])}{' and more' if len(own) > 5 else ''}")
    connections = sql_connections_to(system, entry, name)
    if connections:
        reasons.append(f"SQL connections here use it: {', '.join(connections)}")
    return reasons


def adopt_environment_servers(system):
    """The servers the environments here run on, put in Servers where they are not: an environment made before a server
    had to be chosen from Servers (or by an older release) is then known by it, and can be chosen and removed as the
    others. Nothing is done on those servers: a Linux one is named by its own hostname when Harbor's key reaches it,
    else by its address; a Windows one gets the share and login its environment has. Run by the update."""
    from harbor.environments import settings
    found = servers(system)
    added = []

    def free(name):
        name = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:56] or "server"
        candidate, number = name, 2
        while candidate in found:
            candidate, number = f"{name}-{number}", number + 1
        return candidate

    web = system.path("/var/www")
    state = system.path(settings.STATE)
    names = sorted({path.name for folder in (web, state) if folder.is_dir() for path in folder.iterdir() if path.is_dir()})
    for site in names:
        root = f"/var/www/{site}"
        for target in settings.target_ids(system, root):
            try:
                values = settings.values(system, root, target) or {}
            except settings.SettingsError:
                continue
            if values.get("TARGET") == "windows":
                share = values.get("WINDOWS_SHARE", "").replace("\\", "/").rstrip("/").rsplit("/", 1)[0]
                if not SHARE.fullmatch(share) or any(same_share(values.get("WINDOWS_SHARE"), entry.get("share")) for entry in found.values() if entry.get("kind") == "windows"):
                    continue
                name = free("windows-" + share.lstrip("/").split("/")[0])
                found[name] = {"kind": "windows", "share": share, "user": values.get("SMB_USER", ""), "domain": values.get("SMB_DOMAIN", ""),
                               "added": datetime.now(timezone.utc).isoformat(timespec="seconds"), "adopted": True}
                if values.get("SMB_PASSWORD"):
                    secrets = system.path(SECRETS)
                    secrets.mkdir(parents=True, exist_ok=True)
                    secrets.chmod(0o700)
                    write_json(secrets / f"{name}.json", {"password": values["SMB_PASSWORD"]}, private=True)
                added.append(f"{name} ({share})")
                continue
            host = values.get("IP", "")
            if not host or not HOST.fullmatch(host) or any(entry.get("host") == host for entry in found.values() if entry.get("kind") != "windows"):
                continue
            user = values.get("USER") or "root"
            port = int(values.get("SSH_PORT") or 22) if str(values.get("SSH_PORT") or "22").isdigit() else 22
            entry = {"host": host, "user": user if USER.fullmatch(user) else "root", "port": port}
            known = remote(system, entry, "hostname -s", check=False)
            hostname = known.stdout.strip().splitlines()[-1] if known.ok and known.stdout.strip() else ""
            name = free(hostname if NAME.fullmatch(hostname.lower()) else "server-" + host.replace(".", "-").replace(":", "-"))
            found[name] = {**entry, "added": datetime.now(timezone.utc).isoformat(timespec="seconds"), "adopted": True}
            added.append(f"{name} ({user}@{host})")
    if added:
        write_json(system.path(SERVERS), found)
        system.say(f"Servers the environments here run on, added to Servers: {', '.join(added)}.")
    else:
        system.say("Every server the environments here run on is in Servers.")
    return added


def forget_mail_server(name, everything=False):
    """A server removed from Servers that Mail's mailcow ran on: Mail no longer names it (its relay and update need it).
    With everything Mail forgets mailcow too, its address and API key: Mail is empty until a server is used for it again"""
    from harbor.server.mail_server import _mailcow_settings
    mailcow = _mailcow_settings()
    settings = mailcow.load()
    if settings.get("server") != name:
        return
    if everything:
        mailcow.remove()
    else:
        mailcow.save({key: value for key, value in settings.items() if key != "server"})


def remove(system, name, uninstall=False, forget_mail=False, keep_key=False):
    """A server forgotten here. Harbor's key goes from it too (authorized_keys there), so this server cannot log in
    there any more unseen: always, unless an environment of a site here runs there (it publishes and syncs with the
    key), or the server does not answer. With uninstall Harbor goes from it too (only /opt/harbor and its command),
    unless it is used there (uninstall_blockers). With forget_mail, Mail forgets the mailcow that ran on it too. With
    keep_key Harbor's key stays there, so it is added again without a password (a server that takes keys only). Not with
    uninstall: Harbor gone from it, its key goes with it (where it takes keys only it stays all the same)."""
    keep_key = keep_key and not uninstall
    found = servers(system)
    entry = found.get(name)
    if entry is None:
        raise Stop(f"No server {name}.")
    if entry.get("kind") == "windows":
        # An environment on it is made from it: it stays in Servers while there is one, so what runs where is known
        using = environments_on(system, "", entry.get("share", ""))
        if using:
            raise Stop(f"Environments here run on {name}: {', '.join(using)}. It stays in Servers while they are there.")
        del found[name]
        write_json(system.path(SERVERS), found)
        forget_mail_server(name, forget_mail)
        system.path(f"{SECRETS}/{name}.json").unlink(missing_ok=True)
        system.say(f"{name} is removed here, with its password. Nothing on it was changed.")
        return
    from harbor.server.server_move import forget, moves
    move = moves(system).get(name)
    if move and move.get("state") == "finished":
        # It took over from another server: the machine is that one now. Nothing is done there (Harbor's key stays: the
        # server it is now is reached with it), only this name forgotten, with the host key it had at its old address
        del found[name]
        write_json(system.path(SERVERS), found)
        forget_mail_server(name, forget_mail)
        forget(system, name)
        if not any(other.get("host") == entry["host"] for other in found.values()):
            forget_host_key(system, entry["host"], entry["port"])
        system.say(f"{name} is removed here: it is {move['from']} now.")
        return
    if move:
        # Being given another server: that move ends with it (the server it came from runs on)
        forget(system, name)
    # An environment here runs on it: it stays in Servers (and its key there) while it does, so what runs where is known
    using = environments_on(system, entry["host"])
    if using:
        raise Stop(f"Environments here run on {name}: {', '.join(using)}. It stays in Servers while they are there.")
    answers = remote(system, entry, "true", check=False).ok
    if uninstall and not answers:
        raise Stop(f"{name} does not answer, so Harbor cannot be uninstalled there. Remove it without that.")
    # A server that takes keys only (password logins off, as a cloud image leaves it): its key stays, else it could
    # never be added again here without someone putting the key back by hand
    keys_only = False
    if answers and not keep_key:
        methods = login_methods(system, entry)
        keys_only = methods is not None and not methods & {"password", "keyboard-interactive"}
    revoke_key = answers and not keep_key and not keys_only
    if uninstall:
        result = remote(system, entry, "python3 -", input=STATUS, check=False)
        try:
            there = json.loads(result.stdout.strip().splitlines()[-1]) if result.ok else {}
        except (ValueError, IndexError):
            there = {}
        reasons = uninstall_blockers(system, name, entry, there)
        if reasons:
            raise Stop(f"Harbor stays on {name}: {'; '.join(reasons)}.")
    system.plan([*([f"Uninstall Harbor on {name}"] if uninstall else []), *([f"Take Harbor's key off {name}"] if revoke_key else [])])
    if uninstall:
        system.step(f"Uninstall Harbor on {name}")
        remote(system, entry, "sh -s", input=UNINSTALL, capture=False)
    if revoke_key:
        system.step(f"Take Harbor's key off {name}")
        public = system.path(f"{KEY}.pub").read_text().strip()
        # The last thing done there: after it this server cannot log in again
        command = (f"f=~{entry['user']}/.ssh/authorized_keys; [ -f \"$f\" ] || exit 0; "
                   f"grep -vxF '{public}' \"$f\" > \"$f.harbor\" || true; cat \"$f.harbor\" > \"$f\"; rm -f \"$f.harbor\"")
        remote(system, entry, f"sh -c {shlex.quote(command)}")
    del found[name]
    write_json(system.path(SERVERS), found)
    forget_mail_server(name, forget_mail)
    # Its host key goes too, unless another server here is at the same address
    if not any(other.get("host") == entry["host"] and int(other.get("port", 0)) == int(entry["port"]) for other in found.values()):
        forget_host_key(system, entry["host"], entry["port"])
    left = [] if revoke_key else [f"Harbor's key stays on {entry['host']}" + ("" if keep_key
                                   else ", as it takes SSH keys only: it is added again by the key alone" if keys_only else ", as it does not answer")]
    if not uninstall:
        left.append("Harbor stays installed there")
    system.say(f"{name} is removed here." + (" " + "; ".join(left) + "." if left else ""))


def judged(found):
    """What would keep a server from running Harbor"""
    python = tuple(int(part) for part in re.findall(r"\d+", found.get("python", "0.0"))[:2])
    problems = []
    if found.get("os_id") != "ubuntu":
        problems.append(f"Ubuntu is needed (it runs {found.get('os') or 'something else'})")
    if python < (3, 10):
        problems.append(f"Python 3.10 or newer is needed (it has {found.get('python') or 'none'})")
    return {**found, "compatible": not problems, "problems": problems}


def here(system):
    """This server, as status() tells another one"""
    result = system.run("python3", "-", input=STATUS, check=False, capture=True)
    try:
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        found = {}
    addresses = system.output("hostname", "-I", check=False).split()
    return {"name": system.output("hostname", check=False) or "this server", "host": addresses[0] if addresses else "", "user": "", "port": 22,
            "this": True, "reachable": True, **judged(found),
            # Whether it hosts sites and takes new databases itself, as its card says it (Web Server… and SQL Server… on a master)
            "no_web": web_state(system) == "off", "closed": web_state(system) == "closed", "sql_closed": sql_state(system) != "on",
            "no_sql": sql_state(system) == "off"}


def status(system, name):
    """The version handshake: what the server runs, and whether this Harbor can work with it. A Windows server: whether
    its share opens with the login kept for it."""
    found = servers(system).get(name)
    if found and found.get("kind") == "windows":
        from harbor.sites.windows_import import share as open_share
        share, user, password, domain = windows_login(system, name)
        base = {"name": name, "kind": "windows", "share": share, "user": user, "domain": domain,
                # Its sites listed on Web Server, and the folders left out (harbor servers windows-sites)
                "list_sites": bool(found.get("list_sites")), "exclude": found.get("exclude") or []}
        try:
            open_share(system, share, user, password, domain)
        except Stop as error:
            return {**base, "reachable": False, "error": [str(error) or "the share could not be opened"]}
        return {**base, "reachable": True}
    entry = server(system, name)
    from harbor.server.server_move import empty, moves
    # A server another is being moved to (its move), and one being moved (where it goes)
    known = moves(system)
    move = {"move": known[name]} if name in known else {}
    move.update({"moving_to": target for target, item in known.items() if item.get("from") == name and item.get("state") != "finished"})
    if known.get(name, {}).get("state") == "finished":
        # It took over from another: the server at its old address is that one now, and is not asked as this one
        return {"name": name, **{key: entry[key] for key in ("host", "user", "port")}, "member": bool(entry.get("member")), "reachable": False,
                "error": [f"it is {known[name]['from']} now"], **move}
    result = remote(system, entry, "python3 -", input=STATUS, check=False)
    if not result.ok:
        # A mail server not answering: still one, as known from before (under Mail in Servers, not among Harbor's)
        return {"name": name, **{key: entry[key] for key in ("host", "user", "port")}, "member": bool(entry.get("member")), "no_web": bool(entry.get("no_web")), "closed": bool(entry.get("closed")), "sql_closed": bool(entry.get("sql_closed")), "no_sql": bool(entry.get("no_sql")), "reachable": False,
                "mail": bool(entry.get("mail")), "mail_server": bool(entry.get("mailcow") or entry.get("mail")),
                "error": (result.stderr or result.stdout).strip().splitlines()[-1:] or ["no answer"], **move}
    try:
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        found = {}
    remember_public(system, name, found.get("public", ""), found.get("fqdn"), found.get("admin_names"), bool(found.get("mailcow")))
    # Why Harbor must stay there, for Remove: sites of its own, or SQL connections here that reach it
    found = {"name": name, **{key: entry[key] for key in ("host", "user", "port")}, "member": bool(entry.get("member")), "no_web": bool(entry.get("no_web")), "closed": bool(entry.get("closed")), "sql_closed": bool(entry.get("sql_closed")), "no_sql": bool(entry.get("no_sql")), "reachable": True, **judged(found),
             "keep_harbor": uninstall_blockers(system, name, entry, found), **move}
    # A mail server: mailcow there, and whether it is the one Mail uses
    found["mail"] = bool(entry.get("mail"))
    # The members it was set up for (Set up Harbor's mail): None where it never was
    found["mail_set_up"] = entry.get("mail_set_up")
    # Nothing on it yet: its card offers Set up (a new Harbor, another server moved there, or a mail server). One with
    # mailcow is a mail server, not empty
    found["empty"] = empty(found) and name not in known and not found.get("mailcow")
    return found


def trust_key(system, name):
    """harbor servers trust-key NAME: a server whose SSH host key changed (set up again, or new keys from cloud-init) is
    trusted with the key it shows now. Where another server copies to it (a move), that one forgets the old key too"""
    from harbor.server.server_move import Side, moves
    entry = server(system, name)
    move = moves(system).get(name)
    source = move["from"] if move and move.get("state") != "finished" else ""
    system.plan([*([f"Forget its old key on {source}"] if source else []), f"Trust the key {name} shows now"])
    if source:
        system.step(f"Forget its old key on {source}")
        Side(system, source).run(f"for f in {KNOWN_HOSTS} /root/.ssh/known_hosts /var/lib/harbor-move/ssh/known_hosts; do [ -f \"$f\" ] && ssh-keygen -f \"$f\" -R {shlex.quote(entry['host'])} "
                                 f">/dev/null 2>&1; true; done")
    system.step(f"Trust the key {name} shows now")
    forget_host_key(system, entry["host"], entry["port"])
    if not remote(system, entry, "true", check=False).ok:
        raise Stop(f"{name} does not let Harbor in with its key: put Harbor's key there again.")
    system.say(f"{name}'s new host key is trusted.")


def remember_public(system, name, public, fqdn=None, admin_names=None, mailcow=None):
    """The server's public address, kept with it: DNS for a site there is checked against it (its own may be internal).
    And its full name, when it has one with a domain ("" when not, so it is not asked again)"""
    found = servers(system)
    if name not in found:
        return
    entry = dict(found[name])
    if public and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}", public):
        entry["public"] = public
    if fqdn is not None:
        entry["fqdn"] = fqdn if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", fqdn or "") else ""
    if mailcow is not None:
        # mailcow there: a mail server, never offered for a site or an environment
        if mailcow:
            entry["mailcow"] = True
        else:
            entry.pop("mailcow", None)
    if admin_names is not None:
        # admin.<name>: the names under which its sites can be reached for a test
        entry["names"] = [item[len("admin."):] for item in admin_names if re.fullmatch(r"admin(?:\.[a-z0-9-]+){2,}", item)]
    if entry != found[name]:
        found[name] = entry
        write_json(system.path(SERVERS), found)


def rollback(system, name, release=""):
    """The other server goes back to an earlier release kept there (harbor self rollback there): the one named, or the
    one installed before the one in use"""
    entry = server(system, name)
    found = status(system, name)
    if not found["reachable"]:
        raise Stop(f"{name} does not answer: {' '.join(found['error'])}")
    if not found.get("rollback"):
        raise Stop(f"{name} has no earlier release of VNS Harbor to go back to.")
    # An older Harbor there says only the one before (rollback), not every one kept (rollbacks)
    kept = found.get("rollbacks") or [found["rollback"]]
    chosen = next((item for item in kept if item["name"] == release), None) if release else kept[0]
    if not chosen:
        raise Stop(f"{release} is not an earlier release kept on {name}: {', '.join(item['name'] for item in kept)}.")
    system.plan([f"Roll {name} back to Harbor {chosen['name']}"])
    system.step(f"Roll {name} back to Harbor {chosen['name']}")
    remote(system, entry, f"python3 /opt/harbor/current/bin/harbor self rollback {shlex.quote(chosen['name'])}", capture=False)
    system.say(f"{name} runs Harbor {chosen['name']} again.")


def install(system, name, after_update=True):
    """This server's Harbor release on the other server, made current there: an agent, the harbor command. The same
    again updates it. A release that is there already is only made current (a working copy, -dev, is copied again).
    after_update=False leaves out bringing the server up to it (an empty server being set up: it has no Apache yet,
    and harbor server init then sets up what that would)."""
    import os
    from harbor.install.release import CURRENT, RELEASES
    entry = server(system, name)
    here = system.path(CURRENT)
    if not os.path.islink(here):
        raise Stop("This server runs no Harbor release to install there (harbor self install).")
    release = os.path.basename(os.readlink(here))
    found = status(system, name)
    if not found["reachable"]:
        raise Stop(f"{name} does not answer: {' '.join(found['error'])}")
    if not found["compatible"]:
        raise Stop(f"{name} cannot run Harbor: " + "; ".join(found["problems"]))
    there = f"{RELEASES}/{release}"
    copy = release.endswith("-dev") or not remote(system, entry, f"test -d {there}", check=False).ok
    system.plan([*([f"Copy Harbor {release} to {name}"] if copy else []), f"Use Harbor {release} on {name}",
                 *([f"Bring {name} up to Harbor {release}"] if after_update else [])])
    if copy:
        system.step(f"Copy Harbor {release} to {name}")
        if not remote(system, entry, "command -v rsync", check=False).ok:
            remote(system, entry, "env DEBIAN_FRONTEND=noninteractive apt-get install -y -q rsync")
        remote(system, entry, f"mkdir -p {RELEASES}")
        shell = " ".join(ssh(entry))
        system.run("rsync", "-a", "--delete", "-e", shell, f"{system.path(there)}/", f"{entry['user']}@{entry['host']}:{RELEASES}/.{release}.new/",
                   capture=True)
        remote(system, entry, f"sh -c 'rm -rf {there} && mv {RELEASES}/.{release}.new {there}'")
    system.step(f"Use Harbor {release} on {name}")
    remote(system, entry, f"python3 {there}/bin/harbor self use {release}", capture=False)
    # Then the server is brought up to the release, as an update there does: its sites, its admin, and the old
    # installation removed when nothing uses it
    if after_update:
        system.step(f"Bring {name} up to Harbor {release}")
        remote(system, entry, f"python3 {CURRENT}/bin/harbor self after-update", capture=False)
    system.say(f"{name} runs Harbor {release}.")


# A server that hosts no sites (a SQL Server's, say): no site is made there, nor an environment of one elsewhere, and
# its users have no Web Server there. One that keeps its sites (closed) runs and shows the sites it has, and takes no
# new one: no new site, environment, copy or import lands there. On the server itself a marker its admin reads; in each
# Servers that knows it, a flag on its entry, so the dialogs that choose a server leave it out
NO_WEB = "/var/lib/harbor/no-web"
CLOSED = "/var/lib/harbor/no-new-sites"
WEB_STATES = ("on", "closed", "off")


def web_state(system):
    """Whether this server hosts sites: on, closed (keeps its sites, takes no new one) or off"""
    return "off" if system.path(NO_WEB).exists() else "closed" if system.path(CLOSED).exists() else "on"


def hosts_sites(system):
    """Whether this server hosts sites (it does unless it was set not to)"""
    return web_state(system) != "off"


def set_hosts_sites(system, state):
    """This server set to host sites (on), keep those it has and take no new one (closed), or host none (off): its
    admin makes none then, and with none its Web Server is off in its menu"""
    if state not in WEB_STATES:
        raise Stop(f"Choose {', '.join(WEB_STATES)}.")
    for path, wanted in ((NO_WEB, state == "off"), (CLOSED, state == "closed")):
        marker = system.path(path)
        if wanted:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(f"This server {'hosts no sites' if state == 'off' else 'takes no new sites'} (Harbor: harbor server web on to change it).\n")
        else:
            marker.unlink(missing_ok=True)
    system.say({"on": "This server hosts sites.", "closed": "This server keeps its sites and takes no new one.",
                "off": "This server hosts no sites: none is made here."}[state])


def entry_web_state(entry):
    """A server in Servers: on, closed or off, as its entry is marked"""
    return "off" if entry.get("no_web") else "closed" if entry.get("closed") else "on"


def set_entry_web(system, name, state):
    """A server in Servers marked as hosting sites (on), keeping its own (closed), or hosting none (off), here"""
    if state not in WEB_STATES:
        raise Stop(f"Choose {', '.join(WEB_STATES)}.")
    found = read_json(system.path(SERVERS)) or {}
    if name not in found:
        raise Stop(f"No server {name}.")
    entry = {key: value for key, value in found[name].items() if key not in ("no_web", "closed")}
    found[name] = {**entry, **({"no_web": True} if state == "off" else {"closed": True} if state == "closed" else {})}
    write_json(system.path(SERVERS), found)


# A server's SQL Server (Microsoft SQL Server and PostgreSQL) that keeps its databases and takes no new one from a
# conversion, a move or a copy: a database never ends up on a server it does not belong on. On the server itself a
# marker its admin reads; in each Servers that knows it, a flag on its entry (sql_closed). Create database on its SQL
# Server page is still there: one made by hand is meant to be there. One that hosts no databases (off, as a master that
# is no SQL server) takes none either, and its SQL Server part is not shown on its own page (a master's Software)
SQL_CLOSED = "/var/lib/harbor/no-new-databases"
NO_SQL = "/var/lib/harbor/no-sql"
SQL_STATES = ("on", "closed", "off")


def sql_state(system):
    """Whether this server's SQL Server takes new databases (on), keeps its own only (closed) or hosts none (off)"""
    return "off" if system.path(NO_SQL).exists() else "closed" if system.path(SQL_CLOSED).exists() else "on"


def set_sql_state(system, state):
    if state not in SQL_STATES:
        raise Stop(f"Choose {', '.join(SQL_STATES)}.")
    # Off takes no new database either: both markers, so what reads the older one alone (Convert) refuses it too
    for path, wanted, text in ((SQL_CLOSED, state in ("closed", "off"), "This server's SQL Server takes no new database from Convert, Move or Copy"),
                               (NO_SQL, state == "off", "This server hosts no databases")):
        marker = system.path(path)
        if wanted:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(f"{text} (Harbor: harbor server sql on to change it).\n")
        else:
            marker.unlink(missing_ok=True)
    system.say({"on": "This server's SQL Server takes new databases.",
                "closed": "This server's SQL Server keeps its databases: none is converted, moved or copied here.",
                "off": "This server hosts no databases: none is converted, moved or copied here."}[state])


def entry_sql_state(entry):
    """A server in Servers: on, closed or off, as its entry is marked"""
    return "off" if entry.get("no_sql") else "closed" if entry.get("sql_closed") else "on"


def set_entry_sql(system, name, state):
    """A server in Servers marked as taking new databases (on), keeping its own (closed) or hosting none (off: closed
    too, so what reads sql_closed alone refuses it), here"""
    if state not in SQL_STATES:
        raise Stop(f"Choose {', '.join(SQL_STATES)}.")
    found = read_json(system.path(SERVERS)) or {}
    if name not in found:
        raise Stop(f"No server {name}.")
    entry = {key: value for key, value in found[name].items() if key not in ("sql_closed", "no_sql")}
    found[name] = {**entry, **({"sql_closed": True} if state in ("closed", "off") else {}), **({"no_sql": True} if state == "off" else {})}
    write_json(system.path(SERVERS), found)
