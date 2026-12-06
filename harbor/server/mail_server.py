"""A mail server in Servers: mailcow (mailcow-dockerized) set up on an empty server, or found on one added, and the two
files that say who may send mail through it without logging in. Harbor reaches it as any server in Servers, with its
own SSH key: from inside to a mail server in a DMZ, never the other way.

  harbor servers mail-setup NAME --hostname mail.example.com [--tz Europe/Copenhagen] [--network CIDR[=label] ...]
  harbor servers mail-relay NAME                      what the files say, as JSON
  harbor servers mail-relay NAME --set                new networks or files as JSON on stdin; postfix and rspamd restarted

The relay networks are in both files, the same: Postfix's mynetworks (extra.cf) lets them send without a login, and
Rspamd's local_addrs (options.inc) does not score them as strangers. mailcow's own networks (loopback, link-local and
its Docker network) are always in both and never shown to be taken out.
"""
import ipaddress
import json
import re
import secrets
import shlex
import time

from harbor.core.system import Stop

MAILCOW = "/opt/mailcow-dockerized"
EXTRA = f"{MAILCOW}/data/conf/postfix/extra.cf"
OPTIONS = f"{MAILCOW}/data/conf/rspamd/override.d/options.inc"
REPOSITORY = "https://github.com/mailcow/mailcow-dockerized"
# The server's own name with a subdomain (mail.example.com): mailcow's set-up asks before it takes one without
HOSTNAME = re.compile(r"(?=.{5,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?){2,}")
TIMEZONE = re.compile(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2}")
LABEL = re.compile(r"[^\n\r\t\"]{0,60}")


# ---- the networks

def clean_network(text):
    """A network as Harbor keeps it (203.0.113.0/24, 2001:db8::/32, an address alone as /32 or /128); ValueError for
    what is not one, or one that is everyone (an open relay)"""
    text = str(text or "").strip().strip("[]").replace("]/", "/")
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise ValueError(f"{text or 'Nothing'} is not a network: give an address, or one with its prefix (203.0.113.0/24).") from None
    if network.prefixlen == 0:
        raise ValueError("Everyone may not send through it without a login: that is an open relay.")
    return network.with_prefixlen


def base_networks(conf=""):
    """mailcow's own networks: loopback, link-local and its Docker network, as mailcow.conf has it"""
    ipv4 = re.search(r"(?m)^IPV4_NETWORK=([0-9.]+)\s*$", conf or "")
    ipv6 = re.search(r"(?m)^IPV6_NETWORK=(\S+)\s*$", conf or "")
    return ["127.0.0.0/8", "::ffff:127.0.0.0/104", "::1/128", "fe80::/10", f"{ipv4[1] if ipv4 else '172.22.1'}.0/24",
            clean_network(ipv6[1]) if ipv6 else "fd4d:6169:6c63:6f77::/64"]


def postfix_form(network):
    """IPv6 in brackets, as Postfix writes it ([2001:db8::]/32)"""
    address, _, length = network.partition("/")
    return f"[{address}]/{length}" if ":" in address else network


def networks_in_extra(text):
    """The networks of the mynetworks line in extra.cf, as Harbor writes them; [] without one"""
    match = re.search(r"(?m)^\s*mynetworks\s*=\s*(.*)$", text or "")
    found = []
    for part in re.split(r"[\s,]+", match[1].strip()) if match else []:
        try:
            found.append(clean_network(part))
        except ValueError:
            continue
    return found


def networks_in_options(text):
    match = re.search(r"(?m)^\s*local_addrs\s*=\s*\[(.*)\]\s*;?\s*$", text or "")
    found = []
    for part in re.split(r"[\s,]+", match[1]) if match else []:
        part = part.strip().strip("\"'")
        try:
            found.append(clean_network(part))
        except ValueError:
            continue
    return found


def with_networks(extra, options, networks, base):
    """The two files with these networks after mailcow's own (the same in both), all else in them kept as it is"""
    every = list(dict.fromkeys([*base, *networks]))
    line = "mynetworks=" + " ".join(postfix_form(item) for item in every)
    if re.search(r"(?m)^\s*mynetworks\s*=", extra or ""):
        extra = re.sub(r"(?m)^\s*mynetworks\s*=.*$", lambda _match: line, extra)
    else:
        extra = (extra or "").rstrip("\n") + ("\n" if (extra or "").strip() else "") + line + "\n"
    addresses = "local_addrs = [" + ", ".join(every) + "];"
    if re.search(r"(?m)^\s*local_addrs\s*=", options or ""):
        options = re.sub(r"(?m)^\s*local_addrs\s*=.*$", lambda _match: addresses, options)
    else:
        options = (options or "").rstrip("\n") + ("\n" if (options or "").strip() else "") + addresses + "\n"
    return extra, options


# ---- on the server

def _entry(system, name):
    from harbor.server.servers import server
    return server(system, name)


def _run(system, entry, command, input=None, check=True):
    from harbor.server.servers import remote
    return remote(system, entry, command, input=input, check=check)


def _read(system, entry, path):
    result = _run(system, entry, f"cat {shlex.quote(path)} 2>/dev/null || true")
    return result.stdout


def _write(system, entry, path, text):
    folder = path.rsplit("/", 1)[0]
    _run(system, entry, f"mkdir -p {shlex.quote(folder)} && cat > {shlex.quote(path)}.harbor-new && mv {shlex.quote(path)}.harbor-new {shlex.quote(path)}",
         input=text)


def found(system, entry):
    """Whether mailcow is on the server, and its version: {"mailcow": bool, "version": "2026-11a"}"""
    result = _run(system, entry, f"test -f {MAILCOW}/mailcow.conf && (cd {MAILCOW} && git describe --tags --abbrev=0 2>/dev/null || echo yes)", check=False)
    version = result.stdout.strip().splitlines()[-1] if result.ok and result.stdout.strip() else ""
    return {"mailcow": bool(version), "version": "" if version == "yes" else version}


def relay(system, name):
    """What the two files say: mailcow's own networks, the others (in mynetworks), whether the two lists differ, and
    the files themselves"""
    entry = _entry(system, name)
    conf = _read(system, entry, f"{MAILCOW}/mailcow.conf")
    if not conf:
        raise Stop(f"{name} has no mailcow ({MAILCOW}/mailcow.conf).")
    extra, options = _read(system, entry, EXTRA), _read(system, entry, OPTIONS)
    base = base_networks(conf)
    postfix, rspamd = networks_in_extra(extra), networks_in_options(options)
    others = [item for item in postfix if item not in base]
    return {"base": base, "networks": others, "differ": sorted(set(postfix) ^ set(rspamd)), "extra": extra, "options": options}


def set_relay(system, name, networks=None, extra=None, options=None, planned=True):
    """New networks (written in both files), or the files as given: the old kept as .harbor-bak, postfix and rspamd
    restarted, and put back when postfix does not start with them. planned=False: a step of another command's, which
    planned its own steps"""
    entry = _entry(system, name)
    now = relay(system, name)
    if networks is not None:
        cleaned = list(dict.fromkeys(clean_network(item) for item in networks))
        extra, options = with_networks(extra if extra is not None else now["extra"], options if options is not None else now["options"], cleaned, now["base"])
    extra = now["extra"] if extra is None else extra
    options = now["options"] if options is None else options
    for text, what in ((extra, "extra.cf"), (options, "options.inc")):
        if len(text) > 200_000 or "\x00" in text:
            raise Stop(f"{what} is not a file Harbor writes.")
    # Never an open relay, whatever was typed in the files themselves
    for network in networks_in_extra(extra):
        if network.endswith("/0"):
            raise Stop("mynetworks may not hold everyone (/0): that is an open relay.")
    # Its own steps, or lines said within another command's step
    step = system.step if planned else system.say
    if planned:
        system.plan([f"Keep the files as they are on {name}", f"Write the new files on {name}", "Restart postfix and rspamd", "Check that postfix runs"])
    step(f"Keep the files as they are on {name}")
    for path in (EXTRA, OPTIONS):
        _run(system, entry, f"test -f {path} && cp -p {path} {path}.harbor-bak || true")
    step(f"Write the new files on {name}")
    _write(system, entry, EXTRA, extra)
    _write(system, entry, OPTIONS, options)
    step("Restart postfix and rspamd")
    _run(system, entry, f"cd {MAILCOW} && docker compose restart postfix-mailcow rspamd-mailcow >/dev/null")
    step("Check that postfix runs")
    time.sleep(5)
    fatal = _run(system, entry, f"cd {MAILCOW} && docker compose logs --since 1m postfix-mailcow 2>&1 | grep -i fatal | tail -3", check=False).stdout.strip()
    if fatal:
        for path in (EXTRA, OPTIONS):
            _run(system, entry, f"test -f {path}.harbor-bak && cp -p {path}.harbor-bak {path} || true")
        _run(system, entry, f"cd {MAILCOW} && docker compose restart postfix-mailcow rspamd-mailcow >/dev/null", check=False)
        raise Stop(f"Postfix did not take the new files, so the old ones are back: {fatal.splitlines()[-1]}")
    system.say(f"The relay of {name} is saved: postfix and rspamd run with it.")


# ---- set up on an empty server

DOCKER = r"""
set -e
export DEBIAN_FRONTEND=noninteractive
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  apt-get update -q
  apt-get install -yq ca-certificates curl git
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  printf 'Types: deb\nURIs: https://download.docker.com/linux/ubuntu\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
    "$VERSION_CODENAME" "$(dpkg --print-architecture)" > /etc/apt/sources.list.d/docker.sources
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker containerd
fi
command -v git >/dev/null || apt-get install -yq git
"""


def harbor_addresses(system, entry):
    """Where Harbor's calls come from as the mail server sees them: the address its SSH login comes from (inside to a
    DMZ: this server's own), and this server's public one (the API is asked by the mail server's public name)"""
    seen = _run(system, entry, "echo ${SSH_CLIENT%% *}", check=False).stdout.strip()
    addresses = [seen] if re.fullmatch(r"[0-9a-fA-F.:]+", seen or "") else []
    try:
        import urllib.request
        with urllib.request.urlopen("https://api.ipify.org", timeout=5) as response:
            public = response.read(64).decode().strip()
        if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}", public):
            addresses.append(public)
    except OSError:
        pass
    return list(dict.fromkeys(addresses))


def new_key():
    """An API key as mailcow makes them: five groups of six letters and digits"""
    alphabet = "ABCDEF0123456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(6)) for _ in range(5))


def _sql():
    """mailcow's database, a statement on stdin"""
    return f"cd {MAILCOW} && docker compose exec -T mysql-mailcow sh -c 'mysql -N -u root -p\"$MYSQL_ROOT_PASSWORD\" mailcow' 2>/dev/null"


def harbor_key(system, entry):
    """An API key Harbor may use, from its own addresses: mailcow's read and write key when it has one (Harbor's
    addresses added to those it may be used from, unless it is open to all), else a new one of Harbor's own"""
    allow = harbor_addresses(system, entry)
    if not allow:
        raise Stop("Harbor's own address could not be told, so its API key would let no one in.")
    rows = _run(system, entry, _sql(), input="SELECT api_key, allow_from, skip_ip_check FROM api WHERE access = 'rw' AND active = 1 LIMIT 1;",
                check=False).stdout
    row = (rows.strip().splitlines() or [""])[0].split("\t")
    if len(row) == 3 and re.fullmatch(r"[0-9A-Fa-f-]{10,64}", row[0]):
        key, given, open_to_all = row
        if open_to_all.strip() != "1":
            known = [item.strip() for item in re.split(r"[,\s]+", given) if item.strip() and item.strip() != "NULL"]
            wanted = list(dict.fromkeys([*known, *allow]))
            if wanted != known and all(re.fullmatch(r"[0-9A-Fa-f.:/]+", item) for item in wanted):
                _run(system, entry, _sql(), input=f"UPDATE api SET allow_from = '{','.join(wanted)}' WHERE api_key = '{key}';")
        return key
    key = new_key()
    _run(system, entry, _sql(), input=(f"INSERT INTO api (api_key, allow_from, skip_ip_check, access, active, description) "
                                       f"VALUES ('{key}', '{','.join(allow)}', 0, 'rw', 1, 'Harbor');"))
    return key


def setup(system, name, hostname, timezone="Europe/Copenhagen", networks=(), labels=None, admin_password=""):
    """mailcow on an empty server in Servers: Docker, mailcow at its hostname, the relay networks given, an API key of
    Harbor's own (read and write, from Harbor's addresses only, described as Harbor), and Mail set to use it"""
    from harbor.server.servers import servers, write_json, SERVERS
    if not HOSTNAME.fullmatch(hostname or ""):
        raise Stop("Give the mail server's own name, such as mail.example.com: not the mail domain.")
    if not TIMEZONE.fullmatch(timezone or ""):
        raise Stop("Give the time zone, such as Europe/Copenhagen.")
    if not 10 <= len(admin_password or "") <= 128 or "\n" in admin_password:
        raise Stop("Give mailcow's admin a password of 10 to 128 characters: never its default.")
    cleaned = list(dict.fromkeys(clean_network(item) for item in networks))
    entry = _entry(system, name)
    if found(system, entry)["mailcow"]:
        raise Stop(f"{name} has mailcow already: add it to Mail instead.")
    system.plan([f"Install Docker on {name}", "Get mailcow", f"Configure mailcow as {hostname}", "Write who may send without a login",
                 "Start mailcow (this takes a while)", "Wait for mailcow to answer", "Set the admin's password", "Give Harbor an API key", "Use it under Mail", *CONNECT_STEPS])
    system.step(f"Install Docker on {name}")
    _run(system, entry, "bash -s", input=DOCKER)
    system.step("Get mailcow")
    _run(system, entry, f"test -d {MAILCOW}/.git || git clone -q {REPOSITORY} {MAILCOW}")
    system.step(f"Configure mailcow as {hostname}")
    # generate_config.sh asks nothing when each answer is given: the name, the time zone, ClamAV, the stable branch
    _run(system, entry, f"cd {MAILCOW} && MAILCOW_HOSTNAME={shlex.quote(hostname)} MAILCOW_TZ={shlex.quote(timezone)} MAILCOW_BRANCH=master "
                        f"SKIP_CLAMD=$(awk '/MemTotal/ {{print ($2 <= 2621440) ? \"y\" : \"n\"}}' /proc/meminfo) ./generate_config.sh </dev/null >/dev/null")
    system.step("Write who may send without a login")
    conf = _read(system, entry, f"{MAILCOW}/mailcow.conf")
    extra, options = with_networks(f"myhostname = {hostname}\n", "", cleaned, base_networks(conf))
    _write(system, entry, EXTRA, extra)
    _write(system, entry, OPTIONS, options)
    system.step("Start mailcow (this takes a while)")
    _run(system, entry, f"cd {MAILCOW} && docker compose pull -q && docker compose up -d --quiet-pull >/dev/null 2>&1")
    system.step("Wait for mailcow to answer")
    sql = _sql()
    for _ in range(90):
        if _run(system, entry, sql, input="SELECT COUNT(*) FROM api;", check=False).ok:
            break
        time.sleep(10)
    else:
        raise Stop("mailcow did not come up within 15 minutes: see docker compose logs on the server.")
    system.step("Set the admin's password")
    # Hashed by mailcow's own Dovecot, the password read from stdin, never on a command line
    hashed = _run(system, entry, f"cd {MAILCOW} && docker compose exec -T dovecot-mailcow sh -c 'read -r p; doveadm pw -s BLF-CRYPT -p \"$p\"'",
                  input=admin_password + "\n").stdout.strip()
    if not re.fullmatch(r"\{BLF-CRYPT\}\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}", hashed):
        raise Stop("mailcow's admin password could not be set: its login is still the default, admin / moohoo. Change it at once.")
    _run(system, entry, sql, input=f"UPDATE admin SET password = '{hashed}' WHERE username = 'admin';")
    system.step("Give Harbor an API key")
    key = harbor_key(system, entry)
    system.step("Use it under Mail")
    known = servers(system)
    known[name] = {**known[name], "mail": True}
    write_json(system.path(SERVERS), known)
    mail(system, name, hostname, key, labels or {}, entry["host"], pin_of(system, entry))
    connect(system, name, hostname)
    system.say(f"mailcow runs on {name} as {hostname}, and Mail uses it. Its own admin: https://{hostname}/admin, user admin with the password given.")


def mail(system, name, hostname, key, labels, address="", pin=""):
    """Mail set to use the mailcow on this server (the admin's /etc/harbor/secrets/mailcow.json), its relay labels kept"""
    # Its own address and certificate too: reached by them until DNS points its name there
    settings = {"host": hostname, "key": key, "server": name, **({"labels": labels} if labels else {}), **({"address": address} if address else {}),
                **({"pins": [pin]} if pin else {})}
    _mailcow_settings().save(settings)


def pin_of(system, entry):
    """The SHA-256 of mailcow's certificate on the server, read over SSH: Mail reaches it by that at its own address
    before DNS points its name there"""
    result = _run(system, entry, f"openssl x509 -in {MAILCOW}/data/assets/ssl/cert.pem -outform DER | sha256sum", check=False)
    found = (result.stdout.split() or [""])[0]
    return found if re.fullmatch(r"[0-9a-f]{64}", found) else ""


def _mailcow_settings():
    import importlib.util
    from harbor.core.paths import LIB
    spec = importlib.util.spec_from_file_location("vns_mailcow_link", LIB / "mailcow.py")
    mailcow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mailcow)
    return mailcow


def link(system, name):
    """A server in Servers that runs mailcow made the one Mail uses (its relay edited here): marked in Servers, and
    named in Mail's settings. Mail without a mailcow yet gets this one's: its name from mailcow.conf, and an API key
    read or made over SSH (harbor_key)"""
    from harbor.server.servers import servers, write_json, SERVERS
    entry = _entry(system, name)
    if not found(system, entry)["mailcow"]:
        raise Stop(f"{name} has no mailcow ({MAILCOW}).")
    system.plan(["Use it under Mail", *CONNECT_STEPS])
    system.step("Use it under Mail")
    mailcow = _mailcow_settings()
    settings = mailcow.load()
    if not settings:
        hostname = re.search(r"(?m)^MAILCOW_HOSTNAME=([^\s#]+)", _read(system, entry, f"{MAILCOW}/mailcow.conf"))
        if not hostname or not HOSTNAME.fullmatch(hostname[1].strip("'\"").lower()):
            raise Stop(f"mailcow on {name} has no name in its mailcow.conf (MAILCOW_HOSTNAME): set its address and API key under Mail instead.")
        settings = {"host": hostname[1].strip("'\"").lower(), "key": harbor_key(system, entry)}
    known = servers(system)
    for other, item in known.items():
        if isinstance(item, dict) and other != name and item.get("mail"):
            known[other] = {key: value for key, value in item.items() if key != "mail"}
    known[name] = {**known[name], "mail": True}
    write_json(system.path(SERVERS), known)
    pin = pin_of(system, entry)
    mailcow.save({**settings, "server": name, "address": entry["host"], **({"pins": [pin]} if pin else {})})
    connect(system, name, settings["host"])
    system.say(f"Mail's mailcow ({settings['host']}) runs on {name}: its relay is edited under Mail.")


# ---- the mail server made ready for Harbor's own servers

def _site_report():
    import importlib.util
    from harbor.core.paths import LIB
    spec = importlib.util.spec_from_file_location("vns_mail_site_report", LIB / "site_report.py")
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    return report


def harbor_mail(hostname):
    """Harbor's own mail through the mail server, as its servers send it: its name, STARTTLS without a login (they are
    in its relay), from harbor@ the domain it is named in"""
    return {"host": hostname, "port": 587, "security": "starttls", "user": "", "password": "",
            "sender": "harbor@" + hostname.split(".", 1)[1], "to": []}


CONNECT_STEPS = ["Name it in the servers' /etc/hosts", "Let Harbor's servers send through it", "Send Harbor's mail through it"]


def connect(system, name, hostname=None):
    """The mail server made ready for every server in Harbor: its name at its internal address in the members' (and
    this server's) /etc/hosts, so their mail goes straight to it from their own address and not round through the
    router's public one; their addresses in its relay where they are not yet; and Harbor's mail (Notifications) sent
    through it where no mail server is set up yet, the members told so. Nothing set up already is changed."""
    import ipaddress
    from harbor.server import master
    entry = _entry(system, name)
    if not hostname:
        found_name = re.search(r"(?m)^MAILCOW_HOSTNAME=([^\s#]+)", _read(system, entry, f"{MAILCOW}/mailcow.conf"))
        hostname = found_name[1].strip("'\"").lower() if found_name else ""
    if not HOSTNAME.fullmatch(hostname or ""):
        raise Stop(f"mailcow on {name} has no name in its mailcow.conf (MAILCOW_HOSTNAME).")
    system.step("Name it in the servers' /etc/hosts")
    address = master.reached_at(entry["host"])
    if not master.IPV4.fullmatch(address):
        system.warn(f"{name} is reached at {entry['host']}, not an IPv4 address: its name is not put in /etc/hosts.")
    elif master.keep_name(system, address, [hostname]):
        system.say(f"{hostname} is {address} on every server now.")
    else:
        system.say(f"{hostname} at {address} is kept among the other names: it is written once the members' names are kept (Servers, The members' names).")
    system.step("Let Harbor's servers send through it")
    members = master.members(system)
    # This server as the mail server sees it: the address its SSH login comes from
    seen = _run(system, entry, "echo ${SSH_CLIENT%% *}", check=False).stdout.strip()
    wanted = {"this server": [seen]}
    for member, item in members.items():
        wanted[member] = [master.reached_at(item.get("host", ""))]
    now = relay(system, name)
    held = [ipaddress.ip_network(item, strict=False) for item in now["networks"] + now["base"]]
    missing = {}
    for server, addresses in wanted.items():
        for each in addresses:
            try:
                ip = ipaddress.ip_address(each)
            except ValueError:
                continue
            if not any(ip.version == network.version and ip in network for network in held):
                missing[clean_network(each)] = server
    if missing:
        mailcow = _mailcow_settings()
        settings = mailcow.load()
        if settings:
            mailcow.save({**settings, "labels": {**settings.get("labels", {}), **missing}})
        set_relay(system, name, now["networks"] + list(missing), planned=False)
        system.say("Added to its relay: " + ", ".join(f"{network} ({server})" for network, server in missing.items()))
    else:
        system.say("Every server in Harbor may send through it already.")
    system.step("Send Harbor's mail through it")
    report = _site_report()
    current = report.load_mail()
    if current.get("host") and current["host"] != hostname:
        system.say(f"Harbor's mail goes through {current['host']}: Notifications, Mail server changes it to {hostname}.")
        return
    if not current.get("host"):
        current = harbor_mail(hostname)
        report.save_mail(current)
        system.say(f"Harbor's mail goes through {hostname} now, from {current['sender']}.")
    else:
        system.say(f"Harbor's mail goes through {hostname} already.")
    for member, item in members.items():
        try:
            answer = master.ask(system, member, item, "PUT", "/api/notifications/inherit", body={"mail": current})
            if answer.get("status") != 200:
                system.warn(f"{member} did not take the mail server: {(answer.get('body') or {}).get('error') or answer.get('status')}")
        except Stop as error:
            system.warn(f"{member} did not take the mail server: {error}")


# ---- how the server is (Mail's Status)

# Run on the server as python3 -c, with lib/server_health.py on stdin: nothing is installed or kept there
HEALTH_DRIVER = """
import json, sys
health = {"__name__": "vns_health"}
exec(compile(sys.stdin.read(), "server_health.py", "exec"), health)
with open("/proc/uptime") as stream:
    uptime = int(float(stream.read().split()[0]))
try:
    updates = health["updates"]()
except Exception:
    updates = None
print(json.dumps({"now": health["sample"](), "updates": updates, "uptime": uptime}))
"""


def health(system, name):
    """How the mail server is now, as Health measures a Harbor server: its memory, swap, load and disks, the OS updates
    waiting (from apt's lists as they are), whether it asks to be restarted, and how long it has run"""
    from harbor.core.paths import LIB
    entry = _entry(system, name)
    result = _run(system, entry, f"python3 -c {shlex.quote(HEALTH_DRIVER)}", input=(LIB / "server_health.py").read_text(), check=False)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Stop(f"{name} could not be measured: {(result.stderr or result.stdout).strip().splitlines()[-1:] or 'no answer'}") from None


# ---- the OS on the mail server: its updates installed, and a restart, as Updates does on a Harbor server

OS_ENV = "export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a"
APT = "apt-get -y -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"


def os_update(system, name, scope):
    """The OS updates installed on the mail server over SSH: the security updates (security) or all of them (all), a
    changed config file kept as it is, apt waiting while unattended-upgrades holds its lock, nothing removed. Docker
    among them restarts mailcow's containers, which start again by themselves"""
    from harbor.server.servers import remote
    if scope not in ("security", "all"):
        raise Stop("Install the security updates or all of them.")
    entry = _entry(system, name)
    steps = ["Finish an update that was stopped", "Read the package lists", "Install the security updates" if scope == "security" else "Install the updates",
             "Read what waits now"]
    system.plan(steps)
    system.step(steps[0])
    # In one shell, so sudo (a login that is not root's) runs it all with its variables
    apt = lambda command: remote(system, entry, "bash -c " + shlex.quote(f"{OS_ENV}; {command}"), capture=False)
    apt("dpkg --force-confdef --force-confold --configure -a")
    system.step(steps[1])
    apt("apt-get -o DPkg::Lock::Timeout=600 update")
    system.step(steps[2])
    names = None
    if scope == "security":
        names = [item["name"] for item in (health(system, name).get("updates") or {}).get("packages", []) if item.get("security")]
        if names:
            apt(f"{APT} install --only-upgrade " + " ".join(shlex.quote(item) for item in names))
    else:
        apt(f"{APT} upgrade --with-new-pkgs")
    system.step(steps[3])
    found = health(system, name).get("updates") or {}
    done = "No security update waited." if names == [] else f"{len(names)} security update{'' if len(names) == 1 else 's'} installed." if names else "The updates are installed."
    left = f" {found.get('count')} update{'' if found.get('count') == 1 else 's'} still wait." if found.get("count") else " Nothing waits now."
    system.say(done + left + (" The server asks to be restarted." if found.get("reboot") else ""))


def reboot(system, name):
    """The mail server restarted: mailcow's containers start again with Docker. Mail sent meanwhile waits at the sender"""
    from harbor.server.servers import remote
    entry = _entry(system, name)
    system.plan([f"Restart {name}", "Wait for it to answer"])
    system.step(f"Restart {name}")
    remote(system, entry, "systemd-run --on-active=2 systemctl reboot >/dev/null", check=False)
    system.step("Wait for it to answer")
    time.sleep(20)
    for _ in range(36):
        if _run(system, entry, "true", check=False).ok:
            system.say(f"{name} is back. mailcow's containers start with Docker: Status shows when they run.")
            return
        time.sleep(5)
    raise Stop(f"{name} did not answer within three minutes of its restart: look at it in Proxmox.")


# ---- mailcow's own update (update.sh), run on its server

def update_check(system, name):
    """Whether mailcow has an update: update.sh --check (0: there is one, 3: none). {available, version}"""
    entry = _entry(system, name)
    if not found(system, entry)["mailcow"]:
        raise Stop(f"{name} has no mailcow ({MAILCOW}).")
    result = _run(system, entry, f"cd {MAILCOW} && ./update.sh --check >/dev/null 2>&1; echo $?", check=False)
    code = (result.stdout.strip().splitlines() or ["99"])[-1]
    if code not in ("0", "3"):
        raise Stop(f"mailcow on {name} could not tell whether it has an update (update.sh --check said {code}).")
    return {"available": code == "0", "version": found(system, entry)["version"]}


def update(system, name):
    """mailcow updated as its own update.sh does it, asking nothing (-f): its code, images and containers. update.sh
    updates itself first at times, and asks to be run again: then it is, once"""
    from harbor.server.servers import remote
    entry = _entry(system, name)
    before = found(system, entry)["version"]
    system.plan(["Look for an update", "Update mailcow (this takes a while)", "Check that mailcow runs"])
    system.step("Look for an update")
    if not update_check(system, name)["available"]:
        system.say(f"mailcow on {name} is up to date ({before}).")
        return
    system.step("Update mailcow (this takes a while)")
    for _ in range(2):
        remote(system, entry, f"cd {MAILCOW} && ./update.sh -f --skip-ping-check", capture=False)
        if not update_check(system, name)["available"]:
            break
    system.step("Check that mailcow runs")
    stopped = _run(system, entry, f"cd {MAILCOW} && docker compose ps -a --format '{{{{.Service}}}} {{{{.State}}}}' | grep -v ' running$' || true").stdout.strip()
    if stopped:
        raise Stop(f"mailcow was updated, but these do not run: {', '.join(line.split()[0] for line in stopped.splitlines())}.")
    after = found(system, entry)["version"]
    system.say(f"mailcow on {name} is updated: {before or 'before'} → {after or 'now'}.")


def main_json(value):
    print(json.dumps(value))
