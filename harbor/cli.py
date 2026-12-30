"""harbor <group> <command> [arguments]: everything the admin site and the scripts do, as one command.

Each command has the arguments its script had, and reads the same VNS_* settings from the environment, so a script
that has become a wrapper behaves as before.
"""
import argparse
from contextlib import nullcontext
import os
import sys

from harbor.core.system import CommandFailed, Stop, System


def _servername(args, system):
    from harbor.server.apache import set_servername
    set_servername(system)


def _apache_conf(args, system):
    from harbor.server.apache import install_apache_conf
    install_apache_conf(system)


def _apache_restart(args, system):
    from harbor.server.apache import install_restart
    install_restart(system)


def _tls_policy(args, system):
    from harbor.server.apache import install_tls_policy
    install_tls_policy(system, start_if_stopped=args.start_if_stopped)


def _fix_permissions(args, system):
    from harbor.sites.permissions import fix_permissions, permissions_needed
    # The environment, as the script read it: VNS_TARGET, the older single one when it is not set
    if args.check:
        import json
        print(json.dumps(permissions_needed(system, args.site, args.scope, os.environ.get("VNS_TARGET") or "prod")))
        return
    fix_permissions(system, args.site, args.scope, os.environ.get("VNS_TARGET") or "prod")


def target():
    """The environment, as the scripts read it: VNS_TARGET, the older single one when it is not set"""
    return os.environ.get("VNS_TARGET") or "prod"


def _site_action(args, system):
    from harbor.sites import actions
    from harbor.core.system import Stop
    if args.action == "issue_certificate":
        actions.issue_certificate(system, args.site, yes=args.yes or args.argument == "--yes")
    elif args.action == "change_env":
        actions.change_environment(system, args.site, args.argument or "")
    else:
        raise Stop(f"Unknown action: {args.action}")


def _environment_action(args, system):
    from harbor.environments import actions
    from harbor.core.system import Stop
    if args.action == "issue_certificate":
        actions.issue_certificate(system, args.site, target(), yes=args.yes or args.argument == "--yes")
    elif args.action == "change_env":
        actions.change_environment(system, args.site, target(), args.argument or "")
    else:
        raise Stop(f"Unknown action: {args.action}")


def _copy_site(args, system):
    from harbor.sites.copy import copy_site
    copy_site(system, args.source, args.target, args.binding, args.database or "", stop_source=args.stop_source, remove_source=args.remove_source or "")


def _convert_site(args, system):
    from harbor.sites.convert import convert_site
    convert_site(system, args.unit, args.to, args.database or "", args.login or "", args.file or "", args.key or "", args.by or "")


def _convert_info(args, system):
    import json
    from harbor.sites.convert import overview
    print(json.dumps(overview(system, args.units)))


def _convert_remote(args, system):
    from harbor.sites.convert import remote
    remote(system, args.site, args.target, args.action, args.arguments)


def _convert_move(args, system):
    from harbor.sites.convert import move_site
    move_site(system, args.unit, args.database, args.login or "", args.keep_login, args.key or "", args.by or "")


def _convert_transfer(args, system):
    from harbor.sites.convert import transfer_database
    transfer_database(system, args.database, args.name, args.login, args.move)


def _convert_database(args, system):
    from harbor.sites.convert import convert_database
    convert_database(system, args.database, args.to, args.name, args.login or "", args.id or "", args.by or "")


def _copy_sqlite(args, system):
    from harbor.sites.convert import copy_sqlite
    copy_sqlite(system, args.path, args.name, args.login, args.site or "", target())


def _convert_side(args, system):
    from harbor.sites.convert import convert_side
    convert_side(system, args.action, args.path, args.database or "", args.connection or "", args.engine or "", args.port or "", args.login or "")


def _convert_across(args, system):
    from harbor.sites.convert import convert_across
    convert_across(system, args.database, args.source_server or "", args.source_connection, args.target_server or "", args.target_connection or "",
                   args.target_engine or "", args.target_port or "", args.name, args.login or "")


def _export(args, system):
    from harbor.sites import export
    if args.action == "site":
        export.export_site(system, args.name, args.os, [item for item in (args.targets or "").split(",") if item], args.delete, args.by or "", args.keep)
    elif args.action == "restore":
        export.restore(system, args.name)
    elif args.action == "restore-here":
        export.restore_here(system, args.name)
    elif args.action == "snapshot":
        export.snapshot_here(system, args.name, args.unit)
    elif args.action == "forget":
        export.forget(system, args.name)
    elif args.action == "downloaded":
        export.downloaded(system, args.name)
    elif args.action == "list":
        export.export_list(system, [item for item in (args.units or "").split(",") if item])
    else:
        export.cleanup(system)


def _convert_rollback(args, system):
    from harbor.sites.convert import rollback_to
    rollback_to(system, args.id, leave=args.leave_databases)


def _convert_delete(args, system):
    from harbor.sites.convert import delete_old
    delete_old(system, args.id, leave=args.leave_databases)


def _convert_relay(args, system):
    from harbor.sites import convert
    if args.step == "prepare":
        convert.relay_prepare(system, args.unit, args.key or "")
    elif args.step == "stop":
        convert.relay_stop(system, args.unit, args.key or "")
    elif args.step == "login":
        convert.relay_login(system, args.unit, args.key or "")
    elif args.step == "switch":
        convert.relay_switch(system, args.unit, args.engine or "", args.database or "", args.login or "", args.key or "", args.running, args.by or "", args.origin or "")
    elif args.step == "sqlite":
        convert.relay_sqlite(system, args.unit, args.key or "", args.by or "", args.incoming or "", args.file or "", args.running, args.origin or "")
    elif args.step == "resume":
        convert.relay_resume(system, args.unit)
    else:
        convert.relay_finish(system, args.unit, args.engine or "", args.database or "", args.login or "", args.key or "", args.running, args.by or "")


def _setup_site(args, system):
    from harbor.sites.setup import setup_site
    setup_site(system, args.site, args.binding, args.certificate, args.environment, check=True)


def _convert_kind(args, system):
    from harbor.sites.convert_kind import convert, convert_to_html
    if args.to == "html":
        convert_to_html(system, args.site, args.rest)
    else:
        convert(system, args.site, args.root_files)


def _to_environment(args, system):
    from harbor.sites.to_environment import convert, convert_back, from_project
    if args.project_from:
        # Sent from the server its main site is on (Remove…, Make it a main site, harbor/sites/adopt.py)
        from harbor.state.migrate import server_migrated
        from_project(system, args.site, args.project_from, args.publish_folder, [], args.made_from or "its main site", server_migrated(system))
    else:
        (convert_back if args.back else convert)(system, args.site)


def _rename_site(args, system):
    from harbor.sites.rename import problem, rename_site
    if args.check:
        # Asked by its Rename… dialog while a name is typed: nothing is changed
        import json
        print(json.dumps({"problem": problem(system, args.site, args.new_name, args.project)}))
        return
    rename_site(system, args.site, args.new_name, args.project, args.binding)


def _name_check(args, system):
    # Asked by the New site dialog while a folder name is typed: nothing is changed
    import json
    from harbor.sites.create import name_problem
    print(json.dumps({"problem": name_problem(system, args.site)}))


def _create_external(args, system):
    from harbor.sites.receive_build import create_external
    create_external(system, args.site, args.project, args.binding, args.https, args.environment)


def _receive_build(args, system):
    from harbor.sites.receive_build import receive_build
    receive_build(system, args.site, args.binding, args.https, args.environment, args.keep, args.appsettings,
                  sys.stdin.buffer if args.stdin else None, args.by, args.commit, args.dirty, scripts_trusted=not args.scripts_pending)


def _rollback_build(args, system):
    from harbor.sites.receive_build import rollback
    rollback(system, args.site)


def _delete_site(args, system):
    from harbor.sites.delete import delete_site
    delete_site(system, args.site, args.certificates, args.scope, os.environ.get("VNS_TARGET", ""))


def _change_binding(args, system):
    from harbor.sites.bindings import change_binding
    change_binding(system, args.site, args.binding, args.aliases, yes=args.confirm == "--yes" or args.yes)


def _create_site(args, system):
    from harbor.sites.create import create_site
    create_site(system, args.arguments)


def _register_environment(args, system):
    from harbor.environments.register import register_environment
    register_environment(system, args.site)


def _remote_action(args, system):
    from harbor.environments.remote import remote_action
    remote_action(system, args.site, args.action, target())


def _adopt_site(args, system):
    from harbor.sites.adopt import adopt_site
    adopt_site(system, args.site, args.main, args.environment)


def _release_site(args, system):
    from harbor.sites.adopt import release_site
    release_site(system, args.main, args.environment, args.main_site)


def _carry_snippets(args, system):
    from harbor.environments.snippets import carry_snippets
    carry_snippets(system, args.site, target())


def _sync_environments(args, system):
    from harbor.environments.sync import sync_environments
    sync_environments(system, args.site, args.source, args.destination, args.data or "", args.dry_run)


def _data_sync(args, system):
    from harbor.environments.data import data_sync
    data_sync(system, args.site, args.action, args.source, args.destinations, args.option[0] if args.option else "")


def _rename_environment(args, system):
    from harbor.sites.rename import environment_problem, rename_environment
    if args.check:
        # Asked by its Rename… dialog while a name is typed: nothing is changed
        import json
        print(json.dumps({"problem": environment_problem(system, args.site, target(), args.new_name)}))
        return
    rename_environment(system, args.site, target(), args.new_name, args.binding)


def _move_environment(args, system):
    from harbor.environments.move import move_environment
    move_environment(system, args.site, args.environment)


def _move_site(args, system):
    from harbor.sites.move import move_site
    move_site(system, args.site)


def _receive_sites(args, system):
    from harbor.sites.move import receive
    receive(system, args.incoming, args.sql_server)


def _sql(args, system):
    from harbor.sql import databases, server
    name = args.command.replace("-", "_")
    module = server if name in ("install_server", "update_server", "uninstall_server", "install_sql_tools", "uninstall_sql_tools",
                                "set_sa_password", "import_sa_password", "own_connections") else databases
    words = {"copy": 2, "drop": 2, "create": 1, "restore": 1}.get(name, 0)
    # The answers the admin gives as options (each is asked in the terminal when it is not given)
    options = {key: getattr(args, key) for key in ("edition", "with_tools", "assume_yes", "delete_data")
               if getattr(args, key, None) not in (None, "")}
    if getattr(args, "older_ubuntu", False):
        options["older_ubuntu"] = True
    getattr(module, name)(system, *getattr(args, "names", [])[:words], **options)


def _postgres(args, system):
    from harbor.sql import postgres
    name = args.command.replace("-", "_")
    if name == "uninstall":
        postgres.uninstall(system, delete_data=args.delete_data, with_tools=args.with_tools)
    else:
        getattr(postgres, name)(system)


def _users_sync(args, system):
    import json
    from harbor.server.users import sync
    try:
        if args.config:
            users = json.loads(system.path(args.config).read_text()).get("users", [])
        else:
            users = json.loads(sys.stdin.read() or "[]")
    except (OSError, ValueError) as error:
        raise Stop(f"The admin's users could not be read: {error}")
    if not isinstance(users, list):
        raise Stop("The admin's users must be a list.")
    sync(system, users)


def _users_sftp(args, system):
    from harbor.server import sftp
    from harbor.server.users import linux_name, mapping
    if args.command == "mounts":
        sftp.remount(system)
        return
    name = linux_name(system, args.user) or (args.user if any(entry.get("linux") == args.user for entry in mapping(system).values()) else "")
    if not name:
        raise Stop(f"No Linux user for {args.user}.")
    if args.command == "sftp-password":
        sftp.set_password(system, name, os.environ.get("HARBOR_SFTP_PASSWORD", ""))
    else:
        sftp.set_keys(system, name, sys.stdin.read())


def _migrate(args, system):
    import json
    from harbor.state import migrate
    if args.rollback:
        migrate.rollback(system, args.site or "")
        return
    if not args.dry_run:
        migrate.migrate_all(system, args.site)
        return
    plans = migrate.dry_run(system, args.site) if not args.json else [migrate.plan(system, name) for name in ([args.site] if args.site else migrate.sites(system))]
    if args.json:
        print(json.dumps(plans, indent=2))
    if not all(item["ready"] for item in plans):
        raise Stop("", 2)


def _windows_move(args, system):
    """Environments on Windows moved to a Linux server Harbor knows (harbor/environments/windows_move.py)"""
    import json
    from harbor.environments import windows_move
    if args.action == "list":
        print(json.dumps(windows_move.candidates(system), indent=2))
    elif args.action == "move":
        if args.site:
            windows_move.move(system, args.site, args.target, args.server, args.alias)
        else:
            # The admin's choice: [{"site", "target", "alias"}], in VNS_WINDOWS_MOVES
            windows_move.move_all(system, json.loads(os.environ.get("VNS_WINDOWS_MOVES") or "[]"), args.server)
    elif args.action == "refresh":
        if args.site:
            windows_move.refresh(system, args.site, args.target, pause=args.pause)
        else:
            windows_move.refresh_all(system, pause=args.pause)
    elif args.action == "take-over":
        windows_move.take_over(system, args.site, args.target)


def _windows_sites(args, system):
    """A Windows server's sites listed where they are (harbor/server/windows_sites.py)"""
    import json
    from harbor.server import windows_sites
    if args.command == "sites":
        print(json.dumps({"sites": windows_sites.folders(system, args.server, everything=args.all)}))
    elif args.command == "site-files":
        windows_sites.site_files(system, args.server, args.folder)
    elif args.command == "windows-sites":
        windows_sites.configure(system, args.name, args.state == "on", args.exclude)


def _server_files(args, system):
    """A server in Servers' own files, one operation (harbor/server/server_files.py)"""
    from harbor.server import server_files
    server_files.files(system, args.name)


def _windows(args, system):
    """Sites moved from a Windows server (harbor/sites/windows_import.py); the SMB password in VNS_SMB_PASSWORD"""
    import json
    from harbor.sites import windows_import
    password = os.environ.get("VNS_SMB_PASSWORD", "")
    if getattr(args, "server", ""):
        # A Windows server kept in harbor servers: its share and login
        from harbor.server import servers
        args.share, args.user, password, args.domain = servers.windows_login(system, args.server)
    if args.command in ("list", "import", "import-all") and not (args.share and args.user):
        from harbor.core.system import Stop
        raise Stop("Give the share and --user, or --server with a Windows server kept in harbor servers.")
    if args.command == "list":
        print(json.dumps({"folders": windows_import.list_folders(system, args.share, args.user, password, args.domain)}, indent=2))
    elif args.command == "import":
        windows_import.import_site(system, args.share, args.folder, args.binding, args.user, password, args.domain, args.aliases)
    elif args.command == "import-all":
        # The admin's choice: [{"folder", "binding", "aliases"}], in VNS_WINDOWS_SITES
        windows_import.import_all(system, args.share, json.loads(os.environ.get("VNS_WINDOWS_SITES") or "[]"), args.user, password, args.domain)
    elif args.command == "refresh":
        windows_import.refresh(system, args.site, pause=args.pause)
    elif args.command == "refresh-all":
        windows_import.refresh_all(system, pause=args.pause)
    elif args.command == "take-over":
        windows_import.take_over(system, args.site)


def _dns(args, system):
    from harbor.server import dns_move
    dns_move.move(system, args.domain, args.to, args.account or "")


def _servers(args, system):
    import json
    from harbor.server import servers
    if args.command == "add":
        servers.add(system, args.name, args.host, args.user, args.port, os.environ.get("HARBOR_SSH_PASSWORD", ""))
        if args.member:
            # A master's new server is its member at once: its Harbor this one's, then joined and made known to the others.
            # An empty one (no Harbor, admin or sites) waits for Set up on its card: a new Harbor, or another server moved there
            from harbor.server import master
            from harbor.server.server_move import empty
            found = servers.status(system, args.name)
            # A mail server (mailcow there): no Harbor, no member; Mail uses it from its card
            if found.get("mailcow"):
                system.say(f"{args.name} is a mail server (mailcow): choose Use for Mail on its card. Harbor is not installed there.")
                return
            if empty(found):
                system.say(f"{args.name} is empty: set it up from its card, as a new Harbor or with another server moved there.")
                return
            servers.install(system, args.name)
            master.join(system, args.name)
    elif args.command == "proxmox-migrate":
        from harbor.server import proxmox
        proxmox.migrate(system, args.name, args.node)
    elif args.command == "mail-setup":
        from harbor.server import mail_server
        networks, labels = [], {}
        for given in args.network or []:
            network, _, label = given.partition("=")
            try:
                cleaned = mail_server.clean_network(network)
            except ValueError as error:
                raise Stop(str(error)) from None
            networks.append(cleaned)
            if label.strip():
                labels[cleaned] = label.strip()[:60]
        mail_server.setup(system, args.name, args.hostname, args.tz, networks, labels, os.environ.get("HARBOR_MAILCOW_PASSWORD", ""))
    elif args.command == "mail-relay":
        from harbor.server import mail_server
        import json
        if args.set:
            # From the admin in the task's environment (HARBOR_MAIL_RELAY), else on stdin
            given = json.loads(os.environ.get("HARBOR_MAIL_RELAY") or sys.stdin.read() or "{}")
            try:
                mail_server.set_relay(system, args.name, given.get("networks"), given.get("extra"), given.get("options"))
            except ValueError as error:
                raise Stop(str(error)) from None
        else:
            print(json.dumps(mail_server.relay(system, args.name)))
    elif args.command == "mail-loop":
        from harbor.server import mail_server
        import json
        if args.split:
            mail_server.set_split(system, args.name, args.split == "on")
        elif args.add or args.remove:
            mail_server.set_loop(system, args.name, args.add or args.remove, add=bool(args.add), by=args.by, code=args.code, text=args.text)
        else:
            print(json.dumps(mail_server.loop(system, args.name)))
    elif args.command == "mail-visitor-ip":
        from harbor.server import mail_server
        import json
        if args.rules:
            # From the admin in the task's environment (HARBOR_MAIL_RULES), else on stdin: {"rules": [...]}
            given = json.loads(os.environ.get("HARBOR_MAIL_RULES") or sys.stdin.read() or "{}")
            try:
                mail_server.set_visitor_rules(system, args.name, given.get("rules"))
            except ValueError as error:
                raise Stop(str(error)) from None
            print(json.dumps(mail_server.visitor_ip(system, args.name)))
        elif args.block or args.unblock:
            try:
                mail_server.block_visitor(system, args.name, args.block or args.unblock, block=bool(args.block))
            except ValueError as error:
                raise Stop(str(error)) from None
            print(json.dumps(mail_server.visitor_ip(system, args.name)))
        elif args.on or args.off:
            mail_server.set_visitor_ip(system, args.name, on=bool(args.on))
            print(json.dumps(mail_server.visitor_ip(system, args.name)))
        else:
            print(json.dumps(mail_server.visitor_ip(system, args.name)))
    elif args.command == "mail-health":
        from harbor.server import mail_server
        import json
        print(json.dumps(mail_server.health(system, args.name)))
    elif args.command == "mail-update":
        from harbor.server import mail_server
        if args.check:
            import json
            print(json.dumps(mail_server.update_check(system, args.name)))
        else:
            mail_server.update(system, args.name)
    elif args.command == "mail-link":
        from harbor.server import mail_server
        mail_server.link(system, args.name)
    elif args.command == "mail-os-update":
        from harbor.server import mail_server
        mail_server.os_update(system, args.name, args.scope)
    elif args.command == "reboot":
        from harbor.server import servers as known
        known.reboot(system, args.name)
    elif args.command == "mail-reboot":
        from harbor.server import mail_server
        mail_server.reboot(system, args.name)
    elif args.command == "mail-connect":
        from harbor.server import mail_server
        system.plan(mail_server.CONNECT_STEPS)
        mail_server.connect(system, args.name)
    elif args.command == "trust-key":
        servers.trust_key(system, args.name)
    elif args.command == "new-vm":
        # A VM from a Proxmox template, added here as an empty server
        from harbor.server import proxmox
        try:
            values = proxmox.checked({"name": args.name, "template": args.template, "vmid": args.vmid, "node": args.node, "sockets": args.sockets,
                                      "cores": args.cores, "memory": args.memory, "disk": args.disk, "address": args.address, "gateway": args.gateway,
                                      "bridge": args.bridge, "vlan": args.vlan})
        except ValueError as error:
            raise Stop(str(error)) from None
        proxmox.new_server(system, values)
    elif args.command == "proxmox-template":
        # Ubuntu's newest cloud image made a template in Proxmox, root's login from the task's environment (never kept)
        from harbor.server import proxmox
        settings = proxmox.load()
        if not settings:
            raise Stop("No Proxmox cluster is connected (Servers, Proxmox).")
        proxmox.make_template(system, settings, {"node": args.node, "storage": args.storage, "disk_storage": args.disk_storage, "vmid": args.vmid,
                                                  "bridge": args.bridge, "disk": args.disk, "address": args.address, "gateway": args.gateway,
                                                  "name": args.called, "cipassword": os.environ.get("HARBOR_TEMPLATE_PASSWORD", "")},
                              os.environ.get("HARBOR_PROXMOX_LOGIN", "root@pam"), os.environ.get("HARBOR_PROXMOX_PASSWORD", ""))
    elif args.command == "setup":
        from harbor.server.server_move import setup
        setup(system, args.name, args.site, args.binding, args.user, args.https == "y", args.member, os.environ.get("VNS_ADMIN_PASSWORD", ""))
    elif args.command == "move":
        from harbor.server import server_move
        if args.action == "start":
            if not args.source:
                raise Stop("Name the server moved there: --from NAME (this: this server).")
            server_move.start(system, args.name, args.source)
        else:
            getattr(server_move, args.action.replace("-", "_"))(system, args.name)
    elif args.command == "remove":
        # A member leaves first (its users and their access go, on both sides), while it can still be asked; not when
        # it stays in Servers anyway (an environment here runs there)
        entry = servers.servers(system).get(args.name) or {}
        if entry.get("member"):
            from harbor.server import master
            using = servers.environments_on(system, entry.get("host", ""))
            if using:
                raise Stop(f"Environments here run on {args.name}: {', '.join(using)}. It stays in Servers while they are there.")
            master.leave(system, args.name)
        servers.remove(system, args.name, uninstall=args.uninstall, forget_mail=args.forget_mail, keep_key=args.keep_key)
    elif args.command == "adopt":
        servers.adopt_environment_servers(system)
    elif args.command == "list":
        print(json.dumps(servers.servers(system), indent=2))
    elif args.command == "join":
        from harbor.server import master
        master.join(system, args.name, own_users=args.own_users, each=dict(item.split("=", 1) for item in args.own_user if "=" in item))
    elif args.command == "leave":
        from harbor.server import master
        master.leave(system, args.name)
    elif args.command == "add-windows":
        servers.add_windows(system, args.name, args.share, args.user, os.environ.get("VNS_SMB_PASSWORD", ""), args.domain)
        # On a master, its members know it at once, as they know each other (none on a member, which has no members)
        from harbor.server import master
        if master.members(system):
            master.share_windows(system, server=args.name)
    elif args.command == "install":
        # One after another (Update all): one that fails is said, and the rest are still updated
        failed = []
        for name in args.name:
            try:
                servers.install(system, name)
            except Stop as error:
                if len(args.name) == 1:
                    raise
                failed.append(name)
                system.warn(f"{name} was not updated: {error}")
        if failed:
            raise Stop(f"Not updated: {', '.join(failed)}. The others are.")
    elif args.command == "rollback":
        servers.rollback(system, args.name, args.release or "")
    elif args.command == "web":
        entry = servers.servers(system).get(args.name) or {}
        if entry.get("member") and not args.here:
            from harbor.server import master
            master.web(system, args.name, args.state)
        else:
            servers.set_entry_web(system, args.name, args.state)
            system.say(f"{args.name} {({'on': 'hosts sites', 'closed': 'keeps its sites and takes no new one', 'off': 'hosts no sites'})[args.state]} here.")
    elif args.command == "sql":
        entry = servers.servers(system).get(args.name) or {}
        if entry.get("member") and not args.here:
            from harbor.server import master
            master.sql(system, args.name, args.state)
        else:
            servers.set_entry_sql(system, args.name, args.state)
            system.say(f"{args.name} {({'on': 'takes new databases', 'closed': 'keeps its databases', 'off': 'hosts no databases'})[args.state]} here.")
    elif args.command == "set-host":
        servers.set_host(system, args.name, args.host)
    elif args.command == "rename":
        servers.rename(system, args.name, args.new)
    elif args.command == "edit":
        # The name first: the address is then changed under the new one
        name = args.name
        if args.new_name and args.new_name != name:
            servers.rename(system, name, args.new_name)
            name = args.new_name
        if args.host:
            servers.set_host(system, name, args.host)
    else:
        # This server only: Servers shows it at once, and asks each of the others on its own
        names = [] if getattr(args, "here", False) else [args.name] if args.name else sorted(servers.servers(system))  # a Windows server tells whether its share opens
        # Every server: this one first
        found = ([] if args.name else [servers.here(system)]) + [servers.status(system, name) for name in names]
        print(json.dumps(found, indent=2))


def _master(args, system):
    import json
    import sys
    from harbor.server import master
    if args.command == "call":
        given = json.loads(sys.stdin.read() or "null") if args.body or args.raw else None
        print(json.dumps(master.call(system, args.method, args.path, None if args.raw else given, raw=given if args.raw else None, as_user=args.as_user or None,
                                     client=args.client or None)))
    elif args.command == "ws":
        master.bridge(system, args.path, args.as_user or None)
    elif args.command == "sql":
        print(json.dumps(master.connections(system), indent=2))
    elif args.command == "introduce":
        master.introduce(system)
    elif args.command == "hosts":
        master.hosts(system, args.state, args.names)
    else:
        print(json.dumps(master.sites(system), indent=2))


def _users_list(args, system):
    import json
    from harbor.server.users import mapping
    print(json.dumps(mapping(system), indent=2))


def _server_status(args, system):
    import json
    from harbor.server.tools import status
    print(json.dumps(status(system), indent=2))


def _server_cron(args, system):
    from harbor.server.tools import cron, cron_upgrade
    if args.state == "upgrade":
        cron_upgrade(system)
    else:
        cron(system, args.state == "on", args.job)


def _server_dotnet(args, system):
    from harbor.server.tools import dotnet_install, dotnet_remove
    if args.action == "remove":
        dotnet_remove(system, args.channel, last=args.last)
    else:
        dotnet_install(system, args.channel, update=args.action == "update")


def _server_os_update(args, system):
    from harbor.server.tools import os_update
    os_update(system, args.scope)


def _env_size(args, system):
    import json
    from harbor.core.templates import Site
    from harbor.environments.settings import environment_size
    if args.site == "all":
        from harbor.environments.settings import environment_sizes
        print(json.dumps(environment_sizes(system)))
        return
    try:
        size = environment_size(system, Site(args.site).site_root, args.target)
    except Exception as error:  # noqa: BLE001  (an environment not reached says so)
        print(json.dumps({"size_mb": None, "error": str(error)}))
        return
    print(json.dumps({"size_mb": size}))


def _env_import_off(args, system):
    from harbor.environments.data import import_at_startup_off
    import_at_startup_off(system, args.site or None)


def _limit_value(text):
    from harbor.core.system import Stop
    if text == "none":
        return None
    if not text.isdigit():
        raise Stop("The limit is a number of MB, or none.")
    return int(text)


def _server_usage_limit(args, system):
    from harbor.server.tools import usage_limit
    usage_limit(system, args.site, _limit_value(args.limit), args.origin, args.origin_site, args.origin_target, args.mails != "n", args.origin_port)


def _server_usage_check(args, system):
    from harbor.server.tools import usage_check
    usage_check(system)


def _server_usage_tell(args, system):
    from harbor.server.tools import usage_tell
    usage_tell(system, args.keys)


def _server_usage_limit_back(args, system):
    from harbor.server.tools import usage_limit_back
    usage_limit_back(system, args.site, _limit_value(args.limit), args.raise_site)


def _env_limit_room(args, system):
    from harbor.server.tools import environment_room
    environment_room(system, args.site, args.target)


def _server_usage_room(args, system):
    from harbor.server.tools import usage_room
    usage_room(system, args.site)


def _env_set_limit(args, system):
    from harbor.server.tools import environment_limit
    environment_limit(system, args.site, args.target, _limit_value(args.limit), args.raise_site)


def _env_push_limit(args, system):
    import json
    from harbor.core.templates import Site
    from harbor.environments.settings import push_limit
    try:
        print(json.dumps(push_limit(system, Site(args.site).site_root, args.target, _limit_value(args.limit))))
    except Exception as error:  # noqa: BLE001  (the limit is kept here; only sending it failed)
        print(json.dumps({"sent": False, "error": str(error)}))


def _server_unattended(args, system):
    from harbor.server.tools import unattended_off, unattended_on
    (unattended_on if args.state == "on" else unattended_off)(system)


def _server_crontab(args, system):
    import json
    from harbor.server.tools import crontab_clear_errors, crontab_clear_log, crontab_entries, crontab_log, crontab_run, crontab_save
    if args.action == "run":
        crontab_run(system, args.command)
    elif args.action in ("logrotate-on", "logrotate-off"):
        from harbor.server.tools import logrotate
        logrotate(system, args.action == "logrotate-on")
    elif args.action == "list":
        print(json.dumps(crontab_entries(system, with_runs=True), indent=2))
    elif args.action in ("log", "clear-log", "clear-errors"):
        try:
            command = json.loads(sys.stdin.read()).get("command", "")
        except (ValueError, AttributeError):
            raise Stop("The job's command comes as JSON on stdin.") from None
        if args.action == "log":
            print(json.dumps(crontab_log(system, command), indent=2))
        elif args.action == "clear-errors":
            crontab_clear_errors(system, command)
        else:
            crontab_clear_log(system, command)
    else:
        try:
            entries = json.loads(sys.stdin.read())
        except ValueError:
            raise Stop("The crontab comes as JSON on stdin.") from None
        crontab_save(system, entries if isinstance(entries, list) else [])


def _server_sql(args, system):
    from harbor.server.servers import set_sql_state
    set_sql_state(system, args.state)


def _server_web(args, system):
    from harbor.server.servers import set_hosts_sites
    set_hosts_sites(system, args.state)


def _server_ssh_root(args, system):
    from harbor.server.ssh import set_root_login
    set_root_login(system, args.mode)


def _server_fix_permissions(args, system):
    import json
    from harbor.sites import permissions_auto
    if args.state == "install":
        permissions_auto.install(system)
    elif args.state == "run":
        return permissions_auto.run(system)
    else:
        print(json.dumps(permissions_auto.status(system)))
    return 0


def _server_auto_packages(args, system):
    import json
    from harbor.sites import auto_packages
    if args.state == "install":
        auto_packages.install(system)
    elif args.state == "run":
        return auto_packages.run(system, args.dry_run, args.package)
    elif args.state in ("add", "remove"):
        if not args.package or not args.site:
            raise Stop("Give the package and the sites: --package NAME --site SITE")
        return getattr(auto_packages, args.state)(system, args.package, args.site)
    else:
        print(json.dumps(auto_packages.status(system)))
    return 0


def _server_follow_package(args, system):
    from harbor.sites import follow_package
    follow_package.update(system, args.dry_run)
    return 0


def _server_samba(args, system):
    import json
    from harbor.server import samba
    if args.action == "shares":
        print(json.dumps(samba.shares(system), indent=2))
    elif args.action == "save-share":
        samba.save_share(system, {"name": args.name, "path": args.path, "read_only": args.read_only, "browseable": not args.hidden,
                                  "guest_ok": args.guest_ok, "force_user": args.force_user, "valid_users": args.valid_users,
                                  "comment": args.comment}, args.old_name)
    elif args.action == "delete-share":
        samba.delete_share(system, args.name)
    elif args.action in ("start", "stop"):
        samba.turn(system, args.action == "start")
    elif args.action == "users":
        print(json.dumps(samba.users(system), indent=2))
    elif args.action == "add-user":
        samba.add_user(system, args.name)
    elif args.action == "user-password":
        samba.user_password(system, args.name)
    elif args.action == "delete-user":
        samba.delete_user(system, args.name)
    else:
        {"on": samba.share_over_samba, "password": samba.change_password, "off": samba.stop_sharing}[args.action](system)


def _server_zerotier(args, system):
    import json
    from harbor.server import zerotier
    if args.action == "status":
        print(json.dumps(zerotier.status(system), indent=2))
    elif args.action == "install":
        zerotier.install(system, args.role)
    elif args.action in ("start", "stop"):
        zerotier.turn(system, args.action == "start")
    elif args.action == "remove":
        zerotier.remove(system, args.delete_data)
    elif args.action == "join":
        zerotier.join(system, args.network, args.routes)
    elif args.action == "take":
        zerotier.take(system, args.network, args.routes, args.public, args.default)
    elif args.action == "leave":
        zerotier.leave(system, args.network)
    else:
        zerotier.settle(system)


def _server_netbird(args, system):
    import json
    from harbor.server import netbird
    if args.action == "status":
        print(json.dumps(netbird.status(system), indent=2))
    elif args.action == "connect":
        netbird.connect(system, args.url, args.routes, args.post_quantum)
    elif args.action == "change":
        netbird.change(system, args.routes, args.post_quantum)
    elif args.action in ("start", "stop"):
        netbird.turn(system, args.action == "start")
    else:
        {"install": netbird.install, "leave": netbird.leave, "remove": netbird.remove}[args.action](system)


def _server_node(args, system):
    from harbor.server import tools
    if args.action == "remove":
        tools.node_remove(system)
    else:
        tools.node_install(system, args.major)


def _state_sync(args, system):
    from harbor.state.store import sync_command
    sync_command(system, args.site)


def _site_tool(args, system):
    from harbor.sites import tools
    name = args.command.replace("-", "_")
    if name == "publish":
        tools.publish(system, args.site, args.configuration, args.folder, args.environment_name)
    elif name == "restart_apache":
        tools.restart_apache(system)
    else:
        getattr(tools, name)(system, args.site)


def _clear_environment_logs(args, system):
    from harbor.sites.tools import clear_environment_logs
    clear_environment_logs(system, args.site, target())


def _publish_environment(args, system):
    from harbor.environments.publish import publish_environment
    publish_environment(system, args.site, target(), args.project, args.local_publish, dry_run=args.dry_run)


def _create_environment(args, system):
    from harbor.core.templates import Site
    from harbor.environments import settings
    from harbor.environments.create import Main, create_environment
    from harbor.sites.actions import site_named
    site = site_named(system, args.site)
    if args.site_root:
        main = Main(site.name, args.site_root, args.binding, args.project, args.publish_folder, args.admin_mail, args.kind)
    else:
        # Not rendered for it: the site's own values, as the admin renders them
        found = settings.load_main_site(system, site)
        main = Main(site.name, site.site_root, found.binding, found.project_name, found.publish_folder, found.admin_mail, found.csharp_kind)
    create_environment(system, main, args.target)


def _connect(args, system):
    from harbor.umbraco import backoffice
    if args.here:
        # A copy: this server's Harbor, never the one its copied vns-harbor.json named (only with the package)
        backoffice.reconnect(system, args.site, [args.environment], restart=True)
        return
    backoffice.connect(system, args.site, args.environment, args.harbor_url)


def _backoffice_user(args, system):
    from harbor.umbraco import backoffice
    backoffice.set_backoffice_user(system, args.site, args.user, args.environment)


def _backoffice_link(args, system):
    from harbor.umbraco import backoffice
    system.say(backoffice.login_link(system, args.site, args.environment, args.who))


def _import_settings(args, system):
    from harbor.umbraco import backoffice
    backoffice.import_settings(system, args.site, args.environment)


def _content(args, system):
    from harbor.umbraco import backoffice
    backoffice.content(system, args.site, args.action, args.environment)


def _server_init(args, system):
    from harbor.server.init import init
    init(system)


def _adopt_certificates(args, system):
    from harbor.server.acme import adopt
    adopt(system, args.dry_run)


def _gate(args, system):
    from harbor.sites import gate
    gate.apply(system, args.site, on=not args.off)


def _expired_page(args, system):
    from harbor.sites import expiry
    if expiry.page(system, args.site, on=not args.off, stop=args.stop):
        print(expiry.RESTS)


def _expiry(args, system):
    import json
    from harbor.sites import expiry
    if args.off:
        expiry.clear(system, args.site, args.env)
    elif args.last_day:
        try:
            databases = json.loads(args.databases)
        except ValueError:
            raise Stop("The databases are given as JSON.") from None
        expiry.save(system, args.site, args.last_day, args.then, args.certificates, databases, args.by, args.env, args.note)
    else:
        print(json.dumps(expiry.read(system, args.site, args.env)))


def _server_expiry(args, system):
    from harbor.sites import expiry
    if args.state == "install":
        expiry.install(system)
        return 0
    return expiry.run(system, args.dry_run)


def _hardware(args, system):
    """Hardware given to the server while it runs, taken in use (harbor/server/hardware.py)"""
    import json
    from harbor.server import hardware
    if args.on:
        found = hardware.on(system, args.on, args.apply)
        if not args.apply:
            print(json.dumps(found))
    elif args.apply:
        hardware.apply(system)
    else:
        print(json.dumps(hardware.check(system)))


def _geoip(args, system):
    from harbor.server import geoip
    geoip.update(system, job=not args.off)


def _admin(args, system):
    from harbor.install import admin
    if args.command == "install":
        admin.install(system, args.site, args.binding, args.user, args.https, args.allow)
    elif args.command == "update":
        admin.update(system, args.site)
    elif args.command == "set-password":
        admin.set_password(system, args.site)
    elif args.command == "unblock":
        admin.unblock(system, args.address, args.site)
    elif args.command == "uninstall":
        admin.uninstall(system, args.site, args.delete_certificate)
    elif args.command == "access":
        if args.everyone or args.allow:
            admin.set_allowed_addresses(system, args.site, [] if args.everyone else args.allow, args.others, args.redirect_to)
        else:
            import json
            print(json.dumps(admin.access_settings(system, args.site)))


def _self(args, system):
    from harbor.install import release
    if args.command == "uninstall":
        from harbor.install.uninstall import uninstall
        uninstall(system, assume_yes=args.yes)
    elif args.command == "after-update":
        from harbor.install import update
        update.after_update(system)
    elif args.command == "install":
        release.install(system, args.source)
    elif args.command == "rollback":
        release.rollback(system, getattr(args, "release", "") or "")
    elif args.command == "use":
        release.use(system, args.release)
    elif args.command == "update":
        from harbor.install import update
        update.update(system, args.ref)
    elif args.command == "auto-update":
        import json
        from harbor.install import autoupdate
        if args.state == "on":
            autoupdate.turn_on(system, args.at)
        elif args.state == "off":
            autoupdate.turn_off(system)
        elif args.state == "run":
            autoupdate.run(system)
        else:
            print(json.dumps(autoupdate.status(system)))
    elif args.command == "finish-update":
        from harbor.install import update
        update.finish_update(system, args.source)
    elif args.command == "check":
        import json
        from harbor.install import update
        print(json.dumps(update.check(system), indent=2))
    elif args.command == "releases":
        for item in release.releases(system):
            system.say(f"{'*' if item['current'] else ' '} {item['name']}  {item['installed']}")
    else:
        release.version(system)


def _environment_binding(args, system):
    from harbor.environments.bindings import change_binding
    change_binding(system, args.site, args.binding, args.aliases, yes=args.confirm == "--yes" or args.yes, target=target())


def _windows_file(args, system):
    from harbor.environments.actions import windows_file
    windows_file(system, args.site, args.action, args.file, target())


def _windows_files(args, system):
    from harbor.environments.actions import windows_files
    windows_files(system, args.site, target())


def parser():
    root = argparse.ArgumentParser(prog="harbor", description="VNS Harbor: web sites on this server, and their environments.")
    groups = root.add_subparsers(dest="group", required=True, metavar="<group>")

    server = groups.add_parser("server", help="the server itself").add_subparsers(dest="command", required=True, metavar="<command>")
    command = server.add_parser("geoip", help="fetch the country database the admin keeps countries out with (DB-IP Lite), and each month after")
    command.add_argument("--off", action="store_true", help="no longer fetched each month (the database is kept)")
    command.set_defaults(handler=_geoip)
    command = server.add_parser("hardware", help="a bigger disk, more CPUs or memory given while it runs: what there is (JSON), or with --apply taken in use without a restart")
    command.add_argument("--apply", action="store_true")
    command.add_argument("--on", default="", metavar="NAME", help="on a server in Servers, with Harbor there or not")
    command.set_defaults(handler=_hardware)
    command = server.add_parser("restart-apache", help="restart Apache (was a site's restart_apache.sh)")
    command.set_defaults(handler=_site_tool)
    command = server.add_parser("set-servername", help="give Apache a global ServerName (was set_servername.sh)")
    command.set_defaults(handler=_servername)
    command = server.add_parser("install-apache-conf", help="the server-wide Apache configs (was install_apache_conf.sh)")
    command.set_defaults(handler=_apache_conf)
    command = server.add_parser("install-apache-restart", help="systemd starts Apache again when it stops with an error (1.0.187)")
    command.set_defaults(handler=_apache_restart)
    command = server.add_parser("install-tls-policy", help="the shared TLS policy (was install_tls_policy.sh)")
    command.add_argument("--start-if-stopped", action="store_true")
    command.set_defaults(handler=_tls_policy)
    command = server.add_parser("init", help="make a new server ready for sites: Apache, acme.sh, keep-alive (was apache/init.sh). .NET comes with the first site that needs it")
    command.set_defaults(handler=_server_init)
    command = server.add_parser("adopt-certificates", help="move the certificates acme.sh kept in /root/.acme.sh to where its cron job renews them (1.0.67)")
    command.add_argument("--dry-run", action="store_true", help="tell what it would do, change nothing")
    command.set_defaults(handler=_adopt_certificates)
    command = server.add_parser("status", help="SQL Server, sqlcmd, the sa password, cron jobs, .NET and Node.js here, as JSON")
    command.set_defaults(handler=_server_status)
    command = server.add_parser("cron", help="the backup and log shrink jobs in root's crontab: on, off, or upgrade (older jobs to harbor commands)")
    command.add_argument("state", choices=("on", "off", "upgrade"))
    command.add_argument("--job", choices=("backup_everything", "shrink_logs", "postgres_backup"), help="on: only this job (as Scheduled jobs suggests it)")
    command.set_defaults(handler=_server_cron)
    command = server.add_parser("dotnet", help="install a .NET channel (SDK and ASP.NET Core runtime), update it to its newest patch, or remove it")
    command.add_argument("action", choices=("install", "update", "remove"))
    command.add_argument("channel", help="such as 10.0")
    command.add_argument("--last", action="store_true", help="remove: the only version too (a master, which hosts nothing)")
    command.set_defaults(handler=_server_dotnet)
    command = server.add_parser("crontab", help="root's crontab: its lines as JSON (list), saved from JSON on stdin (save), a job's runs and output (log), its output file emptied (clear-log), its errors cleared as seen (clear-errors), or a job run now (run --command)")
    command.add_argument("action", choices=("list", "save", "log", "clear-log", "clear-errors", "run", "logrotate-on", "logrotate-off"))
    command.add_argument("--command", default="", help="run: the job's command, as it is in root's crontab")
    command.set_defaults(handler=_server_crontab)
    command = server.add_parser("os-update", help="install the OS updates now: the security updates, or all of them (none removed)")
    command.add_argument("scope", choices=("security", "all"))
    command.set_defaults(handler=_server_os_update)
    command = server.add_parser("usage-limit", help="a site's size limit here, sent from the server that has it as an environment (MB, or none)")
    command.add_argument("site")
    command.add_argument("limit", help="MB, or none")
    command.add_argument("--from", dest="origin", required=True, help="the server it was set on")
    command.add_argument("--site", dest="origin_site", default="", help="the site there it is an environment of")
    command.add_argument("--target", dest="origin_target", default="", help="its environment there")
    command.add_argument("--port", dest="origin_port", type=int, default=22, help="that server's SSH port")
    command.add_argument("--mails", choices=("y", "n"), default="y", help="whether that server mails it (its usage alerts on); n: this one does")
    command.set_defaults(handler=_server_usage_limit)
    command = server.add_parser("usage-check", help="check the usage limits now (asked by the other server where a limit is shared)")
    command.set_defaults(handler=_server_usage_check)
    command = server.add_parser("usage-tell", help="tell the other server where a limit is shared that it changed, so it checks too")
    command.add_argument("keys", nargs="+")
    command.set_defaults(handler=_server_usage_tell)
    command = server.add_parser("usage-limit-back", help="a limit that came from another server, changed here: sent back there, then kept here (MB, or none)")
    command.add_argument("site")
    command.add_argument("limit", help="MB, or none")
    command.add_argument("--raise", dest="raise_site", action="store_true", help="raise the site's limit there by what the share does not fit in")
    command.set_defaults(handler=_server_usage_limit_back)
    command = server.add_parser("usage-room", help="the room for a site here that is an environment of a site on another server, asked there, as JSON")
    command.add_argument("site")
    command.set_defaults(handler=_server_usage_room)
    command = server.add_parser("unattended-upgrades", help="the automatic security updates (unattended-upgrades): on (installed if it is not here) or off")
    command.add_argument("state", nargs="?", choices=("on", "off"), default="on")
    command.set_defaults(handler=_server_unattended)
    command = server.add_parser("web", help="whether this server hosts sites (on), keeps its own and takes no new one (closed), or hosts none (off: a SQL Server's, say)")
    command.add_argument("state", choices=("on", "closed", "off"))
    command.set_defaults(handler=_server_web)
    command = server.add_parser("sql", help="whether this server's SQL Server takes new databases from Convert, Move and Copy (on), keeps its own (closed), or hosts none (off: a master that is no SQL server, say)")
    command.add_argument("state", choices=("on", "closed", "off"))
    command.set_defaults(handler=_server_sql)
    command = server.add_parser("fix-permissions", help="every site's permissions fixed each night, one of Harbor's own jobs: install it, run: the nightly run, status: as JSON")
    command.add_argument("state", choices=("install", "run", "status"))
    command.set_defaults(handler=_server_fix_permissions)
    command = server.add_parser("auto-packages", help="the packages with Auto update brought up to their newest version in the sites' projects each night, one of "
                                                      "Harbor's own jobs; nothing is published: install it, run: the nightly run, status: as JSON")
    command.add_argument("state", choices=("install", "run", "add", "remove", "status"))
    command.add_argument("--site", action="append", default=[], help="with add and remove: a site whose project gets the package, or no longer has it; once for each")
    command.add_argument("--dry-run", action="store_true", help="with run: only say which sites")
    command.add_argument("--package", default="", help="with run: this package alone, also when it has no Auto update")
    command.set_defaults(handler=_server_auto_packages)
    command = server.add_parser("expiry", help="the sites with a last day (harbor site expiry), one of Harbor's own jobs: install it, run: what it does each hour")
    command.add_argument("state", choices=("install", "run"))
    command.add_argument("--dry-run", action="store_true", help="with run: only say what would be done")
    command.set_defaults(handler=_server_expiry)
    command = server.add_parser("follow-package", help="VNS.Harbor in every site's project brought up to the one that came with this Harbor; "
                                                       "nothing is published, and a locked site is left out")
    command.add_argument("--dry-run", action="store_true", help="only say which sites")
    command.set_defaults(handler=_server_follow_package)
    command = server.add_parser("ssh-root", help="how root may log in over SSH: yes (a password or a key), prohibit-password (a key only) or no")
    command.add_argument("mode", choices=("yes", "prohibit-password", "no"))
    command.set_defaults(handler=_server_ssh_root)
    command = server.add_parser("samba", help="share the whole server over Samba as root (on), give root a new Samba password (password), "
                                              "or stop sharing it (off); the password from HARBOR_SAMBA_PASSWORD, else asked")
    command.add_argument("action", choices=("on", "password", "off", "shares", "save-share", "delete-share", "start", "stop",
                                            "users", "add-user", "user-password", "delete-user"),
                         help="on/off: the whole server shared or not; shares: as JSON; save-share: from JSON on stdin; start/stop: Samba itself")
    command.add_argument("name", nargs="?", default="", help="the share (save-share, delete-share) or the user (add-user, user-password, delete-user)")
    command.add_argument("--path", default="", help="save-share: the folder it shares")
    command.add_argument("--old-name", default="", help="save-share: the share it was, when it is changed")
    command.add_argument("--read-only", action="store_true", help="save-share: nothing can be changed through it")
    command.add_argument("--hidden", action="store_true", help="save-share: not listed when the server is browsed")
    command.add_argument("--guest-ok", action="store_true", help="save-share: reached without a login")
    command.add_argument("--force-user", default="", help="save-share: the user its files are read and written as, such as root or www-data")
    command.add_argument("--valid-users", default="", help="save-share: who may log in to it, such as root")
    command.add_argument("--comment", default="", help="save-share: what it is")
    command.set_defaults(handler=_server_samba)
    command = server.add_parser("zerotier", help="ZeroTier: installed as a client or as a network server that runs networks of its own, networks joined and left")
    command.add_argument("action", choices=("status", "install", "start", "stop", "remove", "join", "take", "leave", "settle"),
                         help="status: as JSON; take: what the server takes from a network it is in (--routes, --public, --default); settle: puts networks joined to use, once they have let this server in")
    command.add_argument("network", nargs="?", default="", help="the network's ID (join, take, leave)")
    command.add_argument("--role", choices=("client", "server"), default="client", help="install: a client joins networks, a server runs its own too")
    command.add_argument("--routes", choices=("own", "all", "none"), default="own", help="join, take: the network's own addresses only, or its routes to other networks too; take: or nothing")
    command.add_argument("--public", action="store_true", help="take: its addresses and routes on the internet too")
    command.add_argument("--default", action="store_true", help="take: all the server's traffic through it, where it has a route to everything")
    command.add_argument("--delete-data", action="store_true", help="remove: its identity and networks too")
    command.set_defaults(handler=_server_zerotier)
    command = server.add_parser("netbird", help="NetBird's client: installed, and connected to an account with the setup key in HARBOR_NETBIRD_KEY")
    command.add_argument("action", choices=("status", "install", "connect", "change", "start", "stop", "leave", "remove"),
                         help="status: as JSON; change: the routes and post-quantum keys of one connected")
    command.add_argument("--url", default="", help="connect: a NetBird server of your own (https://netbird.example.com), else NetBird's")
    command.add_argument("--routes", choices=("own", "all"), default="own", help="the peers alone, or the account's routes to other networks too")
    command.add_argument("--post-quantum", choices=("off", "on", "strict"), default="off", help="ML-KEM keys with the peers that have them; strict: no others are reached")
    command.set_defaults(handler=_server_netbird)
    command = server.add_parser("node", help="install Node.js of a major version (NodeSource), or remove it")
    command.add_argument("action", choices=("install", "remove"))
    command.add_argument("major", nargs="?", default="", help="such as 22")
    command.set_defaults(handler=_server_node)

    site = groups.add_parser("site", help="a site on this server").add_subparsers(dest="command", required=True, metavar="<command>")
    command = site.add_parser("fix-permissions", help="the folder the site runs from owned by www-data (was fix_permissions.sh)")
    command.add_argument("site")
    command.add_argument("scope", nargs="?", default="test", help="test (the site here) or prod (the environment in VNS_TARGET)")
    command.add_argument("--check", action="store_true", help="only whether anything needs fixing, as JSON; nothing is changed")
    command.set_defaults(handler=_fix_permissions)
    command = site.add_parser("action", help="issue_certificate or change_env on the site here (was test_action.sh)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("action", nargs="?", default="")
    command.add_argument("argument", nargs="?", default="", help="the environment for change_env, or --yes")
    command.add_argument("--yes", action="store_true", help="no question before a certificate")
    command.set_defaults(handler=_site_action)
    command = site.add_parser("copy", help="copy a site to a new folder here (was copy_site.sh)")
    command.add_argument("source")
    command.add_argument("target")
    command.add_argument("binding")
    command.add_argument("database", nargs="?", default="")
    command.add_argument("--stop-source", action="store_true", help="stop the source while it is copied, then start it again")
    command.add_argument("--remove-source", choices=("config", "all"), help="move: remove the source's service and Apache config, or all of it, once the copy runs")
    command.set_defaults(handler=_copy_site)
    command = site.add_parser("convert", help="a site's SQLite database to Microsoft SQL Server or PostgreSQL, or its database there to SQLite "
                                              "(the connection in VNS_CONVERT_CONNECTION, the new login's password in VNS_CONVERT_LOGIN_PASSWORD)")
    command.add_argument("unit", help="the site's service: the site, or an environment in a folder here")
    command.add_argument("to", choices=("mssql", "postgres", "sqlite"))
    command.add_argument("--database", help="the new database (to a server)")
    command.add_argument("--login", help="the new database's own login (to a server)")
    command.add_argument("--file", help="the new SQLite file's name (to SQLite; Umbraco's in umbraco/Data, another's in App_Data)")
    command.add_argument("--key", help="the connection string to convert, when the site has several")
    command.add_argument("--by", help="who asked for it, kept with the conversion")
    command.set_defaults(handler=_convert_site)
    command = site.add_parser("convert-move", help="a site's database on Microsoft SQL Server or PostgreSQL moved to another server of its kind "
                                                   "(the new one in VNS_CONVERT_CONNECTION, the old in VNS_CONVERT_SOURCE, a new login's password in VNS_CONVERT_LOGIN_PASSWORD)")
    command.add_argument("unit")
    command.add_argument("--database", required=True, help="the database's name on the new server")
    command.add_argument("--login", help="a new login for it (else --keep-login)")
    command.add_argument("--keep-login", action="store_true", help="its login goes with it, by its name and password")
    command.add_argument("--key", help="the connection string, when the site has several")
    command.add_argument("--by", help="who asked for it, kept with the move")
    command.set_defaults(handler=_convert_move)
    command = site.add_parser("convert-transfer", help="a database no site runs on copied (or moved, --move) to another server of its kind, "
                                                       "with a login of its own (the old server in VNS_CONVERT_SOURCE, the new in VNS_CONVERT_CONNECTION)")
    command.add_argument("database")
    command.add_argument("--name", required=True, help="its name on the new server")
    command.add_argument("--login", required=True, help="its own login there (the password in VNS_CONVERT_LOGIN_PASSWORD)")
    command.add_argument("--move", action="store_true", help="the old one deleted once the new one is there")
    command.set_defaults(handler=_convert_transfer)
    command = site.add_parser("convert-database", help="a database no site runs on converted as it is: to SQLite in a zip to download (--id), or to "
                                                       "the other kind of server with a login of its own (the old server in VNS_CONVERT_SOURCE, the new "
                                                       "in VNS_CONVERT_CONNECTION)")
    command.add_argument("database")
    command.add_argument("--to", required=True, choices=("sqlite", "server"), help="SQLite, or the server in VNS_CONVERT_CONNECTION")
    command.add_argument("--name", required=True, help="the SQLite file's name, or the new database's")
    command.add_argument("--login", help="its own login on the new server (the password in VNS_CONVERT_LOGIN_PASSWORD)")
    command.add_argument("--id", help="the conversion's id, which its zip is kept by")
    command.add_argument("--by", help="who asked for it, shown with its zip")
    command.set_defaults(handler=_convert_database)
    command = site.add_parser("copy-sqlite", help="a SQLite file of a site's own copied into a new database on Microsoft SQL Server or PostgreSQL "
                                                  "(the server in VNS_CONVERT_CONNECTION, the new login's password in VNS_CONVERT_LOGIN_PASSWORD); the file is left as it is")
    command.add_argument("path", help="the file; with --site its path in the environment's folder")
    command.add_argument("--name", required=True, help="the new database's name")
    command.add_argument("--login", default="", help="its own login (without one the database alone is made)")
    command.add_argument("--site", help="the site whose environment on another server has it (VNS_TARGET: which)")
    command.set_defaults(handler=_copy_sqlite)
    command = site.add_parser("convert-side", help="(run by Harbor Master) one side of a conversion between servers: read a database here into "
                                                   "SQLite, or load the SQLite file into a new database here")
    command.add_argument("action", choices=("read", "load"))
    command.add_argument("path", help="the SQLite file, under /var/lib/harbor/convert-incoming")
    command.add_argument("--database", help="the database read, or the new one made")
    command.add_argument("--connection", help="the admin's connection here, by its id")
    command.add_argument("--engine", choices=("mssql", "postgres"), help="else this server's own database server of this kind")
    command.add_argument("--port", help="and port")
    command.add_argument("--login", help="the new database's own login (the password in VNS_CONVERT_LOGIN_PASSWORD)")
    command.set_defaults(handler=_convert_side)
    command = site.add_parser("convert-across", help="(on Harbor Master) a database on one server converted to another kind on another, each "
                                                     "side by that server's Harbor with its own tools, the SQLite file carried between")
    command.add_argument("database")
    command.add_argument("--source-server", help="the server its connection is on (this one when left out)")
    command.add_argument("--source-connection", required=True, help="that connection's id there")
    command.add_argument("--target-server", help="the server the new database is made on (this one when left out)")
    command.add_argument("--target-connection", help="the connection there, by its id")
    command.add_argument("--target-engine", choices=("mssql", "postgres"), help="else that server's own database server of this kind")
    command.add_argument("--target-port", help="and port")
    command.add_argument("--name", required=True, help="the new database's name")
    command.add_argument("--login", help="its own login (the password in VNS_CONVERT_LOGIN_PASSWORD)")
    command.set_defaults(handler=_convert_across)
    for name, action, text in (("export", "site", "a site and its environments exported for a customer: builds for --os, its source and databases, "
                                                       "without VNS Harbor, in a zip (Settings, Export)"),
                               ("export-restore", "restore", "a site deleted with its export put back as it was"),
                               ("export-restore-here", "restore-here", "(on an environment's server) its snapshot put back"),
                               ("export-snapshot", "snapshot", "(on an environment's server) its site kept for Restore"),
                               ("export-forget", "forget", "an export deleted, with its zip and snapshots"),
                               ("export-downloaded", "downloaded", "an export's zip downloaded: it is deleted 72 hours later"),
                               ("export-cleanup", "cleanup", "the exports downloaded more than 72 hours ago deleted"),
                               ("export-list", "list", "(for an environment's server) the exports here of the environments named, as JSON")):
        command = site.add_parser(name, help=text)
        command.set_defaults(handler=_export, action=action)
        if action not in ("cleanup", "list"):
            command.add_argument("name", help="the site" if action == "site" else "the export's id")
        if action == "list":
            command.add_argument("--units", required=True, help="the environments' folders, comma separated")
        if action == "site":
            command.add_argument("--os", required=True, choices=("windows", "linux", "any"), help="any: a site that is not built (HTML, Python)")
            command.add_argument("--targets", help="main and the environments' ids, comma separated")
            command.add_argument("--delete", action="store_true", help="the site deleted from Harbor once exported (a snapshot kept for Restore)")
            command.add_argument("--by", help="who asked for it")
            command.add_argument("--keep", type=int, default=72, help="hours it lives after its link was first used (3, 6, 12, 24, 72 or 168; 0: never deleted by itself)")
        if action == "snapshot":
            command.add_argument("unit")
    command = site.add_parser("convert-info", help="the sites' databases as Settings, Convert shows them (JSON), and what they kept after conversions")
    command.add_argument("units", nargs="*")
    command.set_defaults(handler=_convert_info)
    command = site.add_parser("convert-delete", help="the SQLite file a site ran on before a conversion, deleted (or a server's database forgotten)")
    command.add_argument("id")
    command.add_argument("--leave-databases", action="store_true", help="a database on a server only forgotten: the Harbor that asked deletes it")
    command.set_defaults(handler=_convert_delete)
    command = site.add_parser("convert-rollback", help="a conversion undone: the site back on its old database, the new one deleted "
                                                       "(the connection to the new one's server in VNS_CONVERT_CONNECTION)")
    command.add_argument("id")
    command.add_argument("--leave-databases", action="store_true", help="the databases on servers left for the Harbor that asked to delete")
    command.set_defaults(handler=_convert_rollback)
    command = site.add_parser("convert-relay", help="a site's part of a conversion another Harbor does the database's part of "
                                                    "(when this server has not the tools): prepare, finish or resume")
    command.add_argument("step", choices=("prepare", "finish", "resume", "stop", "switch", "sqlite", "login"))
    command.add_argument("unit")
    command.add_argument("--engine", choices=("mssql", "postgres"))
    command.add_argument("--database")
    command.add_argument("--login")
    command.add_argument("--key")
    command.add_argument("--by")
    command.add_argument("--running", action="store_true", help="it ran before: started again when a step fails")
    command.add_argument("--origin", help="(switch, sqlite) the old database, as JSON: kept with the move or conversion")
    command.add_argument("--incoming", help="(sqlite) the SQLite file sent, in /var/lib/harbor/convert-incoming")
    command.add_argument("--file", help="(sqlite) its name in the site")
    command.set_defaults(handler=_convert_relay)
    command = site.add_parser("convert-remote", help="convert, convert-info, convert-rollback or convert-delete run by the Harbor where a site's "
                                                     "environment runs, over SSH (the connections and password in the same variables, sent on its stdin)")
    command.add_argument("site", help="the main site here")
    command.add_argument("target", help="its environment on the other server")
    command.add_argument("action", choices=("convert", "convert-info", "convert-rollback", "convert-delete", "convert-move"))
    command.add_argument("arguments", nargs=argparse.REMAINDER)
    command.set_defaults(handler=_convert_remote)
    command = site.add_parser("setup", help="set up a folder put in /var/www by hand (was setup_site.sh)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("binding", nargs="?", default="", help="the binding, or * to answer any name")
    command.add_argument("certificate", nargs="?", default="", help="y or n")
    command.add_argument("environment", nargs="?", default="")
    command.set_defaults(handler=_setup_site)
    command = site.add_parser("convert-kind", help="an HTML site whose folder now holds a Python app or a C# project or build, made a site of that kind "
                              "(its bindings and certificate kept); with --to html, a Python or C# site whose folder holds HTML pages made an HTML site again")
    command.add_argument("site")
    command.add_argument("--to", choices=("html",), default="", help="html: a Python or C# site made an HTML site again")
    command.add_argument("--rest", choices=("move", "delete"), default="move",
                         help="with --to html, what the app left in the folder: moved to /var/lib/harbor/converted/<site>/, or deleted")
    command.add_argument("--root-files", choices=("move", "delete", "keep"), default="keep",
                         help="the static files in the folder's root (an index.html): moved to wwwroot, deleted, or kept")
    command.set_defaults(handler=_convert_kind)
    command = site.add_parser("to-environment", help="a main site made an environment as it is laid out on a server: its publish folder its folder, "
                              "its project and source kept in /var/lib/harbor/converted/<site>/; with --back, a main site again from that")
    command.add_argument("site")
    command.add_argument("--back", action="store_true", help="the project put back, what the site runs now in its publish folder")
    command.add_argument("--project-from", default="", help="with --back: the project from this folder (sent from its main site's server)")
    command.add_argument("--publish-folder", default="_publish", help="with --project-from: the folder the site runs from")
    command.add_argument("--made-from", default="", help="with --project-from: the main site it was an environment of")
    command.set_defaults(handler=_to_environment)
    command = site.add_parser("name-check", help="only say why a new site cannot have this folder name (JSON), changing nothing")
    command.add_argument("site")
    command.set_defaults(handler=_name_check)
    command = site.add_parser("rename", help="a site given a new name here: its folder, service, Apache config, certificate's folder "
                              "and Harbor's records of it follow, its environments are told (its binding stays)")
    command.add_argument("site")
    command.add_argument("new_name")
    command.add_argument("--project", default="", help="its C# project's new name too (the dll follows at its next publish)")
    command.add_argument("--binding", action="store_true", help="its binding the new name too, when it is the old name")
    command.add_argument("--check", action="store_true", help="only say why it cannot be given that name (JSON), changing nothing")
    command.set_defaults(handler=_rename_site)
    command = site.add_parser("create-external", help="a C# site published from an external source: made now from an empty "
                              "web project's build (the project is not kept), to be replaced by builds of PROJECT.dll")
    command.add_argument("site")
    command.add_argument("--project", required=True, help="the dll the site runs, as the published project names it")
    command.add_argument("--binding", default="", help="the binding, or * to answer any name")
    command.add_argument("--https", default="n", choices=("y", "n"))
    command.add_argument("--environment", default="Production", choices=("Development", "Test", "Staging", "Production"))
    command.set_defaults(handler=_create_external)
    command = site.add_parser("receive-build", help="a C# site published from a developer's machine: the build it sent to "
                              "/var/lib/harbor/incoming/<site> set up (the first time) or put in place, and the site restarted")
    command.add_argument("site")
    command.add_argument("--binding", default="", help="the first time: the binding, or * to answer any name")
    command.add_argument("--https", default="n", choices=("y", "n"), help="the first time: a certificate")
    command.add_argument("--environment", default="Production", choices=("Development", "Test", "Staging", "Production"))
    command.add_argument("--keep", action="append", default=None, metavar="PATH",
                         help="a path the site keeps from its publishes, such as /wwwroot/ (again for more); kept from then on")
    command.add_argument("--appsettings", choices=("build", "server"), default=None,
                         help="build: appsettings.json from the build at every publish (appsettings.<Environment>.json stays); "
                              "server: only the first time. Kept from then on")
    command.add_argument("--stdin", action="store_true", help="the build as a tar on stdin (build/ and scripts/), as the script sends it")
    command.add_argument("--by", default="", help="who published, and from which machine")
    command.add_argument("--commit", default="", help="the git commit published")
    command.add_argument("--dirty", default="", choices=("", "y", "n"), help="y: with changes not committed")
    command.add_argument("--scripts-pending", action="store_true",
                         help="its scripts are not made root's: a publish by a user who is not an administrator")
    command.set_defaults(handler=_receive_build)
    command = site.add_parser("gate", help="a site kept to its Blocking rules (/var/lib/harbor/gate/<site>.json) by a few lines in its Apache config")
    command.add_argument("site")
    command.add_argument("--off", action="store_true", help="the lines taken away: the site no longer has rules")
    command.set_defaults(handler=_gate)
    command = site.add_parser("expiry", help="a site's last day, and what happens after it: visitors see that it has expired, or it is stopped, deleted or only reminded of; without options: as JSON")
    command.add_argument("site")
    command.add_argument("--env", default="", metavar="ID", help="one of its environments alone, by its id")
    command.add_argument("--last-day", default="", metavar="YYYY-MM-DD", help="the last day it is up")
    command.add_argument("--then", default="page", choices=("page", "stop", "delete", "remind"),
                         help="page (the default): visitors see that it has expired; stop: its service is stopped, without that, and started again when the date is moved or taken away; delete: it is deleted with its environments; remind: nothing is changed, only mailed. On Windows page or remind")
    command.add_argument("--note", default="", help="a note to oneself, in the mails and under Needs attention, never shown to visitors")
    command.add_argument("--certificates", action="store_true", help="with delete: the certificates revoked and removed too")
    command.add_argument("--databases", default="[]", help="with delete: the databases deleted too, as the admin gives them (JSON, no passwords)")
    command.add_argument("--by", default="", help="who set it")
    command.add_argument("--off", action="store_true", help="the date taken away: the site is up again")
    command.set_defaults(handler=_expiry)
    command = site.add_parser("expired-page", help="the page that says a site has expired, shown for one site or environment on this server")
    command.add_argument("site")
    command.add_argument("--off", action="store_true", help="not shown any more")
    command.add_argument("--stop", action="store_true", help="its service stopped instead, without the page, and started again with --off")
    command.set_defaults(handler=_expired_page)
    command = site.add_parser("rollback", help="a site published from a machine: the build before its last publish put back")
    command.add_argument("site")
    command.set_defaults(handler=_rollback_build)
    command = site.add_parser("delete", help="delete a site, its environments or one of them (was delete_site.sh)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("certificates", nargs="?", default="", help="y to revoke and remove the certificates")
    command.add_argument("scope", nargs="?", default="all", help="all, test (the site itself) or prod (the environment in VNS_TARGET)")
    command.set_defaults(handler=_delete_site)
    command = site.add_parser("create", help="create an HTML, Python or C# site (was create_site.sh)")
    command.add_argument("arguments", nargs="*", help="folder, html|python|csharp, umbraco|empty, template version, project, binding, "
                         "publish folder, Debug|Release, y|n certificate, template, environment, template package; asked for when not given")
    command.set_defaults(handler=_create_site)
    command = site.add_parser("adopt", help="make a published site an environment of its main site (was adopt_site.sh)")
    command.add_argument("site")
    command.add_argument("main")
    command.add_argument("--environment", default="", choices=("", "Development", "Test", "Staging", "Production"),
                         help="the environment its service runs as from its next start (else as it runs now)")
    command.set_defaults(handler=_adopt_site)
    command = site.add_parser("release", help="make an environment a separate site again (was adopt_site.sh --release)")
    command.add_argument("main")
    command.add_argument("environment", nargs="?", default="")
    command.add_argument("--main-site", action="store_true", help="a main site of its own too, with this site's project (an environment here)")
    command.set_defaults(handler=_release_site)
    command = site.add_parser("move", help="migrate or copy a site with its environments here to another server, "
                              "the server in VNS_MOVE_* (was move_site.sh)")
    command.add_argument("site")
    command.set_defaults(handler=_move_site)
    command = site.add_parser("receive", help="on the new server: set up the sites that arrived in a folder (was move_site.sh --receive)")
    command.add_argument("incoming")
    command.add_argument("sql_server", nargs="?", default="")
    command.set_defaults(handler=_receive_sites)
    # The tools a site's scripts folder had (the site templates of VNS 1.x)
    for name, text in (("check-service", "the service's status (was check_service.sh)"),
                       ("restart-service", "restart the service and see that it runs (was restart_service.sh)"),
                       ("edit-conf", "edit the Apache config, then test and reload (was edit_conf.sh)"),
                       ("edit-service", "edit the service, then reload and restart (was edit_service.sh)"),
                       ("clear-logs", "Umbraco's logs, with the site stopped (was clear_logs.sh)"),
                       ("update-packages", "a Python site's packages upgraded (was update_packages.sh)"),
                       ("fix-app-permissions", "a Python site's app folder owned by www-data (was fix_permissions.sh)"),
                       ("reissue-certificate", "the certificate issued again for the config as it is (was issue_certificat.sh)"),
                       ("outdated", "the project's outdated packages, and an upgrade if wanted (was outdated.sh)"),
                       ("publish", "build into the publish folder and start again (was publish.sh / publish_local.sh)")):
        command = site.add_parser(name, help=text)
        command.add_argument("site")
        if name == "publish":
            command.add_argument("configuration", nargs="?", default="", help="Debug or Release")
            command.add_argument("--folder", default="", help="the publish folder, when not the one the service runs from")
            command.add_argument("--environment-name", default="", help="-p:EnvironmentName for the build, as a very old script had")
        command.set_defaults(handler=_site_tool)
    # VNS.Harbor in Umbraco (phase 9)
    command = site.add_parser("connect", help="write vns-harbor.json where the site runs, for the VNS.Harbor package")
    command.add_argument("site")
    command.add_argument("--environment", default="main", help="main, or an environment on this server")
    command.add_argument("--harbor-url", default="", help="Harbor's address, as the site reaches it")
    command.add_argument("--here", action="store_true", help="a copied site: this server's Harbor, and only when it has the package")
    command.set_defaults(handler=_connect)
    command = site.add_parser("backoffice-user", help="the Umbraco user the Backend button logs in as (empty: the login)")
    command.add_argument("site")
    command.add_argument("user", nargs="?", default="")
    command.add_argument("--environment", default="main")
    command.set_defaults(handler=_backoffice_user)
    command = site.add_parser("backoffice-link", help="a one-time backoffice login link (VNS.Harbor package)")
    command.add_argument("site")
    command.add_argument("--environment", default="main")
    command.add_argument("--who", default="", help="who asked for it, for the log")
    command.set_defaults(handler=_backoffice_link)
    command = site.add_parser("import-settings", help="uSync imports the settings in the site's uSync folder, without a restart (VNS.Harbor package)")
    command.add_argument("site")
    command.add_argument("--environment", default="main")
    command.set_defaults(handler=_import_settings)
    command = site.add_parser("content", help="the site's content exported to files by uSync, or those changed since imported, without a restart (VNS.Harbor package)")
    command.add_argument("action", choices=("export", "import"))
    command.add_argument("site")
    command.add_argument("--environment", default="main")
    command.set_defaults(handler=_content)
    command = site.add_parser("binding", help="change the binding and aliases of the site here (was change_binding.sh)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("binding", nargs="?", default="", help="the new binding, or * to answer any name")
    command.add_argument("aliases", nargs="?", default=None, help="the aliases, separated by commas or spaces; asked for when not given")
    command.add_argument("confirm", nargs="?", default="", help="--yes")
    command.add_argument("--yes", action="store_true")
    command.set_defaults(handler=_change_binding)

    sql = groups.add_parser("sql", help="the local SQL Server and its databases").add_subparsers(dest="command", required=True, metavar="<command>")
    for name, words, text in (
            ("create", 1, "a database with a login of its own (was create_db.sh)"),
            ("copy", 2, "a database copied to a new one with a login of its own (was copy_db.sh)"),
            ("restore", 1, "a database from its backup, with a login of its own (was restore_db.sh)"),
            ("drop", 2, "a database, and its backup if wanted (was drop_db.sh)"),
            ("list-databases", 0, "the databases (was list_dbs.sh)"),
            ("list-backups", 0, "the backup files (was list_backups.sh)"),
            ("backup-everything", 0, "every database backed up (was cron/backup_everything.sh)"),
            ("shrink-logs", 0, "every log shrunk (was cron/shrink_logs.sh)"),
            ("add-to-crontab", 0, "the log shrink and backup in root's crontab (was cron/add_to_crontab.sh)"),
            ("install-server", 0, "SQL Server, the sa password in the scripts and sqlcmd (was install_server.sh)"),
            ("update-server", 0, "SQL Server and sqlcmd to their latest versions (was update_server.sh)"),
            ("uninstall-server", 0, "SQL Server removed, and sqlcmd if wanted (was uninstall_server.sh)"),
            ("install-sql-tools", 0, "sqlcmd without SQL Server (was install_tools.sh)"),
            ("uninstall-sql-tools", 0, "sqlcmd removed (was uninstall_tools.sh)"),
            ("set-sa-password", 0, "the sa password in the scripts in sql/ (was set_sa_password.sh)"),
            ("import-sa-password", 0, "the sa password from the scripts in sql/ into Harbor's secrets, once"),
            ("own-connections", 0, "the admin's connections to this server's own SQL Server and PostgreSQL, as JSON with their passwords (read by another server's admin over SSH)")):
        command = sql.add_parser(name, help=text)
        if name in ("install-server", "update-server", "uninstall-server", "uninstall-sql-tools", "set-sa-password"):
            command.add_argument("--yes", dest="assume_yes", action="store_const", const=True, default=None,
                                 help="answer yes instead of asking")
        if name == "install-server":
            command.add_argument("--edition", default="", help="Developer, Express, Evaluation, Standard or Enterprise: set up "
                                 "without questions, the sa password from HARBOR_SA_PASSWORD")
            command.add_argument("--with-tools", dest="with_tools", action="store_const", const=True, default=None)
            command.add_argument("--without-tools", dest="with_tools", action="store_const", const=False)
            command.add_argument("--older-ubuntu", action="store_true", help="where Microsoft has no SQL Server for this Ubuntu: "
                                 "install the one for an older Ubuntu (not supported by Microsoft)")
        if name == "uninstall-server":
            command.add_argument("--with-tools", dest="with_tools", action="store_const", const=True, default=None, help="remove sqlcmd too")
            command.add_argument("--without-tools", dest="with_tools", action="store_const", const=False, help="keep sqlcmd")
            command.add_argument("--delete-data", dest="delete_data", action="store_const", const=True, default=None)
            command.add_argument("--keep-data", dest="delete_data", action="store_const", const=False)
        if words:
            # As the script: what is not given is asked for, and more is not read
            command.add_argument("names", nargs="*", default=[])
        command.set_defaults(handler=_sql)

    postgres = groups.add_parser("postgres", help="PostgreSQL here, and its tools").add_subparsers(dest="command", required=True, metavar="<command>")
    for name, text in (
            ("install", "PostgreSQL from Ubuntu's packages, its postgres password from HARBOR_POSTGRES_PASSWORD, a connection in the admin"),
            ("update", "PostgreSQL and its tools to the newest packages"),
            ("uninstall", "PostgreSQL removed; its databases kept unless --delete-data"),
            ("install-tools", "psql, pg_dump and pg_restore, to reach a PostgreSQL elsewhere"),
            ("uninstall-tools", "the PostgreSQL tools removed"),
            ("set-password", "the postgres password from HARBOR_POSTGRES_PASSWORD"),
            ("backup-everything", "every database dumped into the backup folder")):
        command = postgres.add_parser(name, help=text)
        if name == "uninstall":
            command.add_argument("--delete-data", action="store_true")
            command.add_argument("--with-tools", action="store_true")
        command.set_defaults(handler=_postgres)

    command = groups.add_parser("migrate", help="Harbor's copy as the truth, the generated scripts out of the site folders (phase 6)")
    command.add_argument("site", nargs="?", default="", help="one site; every site when left out")
    command.add_argument("--dry-run", action="store_true", help="tell what it would do, change nothing")
    command.add_argument("--json", action="store_true", help="the plan as JSON")
    command.add_argument("--rollback", action="store_true", help="put a migrated site's scripts back from its backup")
    command.set_defaults(handler=_migrate, command="")
    windows = groups.add_parser("windows", help="sites moved from a Windows server (IIS) while it stays live").add_subparsers(
        dest="command", required=True, metavar="<command>")
    command = windows.add_parser("list", help="the folders in a share, and what each holds, as JSON (password in VNS_SMB_PASSWORD)")
    command.add_argument("share", nargs="?", default="", help="//server/share/folder")
    command.add_argument("--user", default="")
    command.add_argument("--server", default="", help="a Windows server kept in harbor servers, instead of the share and login")
    command.add_argument("--domain", default="")
    command.set_defaults(handler=_windows)
    command = windows.add_parser("import", help="a folder with a project, or static files, set up here on HTTP")
    command.add_argument("share", help="//server/share/folder, or the name of a Windows server with --server")
    command.add_argument("folder")
    command.add_argument("binding")
    command.add_argument("--user", default="")
    command.add_argument("--server", default="", help="a Windows server kept in harbor servers, instead of the share and login")
    command.add_argument("--domain", default="")
    command.add_argument("--aliases", default="", help="temporary names to test it by, separated by commas")
    command.set_defaults(handler=_windows)
    command = windows.add_parser("import-all", help="the folders in VNS_WINDOWS_SITES (JSON: folder, binding, aliases), one at a time")
    command.add_argument("share", nargs="?", default="")
    command.add_argument("--user", default="")
    command.add_argument("--server", default="", help="a Windows server kept in harbor servers, instead of the share and login")
    command.add_argument("--domain", default="")
    command.set_defaults(handler=_windows)
    command = windows.add_parser("sites", help="the sites listed of a Windows server kept in harbor servers (the folders in its share), as JSON")
    command.add_argument("--server", required=True)
    command.add_argument("--all", action="store_true", help="the folders left out too, each marked so")
    command.set_defaults(handler=_windows_sites)
    command = windows.add_parser("site-files", help="one file operation on a listed site's folder: JSON on stdin, the answer on stdout")
    command.add_argument("--server", required=True)
    command.add_argument("folder")
    command.set_defaults(handler=_windows_sites)
    command = windows.add_parser("refresh-all", help="every site imported from Windows, refreshed one at a time")
    command.add_argument("--pause", action="store_true")
    command.set_defaults(handler=_windows)
    command = windows.add_parser("refresh", help="the live site's data fetched again (SQLite, media, uSync; all files of an HTML site)")
    command.add_argument("site")
    command.add_argument("--pause", action="store_true", help="take the site on Windows offline while its database is copied")
    command.set_defaults(handler=_windows)
    command = windows.add_parser("take-over", help="after the address moved: the aliases go, a certificate, and the Windows source is forgotten")
    command.add_argument("site")
    command.set_defaults(handler=_windows)
    other = groups.add_parser("servers", help="other servers Harbor works with, reached with its own SSH key").add_subparsers(
        dest="command", required=True, metavar="<command>")
    command = other.add_parser("add", help="add a server: Harbor's key is put there with the password in HARBOR_SSH_PASSWORD, once")
    command.add_argument("name", help="a name of its own, such as linux-02")
    command.add_argument("host", help="its address")
    command.add_argument("--user", default="root")
    command.add_argument("--port", default="22")
    command.add_argument("--member", action="store_true", help="(on a master) this release installed there, and the server made a member")
    command.set_defaults(handler=_servers)
    command = other.add_parser("adopt", help="put the servers the environments here run on in Servers, where they are not (run by the update)")
    command.set_defaults(handler=_servers)
    command = other.add_parser("remove", help="forget a server here and take Harbor's key off it (not while environments here run there); Harbor stays there unless --uninstall")
    command.add_argument("name")
    command.add_argument("--uninstall", action="store_true", help="also uninstall Harbor there (/opt/harbor and its command only)")
    command.add_argument("--forget-mail", action="store_true", help="the mail server Mail uses: Mail forgets its mailcow too (its address and API key)")
    command.add_argument("--keep-key", action="store_true", help="leave Harbor's key there, so the server is added again without its password (one that takes keys only)")
    command.set_defaults(handler=_servers)
    command = other.add_parser("install", help="install this server's Harbor release there and use it (an agent); again updates it")
    command.add_argument("name", nargs="+", help="one server or more, one after another")
    command.set_defaults(handler=_servers)
    command = other.add_parser("add-windows", help="a Windows server's share and login, kept for Import from Windows (password in VNS_SMB_PASSWORD)")
    command.add_argument("name", help="a name of its own, such as windows-01")
    command.add_argument("share", help="//server/share/folder")
    command.add_argument("--user", required=True)
    command.add_argument("--domain", default="")
    command.set_defaults(handler=_servers)
    command = other.add_parser("sql", help="whether a server's SQL Server takes new databases (on), keeps its own (closed) or hosts none (off): on a master, told to it and the other members too")
    command.add_argument("name")
    command.add_argument("state", choices=("on", "closed", "off"))
    command.add_argument("--here", action="store_true", help="only in this server's own Servers (as the master tells a member)")
    command.set_defaults(handler=_servers)
    command = other.add_parser("windows-sites", help="a Windows server's sites listed here (on), with folders left out, or not (off)")
    command.add_argument("name")
    command.add_argument("state", choices=("on", "off"))
    command.add_argument("--exclude", action="append", default=[], help="a folder not shown: once for each")
    command.set_defaults(handler=_windows_sites)
    command = other.add_parser("set-host", help="the server has a new address: kept here, and in every environment that was on the old one")
    command.add_argument("name")
    command.add_argument("host", help="its new address")
    command.set_defaults(handler=_servers)
    command = other.add_parser("rename", help="a server's name in Servers changed; nothing changes on the server")
    command.add_argument("name")
    command.add_argument("new")
    command.set_defaults(handler=_servers)
    command = other.add_parser("edit", help="a server's name and address at once (rename, then set-host)")
    command.add_argument("name")
    command.add_argument("--name", dest="new_name", default="")
    command.add_argument("--host", default="")
    command.set_defaults(handler=_servers)
    command = other.add_parser("web", help="whether a server hosts sites (on), keeps its own and takes no new one (closed), or hosts none (off): on a master, told to it and the other members too")
    command.add_argument("name")
    command.add_argument("state", choices=("on", "closed", "off"))
    command.add_argument("--here", action="store_true", help="only in this server's own Servers (as the master tells a member)")
    command.set_defaults(handler=_servers)
    command = other.add_parser("rollback", help="an earlier release kept there used again: the one before the one in use, or the one named")
    command.add_argument("name")
    command.add_argument("--release", default="", help="the release kept there to go back to, by its folder's name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("list", help="the servers, as JSON")
    command.set_defaults(handler=_servers)
    command = other.add_parser("files", help="one file operation on a server's own files (a Linux server's from /, a Windows server's share): JSON on stdin, the answer on stdout")
    command.add_argument("name")
    command.set_defaults(handler=_server_files)
    command = other.add_parser("proxmox-migrate", help="a server's VM moved to another Proxmox node while it runs (a container with a short restart)")
    command.add_argument("name", help="the server, as in Servers; this: this server")
    command.add_argument("--node", required=True)
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-setup", help="mailcow set up on an empty server, its relay networks written, and Mail set to use it (the admin's password in HARBOR_MAILCOW_PASSWORD)")
    command.add_argument("name")
    command.add_argument("--hostname", required=True, help="the mail server's own name, such as mail.example.com")
    command.add_argument("--tz", default="Europe/Copenhagen")
    command.add_argument("--network", action="append", help="a network that may send without a login: CIDR, or CIDR=label")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-relay", help="who may send through the server's mailcow without a login (JSON), or new networks or files from stdin with --set")
    command.add_argument("name")
    command.add_argument("--set", action="store_true")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-loop", help="the loop rule of relay domains on the server's mailcow (JSON), or a domain's rule added or removed; postfix restarted")
    command.add_argument("name")
    group = command.add_mutually_exclusive_group()
    group.add_argument("--add", metavar="DOMAIN")
    group.add_argument("--remove", metavar="DOMAIN")
    group.add_argument("--split", choices=("on", "off"), help="loop protection on or off on the mail server (extra.cf names custom_loop.pcre or not; its rules kept)")
    command.add_argument("--by", default="mx.google.com", help="with --add: the other mail server's name in its Received header (*.name for every name under it)")
    command.add_argument("--code", default="5.1.1", help="with --add: the enhanced status code the sender is told")
    command.add_argument("--text", default="Recipient address does not exist", help="with --add: the words the sender is told")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-visitor-ip", help="whether Rspamd on the server's mailcow keeps the X-Visitor-IP header of the mail sites send, and the visitors blocked (JSON); its module written or taken away (rspamd restarted), or a visitor blocked or unblocked")
    command.add_argument("name")
    group = command.add_mutually_exclusive_group()
    group.add_argument("--on", action="store_true")
    group.add_argument("--off", action="store_true")
    group.add_argument("--block", metavar="IP", help="a visitor's address added to the block list: its form mail refused")
    group.add_argument("--unblock", metavar="IP", help="a visitor's address taken out of the block list")
    group.add_argument("--rules", action="store_true", help="the rules written from stdin as JSON ({\"rules\": [...]}): the same visitor or message so many times within so many minutes, watched or blocked")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-health", help="how the server is now (memory, swap, load, disks, OS updates, uptime), as JSON")
    command.add_argument("name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-os-update", help="the OS updates installed on the mail server: the security updates, or all of them (none removed)")
    command.add_argument("name")
    command.add_argument("scope", choices=("security", "all"))
    command.set_defaults(handler=_servers)
    command = other.add_parser("reboot", help="the server restarted, and waited for until it answers")
    command.add_argument("name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-reboot", help="the mail server restarted, and waited for until it answers")
    command.add_argument("name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-update", help="mailcow on the server updated by its own update.sh, or (--check) whether it has an update, as JSON")
    command.add_argument("name")
    command.add_argument("--check", action="store_true")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-link", help="a server that runs mailcow marked as the mail server")
    command.add_argument("name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("mail-connect", help="the mail server made ready for Harbor's servers: its name in their /etc/hosts at its internal address, them in its relay, and Harbor's mail through it where none is set up")
    command.add_argument("name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("trust-key", help="a server whose SSH host key changed is trusted with the one it shows now (and forgotten where a move copies to it)")
    command.add_argument("name")
    command.set_defaults(handler=_servers)
    command = other.add_parser("proxmox-template", help="Ubuntu's newest cloud image made a template in Proxmox, its image deleted after (root's "
                                                        "login from HARBOR_PROXMOX_LOGIN and HARBOR_PROXMOX_PASSWORD)")
    command.add_argument("name", help="what it is made from (ubuntu)")
    command.add_argument("--called", default="", help="the template's name in Proxmox (none: ubuntu-2604-template, numbered where there is one)")
    command.add_argument("--node", required=True)
    command.add_argument("--storage", required=True, help="where the image is fetched to (it is let hold images to import)")
    command.add_argument("--disk-storage", required=True, help="where the template's disk is")
    command.add_argument("--vmid", type=int, required=True)
    command.add_argument("--bridge", required=True)
    command.add_argument("--disk", type=int, default=4, help="GB: the smallest a VM made from it can have")
    command.add_argument("--address", required=True, help="an address it has while it is made ready, with its prefix (10.0.0.15/24)")
    command.add_argument("--gateway", required=True)
    command.set_defaults(handler=_servers)
    command = other.add_parser("new-vm", help="a VM cloned from a Proxmox template, started and added here as an empty server, to be set up")
    command.add_argument("name", help="its name, in Proxmox and here")
    command.add_argument("--template", type=int, required=True, help="the template's VM ID")
    command.add_argument("--vmid", type=int, required=True, help="the new VM's ID")
    command.add_argument("--node", required=True, help="the node it runs on")
    command.add_argument("--sockets", type=int, default=1)
    command.add_argument("--cores", type=int, default=4, help="per socket")
    command.add_argument("--memory", type=int, default=8, help="GB")
    command.add_argument("--disk", type=int, default=40, help="GB")
    command.add_argument("--address", required=True, help="its address with its prefix, such as 10.0.0.15/24")
    command.add_argument("--gateway", required=True)
    command.add_argument("--bridge", required=True, help="the bridge its network card is on, such as vmbr0")
    command.add_argument("--vlan", type=int, default=0, help="its VLAN tag (0: none)")
    command.set_defaults(handler=_servers)
    command = other.add_parser("setup", help="an empty server made a Harbor of its own: installed, set up for sites, its admin added (password in VNS_ADMIN_PASSWORD)")
    command.add_argument("name")
    command.add_argument("--binding", required=True, help="the admin site's address, such as admin.web-03.example.com")
    command.add_argument("--site", default="", help="the admin site's folder (default: its binding)")
    command.add_argument("--user", default="admin", help="the admin's first user")
    command.add_argument("--https", default="y", choices=("y", "n"))
    command.add_argument("--member", action="store_true", help="(on a master) made a member once it is set up")
    command.set_defaults(handler=_servers)
    command = other.add_parser("move", help="another server moved to an empty one: start (--from NAME, or this), sync, finish, switch (through Proxmox), cancel")
    command.add_argument("name", help="the empty server it goes to")
    command.add_argument("action", choices=("start", "sync", "finish", "switch", "cancel", "take-over"),
                         help="take-over is run by switch itself, when the server moved is the one Harbor runs on")
    command.add_argument("--from", dest="source", default="", help="(start) the server moved there; this: this server")
    command.set_defaults(handler=_servers)
    command = other.add_parser("join", help="make a server a member of this master: its sites are shown and administered here")
    command.add_argument("name")
    command.add_argument("--own-users", choices=("import", "lock", "delete"), default=None,
                         help="its own users: imported here (and deleted there), or locked or deleted there")
    command.add_argument("--own-user", action="append", default=[], metavar="ID=ACTION",
                         help="one of them otherwise: import, merge (into the user of its name here), lock, delete or leave")
    command.set_defaults(handler=_servers)
    command = other.add_parser("leave", help="a member back to an ordinary server in Servers; nothing changes on it")
    command.add_argument("name")
    command.set_defaults(handler=_servers)

    dns = groups.add_parser("dns", help="domains' DNS in Cloudflare and at Simply.com").add_subparsers(dest="command", required=True, metavar="<command>")
    command = dns.add_parser("move", help="a domain registered at Simply.com moved to Cloudflare's name servers or back: its records made there "
                                          "first, DNSSEC off, then its name servers set at the registry")
    command.add_argument("domain")
    command.add_argument("--to", required=True, choices=("cloudflare", "simply"))
    command.add_argument("--account", default="", help="the Cloudflare account a domain not there yet is added to")
    command.set_defaults(handler=_dns)

    master = groups.add_parser("master", help="a master Harbor over many servers: what it asks its members, and what they answer").add_subparsers(
        dest="command", required=True, metavar="<command>")
    command = master.add_parser("hosts", help="the members' names in each member's /etc/hosts: on (and kept up to date), off, sync, show")
    command.add_argument("state", choices=("on", "off", "sync", "show"))
    command.add_argument("--name", dest="names", action="append", metavar="'ADDRESS NAME…'",
                         help="another line kept in the block, as /etc/hosts has it; the ones given replace those kept (--name '' keeps none)")
    command.set_defaults(handler=_master)
    command = master.add_parser("call", help="(on a member) ask the admin here as the master: METHOD PATH, the body as JSON on stdin with --body")
    command.add_argument("method")
    command.add_argument("path")
    command.add_argument("--body", action="store_true")
    command.add_argument("--raw", action="store_true", help="stdin is {type, data (base64)}: what a page sent, as it is")
    command.add_argument("--as", dest="as_user", default="", help="one of the master's users, as whom the admin here answers")
    command.add_argument("--client", default="", help="the address the one on the master's page comes from")
    command.set_defaults(handler=_master)
    command = master.add_parser("ws", help="(on a member) a terminal or task of the admin here, as the master: lines of JSON on stdin and stdout")
    command.add_argument("path")
    command.add_argument("--as", dest="as_user", default="")
    command.set_defaults(handler=_master)
    command = master.add_parser("sites", help="(on the master) every member's sites, as JSON")
    command.set_defaults(handler=_master)
    command = master.add_parser("sql", help="(on the master) every member's SQL connections, as JSON (never a password)")
    command.set_defaults(handler=_master)
    command = master.add_parser("introduce", help="(on the master) the members made known to each other in their own Servers, and its Windows servers to them")
    command.set_defaults(handler=_master)
    command = other.add_parser("status", help="the version handshake with a server, or every server, as JSON")
    command.add_argument("name", nargs="?", default="")
    command.add_argument("--here", action="store_true", help="this server only (Servers shows it at once, the others as they answer)")
    command.set_defaults(handler=_servers)

    users = groups.add_parser("users", help="a Linux user for each user of the admin").add_subparsers(dest="command", required=True, metavar="<command>")
    command = users.add_parser("sync", help="the Linux users equal to the admin's users (JSON on stdin, or --config)")
    command.add_argument("--config", default="", help="the admin's config.json")
    command.set_defaults(handler=_users_sync)
    command = users.add_parser("list", help="which admin user has which Linux user, as JSON")
    command.set_defaults(handler=_users_list)
    command = users.add_parser("sftp-password", help="set a user's SFTP password (from HARBOR_SFTP_PASSWORD)")
    command.add_argument("user", help="the admin user's id, or their Linux name")
    command.set_defaults(handler=_users_sftp)
    command = users.add_parser("sftp-keys", help="set a user's public SSH keys for SFTP (one per line on stdin; none removes them)")
    command.add_argument("user", help="the admin user's id, or their Linux name")
    command.set_defaults(handler=_users_sftp)
    command = users.add_parser("mounts", help="the sites in the SFTP folders again, as after the last sync (at boot)")
    command.set_defaults(handler=_users_sftp)

    admin = groups.add_parser("admin", help="the admin site, run from the Harbor release in use").add_subparsers(dest="command", required=True, metavar="<command>")
    command = admin.add_parser("install", help="add the admin site (the password from VNS_ADMIN_PASSWORD, or asked for) (was install_admin_site.sh)")
    command.add_argument("site", nargs="?", default="", help="its folder in /var/www")
    command.add_argument("binding", nargs="?", default="")
    command.add_argument("user", nargs="?", default="", help="the first user's name")
    command.add_argument("https", nargs="?", default="", help="y or n")
    command.add_argument("--allow", default=None, help="the IP addresses or ranges allowed in, separated by spaces (empty: everyone)")
    command.set_defaults(handler=_admin)
    command = admin.add_parser("update", help="run the admin site from the release in use, with its Python and libraries up to date")
    command.add_argument("site", nargs="?", default="")
    command.set_defaults(handler=_admin)
    command = admin.add_parser("set-password", help="a new password for the admin site's first login; signs everyone out")
    command.add_argument("site", nargs="?", default="")
    command.set_defaults(handler=_admin)
    command = admin.add_parser("access", help="who may reach the admin site: as JSON, or set (--allow ADDRESS ..., or --everyone)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("--allow", nargs="+", default=[], help="IP addresses or CIDR ranges")
    command.add_argument("--everyone", action="store_true", help="no restriction")
    command.add_argument("--others", choices=("forbidden", "notfound", "redirect", "page"), default="forbidden",
                         help="what other addresses get: 403 (default), 404, a redirect (--redirect-to), or Harbor's No access page (403)")
    command.add_argument("--redirect-to", default="", metavar="URL", help="where --others redirect sends them")
    command.set_defaults(handler=_admin)
    command = admin.add_parser("unblock", help="an address blocked after failed sign-ins opened again; without one, the blocked ones listed")
    command.add_argument("address", nargs="?", default="")
    command.add_argument("--site", default="", help="the admin site's folder in /var/www")
    command.set_defaults(handler=_admin)
    command = admin.add_parser("uninstall", help="remove the admin site: files, login, service and Apache config")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("delete_certificate", nargs="?", default="", help="y to revoke and remove its certificate")
    command.set_defaults(handler=_admin)

    own = groups.add_parser("self", help="Harbor itself: its releases in /opt/harbor").add_subparsers(dest="command", required=True, metavar="<command>")
    command = own.add_parser("update", help="update to the newest release on GitHub (or --ref vX.Y.Z); the release installs itself")
    command.add_argument("--ref", default="")
    command.set_defaults(handler=_self)
    command = own.add_parser("auto-update", help="Harbor updated by itself each day (on, with --at HH:MM), or not (off); run: the daily run; status: as JSON")
    command.add_argument("state", choices=("on", "off", "run", "status"))
    command.add_argument("--at", default="04:00", help="the time each day, HH:MM (server time), or soon: each hour, as soon as a release is out")
    command.set_defaults(handler=_self)
    command = own.add_parser("finish-update", help="install this copy of a release (run by self update from the copy it fetched)")
    command.add_argument("source")
    command.set_defaults(handler=_self)
    command = own.add_parser("uninstall", help="take Harbor off this server; the sites go on running (its state and secrets kept in an archive)")
    command.add_argument("--yes", action="store_true", help="without typing the server's name to confirm")
    command.set_defaults(handler=_self)
    command = own.add_parser("after-update", help="bring the server up to the release in use (run by finish-update)")
    command.set_defaults(handler=_self)
    command = own.add_parser("check", help="the installed version, and the releases on GitHub that are newer, as JSON")
    command.set_defaults(handler=_self)
    command = own.add_parser("use", help="use a release that is in /opt/harbor/releases (one copied here from another server)")
    command.add_argument("release")
    command.set_defaults(handler=_self)
    command = own.add_parser("install", help="install a release from a copy of the repository and use it")
    command.add_argument("source")
    command.set_defaults(handler=_self)
    for name, text in (("version", "the release in use"), ("releases", "the installed releases")):
        own.add_parser(name, help=text).set_defaults(handler=_self)
    command = own.add_parser("rollback", help="use an earlier release kept here again: the one before the one in use, or the one named")
    command.add_argument("release", nargs="?", default="")
    command.set_defaults(handler=_self)

    state = groups.add_parser("state", help="Harbor's own copy of the state in the site folders").add_subparsers(dest="command", required=True, metavar="<command>")
    command = state.add_parser("sync", help="make Harbor's copy equal to the site folders, of one site or all")
    command.add_argument("site", nargs="?", default="")
    command.set_defaults(handler=_state_sync)

    environment = groups.add_parser("env", help="an environment of a site, chosen with VNS_TARGET").add_subparsers(dest="command", required=True, metavar="<command>")
    command = environment.add_parser("windows-move", help="Copy from Windows: environments on Windows copied to a Linux server Harbor knows, while Windows runs them")
    command.add_argument("action", choices=("list", "move", "refresh", "take-over"))
    command.add_argument("site", nargs="?", default="", help="move all in VNS_WINDOWS_MOVES, or refresh all, without one")
    command.add_argument("target", nargs="?", default="", help="move: the environment on Windows; refresh and take-over: the one it became")
    command.add_argument("--server", default="", help="move: the Linux server, as named in harbor servers")
    command.add_argument("--alias", default="", help="move: a temporary name to test it by")
    command.add_argument("--pause", action="store_true", help="refresh: take the site on Windows offline while its database is copied")
    command.set_defaults(handler=_windows_move)
    command = environment.add_parser("action", help="issue_certificate or change_env where the environment is (was prod_action.sh)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("action", nargs="?", default="")
    command.add_argument("argument", nargs="?", default="", help="the environment for change_env, or --yes")
    command.add_argument("--yes", action="store_true", help="no question before a certificate")
    command.set_defaults(handler=_environment_action)
    command = environment.add_parser("register", help="make a site on another Linux server an environment of a site here, "
                                     "with VNS_PROD_IP, _USER, _PASSWORD, _SSH_PORT and _FOLDER (was register_env.sh)")
    command.add_argument("site")
    command.set_defaults(handler=_register_environment)
    command = environment.add_parser("remote", help="status, start, stop, restart, logs, check_service, edit_service, edit_conf, "
                                     "shell, files, config, scripts or run_script (VNS_SCRIPT) of an environment on another Linux server (was remote_site.sh)")
    command.add_argument("site")
    command.add_argument("action", nargs="?", default="")
    command.set_defaults(handler=_remote_action)
    command = environment.add_parser("carry-snippets", help="make an environment's Apache config carry the main site's config snippets (was carry_snippets.sh)")
    command.add_argument("site")
    command.set_defaults(handler=_carry_snippets)
    command = environment.add_parser("sync", help="sync settings to environments, or data to one site (was sync_env.sh)")
    command.add_argument("site")
    command.add_argument("source", help="main or an environment")
    command.add_argument("destination", help="environments separated by commas, or all; with --data one site, main too")
    command.add_argument("--data", help="content, media or content,media instead of settings")
    command.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    command.set_defaults(handler=_sync_environments)
    command = environment.add_parser("data-sync", help="settings <site>: set uSync by Sync setup; sync <from> <to>: sync data (was data_sync.sh)")
    command.add_argument("site")
    command.add_argument("action", choices=("settings", "sync"))
    command.add_argument("source", nargs="?", default="")
    command.add_argument("destinations", nargs="?", default="")
    # --dry-run, or anything else, which is refused as the script refused it
    command.add_argument("option", nargs=argparse.REMAINDER, help="--dry-run")
    command.set_defaults(handler=_data_sync)
    command = environment.add_parser("size", help="how big an environment's folder is now, in MB (here or on its server), as JSON; "
                                     "all: every environment of every site, measured several at once")
    command.add_argument("site")
    command.add_argument("target", nargs="?", default="")
    command.set_defaults(handler=_env_size)
    command = environment.add_parser("push-limit", help="an environment's size limit sent to the server it runs on (MB, or none), as JSON")
    command.add_argument("site")
    command.add_argument("target")
    command.add_argument("limit", help="MB, or none")
    command.set_defaults(handler=_env_push_limit)
    command = environment.add_parser("set-limit", help="an environment's size limit here (MB, or none), sent back from the server it runs on")
    command.add_argument("site")
    command.add_argument("target")
    command.add_argument("limit", help="MB, or none")
    command.add_argument("--raise", dest="raise_site", action="store_true", help="raise the site's limit by what the share does not fit in")
    command.set_defaults(handler=_env_set_limit)
    command = environment.add_parser("limit-room", help="the room for an environment's share of its site's limit (MB), as JSON")
    command.add_argument("site")
    command.add_argument("target")
    command.set_defaults(handler=_env_limit_room)
    command = environment.add_parser("import-at-startup-off", help="uSync's ImportAtStartup None on every Umbraco site here and its "
                                     "environments, without a restart (Harbor has uSync import what it syncs or publishes); once")
    command.add_argument("site", nargs="*", help="only these sites, and again even when it was done")
    command.set_defaults(handler=_env_import_off)
    command = environment.add_parser("rename", help="the environment in VNS_TARGET, on this server, given a new name: its service, "
                                     "Apache config and certificate's folder follow (its binding and folder stay)")
    command.add_argument("site")
    command.add_argument("new_name")
    command.add_argument("--binding", action="store_true", help="its binding the new name too, when it is the old name")
    command.add_argument("--check", action="store_true", help="only say why it cannot be given that name (JSON), changing nothing")
    command.set_defaults(handler=_rename_environment)
    command = environment.add_parser("move", help="migrate or copy an environment to another folder or server, "
                                     "the destination in VNS_PROD_* (was move_env.sh)")
    command.add_argument("site")
    command.add_argument("environment", nargs="?", default="")
    command.set_defaults(handler=_move_environment)
    command = environment.add_parser("clear-logs", help="Umbraco's logs where the environment is (was clear_logs_prod.sh)")
    command.add_argument("site")
    command.set_defaults(handler=_clear_environment_logs)
    command = environment.add_parser("publish", help="publish the site to the environment in VNS_TARGET (was publish_prod.sh)")
    command.add_argument("site")
    command.add_argument("--project", default="", help="the project's name, as the environment was made with")
    command.add_argument("--local-publish", default="", help="the site's own publish folder, where a first publish takes its appsettings from")
    command.add_argument("--dry-run", action="store_true", help="Windows: build, and show what would change on the server")
    command.set_defaults(handler=_publish_environment)
    command = environment.add_parser("create", help="add an environment, from the admin's dialog (VNS_PROD_MODAL, VNS_PROD_*) or asked for (was create_prod.sh)")
    command.add_argument("site")
    command.add_argument("target", nargs="?", default="", help="remote, local or windows")
    for option in ("site-root", "binding", "project", "publish-folder", "admin-mail", "kind"):
        command.add_argument(f"--{option}", default="", help="as create_prod.sh was rendered with")
    command.set_defaults(handler=_create_environment)
    command = environment.add_parser("binding", help="change the binding and aliases where the environment is (was change_binding_prod.sh)")
    command.add_argument("site", nargs="?", default="")
    command.add_argument("binding", nargs="?", default="")
    command.add_argument("aliases", nargs="?", default=None, help="the aliases, separated by commas or spaces; asked for when not given")
    command.add_argument("confirm", nargs="?", default="", help="--yes")
    command.add_argument("--yes", action="store_true")
    command.set_defaults(handler=_environment_binding)
    command = environment.add_parser("windows-file", help="read or save web.config or appsettings*.json on Windows (was windows_file.sh)")
    command.add_argument("site")
    command.add_argument("action", choices=("read", "save"))
    command.add_argument("file")
    command.set_defaults(handler=_windows_file)
    command = environment.add_parser("windows-files", help="one file manager operation on Windows, JSON on stdin (was windows_files.sh)")
    command.add_argument("site")
    command.set_defaults(handler=_windows_files)
    return root


def touched_sites(args):
    """The sites a command may have changed the state of; None for every site"""
    if args.group not in ("site", "env"):
        return []
    if args.command == "receive":
        return None
    names = [getattr(args, key, "") for key in ("site", "source", "main")]
    if args.command == "copy":
        # The new site's folder; env create's target is remote, local or windows
        names.append(args.target)
    if getattr(args, "arguments", None):
        # site create: the folder is its first argument
        names.append(args.arguments[0])
    return [name for name in names if isinstance(name, str) and name]


# The commands a site does not answer during: keep-alive does not report it meanwhile (lib/working.py)
WORK = {
    "site": {"action", "copy", "convert", "convert-move", "setup", "convert-kind", "to-environment", "rename", "receive-build", "rollback",
             "delete", "create", "create-external", "adopt", "release", "move", "restart-service", "clear-logs", "update-packages",
             "reissue-certificate", "publish", "binding"},
    "env": {"windows-move", "action", "sync", "data-sync", "rename", "move", "clear-logs", "publish", "create", "binding"},
}


def worked_on(args):
    """What a command works on, as keep-alive names it: a site here by its service, an environment as site/environment"""
    if args.command not in WORK.get(args.group, ()) and not (
            (args.group, args.command) == ("env", "remote") and args.action in ("start", "stop", "restart")):
        return []
    from harbor.core.names import service_name
    if args.group == "env":
        site = getattr(args, "site", "")
        targets = {target()}
        if args.command in ("sync", "data-sync"):
            # The sites it syncs to: main is the site here
            targets = set((getattr(args, "destination", "") or getattr(args, "destinations", "") or "").split(","))
        elif args.command == "windows-move":
            targets = {args.target}
        if not site:
            return []
        return [service_name(site) if each == "main" else f"{site}/{each}" for each in sorted(targets) if each]
    names = [*(touched_sites(args) or []), *([args.unit] if getattr(args, "unit", "") else []),
             *([args.new_name] if getattr(args, "new_name", "") else [])]
    return [service_name(name) for name in names]


def keep_site_rights(system, args):
    """After a command that sets the modes in a site's folder, the site's group gets its rights again (phase 8b)"""
    if os.environ.get("VNS_WEB_ROOT") or (args.group, args.command) not in (("site", "fix-permissions"), ("site", "publish"), ("env", "publish")):
        return
    from harbor.server.users import keep_site
    for name in touched_sites(args) or []:
        try:
            keep_site(system, name)
        except (OSError, CommandFailed) as error:
            system.warn(f"The rights of {name}'s group were not set again: {error}")


def keep_state(system, args):
    """Harbor's copy of the sites' state stays equal to the site folders after a command (harbor/state)"""
    if os.environ.get("VNS_WEB_ROOT"):
        # Sites in a folder of their own (a test): the server's copy is not theirs
        return
    names = touched_sites(args)
    if names == []:
        # Loaded only now: a command on Harbor itself (self update, self uninstall) can have replaced or removed its code
        return
    from harbor.state import store
    try:
        problems = store.sync_all(system) if names is None else [problem for name in names for problem in store.sync(system, name)]
    except (OSError, ValueError) as error:
        problems = [str(error)]
    for problem in problems:
        system.warn(f"Harbor's copy of the state was not updated: {problem}")


def marked_as_working(args):
    from harbor.core.working import marks
    try:
        names = worked_on(args) if not os.environ.get("VNS_WEB_ROOT") else []
    except (Stop, ValueError):
        # A name that is not one: the command itself says so
        names = []
    return marks().on(names)


def main(argv=None, system=None, keep=None):
    """keep: update Harbor's copy of the state after the command; by default only on the server itself (no system given)"""
    args = parser().parse_args(argv)
    keep = system is None if keep is None else keep
    system = system or System()
    try:
        with marked_as_working(args) if keep else nullcontext():
            args.handler(args, system)
        system.finished()
    except Stop as error:
        if str(error):
            system.warn(str(error))
        return error.code
    except CommandFailed as error:
        system.warn(str(error))
        return error.result.returncode or 1
    finally:
        if keep:
            keep_state(system, args)
            keep_site_rights(system, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
