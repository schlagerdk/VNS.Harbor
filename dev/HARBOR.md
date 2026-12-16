# VNS Harbor: from scripts to an application

Where the work stands, so it can go on from here after any interruption.

## Open now (gone through against the code and the servers 2026-12-15)
The only list of what is left; the phases below are what was done, and why.
1. **Claude keeps running when Harbor restarts** (phase 18): an answer being written is cut off by an update, and the
   chat says so. Its unit not tied to the admin, a FIFO inbox and its output appended to a file the admin tails from a
   saved offset, re-attached on start.
2. **The AI sandbox's network** (phase 18): a user's AI (and Terminal) can still reach other sites' local ports, past
   Apache and its Blocking. An nftables rule by cgroup could keep them to Harbor and the internet.

Put aside, taken up if it is missed:
- What differs: who changed a code file, for a source on another server.
- Convert DB for a Python site (DATABASE_URL).
- Cloudflare's firewall rules.
- More AI providers in Profile.
- What is for IIS alone (Changes, Convert DB, names in What differs): no server has a Windows environment any more.

## Decisions
- Name: **VNS Harbor**, command `harbor`, its own repository (schlagerdk/VNS.Harbor) from the cutover.
- Python (3.10+, standard library only in `harbor/`), installed in `/opt/harbor` from GitHub release tarballs, updated from the admin.
- Other servers: a choice of agent only (no UI) or the full admin.
- Nothing changes for a user until phase 6; every step is a normal release; existing servers update without loss.
- **No terminals for actions (added 2026-11-13):** every action that opens a terminal today gets a clean, premium modal
  with its steps and progress instead. The terminal output is kept, and shown only when there are errors or warnings
  (or when asked for). Commands report steps through `System` (`system.step(...)`, `system.warn(...)`), as JSON lines
  when the admin runs them (`HARBOR_PROGRESS=json`), and as plain text in a terminal, as today.

## Phases
1. Logic of `apache/*.sh` and `sql/*.sh` into the `harbor` package; the scripts become `exec harbor …` wrappers.
2. State out of site folders: `/var/lib/harbor`, secrets in `/etc/harbor/secrets`; read both, write the new.
3. `/opt/harbor` with versioned releases and a `current` link, `install-server-admin`, updater, admin moves into the package.
4. Server tools in the admin: SQL Server, SQL tools, sa, cron, Node.js, .NET.
5. Other servers: agent or full admin, installed and updated from the admin over SSH, version handshake.
6. Migration: dry run, import, verify, generated site scripts to a backup, rollback.
7. The `/vns` wrappers go. Done: no server has `/vns` any more.
8. **Users on the server** (asked 2026-11-13; after phase 4, or right after phase 3): each admin user gets a Linux user
   (no sudo), made and removed with the user. Files access to a site becomes access to its folder through a group per
   site and ACLs (the site keeps running as www-data, owners stay). Grants and revokes in the admin update them at once.
   - The terminal of a user who is not an administrator runs as that user, so it reaches only what they may.
   - SFTP: OpenSSH's internal-sftp for these users only (Match Group vns-sftp, ForceCommand internal-sftp), locked to a
     folder that holds only their sites (bind mounts), password or key managed in the admin, on/off per user and server.
   - Depends on phase 2: scripts, .vns-publish and settings with passwords must be out of the site folders first.
9. **NuGet package VNS.Harbor for Umbraco 17+** (asked 2026-11-13; the new backoffice only): a "VNS Harbor" dashboard tab in Umbraco's backoffice
   (beside "Welcome to Umbraco", "Redirect URL Management"), where an editor syncs settings or data from the site
   they are in to the environments they choose, with the same rules as the admin (who may send, who may receive, what
   each takes part with), and the steps shown as they run.
   - The site runs as www-data in its own sandbox and must not run anything as root: it asks the Harbor admin over
     HTTPS with a token of its own, and Harbor runs the sync and reports its steps (the same events as the task window).
   - Harbor gives each site a token scoped to its own syncs, written beside its settings when it is published (never in
     appsettings that are synced or in the repository), and an API: the destinations it may sync to, start a sync,
     follow it. The Harbor that manages the site does the sync, over SSH or SMB as today: the servers synced to need
     nothing new. Only an editor in a site on another server needs that site to reach the managing Harbor over HTTPS;
     from the main site it is local.
   - Who may use it in Umbraco: a permission on Umbraco user groups, off by default.
   - The tab first checks that it reaches the managing Harbor. If it does not, it says the site needs access to Harbor
     at its address over HTTPS to sync from here, and the sync buttons stay off.
   - Depends on phase 2 (settings and the token out of the site folder). Not on phase 5.
   - **Automatic login to the backoffice** (asked 2026-11-13): the admin's Backend button logs straight in. On the site
     one chooses which Umbraco user that is; no Umbraco password is stored or sent. A click makes Harbor issue a
     one-time token that lives for seconds, signed with a key only Harbor and the site have; the package checks it,
     signs that user in with Umbraco's own sign-in and opens /umbraco. Only users with access to the site in Harbor get
     the button, and each login is logged (who, when).

13. **A master Harbor over many servers** (asked 2026-11-27, started 2026-11-27 on harbor.vns.dk): one Harbor (such as harbor.vns.dk) where users
   log in and everything on every server is administered; users' rights per server (where they may create sites,
   environments and databases); placement and moves decided there; later the master as a load balancer for a site on
   two servers. See Phase 13 below. Load balancing may be left out: the master as one place to administer every server
   and log in is the part that matters first.

14. **DNS in Harbor, from Cloudflare** (asked 2026-11-27, done 1.0.99): what account.vns.dk does today (on test-01,
   test.account.vns.dk) moved into Harbor, so a customer has DNS, sites and SQL in one place. Works on one Harbor; on
   the master later. See Phase 14 below.

15. **Mail in Harbor, from mailcow** (asked 2026-11-28): the mailcow server at mailserver.vns.dk administered from
   Harbor: its state, domains and mailboxes. An administrator makes a domain with everything it needs, and Harbor makes
   its DNS records itself (phase 14). A user is given their domain and how many mailboxes they may make, and makes
   their own mailboxes. See Phase 15 below.

16. **Harbor servers as Proxmox VMs, not containers** (asked 2026-11-30): what a container gets from Proxmox for free
   (a new IP, a bigger disk, a hostname) done from Harbor in a VM. Done: every Harbor server is a VM. See Phase 16 below.

17. **Set up an empty server, or move a whole server to it** (asked 2026-11-30, started 2026-11-30): a new VM with an
   internal address is added on the master; its card offers New (a Harbor of its own) or Migrate (another server moved
   there, which it then takes over from). See Phase 17 below.

## Phase 10: PostgreSQL beside Microsoft SQL Server (asked 2026-11-25)
Everything the admin does with Microsoft SQL Server, also with PostgreSQL, for C# and Python sites (Umbraco does not
support PostgreSQL). A server may have either, both or none; connections to either here or on another server.
- **A connection has an engine**: `engine` in sql-connections.json, `mssql` (also when absent: every connection made
  before) or `postgres`. One store, one SQL databases page; each connection shows its engine. The users' grants per
  connection and database, the limits and the usage are the same for both.
- **lib/pg_admin.py** does for PostgreSQL what lib/sql_admin.py does (databases, tables, backups, backup, restore, copy,
  create with a login of its own, drop, queries), with psql, pg_dump and pg_restore (postgresql-client). Backups are
  pg_dump files (custom format) in the connection's backup folder **on the admin server**: pg_dump runs here, so a
  remote PostgreSQL needs no SSH. A user's query runs as a role made for it that reaches only that database.
- **lib/pg_design.py** does what lib/sql_design.py does: the table designer (PostgreSQL's types, identity, defaults,
  primary key) and the logins (roles with LOGIN; per database: owner, read, write; superuser as sysadmin).
- **The admin** picks the module by the connection's engine (`sql_engine()`); routes, tasks and the page stay one.
- **Server tools**: PostgreSQL installed from Ubuntu's packages, its postgres password kept by Harbor
  (/etc/harbor/secrets/postgres.json), a connection to it added (and to Microsoft SQL Server when it is installed, alike), its databases in /var/opt/postgresql/<version>/main (Ubuntu's createcluster.conf, set before the packages) and its backups in /var/opt/postgresql/backup; the client tools alone for one elsewhere; backups as a
  scheduled job, as for Microsoft SQL Server.
- **Sites**: a connection string for Npgsql (C#) or a DATABASE_URL (Python) where the admin changes them (copy, move).

Steps (each deployed to linux-01 and tried with a real PostgreSQL there):
1. [x] Names: the menu, the SQL page, its Settings tab and the users' part stay "SQL Server" (asked 2026-11-25); within
   them each connection, card and text says Microsoft SQL Server or PostgreSQL. With both, the SQL page chooses which
   one is worked with; Settings, SQL Server chooses which is installed.
2. [x] lib/pg_admin.py and lib/pg_design.py, with tests; tried against PostgreSQL 18 on linux-01 (create, design, query, sandbox, backup, copy, restore, logins, drop).
3. [x] The admin: engine on connections, the connection dialog's choice, the routes and tasks by engine, the page's
   texts, types, roles and query presets by engine.
4. [x] Server tools (Settings, SQL Server: choose Microsoft SQL Server or PostgreSQL to install): install, update,
   remove PostgreSQL and its tools; the postgres password; backups as a job of its own, named for its engine ("Back up
   the Microsoft SQL Server databases", "Back up the PostgreSQL databases"), each suggested while its engine is here.
5. [x] Usage and limits; a user's query sandbox; the sites' connection strings (Npgsql in appsettings; Python sites' DATABASE_URL is not changed, as for Microsoft SQL Server).

## Phase 11: Convert a site's database (asked 2026-11-25)
An administrator converts a site's SQLite database to Microsoft SQL Server or PostgreSQL on a connection they choose,
or a site's Microsoft SQL Server or PostgreSQL database to SQLite in the site, and Harbor does all of it: the database
and a login of its own, the conversion, the site's connection string, and the site stopped and started around it.
Built on VNS.SQLConvert (the user's desktop tool, not in git), whose rules are taken over.
- **Where**: Settings, Convert (an administrator's): every site with its database type, and Convert on each, which
  opens a modal with all it needs: the direction, the connection and database name and login (to a server), or the
  file (to SQLite). Offered for every site here (main sites, environments in a folder here; a site managed from another
  server is that server's). Environments on other servers and IIS are step 5.
- **Umbraco**: SQLite and Microsoft SQL Server only (Umbraco does not run on PostgreSQL): umbracoDbDSN and its
  _ProviderName (Microsoft.Data.Sqlite / Microsoft.Data.SqlClient) in every appsettings*.json that has it.
- **Other C# sites**: the connection string in appsettings*.json that points at the database. The site's code must
  use the new provider: the modal says so.
- **Python sites**: DATABASE_URL where the site keeps it (none of the user's Python sites has a database yet: found
  where it is when the first does).
- **The old database is kept**: the SQLite file stays where it was (after a conversion to a server), the server's
  database stays (after one to SQLite); Settings, Convert shows it with Delete (the name typed to confirm).
- **Safe**: the site stops while it is converted; the rows of each table are counted on both sides; when a step fails
  the connection string is put back and the site starts on the old database again.

Steps (each deployed to linux-01 and tried there):
1. [x] lib/sql_convert.py: the schema (tables, columns, keys, identity, indexes) and the rows, SQLite to Microsoft SQL
   Server (sqlcmd) and to PostgreSQL (psql), and either to SQLite. VNS.SQLConvert's type rules (GUID, date, bool
   columns guessed from names and values, Umbraco's own columns, COLLATE NOCASE). Tests with SQLite
   (tests/test_sql_convert.py), and against both servers on linux-01: a copy of a real Umbraco 17 SQLite database
   (81 tables) to each and back gave every value as it was (PostgreSQL keeps 6 decimals of a second, not 7).
   Unlike VNS.SQLConvert: IDENTITY(1,1) on SQL Server (it wrote AUTOINCREMENT there), INT unless a value needs BIGINT,
   DATETIME2, and the server read directly (no script from SSMS).
2. [x] The site's side (harbor/sites/convert.py): its working folder from its service, its connection string in
   appsettings*.json, changed in place (comments and the rest as they were) with the provider, the site stopped and
   started and asked for its home page (Umbraco sent to its installer is a failure), put back on an error with the new
   database and login deleted again. Tests: tests/test_sites_convert.py.
3. [x] `harbor site convert` / `convert-info` / `convert-delete`; the admin's /api/convert and its tasks convert_site and
   convert_delete (an administrator's; the passwords in the task's environment: tests/admin/test_convert.py).
4. [x] Settings, Convert: the sites with a database (one without is not shown), each site's environments together with
   their environment's badge, Convert… and its modal, what an environment kept folded under its row with Roll back and
   Delete (the name typed). The connection string a site had is kept with the conversion (root's file) for Roll back.
   Only an AUTOINCREMENT key is an identity column: an IDENTITY on Umbraco's umbracoDocumentVersion refused Save and publish. Tried on linux-01 through the admin's tasks: staging of mhs.linux-01.vns.dk
   to Microsoft SQL Server (Umbraco ran on it: its home page and /umbraco answered, its login connected), back to
   SQLite (Umbraco-2.sqlite.db), and the old SQL database deleted with its login; then staging put back as it was.
5. [x] An environment on another Linux server: converted there by its own Harbor over SSH, or relayed here
   (`remote` and `convert-relay` in `harbor/sites/convert.py`). Not on IIS (put aside).
6. Python sites: DATABASE_URL, where the first Python site with a database keeps it. Put aside (2026-12-03).

## Phase 12: Copy and migrate with the environments chosen (asked 2026-11-25)
Copy site lets the user choose which environments go with the site, to another server and here.
- **To another server**: each environment is a card to choose (none chosen at first). One here that is chosen is
  copied with the site, as today; one on another server or Windows that is chosen keeps its reference in the copy (the
  site there is never touched). One not chosen is not copied, and the copy on the new server does not know it (its
  reference removed there: harbor site delete … prod, VNS_DELETE_ONLY_HERE).
- **Migrate**: an environment here that is not chosen is asked about in the dialog: deleted here, or kept here as a site
  of its own (its folder moved out of the site's folder to /var/www/<its folder> when it is inside, its service and
  Apache config pointed there, and released from the site).
- **Here** (Copy site to this server): the environments here that are chosen are copied as environments of the copy,
  each with a new folder, service, port and binding. One on another server is not offered: two main sites would publish
  to one site.

Steps:
1. [x] harbor site move: VNS_MOVE_ENVIRONMENTS (the ids that go), VNS_MOVE_LEFT (delete or keep, for a migration);
   the dialog's choices and the question. Tests in tests/test_sites_move.py (harbor alone: the script could not). Not
   tried between two real servers yet (linux-01 cannot reach linux-02 over SSH).
2. [x] harbor site copy here with environments (VNS_COPY_ENVIRONMENTS): each copied as it is, registered (harbor env
   create, no publish) and set up without a build (VNS_MIGRATE_ONLY; with one when the project is renamed). Tried on
   linux-01: mhs.linux-01.vns.dk copied with its staging, both ran, then deleted.
- A copy's vns-harbor.json is written again for the Harbor where it runs (harbor site connect --here): it came with
  its files and named the original.

## Phase 13: A master Harbor over many servers, and later a load balancer (asked 2026-11-27, started 2026-11-27)
Many servers run Harbor; one of them is chosen as the **master** (such as harbor.vns.dk). From the master everything is
administered on every server, users live and log in there only, and the master decides where sites, environments and
databases are. The first step towards load balancing: the same site on two servers, with the master in front.

- **One place to log in**: users are made, changed and removed on the master, and log in there (harbor.vns.dk). A
  member server's own admin is for administrators only (or off); its users come from the master, not its own
  config.json. A user's sites can lie on several servers: a test site on test-01, its production environment on
  prod-01, another site on test-02; the master shows them as one list, as Web Server does today for one server.
- **What a user may, per server**: when a user is made, the master says on which servers they may create sites and
  environments, which SQL Server or PostgreSQL connections (and so servers) they may use, with the limits per server
  (as phase 8 and the usage limits have them for one server). Creating a site or an environment, the user chooses
  among the servers they may use, or the master chooses for them.
- **Placement from the master**: where a site, an environment or a database lies is chosen on the master, and moving
  it is Copy site / migrate (phase 12) between members, started from there. The master knows every member's sites,
  environments, databases, health (Settings, Health) and updates, and can act on each (publish, sync, restart, logs).
- **Members**: today's Servers (phase 5: an SSH key of the master's own, the version handshake, install and update)
  become members. The master asks each member's harbor (as it does over SSH now, or an API with a token of the
  master's, to be decided) and keeps no copy of their state that can go stale; a member that is not reached is shown
  as such, and its sites still run (the master is not in their path until it is a load balancer).
- **Load balancing (later)**: a site on two (or more) members, the master in front as the load balancer (Apache's
  mod_proxy_balancer, or HAProxy/Caddy beside it), with health checks from keep-alive. What that needs, each its own
  step: the same build on each member (publish to all at once), shared or replicated media (or media in blob
  storage), the database on one SQL server they share (or replicated), sessions that do not depend on one member
  (Umbraco: its distributed cache and a load-balanced setup with one backoffice server), certificates on the master.

Decided (2026-11-27), the master being harbor.vns.dk:
- **SSH as today**: the master reaches a member with Harbor's own key, as Servers does. There it runs `harbor master
  call METHOD PATH`, which asks the member's own admin at 127.0.0.1 with a token only root there reads
  (/etc/harbor/secrets/master-token; the admin takes it only from this server itself, not through Apache). So the
  master is answered by the member's own API, and keeps nothing of it. An HTTPS API can replace the SSH later.
- **A member's own admin is for administrators only** once users are on the master (step 2): the fallback when the
  master is down.
- **Users on members are imported once** to the master, their grants mapped to (server, site).
- **linux-01 and linux-02 are the first members**; test-01, prod-01 and kikayo when it works.
- **A member is not always a web server**: one may be a SQL Server only (as sql-01). Web Server lists a member only
  with sites there (or one that does not answer); its connections come on the master's SQL page (step 4), and a
  member's Usage, Health and Servers card show what it is.
- **Linux names from the whole login** (1.0.101): info@anden.dk is info_anden-dk, not info (and the next info-2).
  On the master, users are made once (step 2), and the same Linux name is given on every member they reach.

Decided (2026-12-03):
- The master being down is not planned for: an administrator takes over and helps, or gets the master running again.
  (An administrator can already sign in on a member with the master's password.)
- Load balancing is not Harbor's: a site on two servers is handled elsewhere. Step 5 is dropped.

Steps, roughly in order (each its own release, tried on linux-01 and linux-02 first):
1. [x] A server is chosen as master; the others join it as members (from today's Servers), and the master's Web Server
   lists every member's sites, each marked with the server it is on. (1.0.101: `harbor servers join|leave`, Make
   member in Servers; `harbor master sites`; a group a member under the master's own sites, each opened in the
   member's admin. A server is a master once one has joined it.)
2. Users on the master only: login there, the members' admins for administrators; grants per (server, site,
   environment) and per server (create sites, environments, databases), with limits per server. (1.0.102, started: a user's
   access per member in the user window, sent to each member, which makes them its users from the master; the
   master forwards their calls as them. A member makes no users of its own. 1.0.185: Make member on a server with
   users of its own asks what becomes of them: imported to the master (login, two-step sign-in but passkeys, access on
   the member; one of the same name there is the same person, given that access) and deleted on the member, so they
   sign in on the master; or locked, or deleted there.)
3. Creating and moving from the master: the server chosen for a new site, environment or database; Copy site and
   migrate between members started there.
4. SQL Server and PostgreSQL connections of every member on the master's SQL page, with the users' grants per
   connection as today.
5. ~~Load balancing~~: dropped (2026-12-03), handled outside Harbor.

## Phase 15: Mail in Harbor, from mailcow (asked 2026-11-28)
A mailcow server (mailserver.vns.dk) runs VNS's mail. Harbor administers it through mailcow's REST API
(`/api/v1/…`, an API key with read and write access), so mail sits beside sites, SQL and DNS in one place.

For an administrator:
- Settings: the mailcow server, its address and API key, tried before it is kept; kept as Harbor's other secrets (root
  only, never in a page or a script). mailcow lets the key be used only from the addresses it is given: Harbor's (the
  master's) is added there.
- Mail in the top menu, as DNS is: the server's state (mailcow's containers, its version, disk, the mail queue) on a
  card, as Health shows a server's.
- A new domain with everything it needs, in one dialog: the domain in mailcow (its limits: mailboxes, aliases, total
  and per-mailbox quota), its DKIM key made there, and its DNS records made in Cloudflare where the domain is in the
  account (phase 14): MX, SPF, the DKIM TXT (dkim._domainkey), DMARC, and autodiscover and autoconfig, with the SRV
  records mailcow's own DNS check asks for. Each step is shown as it runs. A domain not in the account: the records are
  listed to be made by hand, and mailcow's DNS check says when they are right.
- Domains listed with their mailboxes, aliases and quota used; the DNS of each checked against what mailcow wants (as
  mailcow's own DNS check), with Fix where Harbor can make the record.
- Mailboxes, aliases and forwards: new, edit (name, quota, password), on or off, delete, as the domain's limits allow.
- Deleting a domain asks for its name to be typed, as other deletes do, and says what goes: its mailboxes and their
  mail. Its DNS records are taken out too, when Harbor made them.

For a user:
- The user dialog (no new one) gets Mail beside Web Server, SQL Server and DNS: on or off, the domains given, and for
  each how many mailboxes they may make (and their total quota). mailcow's own limits on the domain are set to the
  same, so mailcow enforces them too.
- A user sees only their domains, and makes, changes and deletes their own mailboxes and aliases there, up to the
  limit; a full domain shows no New mailbox (the server refuses one too). They never see the API key, DNS they were
  not given, or other domains.

Notes:
- Harbor's users are the ones who log in: mailcow's own domain administrators are not used (one login, one place).
  A mailbox's own login (webmail, SOGo) stays mailcow's.
- Each change is in the audit log: who made, changed or deleted which domain, mailbox or alias.
- On the master (phase 13), Mail is the master's: one mailcow for every member's customers.
- Dropped (2026-12-03): a new site's domain offered mail at once; more than one mailcow server.

Done in 1.0.113: steps 1 to 4 (the server and its state, domains, mailboxes and aliases, a new domain with its DKIM and
DNS records made in Cloudflare and the DNS check with Fix, and users with their domains and a number of mailboxes each).
Dropped (2026-12-03): the user's total quota per domain, forwards as their own kind, and Mail on a new site's domain.

Steps:
1. Settings: the mailcow server and its API key, tried before it is kept; its state on a card.
2. Mail in the top menu: domains, mailboxes and aliases for an administrator.
3. New domain with its DKIM and DNS records made (phase 14), and the DNS check with Fix.
4. Users: Mail, the domains given and their limits, in the user dialog; a user keeps their own mailboxes.

## Phase 14: DNS in Harbor, from Cloudflare (asked 2026-11-27, done 1.0.99)
account.vns.dk (an Umbraco site, Views/DNS.cshtml, Users.cshtml) lets customers keep the DNS of their domains that are
in VNS's Cloudflare account. Harbor takes that over, so DNS sits beside sites and SQL.

What account.vns.dk does today, and Harbor does the same from the first release:
- A domain is chosen from the zones (account.vns.dk keeps them in a file, cf_zones.json; Harbor reads them from
  Cloudflare). An administrator sees every zone; a user only the domains given to them.
- Its records listed by type and name: type, name, content (TXT in a text area), priority (MX), TTL (Auto, 1 min to
  1 day) and proxied. New record (A, AAAA, CNAME, MX, NS, PTR, TXT; @ for the zone itself), edit, delete.
- Records are locked for users by an administrator, one at a time; proxied or not does not lock one (1.0.185).
- Purge cache of a zone, for an administrator.
- Users: the admin's own user dialog (no new one) gets DNS beside Web Server and SQL Server: on or off, and the
  domains the user may keep. account.vns.dk's CVR on a user is not taken over unless it is asked for.

Not as account.vns.dk:
- Cloudflare's credentials are kept as Harbor's other secrets (root only, never in a page or a script): under Settings,
  a Cloudflare account, its auth email and Global API Key, or an API token limited to DNS (recommended). account.vns.dk
  has the key written in its views; it should be changed in Cloudflare once Harbor has taken over.
- Each change is in the audit log: who changed which record of which zone.

Dropped (2026-12-03):
- A new site or environment with a binding in a zone of the account: its record made in Harbor's dialog (A to the
  server's address), where today only DNS is checked.
- On the master (phase 13): DNS there, for every server's customers.

Done in 1.0.98 and 1.0.99: the account, DNS, then Cloudflare in the menu with DNS, Cache, SSL/TLS, Rules (redirects)
and Security as tabs of a domain, and the parts a user may use. Since then Cache Rules and Configuration Rules too, and Page Rules shown and converted to
them. Firewall rules are put aside; the record made with a new site is dropped (2026-12-03).

Steps:
1. Settings: the Cloudflare account (email and key, or a token), tried before it is kept; the zones it has.
2. DNS in the top menu: zones and records, new, edit, delete, proxied and purge for an administrator.
3. Users: DNS and the domains given, in the user dialog; a user sees and keeps only those.
4. ~~New site and Add environment: the record made with the site where its domain is in the account.~~ Dropped
   (2026-12-03).

## Phase 16: Harbor servers as Proxmox VMs, not containers (asked 2026-11-30, done)
Why: on 2026-11-30 a container with SQL Server would not start after a restart migration to another Proxmox node. That
node has 8 NUMA nodes, and `cores: 20` pinned the container to 20 scattered CPUs, so some NUMA nodes had none; SQL
Server's PAL asserts at startup (`sqlpalstubs.cpp Line=887`, `sched_setaffinity` with an empty mask). Fixed by
`pct set <id> --delete cores --cpulimit 20` (all CPUs visible, CPU time capped). A VM has none of this: its own kernel
and virtual CPUs, live migration (`qm migrate --online`, a container only restarts), and SQL Server is supported there
(not in LXC). The cost: some RAM for the guest's kernel, and a new IP or a bigger disk is done inside the guest.

First, by hand (no code; done, and Harbor makes the template itself now: `make_template`):
- A VM template from Ubuntu's cloud image (not the live-server ISO) with a cloud-init drive. Proxmox then sets IP,
  gateway, DNS, hostname, user and SSH key (`qm set <id> --ipconfig0 ip=…/24,gw=…`), and cloud-init grows the root
  partition and filesystem on boot after `qm resize <id> scsi0 +10G`. Both take effect at the next boot.
- One test server moved into such a VM, Harbor installed as on any server, its sites and databases moved over; note
  what was awkward.

Then in Harbor, as it was planned (what was built is Proxmox's API, last):
- Grow disk: free space found after `qm resize`, then `growpart` and `resize2fs` live, steps shown as other tasks.
- Change IP: netplan changed with `netplan try`, so it rolls back by itself if the connection is lost; then what in
  Harbor knows the server's address (Apache, `/etc/hosts`, the master's member list).
- Hostname: changed, with what depends on it.
- Proxmox's API (1.0.137, `harbor/server/proxmox.py`): the cluster connected with a token (Servers, Proxmox), its certificate
  pinned by fingerprint; New VM clones the cloud-init template, sets address, size and keys (Harbor's added), starts it
  and adds it as an empty server. The master must reach the nodes on port 8006 (on VNS's network the nodes are on the
  LAN and the master on VLAN 3: the firewall must let it through). Switch over after a move's Finish (1.0.137): the source shut down
  and onboot off, the VM given its address and name, cloud-init made again, restarted, waited for by machine-id, its
  services checked, its own name taken out of Servers. Dropped (2026-12-03): a resize with growpart, the VM's node and size
  on its server card.

## Phase 17: Set up an empty server, or move a whole server to it (asked 2026-11-30, started 2026-11-30)
How it is used: a new VM is made in Proxmox from the cloud-init template (phase 16) with an internal address, booted,
and added on the master under Servers. An empty server (no Harbor, admin or sites) is not set up when it is added: its
card says Empty and has Set up…:
- **New**: Harbor installed there, `harbor server init`, its admin added (address, HTTPS or HTTP, first user and
  password, the password only in the task's environment), and on a master made a member. The admin's address must
  reach it from outside first (DNS, the firewall) for HTTPS.
- **Migrate**: another Harbor server chosen (a member, or the master itself) and moved there. The copy goes straight
  from it to the new server (rsync over SSH with its Harbor key, put on the new one for that), owners by name (users
  and groups made there first where missing). The new server is kept in standby: none of the services Harbor runs nor
  the units copied are started or enabled, cron is off, so no job runs twice. **Sync** copies what changed, as often as
  wanted. **Finish** (the name typed) stops the source's sites, SQL Server, PostgreSQL, Samba and cron (its admin keeps
  answering), makes the last copy with the databases' data, merges root's SSH keys and known hosts, turns the services
  on as they were on the source for the next boot, keeps cloud-init from making new host keys, and as the last thing
  puts the source's SSH host keys there. Then by hand: shut the source down, give the new server its address and name
  (Proxmox, Cloud-Init), restart it: it is the source now, reached by the master and the other servers as before. Its
  own name is then removed from Servers (nothing done there). **Cancel move** starts what Finish stopped.

What is copied (`harbor/server/server_move.py`): Harbor's folders as a whole (sites, `/var/lib/harbor`, `/etc/harbor`,
`/opt/harbor`, Apache, acme.sh's folders and certificates, `/var/lib/vns*`, .NET, `/home` added to, Samba and Postfix
config), Harbor's files in the system's folders (its commands, cron.d jobs, root's crontab, sshd and apt snippets),
the units of its sites with their drop-ins, the packages the source has that the new server lacks (its system ones
left out: kernel, systemd, network, cloud-init, ssh), the database engines at the same version, and at Finish the data
of SQL Server, PostgreSQL and Samba. Since 1.6.11 also what is not Harbor's: what no package put in `/opt`, `/srv`,
`/usr/local`, the cron folders and folders of its own in `/`, `/root` (added to), every user's crontab, and the files
the units in `/etc/systemd/system` name. Not copied: the system (kernel, network, cloud-init, its own SSH and units),
SFTP's bind mounts (made again at boot), other disks, and the settings and data of packages Harbor does not know: the
last two are said when the copy is made. Finish stops nothing while an enabled unit would lack what it names.

Steps:
1. [x] `harbor servers setup` and `harbor servers move NAME start|sync|finish|cancel`, an empty server left for Set up
   on a master, Remove of one that took over does nothing there; the card and its dialogs (1.0.134).
   Tests: tests/test_server_move.py, tests/admin/test_server_tools.py.
2. [x] Tried for real: servers moved by Martin (done by 2026-12-03).
3. [x] The address and name changed by Harbor (Switch over, phase 16), and the progress of a long copy (GB and percent).
   Migrate is started from the empty server's card on the master (Set up, Migrate), not from the one that moves.

## Phase 18: AI for a site, in Harbor (asked 2026-12-11, started 2026-12-11)
- Done first (1.0.278): AI beside Shell opens a chat in a Harbor window: Claude Code run headless (`-p`, stream-json in
  and out, `--permission-mode auto`) in the site's folder, told the site (`--append-system-prompt`), kept per site and
  folder in `/var/lib/harbor/ai/<user id>/harbor-chats/` and resumed (`--resume`). Each administrator's login in
  `/var/lib/harbor/ai/<user id>` (CLAUDE_CONFIG_DIR), one per server; Profile's AI signs in (`claude auth login` in the
  terminal) and out. Claude Code installed from claude.ai/install.sh the first time. Users and
  environments on other servers came after (below).
- Done (1.0.278): Claude runs as www-data in a systemd sandbox (`ai_sandbox`, as `user_shell`): /var/www holds only
  the site, its scripts/.vns-publish unseen, no sudo, the login folder bound in as its home, `/var/lib/harbor/ai` root's
  (0700). Solution AI (header): its own folder, no site files, Harbor's actions by `harbor-ai` with a key per process
  (`X-Harbor-AI`, localhost, a few paths). Users' Site AI / Solution AI flags; file references (Add a file…) and
  Earlier chats in the window.
- Done (1.0.278): keys act as the chatting user with their rights; a site's key is for that site alone
  (`ai_token_allows`). AI granted site by site (gives Terminal and Files); Solution AI on the user. CLAUDE.md memory
  (`ai_write_memory`). Chats deleted one by one, the shown one, or all earlier; `harbor-ai create-site` for Solution AI.
- Done (1.0.278): Solution AI is an administrator's right (`ai_solution`, kept only with role admin; root always:
  `access.ai_solution`), checked in `ai_folder` (top), the header button and `ai_key_reaches`: its key reaches all of
  `/api/` but `/api/ai`. Harbor's tools as an MCP server (`admin/ai_mcp.py`, stdio JSON-RPC, no packages), started by
  Claude from a per-process config file in its home (0600, its key not on the command line): `--mcp-config
  --strict-mcp-config --allowedTools mcp__harbor --disallowedTools CronCreate,…` (`AI_TOOLS_OFF`). `/api/routes`
  (admin) lists the API with each route's docstring for `harbor_api_routes`. Solution AI's sandbox binds WEB_ROOT
  read-write (ADMIN_SITE and each site's scripts/.vns-publish inaccessible), so it builds sites with its own tools.
  It reaches the master and its members; prod-01 is a member now, so a server that is not one needs no way of its own.
- Done (1.0.278): Changes and AI on remote environments: `/api/via/<site>@<target>/…` (`env_via`, admin only) sends
  the call to Harbor on the environment's server with `harbor master call` over the environment's own SSH
  (`remote.ask`, `master.call_command`/`answered`), only that site's Changes, AI chat/chats/image and fs list/read in
  its folder (`env_via_allows`). The remote status says `harbor` (lib/site_history.py there) to show the buttons, and
  `changes` (the count, read there with site_history). No Claude terminal or sign-in through it.
- Done (1.0.278): Use on every server… (Profile, AI): `claude setup-token` in the login terminal (`HARBOR_AI_RUN=token`),
  the token taken from its output when it ends well (`ai_token_taken`, `ai_token_in`; a terminal is a dock tab, so no
  afterTask), sent in the background (`ai_spread_run`, state in `<uid>.sent.json` for Profile), Claude Code installed
  where missing, kept at `/etc/harbor/secrets/ai/<uid>.token` (0600) and written by `ai_spread` over Harbor's
  key as `/var/lib/harbor/ai/<uid>/.credentials.json` (accessToken, no refresh, a year) with `.harbor-from` on every
  Linux server in Servers. Sign out on the master takes off the copies that came from it. In use:
  four servers have a copy (2026-12-15).
- Done (1.0.278): users with AI on a site run it as their own Linux user, in their shell's sandbox, with a login of their
  own or Harbor's Claude; Solution AI can be given to a user too, over the sites they have AI on, as them.
- After New site (and on any site opened), an AI button opens a chat about that site: develop the site with AI directly
  through Harbor, or have it help with the site's other setup. It helps with everything within the site it was opened on.
- Signing in to Claude the first time the button is used, when not signed in; the login is kept, so it is not asked again.
- Done (1.6.11): Harbor AI in Umbraco for an environment on another Linux server (`umbraco_ai_there`, `umbraco_ai_remote` in `admin/app.py`):
  the site asks this Harbor as before, which decides who it is and asks the Harbor there over the environment's SSH.

## Phase 19: Changes, a history of every site's files (asked 2026-12-11, started 2026-12-11)
- Done (1.0.278): a git repository per folder (each site's main folder and each local environment's) in
  `/var/lib/harbor/history/`, its work tree the folder, never in it (`lib/site_history.py`). Snapshots without commit
  messages: every ten minutes when something changed (`watch`), before Claude works, after a publish or a package
  update. `info/exclude` written by Harbor (logs, builds, media, caches, databases, binaries, Umbraco's backoffice
  assets, nested environment folders), files over 5 MB left out. Changes lists what changed since the start (`start`:
  the newest start, publish-after or accept snapshot); a file's versions (`versions`) each compared with now, Roll
  back… to the one chosen (name typed; a "rollback" snapshot first), Accept changes. About 74 MB for linux-01's test
  sites.
- Done (1.0.278): Settings > General keeps 1-12 months of snapshots (`/var/lib/harbor/history.json`); the night's
  cleanup cuts each history at the limit with git's shallow boundary (`.git/shallow`) and `gc --prune=now`, so no
  snapshot after it is rewritten.
- Done: Changes for environments on other Linux servers, through the Harbor there (`env_via`, phase 18). Not on IIS.

## Phase 8 steps (users on the server)
Harbor only ever touches the Linux users in its group `harbor-users`; other users of the server are left alone. Which
admin user has which Linux user is kept in /var/lib/harbor/users.json. Passwords stay locked until SFTP (8d).
- [x] 8a `harbor users sync` (the admin's users as JSON, or `--config` with the admin's config.json): a Linux user per
  admin user (not root), named from the username (the part before @, made valid; a suffix when the name is taken by a
  user Harbor does not manage), no sudo, its own group and `harbor-users`. A disabled user expires and gets no shell, a
  removed one is deleted with its home. The admin syncs after every change to its users and when it starts, and shows
  each user's Linux name.
  Done 2026-11-13 (tests/test_server_users.py; tried on linux-01: made, disabled and removed, the server's own users
  untouched).
- [x] 8b A group per site (`site-<name>`, shortened with a hash when too long) with ACLs on the site's folder (rwX, default
  ACLs for new files), never on scripts/ or .vns-publish while they hold passwords (until phase 6). A user with the
  Files grant on a site is in its group; grants and revokes change the groups at once.
  Done 2026-11-13 (tests/test_server_users.py; tried on linux-01 on mhs.linux-01.vns.dk: writes in the site and _publish,
  also after fix-permissions, which sets the ACLs again as a publish does; not the script files or .vns-publish; all of
  it gone when the grant is). The admin syncs after each task too, so a site a user creates is theirs at once.
- [x] 8b2 Found on linux-01: the site folders were readable by every user of the server (another site's appsettings.json,
  scripts/). While the server has users, each site's own folder is closed to others (o-rwx on /var/www/<site> only, an
  ACL first gives www-data rX; vns-build keeps its group rights), its mode kept in /var/lib/harbor/closed-sites.json and
  given back when the last user goes. The admin's own folder is left alone. Tried on linux-01: every site answered 200
  closed and open.
- [x] 8c **Terminal** is a grant per site (asked 2026-11-13): it gives Files too, and a shell in the site's folder as the
  user's own Linux user, locked to their sites (asked 2026-11-13: "I must only be locked to my site"): a systemd
  sandbox (systemd-run) where /var/www holds only the sites they have Terminal on, /home only their own, /etc only what a
  shell, editors, git and dotnet need (never Apache, SSH, systemd, Harbor), /srv, /opt, /vns, /root hidden, the rest
  read-only, other processes invisible, no sudo (NoNewPrivileges). It takes keys; their tasks still do not. A shell on another server stays an administrator's (it is root there).
  Tried on linux-01. Note for tests on a server: sync from the admin's config.json, never a list of your own (it
  removed the user "test" Martin had just made; made again at once).
- [x] 8d SFTP, on or off per user in the admin (`sftp` in the user's record):
  - /etc/ssh/sshd_config.d/harbor-sftp.conf: every Harbor user only ever gets internal-sftp, locked in
    /srv/harbor-sftp/<user> (root's, so the user cannot change it), no forwarding; password and key logins only for
    those in `harbor-sftp`, never for the others. Checked with `sshd -t` before ssh is reloaded; a config that does not
    pass is taken back.
  - In their folder a folder per site they have Files on, a bind mount of the site's folder (the site's group and ACLs
    decide what they may do there). harbor-sftp-mounts.service makes the mounts again after a restart.
  - The password (chpasswd, never stored by Harbor) and public keys (~/.ssh/authorized_keys) are set in the admin;
    turned off, the password is locked and the keys go.
  - Done 2026-11-13 (tests/test_server_users.py). Tried on linux-01 with a temporary user added to a copy of the admin's
    config: only their site's folder, upload and delete there, scripts/ not found, no shell, a user without SFTP cannot
    log in; all of it gone again (config, mounts, service) when no user has SFTP.

## Phase 6 steps (the migration)
**The end state (2026-11-13): no site has `.vns-publish` or any of Harbor's scripts any more; a `scripts` folder is
left only for the site's own scripts** (Martin: the site's own custom scripts stay where they are). Harbor's own copy
is the truth:
- System scripts (any version Harbor ever generated, recognised from git: harbor/state/script_history.json, made by
  dev/script_history.py; old names too, such as publish_local.sh, a renamed publish.sh) go to the migration's backup.
- System scripts changed by hand go to the backup too, and the migration lists them, so the change can be seen and, if
  it is still needed, made a custom script.
- The site's own scripts stay in the site's scripts folder, untouched; the admin's Run custom script runs them there.
  The folder goes only when nothing of the site's own is left in it.
- Settings (publish_prod.sh), Sync setup (data_sync.json) and publish status (.vns-publish) are in Harbor's copy already.
Steps:
- [x] 6a `harbor migrate --dry-run [site]`: what would go where, changing nothing; NOT ready when Harbor's copy differs
  from the site folder. (Tried on linux-01: every site ready.)
- [x] 6b Harbor's copy as the truth for a migrated site (`migrated.json` in its state): every reader and writer of
  settings, Sync setup and publish status uses the copy.
  - [x] Reading already falls back to the copy (2b). Writing: `settings.update/write_copy/remove`; harbor state sync
    leaves a migrated site's copy alone; Sync setup and publish status write only the copy (an error there stops them).
  - [x] Create, delete, release, move (here and to another server) and copy an environment or site without scripts;
    keep-alive, data sync and the build helper too. `site.json` in the state holds what the publish script held
    (configuration, folder, EnvironmentName): harbor site publish uses it. (tests/test_migrate.py; the env and site
    tests on linux-01 still pass against the old scripts)
  - [x] Moving a whole site to another server (harbor/sites/move.py) takes Harbor's state and secrets with it, under
    its new name there, and builds through harbor.
- [x] 6c The admin calls harbor, never a script in a site folder; custom scripts from Harbor's folder. For a migrated
  site the admin shows the scripts it had (site.json, written by the migration) and runs the harbor command each
  wrapper called (HARBOR_SCRIPTS in app.py); Publish all and the multi actions go through publish_status.py both with
  harbor:<scope>; a changed binding or HTTPS goes into Harbor's copy. (apache/tests/test_migrated_scripts.py)
  Custom scripts stay in the site's scripts folder and run from there.
- [x] 6d `harbor migrate [site]`: check, backup (/var/lib/harbor/backups/<site>/<time>.tar.gz, root only), marker,
  custom scripts moved, the folders removed. `harbor migrate --rollback <site>` puts it all back. (tests/test_migrate.py:
  the folder byte for byte as it was after a rollback.) Tried on linux-01 with mig.linux-01.vns.dk (2026-11-13): migrated,
  published through harbor, nothing written back into its folder; left migrated for Martin to try in the admin.
- [x] 6f A new site on a migrated server (`harbor migrate` of every site writes /var/lib/harbor/migrated.json) is made
  migrated: no scripts folder, the names of the scripts it would have had in site.json. (tests/test_migrate.py)
- Tried between servers (2026-11-13): mhs's Production copied to linux-02 as production-2 (HTTPS, the VNS.Harbor
  connection written over SSH, the Backend login there, its token reaches Harbor here); the migrated mig copied to
  linux-02 as mig.linux-02.vns.dk (its Harbor state along, set up by linux-02's harbor, published there). Found and
  fixed: create_prod.sh removes itself (harbor removed it again and stopped); a folder closed to others (users here)
  came without its ACL, so www-data could not enter it there; a failed move left the Harbor state there.
  Known, and left so: a server without the vns-build group shows the folder's group as a number (its build did not need it).
- [x] 6e The bridge release migrates every site (the cutover, step 1): update.sh runs `harbor migrate` after Harbor is
  installed (a site that is not ready is left and told); VERSION 1.2.0 with its CHANGELOG. Tried on linux-01
  (2026-11-13): every site migrated, every one answers. Released as v1.2.0 by Martin.
  - Found on linux-02 with the real release: the update.sh that runs is the one the server had (it replaces itself as
    it goes), so a server on 1.1.x did nothing of the bridge on its first update. 1.2.1: the admin updater, which runs
    after the new code is in place, does the bridge steps too (harmless to repeat). Tried on linux-02 put back on a real
    1.1.16: one Update installed Harbor and migrated its site.

## Phase 5 steps (other servers)
linux-02 (172.23.3.16) is the test server, reached from linux-01 (172.23.3.17) since 2026-11-13.
Harbor reaches another server with an SSH key of its own (/etc/harbor/ssh/id_ed25519, root only); a password is used
once to put the key there and is never stored.
- [x] 5a `harbor servers add <name> <host> [--user root] [--port 22]` (the password once, from HARBOR_SSH_PASSWORD),
  `harbor servers list|remove`: /var/lib/harbor/servers.json.
- [x] 5b `harbor servers status [name]`: the version handshake: its Ubuntu, Python, and the Harbor release it runs (or
  the old /vns), and whether this Harbor can work with it.
- [x] 5c `harbor servers install <name> [--admin <host name>]`: this release copied there and made current (an agent:
  the harbor command only), or also the admin site. Update is the same: the newest release here, made current there.
  Done 2026-11-13 for an agent (tests/test_servers.py): linux-02 added from linux-01 with its password once, the
  handshake (Ubuntu 26.04, Python 3.14, old VNS 1.1.16 with its admin), and Harbor installed there (`harbor self use`).
  The admin site on another server is installed or updated with the cutover (its installer is still /vns's).
- [x] 5d A Servers window in the admin (Server → Tools → Servers…): each server with its state and version, Add server
  (the password in the task's environment, once), Install or Update to this server's release, Remove (with the
  choice of uninstalling Harbor there and taking its key off; sites and /vns are never touched). This server is listed
  first. Tried on linux-02: removed with both, added and installed again.

## Phase 4 steps (server tools in the admin)
One "Server tools" window (Server menu) shows what the server has and does each action as a task with its steps. The
terminal scripts in sql/ keep asking as they do; the admin gives the answers as options and the passwords in the task's
environment (never on the command line).
- [x] 4a `harbor server status` (JSON): Ubuntu, SQL Server (installed, version, running), sqlcmd, whether the sa password
  is set in sql/, the backup and log shrink cron jobs, .NET SDKs and ASP.NET Core runtimes, Node.js.
- [x] 4b SQL Server, sqlcmd and the sa password without questions: `--edition`, `--with-tools`, `--yes`,
  `--delete-data`, the password from `HARBOR_SA_PASSWORD`.
- [x] 4c `harbor server cron on|off`: the backup and log shrink jobs added or removed once (the custom cron jobs stay).
- [x] 4d `harbor server dotnet install|update <channel>` and `harbor server node install <major>` (NodeSource).
- [x] 4e The Server tools window in the admin: a card per part with its state and actions, a dialog per action, the task
  window for its steps.
  Done 2026-11-13 (tests/test_server_tools.py, apache/tests/test_server_tools.py; tried on linux-01: status, cron on/off,
  .NET, a wrong sa password refused). The old "Install SQL tools" button in the SQL view stays until the cutover.

## Phase 3 steps (Harbor installed as releases)
/vns stays as it is until phase 7: its scripts, cron jobs and the sa password in sql/ keep working. Harbor itself moves
to releases that are never changed once installed, so an update can be undone.
- Layout: `/opt/harbor/releases/<version>/` (bin, harbor, apache, sql: everything Harbor runs), `/opt/harbor/current` →
  the release in use, `/usr/local/bin/harbor` → `current/bin/harbor`. The three newest releases are kept.
- [x] 3a `harbor self install <source>` installs a release from a copy of the repository (update.sh runs it after it has
  updated /vns, dev/deploy.sh after its markers: a working copy is copied again every time), `harbor self version`,
  `harbor self releases`, `harbor self rollback` (tests/test_self_install.py; on linux-01 since 2026-11-13). Paths that
  are kept elsewhere come from harbor/core/paths.py: from a release they name /opt/harbor/current.
- 3b and 3c move to the cutover (decided 2026-11-13): until /vns goes, its scripts, the admin and cron run /vns's own copy.
  Running the release from /vns/bin/harbor before then would make a rollback change harbor but not /vns/apache or the
  admin: half a system. At the cutover all of it runs from the release, and a rollback is whole.
- [x] 3b (at the cutover, done by 4a/4c) /vns/bin/harbor runs the release in /opt/harbor/current when there is one. What harbor renders into a site
  names /opt/harbor/current (never a release, which is removed later); the sql folder with the password stays /vns/sql.
- [x] 3c (done by 4a) The admin runs from the release (its venv in /opt/harbor/venv), still as the site admin.<host>.

## Phase 2 steps (state out of the site folders)
State in a site folder today: `scripts/publish_prod.sh` and `scripts/targets/<id>/publish_prod.sh` (an environment's
settings, its password too, at the top of the script that publishes), `scripts/data_sync.json` (Sync setup),
`.vns-publish/*.json` (publish status, package update checks). The generated scripts still run and read their settings
from themselves, so while they exist the old files stay the truth: Harbor keeps a copy in its own place, always equal,
and reads through one API. When the scripts are gone (2d, removed in phase 6) the new place becomes the truth.
- Layout: `/var/lib/harbor/sites/<site>/environments/<id>.json` (settings without passwords), `.../data_sync.json`,
  `.../publish/<scope>.json`; `/etc/harbor/secrets/sites/<site>/<id>.json` (passwords; folders 0700, files 0600, root).
- [x] 2a `harbor/state`: the store, and `harbor state sync [site]`, which makes Harbor's copy equal to the site folder
  (idempotent; an environment or site that is gone there goes here too). update.sh runs it for every site.
  (tests/test_state_store.py; on linux-01 after the deploy: 4 sites, no passwords there, so no /etc/harbor yet)
- [x] 2b One API for reading: harbor's settings, and the admin (environments, Sync setup, publish status), read the site
  folder while the old file is there, else Harbor's copy. (`settings.values/target_ids`, `script_ids` for the site folder
  alone; the admin's target_ids/parse_prod use them; lib/data_sync.py and lib/publish_status.py fall back too; tests/test_state_read.py)
- [x] 2c Every harbor command and admin action that changes a site's state syncs that site after; a deleted, renamed,
  copied or moved site or environment takes its state along (also to the other server in move_site).
  (harbor's main syncs the sites a command touched, all of them after `site receive`; the admin syncs all after each task,
  as root only; lib/data_sync.py and lib/publish_status.py write the copy as they write the site folder. Sync reads the
  site folder only, never its own copy. Tried on linux-01: a changed setting is in the copy at once.)
- [x] 2d The site scripts' work into harbor commands (publish, sync, clear logs, change environment, service tools), so
  nothing needs the files in the site folder. The scripts there then only call harbor; phase 6 removes them.
  - [x] The tools: check/restart/edit service, edit conf, restart Apache, clear logs, update packages and app permissions
    (Python), issue the certificate again, outdated, change environment, publish (`harbor site …`), and an environment's
    clear logs (`harbor env clear-logs`; its script no longer holds a password). The templates are wrappers with the
    site baked in (tests/test_site_tools.py against the templates as they were, tests/legacy/solutionfiles).
    update_admin_site.sh leaves a script that calls harbor alone, and upgrades a very old publish.sh to the wrapper
    with its folder and EnvironmentName. A real publish through harbor on linux-01 worked (12 s, status recorded).
  - [x] publish_prod.sh (Linux and Windows) → `harbor env publish` (tests/test_env_publish.py; the Windows publish tests in
    apache/tests/test_windows_prod.py run against the old script and harbor). The settings block stays in the script,
    which only calls harbor. A real publish to linux-01's production environment through harbor worked.
  - [x] create_prod.sh → `harbor env create` (CreateProdTests in apache/tests/test_windows_prod.py run against the old
    script and harbor). A real one on linux-01: a local Test environment made, published and synced in 15 s, then deleted.

- New site defaults (asked 2026-11-13): environment Development and publish folder `_development` (dialog, admin, `harbor site create`).

## Order after phase 2 (2026-11-13)
Phase 9 comes before phases 3–8: it depends only on phase 2, and Martin asked to have it tested on mhs.linux-01.vns.dk.
Phases 3–8 change how servers are installed and updated; they are done with Martin at hand.

## Phase 9 steps (NuGet package VNS.Harbor, Umbraco 17+)
- The package (`nuget/`): App_Plugins/VNS.Harbor (umbraco-package.json, a dashboard as a plain ES module on the
  backoffice's own import map, no build step) and controllers. Who may use it: members of the Umbraco user group
  "VNS Harbor" (alias vnsHarbor), made empty by the package; administrators add who should. Since 1.6.18: chosen in Harbor
  for each Umbraco user and environment (harbor/umbraco/access.py, Umbraco access… in the admin), the group is gone.
- The site's connection: `vns-harbor.json` in the folder the site runs from (root:www-data 0640), written by Harbor when
  it publishes: Harbor's address, the site and environment, a token for Harbor's API and a key for backoffice logins.
  Never in appsettings or the repository. The token and key are kept in /etc/harbor/secrets/sites/<site>/harbor.json.
- [x] 9a Automatic backoffice login: the admin's Backend button asks Harbor for a link; Harbor signs a one-time token
  (HMAC-SHA256 with the site's login key: site, environment, the Umbraco user chosen for it, expiry 60 s, a nonce) and
  the package's /umbraco/vns-harbor/login checks it, signs the user in with Umbraco's own sign-in and opens /umbraco.
  Each login is logged in Harbor (who, when, as whom).
- [x] 9b The dashboard "VNS Harbor": it asks Harbor (with the site's token) which environments it may sync settings
  and data to, starts a sync, and shows its steps as they come. Without access to Harbor it says that access to Harbor's
  address over HTTPS is needed, and the buttons stay off.
- [x] 9c Harbor's side: the token API (destinations, start, follow), `harbor site connect` writing vns-harbor.json
  (here; other servers later), the Umbraco user per environment in the admin.
- Done and tried on mhs.linux-01.vns.dk (package 17.0.2 from a local feed /srv/vns-nuget, nuget.config in the site):
  the Backend login, the dashboard without and with access, a settings sync to one and to all environments through the
  token API. Environments are always in the order main, Development, Test, Staging, Production (also the sync's steps).
  Only administrators get the automatic login for now (Martin decides whether more should).
- [x] A new Umbraco 17+ site gets VNS.Harbor (Create site); one that cannot be added is told, and the site is made all the
  same. The connection names Harbor's own address: the admin site on the server.
- [x] 9d Environments on other servers and Windows: vns-harbor.json written there at publish, over SSH (written whole,
  root:www-data 0640, the token on stdin) or on the IIS site's share; the login link checks that the package runs
  there. (tests/test_umbraco_backoffice.py; not tried on a real remote yet: linux-01 cannot reach linux-02 over SSH.)
  The package is on nuget.org (Martin publishes it).

## Kept as files that can be changed by hand (asked 2026-11-13)
- `apache/solutionfiles/csharp/umbraco/project` (the Umbraco site a new site starts from: Program.cs, the csproj,
  appsettings.json, wwwroot, Views, uSync) changes over time. It stays plain files in Harbor, which anyone can
  overwrite, change, remove or add to, with no code to change. `harbor site create` copies what is there; when Harbor
  moves to /opt/harbor (phase 3), a server can have its own copy that is used instead of the bundled one, and an
  update never overwrites it.
- `sql/clean_umbraco7_db.sh` and `sql/cron/delete_old_2dm_data.sh` (with their .sql) are custom scripts for some
  servers: not part of harbor, kept as they are where they exist (also by the bridge release and the cutover).

## The cutover, when everything is done and works (asked 2026-11-13)
In this order:
1. Release the next version of the scripts. That release is the bridge: when an existing server runs its
   update, it installs Harbor, updates every site, removes the system scripts from each site's `scripts` folder (the
   site's own custom scripts stay), and deletes the `scripts` folder when it is then empty.
2. Delete everything old from the repository (the scripts, `/vns` wrappers and what only they used).
3. Rename this folder to VNS.Harbor and link it to https://github.com/schlagerdk/VNS.Harbor.
4. Release VNS Harbor 1.0.0 from there. Every server then runs Harbor 1.0.0.
5. Only then is the old repository deleted on GitHub (by Martin), once every server has taken the bridge release.

## Cutover steps (agreed 2026-11-13, after every server ran 1.2.2)
- [x] 2a The sa password in Harbor (/etc/harbor/secrets/sql.json, root only): harbor reads it when no wrapper passes it,
  `harbor sql import-sa-password` takes it from sql/ once, Set sa password and the install write it too. The backup and
  log shrink jobs are harbor commands (`harbor server cron upgrade`: same times and logs; custom jobs stay). The admin
  updater runs both. (tests/test_server_tools.py; on linux-01 the password is used from Harbor with no wrapper)
- [x] 2b The admin calls harbor directly, never /vns/apache/*.sh: HARBOR_WRAPPERS in app.py names the harbor command
  each wrapper ran (harbor_argv); Install SQL tools is `harbor sql install-sql-tools`. Left for 2c/2d: the updater
  (update.sh, update_admin_site.sh) and a fallback that reads the default Umbraco version from create_site.sh.
- [x] 2c `harbor self update [--ref vX]` (harbor/install/update.py) fetches a release from VNS.Harbor and runs
  `harbor self finish-update` from the fetched copy, so a release always installs itself (an older one, without it, is
  installed as its update.sh did). REPOSITORY in a copy names where it came from: installed from the old repository, any release
  on VNS.Harbor is newer (Harbor starts its own versions); none there, nothing to update to, never a branch. The
  admin's Update and its check, and update.sh without a source, use it. (tests/test_self_update.py,
  apache/tests/test_system_update.py; on linux-02 `harbor self update --ref v1.2.2` from the old repository worked.)
  VERSION 1.3.0 with its CHANGELOG: Martin releases it, the last release of the scripts.
- Released: 1.3.0 by Martin; every server runs it (2026-11-13). Checked on test-01: Harbor 1.3.0, the sa password used
  from Harbor, both cron jobs run harbor, 21 sites answer.
- [x] 3 Martin renames the folder to VNS.Harbor and links it to https://github.com/schlagerdk/VNS.Harbor.
  Done 2026-11-13: folder renamed, origin is VNS.Harbor, main pushed there without tags.
  **Only main goes there, never the v1.x tags**: a server on VNS 1.3.0 takes any release in VNS.Harbor as newer, so an
  old tag there would be installed again and again. Harbor's own versions start at v1.0.0 (cutover step 4).
- [x] 2d + 4 The old code goes (wrappers, script templates, update.sh/init.sh; tests/legacy is kept, the tests compare with it); Harbor and the admin run
  from /opt/harbor (3b, 3c); Harbor 1.0.0 released from VNS.Harbor. A server on 1.3.0 runs `harbor self update`, which
  fetches 1.0.0 and runs its own `self finish-update`: that is what moves a server over, so it must do all of it.
  Decided (2026-11-13): /vns stays on the servers as it is (custom scripts in /vns/sql and their cron lines live there),
  but nothing of Harbor's uses it any more; /vns/bin/harbor becomes a link to /usr/local/bin/harbor, so anything left
  that calls it runs the current Harbor. Removing /vns is phase 7.
  - [x] 4a The admin runs from the release: code in /opt/harbor/current/apache/solutionfiles/admin/app, its Python in
    /opt/harbor/venv, its data (config.json, audit.log, sql-connections.json, system-update.*, static/vendor) where it
    was, /var/www/<admin>/app (HARBOR_ADMIN_DATA in the service). The apache folder is the release's, never config's.
    Done 2026-11-13 (tests/test_admin_site.py); on linux-01 with dev/deploy.sh: the admin runs from the release. The old
    code and venv in /var/www/<admin> are left as they were (unused).
  - [x] 4b `harbor admin install|update|set-password|uninstall` (install_admin_site.sh, update_admin_site.sh,
    set_password.sh, uninstall_admin_site.sh in Python); `harbor server init` (apache/init.sh).
    Written 2026-11-13; `admin update` tried on linux-01. Install and server init on a new server: 4d.
  - [x] 4c `self finish-update` of 1.0.0: install the release, the server-wide steps update.sh did (TLS policy, Apache
    confs, state sync, migrate, sa password, cron), the admin moved to the release, /vns/bin/harbor linked. What is sent
    to another server names /opt/harbor/current (there since 1.1.x on every server), never /vns.
    Written 2026-11-13: finish-update installs the release and runs `self after-update` from it; the keep-alive job, the
    .sql files and a site move use the release; the sa password is Harbor's own (the scripts in /vns/sql only get it
    while they are there). dev/deploy.sh goes this way: on linux-01 every step ran. A real update from 1.3.0: 4e.
  - [x] 4d A new server: install.sh (apt basics, the newest release fetched, `harbor server init`, the admin) instead of
    init.sh + update.sh + apache/init.sh.
  - [x] 2d The old code goes: the wrappers in apache/ and sql/, the site script templates, update.sh, init.sh,
    install_nodejs.sh, the admin's shell installers and the shell helpers only they used. Done 2026-11-13:
    - A new site records the names of the scripts it would have had (migrate.SITE_SCRIPTS) and never gets a scripts
      folder; an environment's settings go straight into Harbor (env create); a site that still has its scripts is told
      to run `harbor migrate` first. Reading a site's scripts stays, so `harbor migrate` can still move one over.
    - The admin and run_create_prod run `harbor env create` with the site's values instead of a rendered create_prod.sh.
    - The custom SQL scripts (clean_umbraco7_db, delete_old_2dm_data) are not Harbor's: kept locally in misc/ (not in git).
    - Changed from the plan: **tests/legacy stays** (tests only, never in a release). Most tests compare harbor with
      the frozen scripts; without them most coverage would go. Added there: tests/legacy/vns-sql (/vns/sql as 1.3.0
      left it: what import-sa-password reads), tests/legacy/wrappers (the 1.3.0 templates and apache wrappers), and
      the shell helpers. The tests of the wrappers themselves and of update.sh/init.sh/update_admin_site.sh went.
      851 tests pass on linux-01; on linux-01 a site made and deleted through harbor.
  - [x] 4f The NuGet package (nuget/) gets its own docs, README and icon, as VNS.Umbraco has them
    (github.com/schlagerdk/VNS.Umbraco/tree/v18/docs): icon.png and LICENSE.md taken from there, a README.md of its own
    (asked 2026-11-13). Done: nuget/docs, packed at the root of the .nupkg as VNS.Umbraco does. The package version is
    still 17.0.6: a new one is needed before it goes to nuget.org (Martin).
  - [x] 4g A clean layout (asked 2026-11-13): bin/harbor, harbor/, admin/, lib/, templates/{sites,admin,apache,sql},
    tests/ (tests/admin for the admin's); paths in harbor/core/paths.py. Done: what is sent to another server sources
    /opt/harbor/current/lib/common.sh, else /vns/apache/lib/common.sh (a server on VNS 1.x). On linux-01: the admin
    runs from /opt/harbor/current/admin, keep-alive from lib/, a site made, deleted and published.
  - [x] 4k Site publish: the site's environment decides the build (asked 2026-11-13): Staging and Production are
    Release, Development and Test Debug; without one, what the site was made with (tests/test_site_tools.py).
  - [x] 4l A NuGet package added without a version gets the newest stable one from nuget.org, never Version="*"
    (added without a restore, dotnet wrote *) (asked 2026-11-13; tests/admin/test_package_versions.py).
  - [x] 4m VNS.Harbor package 18.0.1: Umbraco's Administrators may always use the dashboard, beside the VNS Harbor group.
  - [x] 4h Branding (asked 2026-11-13): a VNS Harbor logo for the header, the login and elsewhere; the VNS logo moves
    from the header to the bottom of the page and the login as "Powered by VNS" (as "Created by VNS" on vns.dk).
    Done: admin/static/harbor-mark.svg (a lighthouse over the water, the admin's colours) in the header, the login and as
    the favicon; the name is VNS Harbor; admin/static/vns-logo-footer.png (240 px) in the footers.
  - [x] 4i The terminal's scrollbar (task and shell windows) styled for the dark theme: thin and dim, not the light
    browser default (asked 2026-11-13, screenshot of a publish).
  - [x] 4j Found on test-01 (2026-11-13): every C# publish failed (the build user could not write Umbraco's schema files):
    a site folder closed to others (8b2) before it was built has the ACL group::r-x, and chmod g+w only changes the
    mask. lib/build_as.py now sets the group's own entry (setfacl -m g::rwx) before each build
    (tests/admin/test_build_as.py). test-01 was fixed by hand until this is released.
  - [x] 4n Found 2026-11-13: a publish to an environment that exists left out all of wwwroot (its media), so the
    packages' own code in wwwroot/App_Plugins (VNS.Harbor's dashboard, uSync and VNS.Umbraco updates) never reached it.
    wwwroot/App_Plugins now always goes along (rsync, and rclone for Windows); the rest of wwwroot stays as it is.
    On linux-01: mhs's staging, production and test got the dashboard, their media untouched.
  - [x] 4o Found 2026-11-13: an environment connected after the admin moved to the release got an empty Harbor address
    (the admin was found by its service's WorkingDirectory in /var/www). The admin site is now found by its login
    (app/config.json) wherever its code runs (harbor/install/admin.is_admin_site; lib/site_permissions.py and the
    servers' handshake the same). mhs's environments on linux-01 connected again.
  - [x] 7 (asked 2026-11-13: the custom SQL scripts have a new home on every server) after-update removes /vns once nothing
    the server runs names it (cron, crontab, systemd, Apache), and not while it holds the sa password Harbor lacks; it
    is backed up first (/var/lib/harbor/backups/vns-<time>.tar.gz, root only).
  - Tried 2026-11-13 on linux-02, a real 1.3.0: dev/deploy.sh runs what 1.3.0's own update runs after it fetched the
    release (self finish-update from a copy). 1.0.0 in use, the admin on the release (login, logo, libraries), keep-alive
    on the release, /vns backed up and removed, both sites answer. Found and fixed: /vns-offline counted as /vns.
  - [x] 4e REPOSITORY schlagerdk/VNS.Harbor, VERSION 1.0.0, CHANGELOG, README; tried with dev/deploy.sh and a real update on
    linux-02 from 1.3.0. Martin releases it.
- [x] 6 No server has /vns any more (Martin, 2026-12-03). Left in the code, harmless, for a clean-up: /vns fallbacks in
  update.py, paths.SA_SCRIPTS, `source … || source /vns/apache/lib/common.sh` in the environment scripts, servers.py's
  /vns/VERSION. Asked first (2026-11-13): everything about /vns goes from Harbor: removing
  /vns (update.py remove_vns), the /vns fallbacks (common.sh sent to other servers, the sa scripts in /vns/sql,
  /vns/bin/harbor), the migration of sites that still have scripts (harbor migrate and the readers of a site's
  scripts folder), and what only those used.
- [x] 5 Martin deletes the old repository on GitHub once every server has taken 1.3.0. Done 2026-11-13.

## Phase 1 steps
- [x] Package skeleton: `harbor/`, `bin/harbor`, `harbor/core/system.py` (System, RecordingSystem), `harbor/cli.py`
- [x] Tests on Linux: `dev/test.sh` (linux-01, user vns-test), `.github/workflows/tests.yml`
- [x] Test server deploy without a release: `dev/deploy.sh` (linux-01)
- [x] `set_servername.sh` → `harbor server set-servername` (parity tests in tests/test_server_apache.py)
- [x] `lib/domain_names.py` → `harbor/core/names.py` (old file re-exports)
- [x] 1a `harbor/core/bindings.py`: bindings, aliases, certificate domains, project and publish folder names, exclude_from_build (tests/test_core_bindings.py)
- [x] 1a `harbor/core/templates.py` (render, set_site_vars) and `harbor/core/ports.py` (allocate_ports, same lock and reservations) (tests/test_core_templates.py)
- [x] 1a `harbor/core/site_config.py`: Apache config (HTTP only too), service, HTTPS, Umbraco HTTPS settings, default site, certificates with aliases, production TLS config (tests/test_core_site_config.py). Left for the CLI: ask, install_scripts, render_to
- [x] 1a `harbor/environments/settings.py` (prod.sh: environments, settings read as bash reads them, SSH), `harbor/core/dotnet.py`, `harbor/environments/windows.py` (tests/test_environments.py)
- [x] Task window: `System.step/warn` send OSC 7777 events with HARBOR_PROGRESS=1 (set for every admin task); the admin shows actions (auto_close tasks, not shells) in `#dlg-task` with steps, or a script's latest line, the output folded out on failure or warnings, and closing by itself on success. Ported commands should use `system.step` for their main steps.
- [x] Try the task window on linux-01 with real actions (user; used since)
- [x] Check service is a status window: `harbor/sites/service.py` (systemctl show + journalctl, here or over SSH), `/api/sites/<name>/service`, `#dlg-service` (tests/test_sites_service.py)
- [x] 1b install_tls_policy, install_apache_conf, fix_permissions → `harbor server install-tls-policy`, `harbor server install-apache-conf`, `harbor site fix-permissions` (tests/test_server_install.py); run for real by update.sh on linux-01
- [x] 1b test_action, prod_action, windows_file(s) → `harbor site action`, `harbor env action`, `harbor env windows-file(s)` (tests/test_actions.py); what runs on another server is sent word for word as before
- [x] Processes apart from Terminals in the header: the server marks a session as a process (`terminal_process`); actions are listed under Processes and open their window again; Terminals shows only shells
- [x] 1c copy_site → `harbor site copy` (tests/test_sites_copy.py, on the shared fake server in tests/harness.py)
- [x] 1c setup_site → `harbor site setup` (tests/test_sites_setup.py)
- [x] 1c delete_site → `harbor site delete` (tests/test_sites_delete.py)
- [x] 1c change_binding → `harbor site binding` (tests/test_sites_binding.py); old tests that read a converted script use `script_text()`, which prefers tests/legacy
- [x] 1c change_binding_prod → `harbor env binding` (tests/test_env_binding.py); the script sent to the environment stays word for word
- [x] 1c create_site → `harbor site create` (tests/test_sites_create.py); the admin reads the default Umbraco version from harbor/sites/create.py; edits keep a file's line endings (the bundled views have CRLF)
- [x] Design: the Protocol select in Add environment is the HTTPS option card; Environment is four choices in its colours (New site, Add environment, Set up site)
- [x] Copy site on this server can move: Remove it here afterwards (+ Also delete the old folder) and Stop the site here while copying, as for another server; `harbor site copy --remove-source config|all --stop-source`; only a site without environments can be moved, and only by a user who may delete it
- Design: other native selects (Build Debug/Release and the like) the same way, as they come up
- [x] 1d register_env → `harbor env register` (tests/test_env_register.py); create_prod.sh (a site template) still writes the settings, run as before
- [x] 1d remote_site → `harbor env remote` (tests/test_env_remote.py); values sent are quoted for any POSIX shell (shlex) instead of bash's %q, compared word by word
- [x] 1d adopt_site → `harbor site adopt` / `harbor site release`, carry_snippets → `harbor env carry-snippets` (tests/test_sites_adopt.py)
- [x] 1d sync_env → `harbor env sync` (tests/test_env_sync.py, rsync run for real on both sides); `Site` honours VNS_WEB_ROOT as common.sh does (a test hook)
- [x] 1d data_sync → `harbor env data-sync` (tests/test_env_data.py); it uses apache/lib/data_sync.py's functions directly and runs the settings and data syncs in-process
- [x] 1d move_env → `harbor env move` (tests/test_env_move.py: each case on two fake servers built alike, rsync real, create_prod/publish_prod played by a fake bash); a real copy linux-01 → linux-02 failed cleanly on the network (linux-01 cannot reach linux-02 on SSH yet) and was undone
- [x] 1d move_site → `harbor site move` / `harbor site receive` (tests/test_sites_move.py: two fake servers per side; the script receives with its own --receive, harbor with harbor site receive). Not yet tried for real: linux-01 → linux-02 SSH is blocked in the network (linux-02 → linux-01 internally is open, but needs a login)
- [x] 1e sql/* → `harbor sql …` (tests/test_sql.py); sqlcmd gets the sa password in SQLCMDPASSWORD instead of -P. The wrappers keep the line `sa -U sa -P '…' -i scripts/<x>.sql`, so set_sa_password.sh, install_server.sh and update.sh (which reads drop_db.sh) find and keep the password as before. The custom scripts stay outside harbor

## How a script is moved
1. Freeze the script as it is in `tests/legacy/` (and `tests/legacy/lib/` for what it sources).
2. Write the command in `harbor/`, reaching the server only through `System`.
3. Parity test: the frozen script and the command against the same fake root give the same files, commands and output.
   A difference on purpose is a test of its own that says why.
4. The script becomes `exec "$(dirname "$(readlink -f "$0")")/../bin/harbor" <group> <command> "$@"`.
5. `dev/test.sh` (all tests on Linux), `dev/deploy.sh`, and the command run on linux-01.

## Notes
- `apache/lib/domain_names.py` now runs `harbor` from beside the apache folder. A test that puts the apache folder
  elsewhere must link `lib/domain_names.py` to the real one (as the existing tests now do), or copy `harbor` beside it.
- The script ran programs with sudo; harbor runs as root and does not. Parity tests compare without the sudo.
- An older test that runs a script which is now a wrapper runs the frozen copy in `tests/legacy/` instead: it tests the
  behaviour that was, and the parity tests show harbor has it.

- The harness (tests/harness.py) must redirect every server path a script writes or deletes. /var/log/apache2 and
  /root/.acme.sh were missing: the frozen delete_site.sh tried the real ones, and only the unprivileged test user stopped it.

## Test baseline
On linux-01 (Linux, Node) 6 tests fail, the same as v1.1.13 before this work:
test_database_info (3), test_editor_models (1), test_package_updates (1), test_terminal_completion (1).
