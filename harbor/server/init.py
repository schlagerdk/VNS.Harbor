"""A new server made ready for sites: Apache, acme.sh and the keep-alive job (was apache/init.sh). Each step is harmless
to repeat. .NET comes with the first site that needs it (harbor.core.dotnet), Samba from Server tools (harbor.server.samba)."""
from harbor.core.paths import BIN, LIB
from harbor.core.site_config import ACME, ACME_FOLDERS
from harbor.core.templates import ADMIN_MAIL

PACKAGES = ("curl", "unzip", "zip", "tar", "git", "rsync", "ca-certificates", "uuid-runtime", "python3", "python3-venv",
            "python3-pip", "cron", "acl", "apache2", "sshpass")
MODULES = ("ssl", "rewrite", "headers", "proxy", "proxy_http", "proxy_wstunnel")
INITIALIZED = "/var/lib/vns/apache-initialized"


def remove_default_page(system):
    """Ubuntu's own Apache page goes (000-default and /var/www/html), when that is all there is: in /var/www it would
    look like a site. A page put there by hand stays."""
    folder = system.path("/var/www/html")
    files = sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []
    if files != ["index.html"] or "Apache2 Ubuntu Default Page" not in (folder / "index.html").read_text(errors="replace"):
        return
    system.say("Remove Ubuntu's default Apache page")
    if system.path("/etc/apache2/sites-enabled/000-default.conf").exists():
        system.run("a2dissite", "-q", "000-default")
    (folder / "index.html").unlink()
    folder.rmdir()
    system.run("systemctl", "reload", "apache2", check=False)


# Ubuntu's apache2 package owns /var/www/html: dpkg makes it again (empty) each time the package is updated, and in
# /var/www it looks like a site. dpkg is told to leave it out, and an empty one goes; one with files in it stays
NO_WWW_HTML = "/etc/dpkg/dpkg.cfg.d/harbor-no-www-html"
NO_WWW_HTML_RULES = ("# Harbor: Ubuntu's apache2 package does not make /var/www/html again (in /var/www it looks like a site)\n"
                     "path-exclude=/var/www/html\npath-exclude=/var/www/html/*\n")


def keep_www_html_out(system):
    """dpkg told never to make /var/www/html again, and an empty one removed. Whether anything changed"""
    changed = False
    rules = system.path(NO_WWW_HTML)
    if not rules.is_file() or rules.read_text() != NO_WWW_HTML_RULES:
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text(NO_WWW_HTML_RULES)
        changed = True
    folder = system.path("/var/www/html")
    if folder.is_dir() and not folder.is_symlink() and not any(folder.iterdir()):
        folder.rmdir()
        system.say("Removed the empty /var/www/html that Ubuntu's apache2 package made again")
        changed = True
    return changed



# The kernel works out how many threads may run from the memory at boot, and systemd its limits from that (15% for a
# service, half for a user). A VM with memory hotplug boots with ~1 GB: ~1800 threads in all and ~900 for www-data, which
# every site runs as, so after a reboot the last sites to start could not make threads (.NET says "Out of memory"). Fixed
# limits instead, only where the kernel's own were that low (with all its memory a server has far more)
THREADS_MAX = 262144
LOW_THREADS_MAX = 100000
THREADS_SYSCTL = "/etc/sysctl.d/90-harbor-threads.conf"
THREADS_SYSTEMD = "/etc/systemd/system.conf.d/90-harbor-threads.conf"
THREADS_NOTE = "# Harbor: fixed, not worked out from the memory at boot (with memory hotplug only ~1 GB then)\n"
THREADS_SYSCTL_TEXT = f"{THREADS_NOTE}kernel.threads-max = {THREADS_MAX}\n"
THREADS_SYSTEMD_TEXT = f"{THREADS_NOTE}[Manager]\nDefaultTasksMax=4096\nDefaultLimitNPROC=131072\n"


def fix_thread_limits(system):
    """Fixed limits on threads where the kernel's, worked out at boot, were too low for the sites. Whether anything
    changed (applied at once; sites started before keep their old limit until restarted)"""
    try:
        threads_max = int(system.path("/proc/sys/kernel/threads-max").read_text().strip())
    except (OSError, ValueError):
        return False
    if threads_max >= LOW_THREADS_MAX and not system.path(THREADS_SYSCTL).is_file():
        return False
    changed = False
    for name, text in ((THREADS_SYSCTL, THREADS_SYSCTL_TEXT), (THREADS_SYSTEMD, THREADS_SYSTEMD_TEXT)):
        path = system.path(name)
        if not path.is_file() or path.read_text() != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            changed = True
    if changed or threads_max < LOW_THREADS_MAX:
        system.run("sysctl", "-q", "-p", THREADS_SYSCTL, check=False)
    if changed:
        system.run("systemctl", "daemon-reexec", check=False)
        system.say(f"Threads no longer limited by the memory the server booted with (was {threads_max} in all)")
    return changed


def init(system):
    from harbor.server.apache import install_apache_conf, install_restart, install_tls_policy, set_servername
    system.plan(["Install the packages Harbor needs", *([] if system.which("rclone") else ["Install rclone"]), "Set up Apache",
                 *([] if system.path(ACME).is_file() else ["Install acme.sh"]),
                 "Install the keep-alive job"])
    system.step("Install the packages Harbor needs")
    system.run("apt-get", "update")
    system.run("apt-get", "install", "-y", *PACKAGES, env={"DEBIAN_FRONTEND": "noninteractive"})
    if not system.which("rclone"):
        system.step("Install rclone")
        system.run("bash", "-c", "curl -fsSL https://rclone.org/install.sh | bash")

    system.step("Set up Apache")
    # The per-site empty roots that isolate the site services
    system.path("/var/lib/vns-roots").mkdir(parents=True, exist_ok=True)
    system.run("a2enmod", "-q", *MODULES)
    set_servername(system)
    install_tls_policy(system, start_if_stopped=True)
    install_apache_conf(system)
    install_restart(system)
    remove_default_page(system)
    keep_www_html_out(system)
    fix_thread_limits(system)

    # The NuGet packages that come with Harbor (VNS.Harbor), for the Umbraco sites made here
    from harbor.install import packages
    packages.install(system)

    if not system.path(ACME).is_file():
        system.step("Install acme.sh")
        system.run("bash", "-c", "set -e; folder=$(mktemp -d); trap 'rm -rf \"$folder\"' EXIT; "
                   "git clone --quiet --depth 1 https://github.com/acmesh-official/acme.sh.git \"$folder\"; cd \"$folder\"; "
                   f"./acme.sh --install --home /etc/acmesh --config-home /etc/ssl/data --cert-home /etc/ssl/certs --accountemail {ADMIN_MAIL}")
    # acme.sh is given its folders, as when it was installed: without them it looks for its config in /root/.acme.sh
    system.run(ACME, *ACME_FOLDERS, "--set-default-ca", "--server", "letsencrypt")
    system.run(ACME, *ACME_FOLDERS, "--install-cronjob")

    # No .NET: a site installs the .NET it needs when it is made, and Server tools adds a version (harbor.core.dotnet)

    system.step("Install the keep-alive job")
    system.run("python3", f"{LIB}/keep_alive.py", "--install")
    system.run("python3", f"{LIB}/server_health.py", "--install")
    # Every site's permissions fixed each night: one of Harbor's own jobs
    system.run("python3", str(BIN), "server", "fix-permissions", "install")
    # The packages with Auto update looked for each night; none has it until it is turned on
    system.run("python3", str(BIN), "server", "auto-packages", "install")
    # The sites with a last day looked at each hour; none has one until it is set on its page
    system.run("python3", str(BIN), "server", "expiry", "install")
    system.run("systemctl", "enable", "--now", "cron")
    marker = system.path(INITIALIZED)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    system.say("The server is ready. Add the admin site with: harbor admin install")
