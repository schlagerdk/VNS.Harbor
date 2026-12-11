"""A mail server in Servers: mailcow (mailcow-dockerized) set up on an empty server, or found on one added, and the two
files that say who may send mail through it without logging in. Harbor reaches it as any server in Servers, with its
own SSH key: from inside to a mail server in a DMZ, never the other way.

  harbor servers mail-setup NAME --hostname mail.example.com [--tz Europe/Copenhagen] [--network CIDR[=label] ...]
  harbor servers mail-relay NAME                      what the files say, as JSON
  harbor servers mail-relay NAME --set                new networks or files as JSON on stdin; postfix and rspamd restarted
  harbor servers mail-loop NAME                       the loop rule's files and Postfix as they are, as JSON
  harbor servers mail-loop NAME --add|--remove DOMAIN a relay domain's loop rule written or taken out; postfix restarted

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
    return {"base": base, "networks": others, "differ": sorted(set(postfix) ^ set(rspamd)), "extra": extra, "options": options,
            "split": split_marked(extra)}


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


# ---- the loop rule: a relay domain's mail that Google sends back for an address that exists nowhere refused
#
# Split delivery: a domain's MX is Google, which sends the addresses it does not know here; mailcow (Relay Non-Local)
# delivers its own mailboxes and sends the rest back to Google by MX. An address that exists nowhere goes round until
# a hop limit. A Postfix header check (custom_loop.pcre, named by header_checks in extra.cf) refuses mail that comes
# back from Google after this server sent it there. Harbor writes the rules from one template, a line per domain, and
# leaves every other line in the file as it is.

LOOP_FILE = f"{MAILCOW}/data/conf/postfix/custom_loop.pcre"
# The same file as Postfix in its container sees it (mailcow mounts data/conf/postfix at /opt/postfix/conf)
LOOP_TABLE = "pcre:/opt/postfix/conf/custom_loop.pcre"
# The other mail server's name as it writes it in its Received header (by …): Google Workspace's by default. One that
# starts with *. stands for every name under it (Microsoft 365: *.mail.protection.outlook.com)
LOOP_BY = "mx.google.com"
# What the sender is told, by default: the enhanced status code (5.x.x) and its words
LOOP_CODE = "5.1.1"
LOOP_TEXT = "Recipient address does not exist"
LOOP_CODE_FORM = re.compile(r"5\.\d{1,3}\.\d{1,3}")
LOOP_TEXT_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,:;'()!?-]{0,199}")
LOOP_STATE = "/var/lib/harbor/mail-loop.json"
# The relays that send part of a domain's mail back to Google
LOOP_RELAYS = ("nonlocal", "relay")
LOOP_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
# A rule in the template's form, its server's, the other server's and its domain's names as escaped in it
LOOP_RULE = re.compile(r"/\^Received: from (?P<host>[a-z0-9\\.-]+) \.\*by (?P<by>(?:\[\^ \]\*\\\.)?[a-z0-9\\.-]+) \.\*for <\[\^>\]\+@(?P<domain>[a-z0-9\\.-]+)>/"
                       r"\s+REJECT\s+(?P<code>5\.\d{1,3}\.\d{1,3})\s+(?P<text>.+)")
# The backups kept of each file, the newest
LOOP_BACKUPS = 10


def _escaped(name):
    return name.replace(".", r"\.")


def loop_by(value):
    """The other mail server's name, checked: a name, or *. and a name for every name under it"""
    value = str(value or "").strip().lower().rstrip(".")
    if not LOOP_DOMAIN.fullmatch(value[2:] if value.startswith("*.") else value):
        raise Stop(f"{value or 'An empty name'} is not a mail server's name, such as mx.google.com or *.mail.protection.outlook.com.")
    return value


def loop_said(code, text):
    """What the sender is told, checked: an enhanced status code of a refusal (5.x.x) and plain words"""
    code, text = str(code or "").strip(), " ".join(str(text or "").split())
    if not LOOP_CODE_FORM.fullmatch(code):
        raise Stop(f"{code or 'An empty code'} is not a code of a refusal, such as 5.1.1.")
    if not LOOP_TEXT_FORM.fullmatch(text):
        raise Stop("Give what the sender is told in plain words, up to 200 characters.")
    return code, text


def loop_rule(domain, host, by=LOOP_BY, code=LOOP_CODE, text=LOOP_TEXT):
    """The template's rule for a domain: mail from the other mail server (by) to one of its addresses, after this server
    (host, the name it says hello with) sent it there, refused with the code and words given"""
    for value in (domain, host):
        if not LOOP_DOMAIN.fullmatch(value or ""):
            raise Stop(f"{value or 'An empty name'} is not a name Harbor writes a rule for.")
    by = loop_by(by)
    code, text = loop_said(code, text)
    pattern = "[^ ]*\\." + _escaped(by[2:]) if by.startswith("*.") else _escaped(by)
    return f"/^Received: from {_escaped(host)} .*by {pattern} .*for <[^>]+@{_escaped(domain)}>/  REJECT {code} {text}"


def _same(a, b):
    return " ".join(a.split()) == " ".join(b.split())


def loop_rules(text):
    """The file's lines that say something, each with its number, and for one written from the template its domain and
    server (else its domain empty: a rule of someone's own, or a comment)"""
    rules = []
    for number, line in enumerate((text or "").splitlines(), 1):
        if not line.strip():
            continue
        item = {"number": number, "line": line, "domain": "", "host": "", "by": "", "code": "", "text": "", "comment": line.lstrip().startswith("#")}
        found = LOOP_RULE.fullmatch(line.strip())
        if found:
            domain, host = found["domain"].replace("\\", ""), found["host"].replace("\\", "")
            by = found["by"]
            by = "*." + by[len("[^ ]*\\."):].replace("\\", "") if by.startswith("[^ ]*\\.") else by.replace("\\", "")
            try:
                same = LOOP_DOMAIN.fullmatch(domain) and LOOP_DOMAIN.fullmatch(host) and _same(line, loop_rule(domain, host, by, found["code"], found["text"]))
            except Stop:
                same = False
            if same:
                item.update(domain=domain, host=host, by=by, code=found["code"], text=" ".join(found["text"].split()))
        rules.append(item)
    return rules


def _setting(text, key):
    """A setting's value in a Postfix file as Postfix reads it: the last line that sets it, with the lines that go on
    from it (they start with a space); None when no line sets it"""
    value = None
    lines = (text or "").splitlines()
    for index, line in enumerate(lines):
        found = re.match(rf"\s*{re.escape(key)}\s*=(.*)$", line) if not line[:1].isspace() else None
        if found:
            parts = [found[1]]
            for more in lines[index + 1:]:
                if not more[:1].isspace() or not more.strip() or more.lstrip().startswith("#"):
                    break
                parts.append(more)
            value = " ".join(part.strip() for part in parts).strip()
    return value


def _tables(value):
    return [part for part in re.split(r"[\s,]+", value or "") if part]


def header_checks(extra):
    """Whether extra.cf has Postfix read the loop rules: on (header_checks names the file), missing (it sets no
    header_checks) or other (it names other tables only)"""
    value = _setting(extra, "header_checks")
    if value is None:
        return {"state": "missing", "value": ""}
    return {"state": "on" if LOOP_TABLE in _tables(value) else "other", "value": value}


# Split delivery's setting kept on the mail server itself, in extra.cf, so every Harbor that uses the server reads
# the same (a member that adds the server again, the master): a comment line, nothing Postfix reads
SPLIT_MARK = "# Harbor: split delivery on (loop protection for relay domains)"


def split_marked(extra):
    """Whether split delivery is on, as the server says: its mark, or extra.cf naming the loop rules"""
    return any(line.strip() == SPLIT_MARK for line in (extra or "").splitlines()) or header_checks(extra)["state"] == "on"


def with_split_mark(extra):
    if any(line.strip() == SPLIT_MARK for line in (extra or "").splitlines()):
        return extra
    lines = (extra or "").rstrip("\n")
    return (lines + "\n" if lines else "") + SPLIT_MARK + "\n"


def without_split_mark(extra):
    kept = [line for line in (extra or "").splitlines() if line.strip() != SPLIT_MARK]
    return "\n".join(kept) + ("\n" if kept else "")


def with_header_checks(extra):
    """extra.cf with header_checks naming the loop rules (and nested_header_checks empty, so a message attached to
    another is not held to them), the rest as it was"""
    lines = (extra or "").rstrip("\n")
    lines = (lines + "\n" if lines else "") + "# Harbor: mail Google sends back for an address that exists nowhere is refused\n"
    lines += f"header_checks = {LOOP_TABLE}\n"
    if _setting(extra, "nested_header_checks") is None:
        lines += "nested_header_checks =\n"
    return lines


def _postfix(system, entry):
    """Postfix as it runs now: its container's state, the header_checks it uses and the name it says hello with"""
    marker = "@@harbor@@"
    command = (f"cd {MAILCOW} && docker compose ps --format '{{{{.State}}}}|{{{{.Status}}}}' postfix-mailcow 2>/dev/null; echo {marker}; "
               f"docker compose exec -T postfix-mailcow postconf -h header_checks 2>/dev/null; echo {marker}; "
               f"docker compose exec -T postfix-mailcow postconf -xh smtp_helo_name 2>/dev/null")
    parts = (_run(system, entry, command, check=False).stdout or "").split(marker)
    parts += [""] * (3 - len(parts))
    state, _, status = parts[0].strip().partition("|")
    uses = parts[1].strip()
    return {"state": state or "unknown", "status": status.strip(), "header_checks": uses, "uses": LOOP_TABLE in _tables(uses), "helo": parts[2].strip()}


def _loop_state(system):
    try:
        found = json.loads(system.path(LOOP_STATE).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _note_change(system, domain, change):
    state = _loop_state(system)
    state[domain] = change
    path = system.path(LOOP_STATE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1) + "\n")


def loop(system, name):
    """What the loop rule is on the mail server, read back: whether extra.cf and Postfix use the file, its lines, the
    name the server says hello with (the rules' server), and Harbor's last change per domain. What a domain's rule
    names (the other mail server, the code and words) is its own: given when it is added"""
    entry = _entry(system, name)
    if not _read(system, entry, f"{MAILCOW}/mailcow.conf"):
        raise Stop(f"{name} has no mailcow ({MAILCOW}/mailcow.conf).")
    extra, rules = _read(system, entry, EXTRA), _read(system, entry, LOOP_FILE)
    exists = _run(system, entry, f"test -f {LOOP_FILE} && echo yes", check=False).stdout.strip() == "yes"
    postfix = _postfix(system, entry)
    helo = postfix.pop("helo") or _setting(extra, "myhostname") or ""
    return {"server": name, "helo": helo, "defaults": {"by": LOOP_BY, "code": LOOP_CODE, "text": LOOP_TEXT}, "header_checks": header_checks(extra), "postfix": postfix,
            "file": {"exists": exists, "path": "data/conf/postfix/custom_loop.pcre"}, "rules": loop_rules(rules), "changes": _loop_state(system)}


def _relay_of(domain):
    """How mailcow takes a domain's mail ("" mailboxes here, else a relay), from its API"""
    mailcow = _mailcow_settings()
    settings = mailcow.load()
    if not settings:
        raise Stop("Mail has no mailcow set up.")
    return mailcow.domain(settings, domain)["relay"]


def set_loop(system, name, domain, add=True, by=LOOP_BY, code=LOOP_CODE, text=LOOP_TEXT):
    """A domain's loop rule added (from the template) or taken out: both files kept first, Postfix restarted and seen to
    run with them, the old put back when it does not. Every step read back, and the outcome kept for the admin"""
    domain = str(domain or "").strip().lower().rstrip(".")
    if not LOOP_DOMAIN.fullmatch(domain):
        raise Stop("Give the domain the rule is for.")
    entry = _entry(system, name)
    by = loop_by(by)
    code, text = loop_said(code, text)
    now = loop(system, name)
    mine = [item for item in now["rules"] if item["domain"] == domain]
    if add:
        # The other mail server sends what it does not know here, and this server sends part of it back: what has no
        # mailbox here (Relay Non-Local) or what has (Relay). Relay All keeps no addresses here to tell from the other's
        if _relay_of(domain) not in LOOP_RELAYS:
            raise Stop(f"{domain} is neither Relay Non-Local nor Relay in mailcow: only a domain whose mail this server sends back in part can loop, so it needs no loop rule.")
        if not now["helo"]:
            raise Stop(f"The name {name} says hello with could not be read, so the rule cannot be written.")
        if now["header_checks"]["state"] == "other":
            raise Stop(f"header_checks in extra.cf names other tables ({now['header_checks']['value']}): Harbor leaves it as it is. "
                       f"Add {LOOP_TABLE} there by hand, or take the line out, and add the rule again.")
        if any((item["host"], item["by"], item["code"], item["text"]) == (now["helo"], by, code, text) for item in mine):
            system.say(f"{domain} has its loop rule already: nothing to change.")
            return
    elif not mine:
        system.say(f"{domain} has no loop rule Harbor wrote: nothing to change.")
        return
    current = _read(system, entry, LOOP_FILE)
    kept = [line for line in current.splitlines() if not any(item["line"] == line for item in mine)]
    if add:
        kept.append(loop_rule(domain, now["helo"], by, code, text))
    rules = "\n".join(kept) + ("\n" if kept else "")
    extra = _read(system, entry, EXTRA)
    new_extra = with_header_checks(extra) if add and now["header_checks"]["state"] == "missing" else extra
    # A rule there already is changed: its lines replaced by the one written now
    verb = ("Change", "Changed") if add and mine else ("Add", "Added") if add else ("Remove", "Removed")
    what = f"{verb[0]} the loop rule of {domain}"
    done = f"{verb[1]} the loop rule of {domain}: postfix restarted and runs with it"
    _change_loop_files(system, entry, name, rules, extra, new_extra, what, done, uses=True if add else None, note=(domain, "add" if add else "remove"))


def _change_loop_files(system, entry, name, rules, extra, new_extra, what, done, uses, note):
    """The loop rules (custom_loop.pcre: rules, None to leave it) and extra.cf (new_extra) written: both files kept
    first, the rules checked as Postfix reads them, postfix restarted and seen to run, and to read the rules (uses True)
    or no longer (uses False; None: either), the old put back when it does not. The outcome kept for the admin under note's key (a domain, or the setting)"""
    key, action = note
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    system.plan([f"Keep the files as they are on {name}", f"Write the new files on {name}", "Check the rules", "Restart postfix", "Check that postfix runs with them"])
    system.step(f"Keep the files as they are on {name}")
    backups = []
    for path in (LOOP_FILE, EXTRA):
        copy = f"{path}.harbor-bak.{stamp}"
        _run(system, entry, f"test -f {path} && cp -p {path} {copy} && echo {copy} || true")
        # The newest kept, the older ones of Harbor's own taken away
        _run(system, entry, f"ls -1t {path}.harbor-bak.* 2>/dev/null | tail -n +{LOOP_BACKUPS + 1} | xargs -r rm -f --", check=False)
        backups.append(f"{path.rsplit('/', 1)[1]}.harbor-bak.{stamp}")
    had = _run(system, entry, f"test -f {LOOP_FILE} && echo yes", check=False).stdout.strip() == "yes"

    def put_back(why):
        system.say(f"Putting the files back as they were: {why}")
        _run(system, entry, f"test -f {LOOP_FILE}.harbor-bak.{stamp} && cp -p {LOOP_FILE}.harbor-bak.{stamp} {LOOP_FILE} || true", check=False)
        if not had:
            _run(system, entry, f"rm -f {LOOP_FILE}", check=False)
        _run(system, entry, f"test -f {EXTRA}.harbor-bak.{stamp} && cp -p {EXTRA}.harbor-bak.{stamp} {EXTRA} || true", check=False)
        _run(system, entry, f"cd {MAILCOW} && docker compose restart postfix-mailcow >/dev/null", check=False)
        _note_change(system, key, {"action": action, "when": int(time.time()), "ok": False, "said": why, "backup": stamp})
        raise Stop(f"{what} did not go through, so the files are back as they were: {why}")

    system.step(f"Write the new files on {name}")
    if rules is not None:
        _write(system, entry, LOOP_FILE, rules)
    if new_extra != extra:
        _write(system, entry, EXTRA, new_extra)
    system.step("Check the rules")
    # Read back as written, and every rule one Postfix can read (postmap says a line it cannot as a warning)
    if (rules is not None and _read(system, entry, LOOP_FILE) != rules) or _read(system, entry, EXTRA) != new_extra:
        put_back("the files did not read back as written")
    if rules is not None or uses:
        said = _run(system, entry, f"cd {MAILCOW} && docker compose exec -T postfix-mailcow postmap -q 'Received: harbor' {LOOP_TABLE} 2>&1", check=False).stdout
        problem = next((line.strip() for line in said.splitlines() if re.search(r"warning|fatal|error", line, re.I)), "")
        if problem:
            put_back(problem)
    system.step("Restart postfix")
    _run(system, entry, f"cd {MAILCOW} && docker compose restart postfix-mailcow >/dev/null")
    system.step("Check that postfix runs with them")
    system.sleep(5)
    fatal = _run(system, entry, f"cd {MAILCOW} && docker compose logs --since 1m postfix-mailcow 2>&1 | grep -i fatal | tail -3", check=False).stdout.strip()
    if fatal:
        put_back(fatal.splitlines()[-1])
    postfix = _postfix(system, entry)
    if postfix["state"] != "running":
        put_back(f"postfix is {postfix['state']} after the restart")
    if uses and not postfix["uses"]:
        put_back(f"Postfix does not read {LOOP_TABLE} (header_checks is {postfix['header_checks'] or 'empty'})")
    if uses is False and postfix["uses"]:
        put_back(f"Postfix still reads {LOOP_TABLE} (header_checks is {postfix['header_checks']})")
    _note_change(system, key, {"action": action, "when": int(time.time()), "ok": True, "said": done, "backup": stamp})
    system.say(f"{done}. The old files are kept as {' and '.join(backups)}.")


def without_header_checks(extra):
    """extra.cf with the loop rules no longer read: the loop table taken out of header_checks (its line, Harbor's comment
    and an empty nested_header_checks with it, where it named that table alone), the rest as it was"""
    lines = (extra or "").splitlines()
    value = _setting(extra, "header_checks")
    if value is None or LOOP_TABLE not in _tables(value):
        return extra
    others = [item for item in _tables(value) if item != LOOP_TABLE]
    kept = []
    skip = False
    for line in lines:
        if skip and line[:1].isspace() and line.strip():
            continue
        skip = False
        if re.match(r"\s*header_checks\s*=", line):
            skip = True
            if others:
                kept.append(f"header_checks = {', '.join(others)}")
            continue
        if not others and (re.fullmatch(r"\s*nested_header_checks\s*=\s*", line) or line.startswith("# Harbor: mail ") and "exists nowhere" in line):
            continue
        kept.append(line)
    return "\n".join(kept) + ("\n" if kept else "")


def set_split(system, name, on):
    """Split delivery's loop protection turned on or off on the mail server, and the setting kept with Mail's. Off:
    extra.cf no longer names custom_loop.pcre (its rules stay in it, for On). On: it names it again where the file has
    rules (without, the first rule added names it). Postfix restarted with the change, the old put back when it fails"""
    entry = _entry(system, name)
    now = loop(system, name)
    extra = _read(system, entry, EXTRA)
    if on:
        if now["header_checks"]["state"] == "other":
            raise Stop(f"header_checks in extra.cf names other tables ({now['header_checks']['value']}): Harbor leaves it as it is. "
                       f"Add {LOOP_TABLE} there by hand, or take the line out, and turn it on again.")
        rules = [item for item in now["rules"] if item["domain"]]
        new_extra = with_split_mark(extra)
        new_extra = with_header_checks(new_extra) if rules and now["header_checks"]["state"] == "missing" else new_extra
    else:
        new_extra = without_split_mark(without_header_checks(extra))
    if new_extra != extra:
        what, done = (("Turn on loop protection", "Loop protection is on: postfix restarted and reads custom_loop.pcre") if on
                      else ("Turn off loop protection", "Loop protection is off: postfix restarted without custom_loop.pcre, its rules kept in it"))
        # On without rules yet: only the mark, so Postfix need not read a table that is not named
        uses = (True if header_checks(new_extra)["state"] == "on" else None) if on else False
        _change_loop_files(system, entry, name, None, extra, new_extra, what, done, uses=uses, note=("", "on" if on else "off"))
    else:
        system.say(f"Loop protection is {'on' if on else 'off'}: nothing to change on {name}.")
    # The setting, with Mail's: the loop protection shown (on) or not under each relay domain
    mailcow = _mailcow_settings()
    settings = mailcow.load()
    if settings:
        if on:
            settings["split_delivery"] = True
        else:
            settings.pop("split_delivery", None)
        mailcow.save(settings)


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
    # Set up for these servers: its card offers it again only once another member is there (Servers)
    from harbor.server.servers import servers, write_json, SERVERS
    known = servers(system)
    if name in known:
        known[name]["mail_set_up"] = sorted(members)
        write_json(system.path(SERVERS), known)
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
    system.plan([f"Reboot {name}", "Wait for it to answer", "Wait for mailcow to answer"])
    system.step(f"Reboot {name}")
    remote(system, entry, "systemd-run --on-active=2 systemctl reboot >/dev/null", check=False)
    system.step("Wait for it to answer")
    time.sleep(20)
    for _ in range(36):
        if _run(system, entry, "true", check=False).ok:
            break
        time.sleep(5)
    else:
        raise Stop(f"{name} did not answer within three minutes of its reboot: look at it in Proxmox.")
    # The server answering is not mailcow answering: its containers start after it, and its API says 502 until they
    # run, which Mail showed when it was said to be back at once (1.0.231)
    system.step("Wait for mailcow to answer")
    for _ in range(60):
        if mailcow_answers(system, entry):
            system.say(f"{name} is back, and mailcow answers.")
            return
        time.sleep(5)
    raise Stop(f"{name} is back, but mailcow has not answered within five minutes: see docker compose ps on the server.")


# Its API over HTTPS on the server itself, at the port mailcow.conf gives it: a code under 500 is mailcow's own answer
MAILCOW_ANSWERS = (f"port=$(sed -n 's/^HTTPS_PORT=//p' {MAILCOW}/mailcow.conf); "
                   "curl -sk -m 5 -o /dev/null -w '%{http_code}' \"https://127.0.0.1:${port:-443}/api/v1/get/status/version\"")


def mailcow_answers(system, entry):
    code = (_run(system, entry, MAILCOW_ANSWERS, check=False).stdout or "").strip()
    return code.isdigit() and 200 <= int(code) < 500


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
