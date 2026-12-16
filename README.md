# VNS Harbor

<p align="left">
  <img src="admin/static/harbor-mark.svg" alt="VNS Harbor" width="56" />
</p>

VNS Harbor hosts and manages web sites on an Ubuntu server: Apache with Let's Encrypt certificates, .NET and Umbraco,
Python and static sites, Microsoft SQL Server and PostgreSQL with backups, and each site's environments (Development,
Test, Staging, Production) on this server, other Linux servers or IIS on Windows.

Beside the sites it keeps their domains' DNS in Cloudflare and their mail on a mailcow server, and lists the sites of
a Windows server for their files. A Harbor Master administers many servers from one place, with one login for its
users.

It is one command, `harbor`, and a web admin that runs it. Harbor runs as root; the sites run as `www-data`, each in a
sandbox of its own, and builds run as the unprivileged user `vns-build`.

## Screenshots

<p align="center">
  <img src="assets/screenshots/login.jpg" alt="The admin's login" width="49%" />
  <img src="assets/screenshots/overview.jpg" alt="The sites on a server" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/site.jpg" alt="An Umbraco site with its environments and its NuGet packages" width="49%" />
  <img src="assets/screenshots/settings.jpg" alt="Settings: the server's address, its temporary addresses and the sites' keep-alive, with every part of Harbor and the server in the menu" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/notifications.jpg" alt="Notifications: the mail server, and a mail when a site has a problem, a user's site grows past its limit, a scheduled job fails or the server needs someone" width="49%" />
  <img src="assets/screenshots/health.jpg" alt="Health: memory, swap, disks and load now and over the last day or week" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/scheduled-jobs.jpg" alt="Scheduled jobs: root's crontab, a job at a time, with how its last run ended and its log kept small" width="49%" />
  <img src="assets/screenshots/user.jpg" alt="A user: their role, Solution AI, two-step sign-in, and what they may use on each server" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/sql.jpg" alt="SQL Server: a connection, its databases, backups and logins under tabs" width="49%" />
  <img src="assets/screenshots/usage.jpg" alt="Usage: every site with its environments under it, and every database, how big each is, who made it and its limit" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/convert.jpg" alt="Convert DB: each site's database, moved between SQLite and Microsoft SQL Server or PostgreSQL, here or on another server" width="49%" />
  <img src="assets/screenshots/export.jpg" alt="Export Site: a site and its environments for a customer, built for Windows or Linux with its source and databases, without Harbor" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/mail.jpg" alt="Mail: a mailcow domain with its mailboxes and aliases, and the DNS it needs checked and added in Cloudflare" width="49%" />
  <img src="assets/screenshots/dns.jpg" alt="DNS: each Cloudflare domain's DNS records by type, with the proxied ones and those locked to an administrator" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/changes.jpg" alt="Changes: the files changed on a site since its history started, each to open, and to accept all at once" width="49%" />
  <img src="assets/screenshots/sync.jpg" alt="What differs: the files a sync from Development changes in Test" width="49%" />
</p>

<p align="center">
  <img src="assets/screenshots/ai.jpg" alt="Solution AI: Claude over all the sites with Harbor's own actions, asking before it publishes" width="49%" />
</p>

## Installation

On a new Ubuntu server, as root:

```bash
apt-get update && apt-get install -y curl    # a minimal Ubuntu has no curl
curl -fsSL https://raw.githubusercontent.com/schlagerdk/VNS.Harbor/main/install.sh | bash
```

`install.sh` does three things:

1. **Base setup:** the time zone (Europe/Copenhagen), time sync, updates, and the few packages Harbor needs.
2. **Harbor:** the newest release in `/opt/harbor`.
3. **The server:** made ready for sites with `harbor server init` (Apache and its modules, acme.sh, .NET 11, 10 and 8, the Umbraco and VNS templates, when wanted (it asks) a Samba share of / as root named by the server's short name, with a Samba password for root it asks for, the keep-alive job). Then it offers to set up the admin site (`harbor admin install`).

`HARBOR_REF=v1.0.0` installs that release instead of the newest.

The admin site asks for:

- its folder and address
- HTTPS (a Let's Encrypt certificate) or plain HTTP
- the first user and their password (at least 12 characters)
- the IP addresses allowed in

**The admin gives root access to the server:** restrict it to your own addresses.

## Updating

From the admin: ⚙ Server → **Update**. Or on the server:

```bash
sudo harbor self update            # the newest release
sudo harbor self update --ref v1.0.0
```

An update fetches the release from GitHub and lets that release install itself (`harbor self finish-update`). The
release is copied whole to `/opt/harbor/releases/<version>` and made the one in use (`/opt/harbor/current`); the three
newest are kept, and a rollback goes back to the one before, the admin with it: **Roll back to …** on a server's card in
the Servers window, or `sudo harbor self rollback`. The release then brings the server up to
date (`harbor self after-update`):

- the server-wide Apache configs and the keep-alive job
- Harbor's copy of the sites' state
- the sa password and the backup jobs
- the admin site

## Uninstalling

In a terminal on the server (not the admin's own: the admin goes first):

```bash
sudo harbor self uninstall
```

It asks for the server's name to confirm (`--yes` does without). Then it takes off:

- the admin site
- the Linux users Harbor made, with their site groups, ACLs and SFTP
- Harbor's jobs: the backups, the log shrinks and keep-alive
- its state (`/var/lib/harbor`) and secrets (`/etc/harbor`)
- `/opt/harbor` and the `harbor` command

**The sites go on running as they are:** their folders, services, Apache configs and certificates stay, and so do
SQL Server, .NET and Apache's server-wide configs (the TLS policy and the offline page).

Before anything goes, Harbor's state and secrets are kept in `/root/harbor-<time>.tar.gz` (root only). They are the
sites' settings, environments and logins, so keep the archive safe or delete it.

To take Harbor off another server it manages: Servers → **Remove**, with **Uninstall Harbor there**. That removes only
`/opt/harbor` and the command there.

## On the server

| Path | What it is |
| --- | --- |
| `/opt/harbor/current` | The release in use: `bin/harbor`, `harbor/`, `admin/`, `lib/`, `templates/` |
| `/opt/harbor/venv` | The admin's Python (Flask, gunicorn) |
| `/usr/local/bin/harbor` | The command |
| `/var/www/<site>` | A site: its project or files, and its publish folder (`_publish`, `_development`, ...) |
| `/var/www/<admin>/app` | The admin's data: its login (`config.json`), audit log, SQL connections, front-end libraries |
| `/var/lib/harbor` | Harbor's state: each site's settings, environments, Sync setup and publish status, other servers, backups |
| `/etc/harbor/secrets` | Passwords and keys (root only): environments' logins, the sa password, Harbor's SSH key, the mail server, Cloudflare and mailcow |

A site has no scripts of its own: what it does (publish, sync, clear logs, its service and Apache config) is a
`harbor` command, and the admin runs it. A site's own scripts in its `scripts` folder stay, and the admin runs them.

## The command

`harbor --help` lists the groups, and `harbor <group> --help` their commands:

| Group | What it does |
| --- | --- |
| `site` | A site here: create, set up, copy, move, delete, publish, bindings, certificate, service, permissions, convert its database, export |
| `env` | A site's environments: create, publish, sync settings and data, move, register, bindings, logs |
| `server` | This server: init, status, Apache, cron jobs, .NET, Node.js, whether it hosts sites and takes new databases |
| `sql` | The local Microsoft SQL Server: install, databases, backups, restore, the sa password |
| `postgres` | PostgreSQL here and its tools |
| `servers` | Other servers Harbor installs and updates over SSH, and the Windows servers it reads |
| `windows` | Sites from a Windows server (IIS): imported here, or listed where they are with their files |
| `master` | A Harbor Master and its members |
| `users` | A Linux user for each admin user: site folders, a locked-down terminal, SFTP |
| `admin` | The admin site: install, update, set-password, uninstall |
| `self` | Harbor itself: update, releases, rollback |
| `state` | Harbor's own copy of the sites' state |
| `migrate` | Moves a site that still has scripts in its folder into Harbor |

## The admin

The admin site is the web page for all of it:

- the sites and their environments, publishing, syncing settings and data, and Sync setup; What differs shows, file by
  file, what a sync would change on each environment before it is started, and who last changed it. Sync history keeps
  the files each sync changed
- Changes: a history of each site's files, whoever changed them, each file's versions and a way back for each
- AI: a chat with Claude on a site (Ask AI) or over all of them (Solution AI), on the user's own Claude login. A site's chat
  is kept to that site's folder, with images and files added to a message, and does only what its user may do in Harbor
- certificates and bindings
- files with an editor (with IIS and Apache rules to put in), logs, terminals
- NuGet packages and update checks
- Microsoft SQL Server and PostgreSQL databases and backups; a site's database converted or moved
- Cloudflare: the domains' DNS, cache, SSL/TLS, rules and security, and domains added to or taken out of the account
- Mail from mailcow: its state and Rspamd, domains (with their DNS made in Cloudflare and checked), relay domains,
  mailboxes and aliases, and a mailbox's setup sent to its user
- a Windows server's sites, listed with their files and where they are reached
- Server tools: SQL Server, .NET, Node.js and cron jobs; health, usage and their alerts by mail
- other servers, a Harbor Master over them, and users with access per site, SQL connection, domain and mail domain

Each action runs as a task with its steps shown as they come, and its output folded out when something fails.

## VNS.Harbor for Umbraco

The NuGet package VNS.Harbor (Umbraco 18; its versions follow Umbraco's) links a site to the
Harbor that publishes it:

- The admin's **Backend** button logs straight into the backoffice.
- A **VNS Harbor** dashboard lets editors sync settings and data to the site's environments, and see what differs
  there first, and afterwards what each sync changed.
- **Harbor Changes** in Settings shows what changed in the site's templates, partial views, scripts and stylesheets,
  each file's versions, and Accept and Roll back.
- **Harbor AI** is the site's AI chat as a tab in the Content section, off until it is turned on for an environment, and
  seen only by the Harbor user's own Umbraco user. It makes document types, templates, pages and their content through
  uSync while the site runs.

The package comes with Harbor: each release brings the version that belongs to it (`packages/`), every server keeps it as a
NuGet source of its own, and a new Umbraco site gets it from there. Settings, Packages
has the other packages new Umbraco sites get, from nuget.org or uploaded, and can keep them up to date in the sites'
projects (Auto update). The source is in `nuget/`, with its own README in `nuget/docs`.

## Requirements

- Ubuntu (26.04 is what Harbor is tested on), Python 3.10 or newer
- root, and internet access to GitHub, nuget.org, the .NET installer and Let's Encrypt

## Development

- `tests/` and `tests/admin/`: run them on a Linux test server with `dev/test.sh [host] [module ...]` (bash and the programs as on the servers). GitHub runs them on every push.
- `tests/legacy/` is the scripts Harbor replaced, as they were. Many tests compare harbor with them, and they are never part of a release.
- `dev/deploy.sh [host]` installs this working copy on a test server the way an update does.
- `dev/HARBOR.md` is the plan: what is done, and why.
