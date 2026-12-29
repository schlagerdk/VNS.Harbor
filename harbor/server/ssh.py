"""Whether root may log in over SSH, and how: with a password or a key (yes), with a key only (prohibit-password), or not
at all (no). Set from Server tools (harbor server ssh-root), in a file of Harbor's own in sshd_config.d, which sshd reads
before the rest of its config: the first value sshd finds is the one it uses.

A password needs PasswordAuthentication too, which a cloud image turns off for everyone: with yes, Harbor's file turns it on
for root alone, and what the others may is left as it is."""
from harbor.core.system import Stop

DROPIN = "/etc/ssh/sshd_config.d/01-harbor-root-login.conf"
MODES = {"yes": "with a password or a key", "prohibit-password": "with a key only", "no": "not at all"}
# "Match all" ends the block, so nothing read after it is root's alone
PASSWORDS = "Match User root\n    PasswordAuthentication yes\nMatch all\n"


def root_login(system):
    """How root may log in now, as sshd has it for root (sshd -T -C): yes, prohibit-password or no, or "" when it cannot be
    told. PermitRootLogin yes where sshd takes no passwords is a key only, whatever it says"""
    found = system.run("sshd", "-T", "-C", "user=root,host=localhost,addr=127.0.0.1", check=False, capture=True)
    says = {}
    for line in (found.stdout if found.ok else "").splitlines():
        key, _, value = line.strip().partition(" ")
        says[key.lower()] = value.strip().lower()
    value = says.get("permitrootlogin", "")
    # Older sshd's word for the same
    if value == "without-password":
        return "prohibit-password"
    if value == "yes" and says.get("passwordauthentication") == "no" and says.get("kbdinteractiveauthentication", "no") == "no":
        return "prohibit-password"
    return value


def has_password(system):
    """Whether root has a password to log in with (a cloud image leaves root without one); True when it cannot be told"""
    said = system.output("passwd", "-S", "root", check=False).split()
    return len(said) < 2 or said[1].startswith("P")


def status(system):
    return {"installed": system.path("/etc/ssh/sshd_config").is_file(), "root_login": root_login(system),
            "running": system.output("systemctl", "is-active", "ssh", check=False) == "active"
            or system.output("systemctl", "is-active", "ssh.socket", check=False) == "active"}


def set_root_login(system, mode):
    """PermitRootLogin set to mode, checked by sshd before it is used: a config sshd refuses is taken back, so SSH is
    never left unable to start. Connections open now stay."""
    if mode not in MODES:
        raise Stop(f"Not a way for root to log in: {mode} (yes, prohibit-password or no)")
    # A member is reached by its master as root, with a key, over SSH (and so are the other members' copies and moves):
    # with no root login the master loses it
    from harbor.server.master import MEMBERSHIP
    if mode == "no" and system.path(MEMBERSHIP).exists():
        raise Stop("This server is a member of Harbor Master, which reaches it as root over SSH with a key: root keeps its login (a key only is the safest).")
    system.plan([f"Let root log in over SSH {MODES[mode]}"])
    system.step(f"Let root log in over SSH {MODES[mode]}")
    path = system.path(DROPIN)
    before = path.read_text() if path.is_file() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# Set by Harbor (Server tools): how root may log in over SSH\nPermitRootLogin {mode}\n" + (PASSWORDS if mode == "yes" else ""))
    checked = system.run("sshd", "-t", check=False, capture=True)
    if not checked.ok:
        if before is None:
            path.unlink()
        else:
            path.write_text(before)
        raise Stop(f"sshd refused the change, so it is taken back: {(checked.stderr or checked.stdout).strip()}")
    system.run("systemctl", "try-reload-or-restart", "ssh", check=False)
    now = root_login(system)
    if now and now != mode:
        system.warn(f"sshd still lets root log in {MODES.get(now, now)}: another file in /etc/ssh/sshd_config.d is read first.")
        return
    if mode == "yes" and not has_password(system):
        system.warn("Root has no password on this server, so only a key works until it gets one: passwd root, in Shell.")
    system.say(f"Root may log in over SSH {MODES[mode]}." + (" Servers that manage this one over SSH as root cannot any more." if mode == "no" else ""))
