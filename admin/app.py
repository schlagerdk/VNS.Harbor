"""VNS admin site: manage the sites in /var/www, run the VNS scripts, open shells and edit files.

Runs as root behind Apache (HTTPS). Everything except /login and /static requires a logged-in session.
"""
import codecs
import base64
import glob
import gzip
import collections
import pwd
import hashlib
import hmac
import io
import ipaddress
import importlib.util
import json
import os
import socket
import ssl
import queue
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import tempfile
import uuid
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import ptyprocess
from flask import Flask, Response, abort, g, has_request_context, jsonify, redirect, render_template, request, send_file, send_from_directory, session, stream_with_context
from flask_sock import Sock
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
# What the admin writes (its login, audit log, SQL connections, update state, downloaded libraries): the admin site's
# app folder, which its service names (HARBOR_ADMIN_DATA); beside the code only in a working copy
DATA = os.environ.get("HARBOR_ADMIN_DATA") or BASE
CONFIG_PATH = os.environ.get("VNS_ADMIN_CONFIG", os.path.join(DATA, "config.json"))
with open(CONFIG_PATH) as _f:
    cfg = json.load(_f)
# Two-step sign-in was required of everyone or of no one; it is chosen on each user now. Required of everyone, every
# user has it required (kept with the next save; until then this is done again at each start, to the same end)
if cfg.pop("require_two_factor", None):
    for _person in cfg.get("users", []):
        if isinstance(_person, dict):
            _person["require_two_factor"] = True

WEB_ROOT = os.path.realpath(cfg.get("web_root", "/var/www"))
# The Harbor installation this admin is part of (this app is its admin/ folder), so the admin and harbor are always one
# version. A release is named through /opt/harbor/current, as harbor names it (harbor/core/paths.py): what the admin
# writes or runs never names a release that is removed later.
HARBOR_DIR = os.path.dirname(BASE)
if re.match(r"/opt/harbor/releases/[^/]+$", HARBOR_DIR):
    HARBOR_DIR = "/opt/harbor/current"
LIB_DIR = os.path.join(HARBOR_DIR, "lib")
_files_spec = importlib.util.spec_from_file_location("vns_remote_files", os.path.join(LIB_DIR, "remote_files.py"))
_files_module = importlib.util.module_from_spec(_files_spec)
_files_spec.loader.exec_module(_files_module)
editable_file = _files_module.editable_file
contains_editable_files = _files_module.contains_editable_files
file_metadata = _files_module.file_metadata
_history_spec = importlib.util.spec_from_file_location("vns_site_history", os.path.join(LIB_DIR, "site_history.py"))
site_history = importlib.util.module_from_spec(_history_spec)
_history_spec.loader.exec_module(site_history)
_domains_spec = importlib.util.spec_from_file_location("vns_domain_names", os.path.join(LIB_DIR, "domain_names.py"))
_domains_module = importlib.util.module_from_spec(_domains_spec)
_domains_spec.loader.exec_module(_domains_module)
_normalize_dns_name = _domains_module.normalize_dns_name
_display_dns_name = _domains_module.display_dns_name
_normalize_site_name = _domains_module.normalize_site_name
service_name = _domains_module.service_name
# Harbor, installed beside the apache folder (domain_names.py above already needs it): how environments are read
if HARBOR_DIR not in sys.path:
    sys.path.insert(0, HARBOR_DIR)
_publish_spec = importlib.util.spec_from_file_location("vns_publish_status", os.path.join(LIB_DIR, "publish_status.py"))
_publish_module = importlib.util.module_from_spec(_publish_spec)
_publish_spec.loader.exec_module(_publish_module)
_database_spec = importlib.util.spec_from_file_location("vns_database_info", os.path.join(LIB_DIR, "database_info.py"))
_database_module = importlib.util.module_from_spec(_database_spec)
_database_spec.loader.exec_module(_database_module)
_keep_alive_spec = importlib.util.spec_from_file_location(
    "vns_keep_alive", os.path.join(LIB_DIR, "keep_alive.py"))
_keep_alive_module = importlib.util.module_from_spec(_keep_alive_spec)
_keep_alive_spec.loader.exec_module(_keep_alive_module)
_cloudflare_spec = importlib.util.spec_from_file_location("vns_cloudflare", os.path.join(LIB_DIR, "cloudflare.py"))
_cloudflare = importlib.util.module_from_spec(_cloudflare_spec)
_cloudflare_spec.loader.exec_module(_cloudflare)
_simply_spec = importlib.util.spec_from_file_location("vns_simply", os.path.join(LIB_DIR, "simply.py"))
_simply = importlib.util.module_from_spec(_simply_spec)
_simply_spec.loader.exec_module(_simply)
_zonefile_spec = importlib.util.spec_from_file_location("vns_zonefile", os.path.join(LIB_DIR, "zonefile.py"))
_zonefile = importlib.util.module_from_spec(_zonefile_spec)
_zonefile_spec.loader.exec_module(_zonefile)
_network_spec = importlib.util.spec_from_file_location("vns_network", os.path.join(LIB_DIR, "network.py"))
_network = importlib.util.module_from_spec(_network_spec)
_network_spec.loader.exec_module(_network)
_mailcow_spec = importlib.util.spec_from_file_location("vns_mailcow", os.path.join(LIB_DIR, "mailcow.py"))
_mailcow = importlib.util.module_from_spec(_mailcow_spec)
_mailcow_spec.loader.exec_module(_mailcow)
_reset_spec = importlib.util.spec_from_file_location("vns_password_reset", os.path.join(LIB_DIR, "password_reset.py"))
_password_reset = importlib.util.module_from_spec(_reset_spec)
_reset_spec.loader.exec_module(_password_reset)
_two_factor_spec = importlib.util.spec_from_file_location("vns_two_factor", os.path.join(LIB_DIR, "two_factor.py"))
_two_factor = importlib.util.module_from_spec(_two_factor_spec)
_two_factor_spec.loader.exec_module(_two_factor)
_geoip_spec = importlib.util.spec_from_file_location("vns_geoip", os.path.join(LIB_DIR, "geoip.py"))
_geoip = importlib.util.module_from_spec(_geoip_spec)
_geoip_spec.loader.exec_module(_geoip)
_usage_spec = importlib.util.spec_from_file_location("vns_usage", os.path.join(LIB_DIR, "usage.py"))
_usage = importlib.util.module_from_spec(_usage_spec)
_usage_spec.loader.exec_module(_usage)
_cron_watch_spec = importlib.util.spec_from_file_location("vns_cron_watch", os.path.join(LIB_DIR, "cron_watch.py"))
_cron_watch = importlib.util.module_from_spec(_cron_watch_spec)
_cron_watch_spec.loader.exec_module(_cron_watch)
_health_spec = importlib.util.spec_from_file_location("vns_server_health", os.path.join(LIB_DIR, "server_health.py"))
_health = importlib.util.module_from_spec(_health_spec)
_health_spec.loader.exec_module(_health)
_data_sync_spec = importlib.util.spec_from_file_location("vns_data_sync", os.path.join(LIB_DIR, "data_sync.py"))
_data_sync_module = importlib.util.module_from_spec(_data_sync_spec)
_data_sync_spec.loader.exec_module(_data_sync_module)
ADMIN_SITE = cfg.get("admin_site", "")
_output_problem_spec = importlib.util.spec_from_file_location("vns_output_problem", os.path.join(LIB_DIR, "output_problem.py"))
_output_problem = importlib.util.module_from_spec(_output_problem_spec)
_output_problem_spec.loader.exec_module(_output_problem)
_tokens_spec = importlib.util.spec_from_file_location("vns_publish_tokens", os.path.join(LIB_DIR, "publish_tokens.py"))
_publish_tokens = importlib.util.module_from_spec(_tokens_spec)
_tokens_spec.loader.exec_module(_publish_tokens)
_access_spec = importlib.util.spec_from_file_location("vns_access", os.path.join(LIB_DIR, "access.py"))
access = importlib.util.module_from_spec(_access_spec)
_access_spec.loader.exec_module(access)
SQL_HELPER = os.path.join(LIB_DIR, "sql_admin.py")
_sql_spec = importlib.util.spec_from_file_location("vns_sql_admin", SQL_HELPER)
_sql_module = importlib.util.module_from_spec(_sql_spec)
_sql_spec.loader.exec_module(_sql_module)
_design_spec = importlib.util.spec_from_file_location("vns_sql_design", os.path.join(LIB_DIR, "sql_design.py"))
_sql_design = importlib.util.module_from_spec(_design_spec)
_design_spec.loader.exec_module(_sql_design)
_sql_design.use(_sql_module)
SQL_CONNECTIONS = os.path.join(DATA, "sql-connections.json")
SQL_LOCK = threading.Lock()
APACHE_SITES = "/etc/apache2/sites-available"
APACHE_ENABLED = "/etc/apache2/sites-enabled"
SERVICE_DIR = "/etc/systemd/system"

app = Flask(__name__)
app.config.update(
    SECRET_KEY=cfg["secret_key"],
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=not cfg.get("insecure_cookies", False),
    PERMANENT_SESSION_LIFETIME=2 * 60 * 60,  # idle timeout: the session cookie is refreshed on every request
    MAX_CONTENT_LENGTH=500 * 1024 * 1024,
)
sock = Sock(app)


@app.route("/static/vendor/<path:name>")
def vendor_file(name):
    """The downloaded front-end libraries (xterm.js, Monaco): kept with the admin's data, as a release never changes"""
    return send_from_directory(os.path.join(DATA, "static", "vendor"), name)

NAME_RE = re.compile(r"^[^\W_](?:(?:[^\W_]|-)*[^\W_])?(?:\.[^\W_](?:(?:[^\W_]|-)*[^\W_])?)*$")
BINDING_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$")
PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
FOLDER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.+-]*$")
PACKAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SCRIPT_RE = re.compile(r"^[\w.-]+\.sh\Z")


@app.route("/api/keep-alive", methods=["GET", "PUT"])
def api_keep_alive():
    try:
        settings = _keep_alive_module.load()
        if request.method == "PUT":
            require_admin()
            # What is sent changes what was there: the interval alone keeps the report, and the other way round
            changes = request.get_json(silent=True)
            if not isinstance(changes, dict):
                return error("Expected keep-alive settings")
            settings = _keep_alive_module.validate({**settings, **changes})
            _keep_alive_module.save(settings)
            if "report" in changes:
                audit("Changed the keep-alive report")
                pushed = pushed_notification("report")
        # When it last ran: cron starts it each minute, and it runs once the interval has gone since then
        try:
            last_run = int(float((_keep_alive_module.STATE / "last-run").read_text()))
        except (OSError, ValueError):
            last_run = None
        return jsonify(**settings, installed=os.path.isfile("/etc/cron.d/vns-keep-alive"), last_run=last_run,
                       mail=bool(_keep_alive_module.report.load_mail().get("host")) if is_admin() else None,
                       # Who the report goes to where it names no one: the mail server's default recipients
                       mail_to=_keep_alive_module.report.default_recipients() if is_admin() else None,
                       **(pushed if request.method == "PUT" and "report" in changes else {}))
    except FileNotFoundError:
        return error("Keep-alive is not installed. Run harbor server init on this server.", 503)
    except ValueError as exc:
        return error(str(exc), 400)
    except OSError:
        app.logger.exception("Could not read or save keep-alive settings")
        return error("Could not read or save keep-alive settings. Inspect the admin app log.", 500)


@app.route("/api/keep-alive/log")
def api_keep_alive_log():
    """What keep-alive finds wrong now, what started and ended lately (newest first), and the report's last mail error"""
    require_admin()
    site_report = _keep_alive_module.report
    state = _keep_alive_module.STATE
    saved = site_report.read_json(state / "report.json", {})
    opened = saved.get("open", {}) if isinstance(saved.get("open"), dict) else {}
    problems = [{"name": key.split("|", 1)[0], "check": key.split("|", 1)[1], **value} for key, value in sorted(opened.items())]
    return jsonify(problems=problems, events=list(reversed(site_report.events(state)[-200:])), checked=saved.get("checked"),
                   mail_error=mail_error_shown(saved.get("mail_error")), checks=site_report.CHECKS)


@app.route("/api/keep-alive/test", methods=["POST"])
def api_keep_alive_test():
    """A test run of keep-alive: every site checked now, and a test report mailed to the report's recipients and shown"""
    require_admin()
    try:
        # The report as typed (its recipients and checks), when the dialog sends it: else the one saved
        typed = (request.get_json(silent=True) or {}).get("report")
        result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "keep_alive.py"), "--test-report"], capture_output=True, text=True, timeout=110,
                                input=json.dumps(typed) if isinstance(typed, dict) else "")
        if result.returncode and "ValueError" not in result.stderr and not result.stdout.strip():
            return error((result.stderr.strip().splitlines() or ["The test run failed."])[-1])
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
        app.logger.error("keep-alive test report: %s", exc)
        return error("The test run could not be made.", 502)


@app.route("/api/usage", methods=["GET", "PUT"])
def api_usage():
    """The usage alerts: who is mailed when a user's site or database grows past its limit (lib/usage.py checks once
    an hour, by cron, when they are on), and what was over at the last check"""
    require_admin()
    settings = _usage.load_settings(DATA)
    if request.method == "PUT":
        try:
            settings = save_usage_alerts(request.get_json(silent=True))
        except ValueError as exc:
            return error(str(exc))
        except (OSError, subprocess.SubprocessError):
            app.logger.exception("Could not save the usage alerts")
            return error("The usage alerts could not be saved. Inspect the admin app log.", 500)
        audit("Changed the usage alerts")
    state = _keep_alive_module.report.read_json(Path(DATA) / "usage-state.json", {})
    opened = state.get("open") if isinstance(state.get("open"), dict) else {}
    return jsonify(**settings, installed=os.path.isfile(str(_usage.CRON)), checked=state.get("checked"), over=list(opened.values()),
                   mail_error=mail_error_shown(state.get("mail_error"), state.get("mail_error_at")), mail=bool(_keep_alive_module.report.load_mail().get("host")),
                   **(pushed_notification("usage") if request.method == "PUT" else {}))


def save_usage_alerts(data):
    """The usage alerts saved, the server's own limits kept as they are: what is saved now"""
    settings = _usage.validate_settings(data)
    # The server's own limits stay as they are, with where each came from
    saved = _usage.report.read_json(Path(DATA) / "usage.json", {})
    _usage.write_json(os.path.join(DATA, "usage.json"), {**settings, "limits": _usage.load_limits(DATA),
                                                         "limits_from": saved.get("limits_from") or {}})
    sync_usage_job()
    # The servers its environments run on are told whether it mails their limits now: they mail them when it does not
    resend_environment_limits()
    return settings


@app.route("/api/usage/limit", methods=["PUT"])
def api_usage_limit():
    """The server's own limit on a site or a database, whoever's it is: its size in MB, or none (limit_mb null). Past
    it, it shows in Usage and is mailed with the usage alerts. Checked at once."""
    require_admin()
    data = request.get_json(silent=True) or {}
    # A limit set from the server that has the site as an environment: changed there too (over SSH, when Harbor here
    # knows that server), so the two never tell different limits
    # Also one whose limit was taken away there, but which is known as an environment of a site there, where Harbor here
    # can reach that server: a limit set here is sent there, and so shared
    origin = None
    if data.get("kind") == "site":
        origin = _usage.load_limit_origins(DATA).get(f"site|{data.get('name')}")
        if not origin:
            known = _usage.load_environment_of(DATA).get(f"site|{data.get('name')}")
            try:
                from harbor.core.system import System
                from harbor.server.tools import origin_server
                if known and origin_server(System(), {"address": "", **known})[1]:
                    origin = known["host"]
            except (ImportError, OSError):
                pass
    if origin:
        limit = data.get("limit_mb")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 1 <= limit <= 10 ** 8):
            return error("The limit is a size in MB")
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "usage-limit-back", str(data.get("name")),
                                 "none" if limit is None else str(int(limit)), *(["--raise"] if data.get("raise") is True else [])],
                                capture_output=True, text=True, timeout=90)
        if result.returncode:
            return error(((result.stderr or result.stdout).strip().splitlines() or [f"{origin} did not take the limit."])[-1])
        sync_usage_job(check_now=True)
        audit(f"Set the limit of site {data.get('name')} here and on {origin}")
        return jsonify(limits=_usage.load_limits(DATA), remote={"sent": True, "error": "", "to": origin})
    # A part of the site's limit is never above it, nor the site's below one of its parts
    conflict = _usage.limit_conflict(DATA, data.get("kind"), data.get("name"), data.get("connection") or "", data.get("limit_mb")) \
        if isinstance(data.get("limit_mb"), (int, float)) and not isinstance(data.get("limit_mb"), bool) else ""
    if conflict:
        return error(conflict)
    try:
        _usage.set_limit(DATA, data.get("kind"), data.get("name"), data.get("connection") or "", data.get("limit_mb"))
        sync_usage_job(check_now=True)
        # An environment on another server: its limit sent there too, so that server's admin shows it (1.0.97)
        remote = push_environment_limit(data) if data.get("kind") == "environment" and data.get("connection") != "main" else None
    except ValueError as exc:
        return error(str(exc))
    except (OSError, subprocess.SubprocessError):
        app.logger.exception("Could not save the limit")
        return error("The limit could not be saved. Inspect the admin app log.", 500)
    audit(f"Set the limit of {data.get('kind')} {data.get('name')}")
    return jsonify(limits=_usage.load_limits(DATA), remote=remote)


def resend_environment_limits():
    """Every environment limit sent again to the server it runs on (behind the request: one SSH login each)"""
    limits = [key.split("|") for key in _usage.load_limits(DATA) if key.startswith("environment|")]
    if not limits:
        return
    def resend():
        for _, site, target in limits:
            push_environment_limit({"name": site, "connection": target, "limit_mb": _usage.load_limits(DATA).get(f"environment|{site}|{target}")})
    threading.Thread(target=resend, daemon=True).start()


def push_environment_limit(data):
    """harbor env push-limit: {sent, error}, or None for an environment here. The limit is kept here either way."""
    limit = data.get("limit_mb")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "env", "push-limit", str(data.get("name")), str(data.get("connection")),
                                 "none" if limit is None else str(int(limit))], capture_output=True, text=True, timeout=60)
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("Could not send the limit")
        return {"sent": False, "error": "It could not be sent to its server."}
    return found if found.get("sent") or found.get("error") else None


def sync_usage_job(check_now=False):
    """The hourly usage check, while the alerts are on or a user has a size limit (lib/usage.py --sync). check_now: a
    check at once as well, in the background, so a limit just changed shows (and is mailed) without waiting the hour"""
    script = os.path.join(LIB_DIR, "usage.py")
    subprocess.run(["/usr/bin/python3", script, "--sync", DATA], check=True, capture_output=True, text=True, timeout=30)
    if check_now and os.path.isfile(str(_usage.CRON)):
        subprocess.Popen(["/usr/bin/python3", script, "--data", DATA], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def usage_over(user):
    """What of the user's is over its limit at the last check: for the warning they are shown. An administrator is
    shown all of it (Needs attention on Web Server, the banner on the SQL page)"""
    state = _keep_alive_module.report.read_json(Path(DATA) / "usage-state.json", {})
    opened = state.get("open") if isinstance(state.get("open"), dict) else {}
    if access.is_admin(user):
        return [item for item in opened.values() if isinstance(item, dict)]
    def theirs(item):
        if item.get("user_id") == user.get("id"):
            return True
        # Past the server's own limit (an administrator's): told to each user who has the site or database too
        if str(item.get("key", "")).startswith("limit|"):
            if item.get("kind") == "site":
                return access.site_access(user, item.get("name")) is not None
            if item.get("kind") == "environment":
                return access.sees_env(user, item.get("site"), item.get("target"))
            return access.can_sql(user, item.get("connection"), item.get("name"), "view")
        return False
    return [item for item in opened.values() if isinstance(item, dict) and theirs(item)]


def user_usage(user):
    names = {item["id"]: item.get("name") for item in _sql_module.public_connections(SQL_CONNECTIONS)} if os.path.isfile(SQL_CONNECTIONS) else {}
    # A site's size is its solution: its folder and its environments elsewhere, as measured last for Usage
    kept = {}
    def measure_site(site):
        if "environments" not in kept:
            kept["environments"] = _usage.kept_environments(DATA)
            if kept["environments"] is None:
                kept["environments"] = _usage.all_environments_mb()
        return _usage.solution_mb(site, WEB_ROOT, kept["environments"])
    return _usage.of_user(DATA, user, names, measure_site=measure_site)


@app.route("/api/usage/all")
def api_usage_all():
    """Every site and database, how big each is, who made it and its limit: Usage under Settings. The sizes measured
    last come at once (measuring environments on other servers over SSH takes a while), with when and whether they are
    stale; ?fresh=1 measures now, and keeps it"""
    require_admin()
    connections = {item["id"]: item.get("name") or item["id"] for item in _sql_module.public_connections(SQL_CONNECTIONS)} if os.path.isfile(SQL_CONNECTIONS) else {}
    # The admin site is Harbor itself: never a site with a size to watch
    sites = [site for site in site_dirs() if site != ADMIN_SITE]
    result = _usage.kept_overview(DATA, sites, connections, fresh=request.args.get("fresh") == "1",
                                  measure_site=lambda site: _usage.site_mb(site, WEB_ROOT))
    # Measured now: what is over is checked at once too, so Needs attention and the mail follow what Usage shows
    if request.args.get("fresh") == "1":
        try:
            sync_usage_job(check_now=True)
        except (OSError, subprocess.SubprocessError):
            app.logger.exception("Could not start the usage check")
    # A limit from another server can be changed here when Harbor here knows that server (Settings, Servers)
    sources = _usage.load_limit_sources(DATA)
    # A site that is an environment of a site on another server, with no limit now: said so, as its limit is a share there
    known = _usage.load_environment_of(DATA)
    for item in result["sites"]:
        if not item.get("server_limit_from") and f"site|{item['name']}" in known:
            item["environment_of"] = known[f"site|{item['name']}"].get("host")
            sources.setdefault(f"site|{item['name']}", {"address": "", **known[f"site|{item['name']}"]})
    if any(item.get("server_limit_from") or item.get("environment_of") for item in result["sites"]):
        try:
            from harbor.core.system import System
            from harbor.server.tools import origin_server
            system = System()
            for item in result["sites"]:
                source = sources.get(f"site|{item['name']}")
                item["server_limit_back"] = bool(source and source.get("site") and origin_server(system, source)[1])
                item["server_limit_address"] = (source or {}).get("address", "")
                item["server_limit_port"] = (source or {}).get("port", 22)
        except (ImportError, OSError):
            pass
    return jsonify(result)


@app.route("/api/usage/room/<site>")
def api_usage_room(site):
    """The room for a site here that is an environment of a site on another server, asked there: its limit dialog
    knows the least and most it may be before it is typed"""
    require_admin()
    if site not in site_dirs():
        abort(404, "No such site.")
    # A part of a site here (?target=): its room from this server's own limits and sizes
    target = request.args.get("target", "")
    if target:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", target):
            abort(400, "Unknown environment")
        return jsonify(**_usage.limit_room(DATA, site, target), site=site, host="")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "usage-room", site], capture_output=True, text=True, timeout=60)
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("usage room")
        return jsonify(error="The room could not be asked for.")


@app.route("/api/usage/site/<site>")
def api_usage_site(site):
    """The limits a site is held to and its size now: Add environment tells whether a new environment counts in them"""
    require_admin()
    if site not in site_dirs():
        abort(404, "No such site.")
    environments = _usage.kept_environments(DATA)
    return jsonify(_usage.site_limits(DATA, site, measure_site=lambda name: _usage.solution_mb(
        name, WEB_ROOT, environments if environments is not None else _usage.all_environments_mb())))


# ---- DNS, from Cloudflare (phase 14, lib/cloudflare.py)

# ---- Mail (phase 15): the mailcow server, its domains, mailboxes and aliases, and each domain's DNS made in Cloudflare.
# An administrator keeps every domain; a user the domains given them, and as many mailboxes there as they may have
# The DNS records Harbor made for each mail domain, by their ids in Cloudflare: taken out with the domain
MAIL_DNS = os.path.join(DATA, "mail-dns.json")
MAIL_LOCK = threading.Lock()


def mail_domain_list():
    """The mailcow server's domains for the user dialog, [{domain, relay}]; None without a server (no Mail part)"""
    settings = _mailcow.load()
    if not settings:
        return None
    try:
        return [{"domain": item["domain"], "relay": item["relay"]} for item in _mailcow.domains(settings)]
    except _mailcow.MailcowError:
        app.logger.exception("Could not read the mailcow domains")
        return []


def mail_domains_for_users():
    """The user dialog's Mail part: the domains by name, and how each takes mail (a Relay All one has no mailboxes)"""
    found = mail_domain_list()
    if found is None:
        return {"mail_domains": None, "mail_relays": {}}
    return {"mail_domains": [item["domain"] for item in found], "mail_relays": {item["domain"]: item["relay"] for item in found if item["relay"]}}


def mail_domain_names():
    """The mailcow server's domains, by name; None without a server"""
    found = mail_domain_list()
    return None if found is None else [item["domain"] for item in found]


def mail_server():
    """The mailcow server, for one who has Mail"""
    settings = _mailcow.load()
    if not settings:
        abort(404, "No mailcow server is set up.")
    if not access.has_mail(me()):
        abort(403, "Mail is not yours.")
    return settings


def mail_domain_of(name):
    """A domain the user may keep, by its name"""
    try:
        name = _mailcow.domain_name(name)
    except ValueError:
        abort(404, "No such domain.")
    if not access.mail_domain(me(), name):
        abort(404, "No such domain.")
    return name


def mail_errors(work):
    """mailcow's and Cloudflare's refusals, and a value that is wrong, as the page shows them"""
    try:
        return work()
    except ValueError as exc:
        return error(str(exc))
    except _mailcow.MailcowError as exc:
        return error(str(exc), 502)
    except _cloudflare.CloudflareError as exc:
        return error(f"Cloudflare: {exc}", 502)


@app.route("/api/mail/settings", methods=["GET", "PUT", "DELETE"])
def api_mail_settings():
    """The mailcow server Mail uses: its host (never its key), tried before it is kept"""
    require_admin()
    current = _mailcow.load()
    if request.method == "DELETE":
        _mailcow.remove()
        # Nothing of the server left behind: the DNS Harbor made for its domains (the records stay where they are, in
        # Cloudflare or at Simply.com), the DKIM keys made ready, and its domains in users and whose they are
        forget_file(MAIL_DNS)
        shutil.rmtree(_mailcow.PENDING_DKIM, ignore_errors=True)
        gone = domains_forgotten()
        audit("Removed the mailcow server" + (f"; forgot {', '.join(gone)}" if gone else ""))
        return jsonify(_mailcow.shown({}))
    if request.method == "PUT":
        try:
            settings = _mailcow.validate(request.get_json(silent=True), current)
            if settings.get("spf"):
                _mailcow.check_spf_include(settings["spf"], settings["host"])
            version = _mailcow.verify(settings)
        except ValueError as exc:
            return error(str(exc))
        except _mailcow.MailcowError as exc:
            return error(f"mailcow did not take it: {exc}")
        _mailcow.save(settings)
        audit(f"Set the mailcow server {settings['host']}")
        return jsonify(**_mailcow.shown(settings), version=version)
    # The shared SPF record found by itself, for the settings to say what an empty field means
    return jsonify(**_mailcow.shown(current), **({"spf_found": _mailcow.spf_include(current["host"])} if current and not current.get("spf") else {}))


@app.route("/api/mail/status")
def api_mail_status():
    """The server's state: its version, containers and the mail storage's disk"""
    require_admin()
    settings = _mailcow.load()
    if not settings:
        return error("No mailcow server is set up.", 404)
    return mail_errors(lambda: jsonify(**_mailcow.status(settings), host=settings["host"]))


@app.route("/api/mail/rspamd")
def api_mail_rspamd():
    """Rspamd, the spam filter: its counts and the latest messages it scanned (an administrator's)"""
    require_admin()
    settings = _mailcow.load()
    if not settings:
        return error("No mailcow server is set up.", 404)
    # One action: every message it did so, of all Rspamd keeps (a filter of What it did)
    action = request.args.get("action") or None

    def answer():
        found = _mailcow.rspamd(settings, action=action)
        # Which of Harbor's servers sent each, by its address; one Servers does not have by its reverse DNS name
        names = {**cloudflare_names(), **sender_names()}
        # This server's own public address: another server said to have it too (one behind the same NAT) is not its
        # only one, so it names none of them
        me = socket.gethostname().split(".")[0]
        public = detected_public_address()
        if public and names.get(public) not in (None, "", me):
            names[public] = ""
        # An address none of that names (several servers go out through it, a NAT) by what Network says it is: written
        # there by a name, or forwarded to one server it knows
        for ip, name in network_names().items():
            if not names.get(ip):
                names[ip] = name
        others = reverse_names({item.get("ip") or "" for item in found["history"]} - set(names))
        systems = server_systems()
        known = harbor_senders(me)
        for item in found["history"]:
            ip = item.get("ip") or ""
            item["server"] = sender_by_subject(item, known) or names.get(ip, "")
            # One of Harbor's servers; else mailcow itself (SOGo's notices, from its own Docker network), or a server
            # elsewhere by its reverse DNS name (Google's mail-ed1-f69.google.com), shown as not Harbor's
            item["sender"] = "harbor" if item["server"] else "mailcow" if mailcow_inside(ip) else "dns" if others.get(ip) else ""
            item["server"] = item["server"] or others.get(ip, "")
            # Windows or Linux: a server in Servers by its kind, this one, else as its web server says
            item["os"] = systems.get(item["server"], "")
        told = systems_by_answer({item["ip"] for item in found["history"] if item.get("server") and not item["os"] and item.get("ip")})
        for item in found["history"]:
            item["os"] = item["os"] or told.get(item.get("ip") or "", "")
        return jsonify(**found, host=settings["host"], rspamd_password=bool(settings.get("rspamd_password")))
    return mail_errors(answer)


HARBOR_SERVERS = "/var/lib/harbor/servers.json"
SENDER_NAMES = {"until": 0, "names": {}}


def harbor_senders(me):
    """Harbor's servers by name (this one and those in Servers), and the address Harbor's own mail is sent from"""
    try:
        with open(HARBOR_SERVERS, encoding="utf-8") as stream:
            known = json.load(stream)
    except (OSError, ValueError):
        known = {}
    names = {name.casefold(): name for name in (known if isinstance(known, dict) else {})}
    names[me.casefold()] = me
    sender = str(_keep_alive_module.report.load_mail().get("sender") or "").casefold()
    return {"names": names, "sender": sender}


# mailcow's own Docker network (IPV4_NETWORK in mailcow.conf, 172.22.1 unless changed): SOGo, the watchdog
MAILCOW_NETWORK = ipaddress.ip_network("172.22.1.0/24")


def mailcow_inside(address):
    """Whether a message came from inside mailcow itself, its own containers"""
    try:
        return ipaddress.ip_address(address) in MAILCOW_NETWORK
    except ValueError:
        return False


def sender_by_subject(item, known):
    """Harbor's own mail names the server that sent it first in its subject ([sql-02] …): that server, where the mail is
    from Harbor's sender, also when its address is a NAT's that many go out through"""
    tag = re.match(r"\s*\[([A-Za-z0-9][A-Za-z0-9.-]{0,62})\]", item.get("subject") or "")
    sender = (item.get("from") or "").casefold()
    if not tag or not known.get("sender") or known["sender"] not in sender:
        return ""
    return known["names"].get(tag[1].split(".")[0].casefold(), "")


def server_systems():
    """{server name: "windows" or "linux"}: each in Servers by its kind, and this one (Linux, as Harbor runs on it)"""
    try:
        with open(HARBOR_SERVERS, encoding="utf-8") as stream:
            known = json.load(stream)
    except (OSError, ValueError):
        known = {}
    systems = {name: "windows" if entry.get("kind") == "windows" else "linux"
               for name, entry in (known.items() if isinstance(known, dict) else []) if isinstance(entry, dict)}
    systems[socket.gethostname().split(".")[0]] = "linux"
    return systems
CLOUDFLARE_NAMES = {"until": 0, "names": {}}


def cloudflare_names():
    """{address: server name} by the admin's own domain in Cloudflare: an address with one A record of one name right
    under the domain (prod-01.example.com) is that server. Sites point to their server by CNAME and are not taken; an
    address several such names point to is not guessed. Kept ten minutes; {} without Cloudflare or the domain there"""
    if CLOUDFLARE_NAMES["until"] > time.time():
        return CLOUDFLARE_NAMES["names"]
    names = {}
    settings = _cloudflare.load()
    domain = ".".join(ADMIN_SITE.split(".")[-2:]) if ADMIN_SITE.count(".") >= 1 else ""
    if settings and domain:
        try:
            zone = next((item for item in cloudflare_zones(settings) if item["name"] == domain), None)
            found = {}
            for record in _cloudflare.records(settings, zone["id"]) if zone else []:
                name = str(record.get("name") or "")
                label = name[:-len(domain) - 1] if name.endswith("." + domain) else ""
                if record.get("type") == "A" and label and "." not in label:
                    found.setdefault(str(record.get("content") or ""), set()).add(label)
            names = {address: next(iter(labels)) for address, labels in found.items() if len(labels) == 1}
        except (_cloudflare.CloudflareError, KeyError, TypeError):
            app.logger.exception("Could not read the servers' names from Cloudflare")
    CLOUDFLARE_NAMES.update(until=time.time() + 600, names=names)
    return names


def system_by_web_server(address, ask=None):
    """Windows or Linux as the web server at the address says in its Server header (IIS and Windows' HTTP.sys:
    Windows; Apache, nginx and the like: Linux); "" when it says neither, or does not answer"""
    def head(host):
        import http.client
        connection = http.client.HTTPConnection(host, 80, timeout=2)
        connection.request("HEAD", "/", headers={"User-Agent": "Harbor"})
        return connection.getresponse()
    try:
        server = (ask or head)(address).getheader("Server", "") or ""
    except OSError:
        return ""
    if re.search(r"Microsoft-(IIS|HTTPAPI)", server, re.I):
        return "windows"
    if re.search(r"\b(Apache|nginx|openresty|LiteSpeed|Caddy|Ubuntu|Debian)\b", server, re.I):
        return "linux"
    return ""


# What the web server at an address said of its system, as found: {address: (until, "windows" | "linux" | "")}
WEB_SYSTEMS = {}


def systems_by_answer(addresses):
    """{address: "windows" or "linux"} by their web servers, for senders Servers does not have: at most a second for
    them all, each kept an hour"""
    from concurrent.futures import ThreadPoolExecutor, wait
    now = time.time()
    wanted = [address for address in addresses if address and not (WEB_SYSTEMS.get(address, (0, ""))[0] > now)][:20]
    if wanted:
        pool = ThreadPoolExecutor(max_workers=min(10, len(wanted)))
        futures = {pool.submit(system_by_web_server, address): address for address in wanted}
        done, _ = wait(futures, timeout=1)
        for future in done:
            WEB_SYSTEMS[futures[future]] = (now + 3600, future.result())
        pool.shutdown(wait=False)
    return {address: WEB_SYSTEMS[address][1] for address in addresses if WEB_SYSTEMS.get(address, (0, ""))[1]}


# Addresses by their reverse DNS (PTR) name, as found: {address: (until, name)}
REVERSE_NAMES = {}


def reverse_names(addresses):
    """{address: name} by reverse DNS, for addresses Servers does not have: at most a second for them all, each kept an
    hour, found or not (most have no PTR)"""
    from concurrent.futures import ThreadPoolExecutor, wait
    now = time.time()
    wanted = [address for address in addresses if address and not (REVERSE_NAMES.get(address, (0, ""))[0] > now)][:50]

    def look(address):
        try:
            return socket.gethostbyaddr(address)[0].rstrip(".")
        except OSError:
            return ""
    if wanted:
        pool = ThreadPoolExecutor(max_workers=min(10, len(wanted)))
        futures = {pool.submit(look, address): address for address in wanted}
        done, _ = wait(futures, timeout=1)
        for future in done:
            REVERSE_NAMES[futures[future]] = (now + 3600, future.result())
        pool.shutdown(wait=False)
    return {address: REVERSE_NAMES[address][1] for address in addresses if REVERSE_NAMES.get(address, (0, ""))[1]}


def sender_names():
    """{address: server name}: Harbor's servers by their addresses, for the mail they send (Rspamd's latest messages).
    Each by the host and public address Servers has, a Windows server by its share, and any by what <its name>.<the
    admin's domain> points to (old-prod-01.example.com); this server by its own. An address several of them have (a NAT
    many go out through) names none of them ("": the address is shown, not a guess), unless one is the mail server: what
    comes from its own address is its. Kept ten minutes"""
    if SENDER_NAMES["until"] > time.time():
        return SENDER_NAMES["names"]
    try:
        with open(HARBOR_SERVERS, encoding="utf-8") as stream:
            known = json.load(stream)
    except (OSError, ValueError):
        known = {}
    domain = ".".join(ADMIN_SITE.split(".")[-2:]) if ADMIN_SITE.count(".") >= 1 else ""
    found = {}

    def add(address, name):
        if address and re.fullmatch(r"[0-9.]+|[0-9a-fA-F]*:[0-9a-fA-F:]*", address):
            found.setdefault(address, set()).add(name)

    def resolve(host):
        try:
            return socket.gethostbyname(host) if host else ""
        except OSError:
            return ""
    # What every name under the domain gets (a wildcard, *.example.com): such an answer is no server's own
    wildcard = resolve(f"harbor-no-such-name-{secrets.token_hex(4)}.{domain}") if domain else ""

    def own(host):
        address = resolve(host)
        return "" if address and address == wildcard else address
    for name, entry in (known.items() if isinstance(known, dict) else []):
        if not isinstance(entry, dict):
            continue
        for address in (entry.get("host"), entry.get("public")):
            add(address or "", name)
            add(resolve(address or ""), name)
        share = re.match(r"//([^/]+)/", entry.get("share") or "")
        if share:
            add(share[1], name)
            add(resolve(share[1]), name)
        if domain:
            add(own(f"{name}.{domain}"), name)
    # This server: by its admin's address and its own name
    me = socket.gethostname().split(".")[0]
    add(own(ADMIN_SITE), me)
    add(resolve(me), me)
    if domain:
        add(own(f"{me}.{domain}"), me)
    mail = {name for name, entry in (known.items() if isinstance(known, dict) else [])
            if isinstance(entry, dict) and (entry.get("mailcow") or entry.get("mail"))}
    names = {}
    for address, servers in found.items():
        servers = (servers & mail) or servers
        names[address] = next(iter(servers)) if len(servers) == 1 else ""
    SENDER_NAMES.update(until=time.time() + 600, names=names)
    return names


# ---- the mail server's day to day (Mail, Mail server's tabs): mailcow's API, an administrator's

def mail_server_name(settings):
    """The server in Servers Mail's mailcow runs on, while it is still there ("" when none, or it was removed)"""
    name = (settings or {}).get("server") or ""
    try:
        with open(HARBOR_SERVERS, encoding="utf-8") as stream:
            known = json.load(stream)
    except (OSError, ValueError):
        known = {}
    return name if isinstance(known, dict) and name in known else ""


def mail_settings_or_404():
    settings = _mailcow.load()
    if not settings:
        abort(404, "No mailcow server is set up.")
    return settings


@app.route("/api/mail/queue", methods=["GET", "POST"])
def api_mail_queue():
    """Postfix's queue, and a message in it sent now, held, let go or deleted (or the whole queue sent now)"""
    require_admin()
    settings = mail_settings_or_404()
    if request.method == "GET":
        return mail_errors(lambda: jsonify(items=_mailcow.queue(settings)))
    data = request.get_json(silent=True) or {}
    action, ids = str(data.get("action") or ""), data.get("ids") or []

    def done():
        _mailcow.queue_action(settings, action, ids)
        audit(f"Mail queue: {action}" + (f" {len(ids)} message{'' if len(ids) == 1 else 's'}" if action != "flush" else ""))
        return jsonify(items=_mailcow.queue(settings))
    return mail_errors(done)


@app.route("/api/mail/quarantine", methods=["GET", "POST"])
def api_mail_quarantine():
    """What Rspamd held back, and a held message released, taught or deleted"""
    require_admin()
    settings = mail_settings_or_404()
    if request.method == "GET":
        return mail_errors(lambda: jsonify(items=_mailcow.quarantine(settings)))
    data = request.get_json(silent=True) or {}
    action, ids = str(data.get("action") or ""), data.get("ids") or []

    def done():
        _mailcow.quarantine_action(settings, action, ids)
        audit(f"Mail quarantine: {action} {len(ids)} message{'' if len(ids) == 1 else 's'}")
        return jsonify(items=_mailcow.quarantine(settings))
    return mail_errors(done)


@app.route("/api/mail/logs")
def api_mail_logs():
    """One of mailcow's logs, newest first"""
    require_admin()
    settings = mail_settings_or_404()
    kind = request.args.get("kind") or "postfix"
    count = request.args.get("count", "300")
    return mail_errors(lambda: jsonify(kind=kind, items=_mailcow.logs(settings, kind, int(count) if count.isdigit() else 300)))


@app.route("/api/mail/bans", methods=["GET", "POST"])
def api_mail_bans():
    """Fail2ban: who is banned, the networks never and always banned, and its settings"""
    require_admin()
    settings = mail_settings_or_404()
    if request.method == "GET":
        return mail_errors(lambda: jsonify(_mailcow.bans(settings)))
    data = request.get_json(silent=True) or {}

    def done():
        _mailcow.ban_action(settings, str(data.get("action") or ""), str(data.get("network") or ""), data.get("values") if isinstance(data.get("values"), dict) else None)
        audit(f"Mail bans: {data.get('action')}" + (f" {data.get('network')}" if data.get("network") else ""))
        return jsonify(_mailcow.bans(settings))
    return mail_errors(done)


@app.route("/api/mail/rate-limits", methods=["GET", "POST"])
def api_mail_rate_limits():
    """How many mails each domain and mailbox may send, and one set (0: no limit)"""
    require_admin()
    settings = mail_settings_or_404()
    if request.method == "GET":
        return mail_errors(lambda: jsonify(**_mailcow.rate_limits(settings), domains_known=sorted(item["domain"] for item in _mailcow.domains(settings))))
    data = request.get_json(silent=True) or {}

    def done():
        _mailcow.set_rate_limit(settings, data.get("kind"), data.get("name"), data.get("value"), data.get("frame"))
        audit(f"Mail rate limit of {data.get('name')}: " + (f"{data.get('value')} a {dict(s='second', m='minute', h='hour', d='day').get(data.get('frame'), '?')}" if data.get("value") else "none"))
        return jsonify(**_mailcow.rate_limits(settings))
    return mail_errors(done)


@app.route("/api/mail/spam", methods=["GET", "POST"])
def api_mail_spam():
    """The spam filter: the scores for all, and a domain's own allow and deny lists, one added or taken away"""
    require_admin()
    settings = mail_settings_or_404()
    domain = request.args.get("domain") or (request.get_json(silent=True) or {}).get("domain") or ""
    if request.method == "GET":
        return mail_errors(lambda: jsonify(score=_mailcow.spam_score(settings), domains=sorted(item["domain"] for item in _mailcow.domains(settings)),
                                           **(_mailcow.spam_filter(settings, domain) if domain else {})))
    data = request.get_json(silent=True) or {}

    def done():
        if data.get("action") == "add":
            _mailcow.add_spam_rule(settings, domain, data.get("kind"), data.get("sender"))
            audit(f"Mail spam filter of {domain}: {data.get('kind')} {data.get('sender')}")
        elif data.get("action") == "delete":
            _mailcow.delete_spam_rule(settings, data.get("ids"))
            audit(f"Mail spam filter of {domain}: took away {len(data.get('ids') or [])}")
        else:
            raise ValueError("Add or delete.")
        return jsonify(score=_mailcow.spam_score(settings), **_mailcow.spam_filter(settings, domain))
    return mail_errors(done)


@app.route("/api/mail/update")
def api_mail_update():
    """Whether mailcow has an update (update.sh --check on its server in Servers)"""
    require_admin()
    settings = mail_settings_or_404()
    if not mail_server_name(settings):
        return jsonify(server="", available=None)
    said = ""
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "mail-update", settings["server"], "--check"], capture_output=True, text=True, timeout=120)
        said = result.stdout + result.stderr
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        lines = [line for line in said.splitlines() if line.strip()]
        return error(lines[-1] if lines else "mailcow could not be asked for an update.", 502)
    return jsonify(server=settings["server"], **found)


@app.route("/api/mail/health")
def api_mail_health():
    """How the server mailcow runs on is now (harbor servers mail-health), with this Harbor's health limits"""
    require_admin()
    settings = mail_settings_or_404()
    if not mail_server_name(settings):
        return jsonify(server="")
    said = ""
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "mail-health", settings["server"]], capture_output=True, text=True, timeout=180)
        said = result.stdout + result.stderr
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        lines = [line for line in said.splitlines() if line.strip()]
        return error(lines[-1] if lines else f"{settings['server']} could not be measured.", 502)
    return jsonify(server=settings["server"], limits=_health.load_settings(), **found)


@app.route("/api/mail/relay")
def api_mail_relay():
    """Who may send through Mail's mailcow without a login, read on its server in Servers (harbor servers mail-relay):
    mailcow's own networks, the others with their names, whether the two files differ, and the files themselves"""
    require_admin()
    settings = _mailcow.load()
    if not settings or not mail_server_name(settings):
        return jsonify(server="", host=(settings or {}).get("host", ""))
    said = ""
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "mail-relay", settings["server"]], capture_output=True, text=True, timeout=60)
        said = result.stdout + result.stderr
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        # Why not, as the command said it (its server does not answer, or has no mailcow)
        lines = [line for line in said.splitlines() if line.strip()]
        return error(lines[-1] if lines else f"{settings['server']} could not be read.", 502)
    labels = settings.get("labels") or {}
    # Split delivery as the server says it (its mark in extra.cf), kept here too: a Harbor that added the server again,
    # or that is not the one that turned it on, has it as it is there
    split = bool(found.get("split", settings.get("split_delivery")))
    if split != bool(settings.get("split_delivery")):
        if split:
            settings["split_delivery"] = True
        else:
            settings.pop("split_delivery", None)
        _mailcow.save(settings)
    return jsonify(server=settings["server"], host=settings["host"], split=split, base=found["base"], differ=found["differ"], extra=found["extra"],
                   options=found["options"], networks=[{"network": item, "label": labels.get(item, "")} for item in found["networks"]])


@app.route("/api/mail/domains/<name>/loop")
def api_mail_loop(name):
    """A relay domain's loop rule as it is on Mail's mailcow server (harbor servers mail-loop), read back: the domain's
    relay from mailcow's API, whether extra.cf and Postfix use custom_loop.pcre, its lines, and Harbor's last change"""
    require_admin()
    mailcow = mail_server()
    name = mail_domain_of(name)
    settings = _mailcow.load()
    try:
        relay = _mailcow.domain(mailcow, name)["relay"]
    except (_mailcow.MailcowError, ValueError) as exc:
        return error(str(exc), 502)
    if not settings.get("split_delivery"):
        return error("Split delivery is off: turn it on under Mail server, Relay.", 409)
    if not mail_server_name(settings):
        return jsonify(server="", host=mailcow["host"], domain=name, relay=relay)
    said = ""
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "mail-loop", settings["server"]], capture_output=True, text=True, timeout=90)
        said = result.stdout + result.stderr
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        lines = [line for line in said.splitlines() if line.strip()]
        return error(lines[-1] if lines else f"{settings['server']} could not be read.", 502)
    return jsonify(**found, host=mailcow["host"], domain=name, relay=relay, change=found["changes"].get(name))


@app.route("/api/mail/rspamd/clear", methods=["POST"])
def api_mail_rspamd_clear():
    """Rspamd's latest messages emptied and its counts set to nought, with the password of its own UI: the one given, kept for the next time, or
    the one kept. A kept one Rspamd no longer takes is forgotten, so it is asked for again"""
    require_admin()
    settings = _mailcow.load()
    if not settings:
        return error("No mailcow server is set up.", 404)
    given = str((request.get_json(silent=True) or {}).get("password") or "")
    password = given or settings.get("rspamd_password", "")
    if not password:
        return error("Type the password of Rspamd's own UI.")
    try:
        _mailcow.rspamd_clear(settings, password)
    except _mailcow.RspamdPasswordError as exc:
        if not given and settings.pop("rspamd_password", None):
            _mailcow.save(settings)
        return error(str(exc), 403)
    except _mailcow.MailcowError as exc:
        return error(str(exc), 502)
    if given and given != settings.get("rspamd_password"):
        settings["rspamd_password"] = given
        _mailcow.save(settings)
    audit("Cleared Rspamd's latest messages and counts")
    return jsonify(ok=True)


def mail_zone(name):
    """Where a mail domain's records go: (settings, zone {id, name}) of its Cloudflare zone, or of its domain at Simply.com
    when its DNS is kept there (the zone marked simply, the settings Simply.com's with the domain's name: dns_keeper
    writes them as Cloudflare's are written), or (settings, None): no account, or not in one. Where Simply.com keeps its
    DNS (its name servers Simply.com's at the registry) the records go there, also when a zone of it is left active in
    Cloudflare (moved back, Cloudflare not noticing yet): written there they would make no difference"""
    settings = _cloudflare.load()
    # Cloudflare names a zone with æ, ø and å as they read, mailcow in punycode: compared as DNS does
    name = _mailcow.ascii_host(name)
    zone = None
    if settings:
        try:
            zones = cloudflare_zones(settings)
            found = [item for item in zones if name == _mailcow.ascii_host(item["name"]) or name.endswith("." + _mailcow.ascii_host(item["name"]))]
            zone = max(found, key=lambda item: len(item["name"])) if found else None
        except _cloudflare.CloudflareError:
            zone = None
    simply = _simply.load()
    if simply:
        try:
            products = simply_products(simply)
        except _simply.SimplyError:
            products = []
        found = [item for item in products if name == item["name"] or name.endswith("." + item["name"])]
        product = max(found, key=lambda item: len(item["name"])) if found else None
        # Simply.com's list can be behind the registry (schlager.dk said Simply.com's while the registry had Cloudflare's,
        # and its mail DNS was said missing in the empty zone there): with a zone in Cloudflare too, the registry decides
        if product and _simply.keeps_dns(product["name_servers"]) and not (zone and _cloudflare.serves(zone, _cloudflare.delegation(product["name"]))):
            return {**simply, "zone": product["name"]}, {"id": product["object"], "name": product["name"], "simply": True}
    return settings, zone


# The Simply.com account's domains, kept a minute: every mail domain's DNS asks where it is kept
SIMPLY_PRODUCTS = {"until": 0, "key": None, "products": []}


def simply_products(simply):
    if SIMPLY_PRODUCTS["until"] < time.time() or SIMPLY_PRODUCTS["key"] != simply.get("key"):
        SIMPLY_PRODUCTS.update(products=_simply.products(simply), until=time.time() + 60, key=simply.get("key"))
    return SIMPLY_PRODUCTS["products"]


class SimplyKeeper:
    """A domain's records at Simply.com read and written as lib/cloudflare.py's are (records, create, update, delete,
    with Cloudflare's bodies), so Mail makes its DNS wherever the domain's DNS is kept. settings carries the domain's
    name (mail_zone); Simply.com's errors are said as Cloudflare's, which the callers catch"""
    CloudflareError = _cloudflare.CloudflareError

    @staticmethod
    def _do(work):
        try:
            return work()
        except _simply.SimplyError as exc:
            raise _cloudflare.CloudflareError(str(exc)) from None

    @staticmethod
    def records(settings, zone):
        SimplyKeeper.domains[zone] = settings["zone"]
        return SimplyKeeper._do(lambda: [_simply.shown_record(item, settings["zone"]) for item in _simply.records(settings, zone)])

    @staticmethod
    def _body(settings, zone, body):
        there = _simply.records(settings, zone)
        made = _simply.simply_body(body, settings["zone"], _simply.writes_full_names(there, settings["zone"]))
        if made is None:
            raise ValueError("Simply.com keeps the domain's own name servers itself.")
        return made

    @staticmethod
    def create(settings, zone, body):
        def work():
            answer = _simply.create_record(settings, zone, SimplyKeeper._body(settings, zone, body)) or {}
            return {"id": str((answer.get("record") or {}).get("id", ""))}
        return SimplyKeeper._do(work)

    @staticmethod
    def update(settings, zone, record, body):
        return SimplyKeeper._do(lambda: (_simply.update_record(settings, zone, record, SimplyKeeper._body(settings, zone, body)), {"id": str(record)})[1])

    @staticmethod
    def delete(settings, zone, record):
        SimplyKeeper._do(lambda: _simply.delete_record(settings, zone, record))

    @staticmethod
    def is_locked(_locks, zone, record):
        # Simply.com's own locks, not the Cloudflare ones the caller read
        return _simply.is_locked(_simply.load_locks(SIMPLY_LOCKS), SimplyKeeper.domains.get(zone, ""), record.get("id"))

    # The domain of a product, as records() was asked for it (a product is named by its object)
    domains = {}

    @staticmethod
    def keep_open(*_args):
        pass


def dns_keeper(zone):
    """Who keeps a zone's records, as mail_zone found it: lib/cloudflare.py, or Simply.com through SimplyKeeper"""
    return SimplyKeeper if zone and zone.get("simply") else _cloudflare


def mail_dns(mailcow, name, relay=None):
    """A domain's DNS as mailcow wants it, checked against its zone: {zone, relay, records: [{..., state}]}. A relay
    domain's MX stays with its own mail server. An alias domain is given its relay ("": its mail comes here)"""
    key = _mailcow.dkim(mailcow, name)
    relay = _mailcow.domain(mailcow, name)["relay"] if relay is None else relay
    pending = _mailcow.pending_dkim(name)
    wanted = _mailcow.wanted_records(mailcow["host"], name, key, relay, pending, _mailcow.spf_include(mailcow["host"], chosen=mailcow.get("spf", "")))
    selector = key["selector"] if key else None
    cloudflare, zone = mail_zone(name)
    if not zone:
        # Kept elsewhere: checked in public DNS as it answers now (fixed there, not here)
        public = _mailcow.public_records(wanted)
        if public is None:
            return {"zone": None, "relay": relay, "public": False, "records": [{**item, "state": "unknown", "current": []} for item in wanted],
                    "selector": selector, "pending": bool(pending)}
        return {"zone": None, "relay": relay, "public": True, "records": _mailcow.check_records(wanted, public, _mailcow.Resolver()),
                "selector": selector, "pending": bool(pending)}
    return {"zone": zone, "relay": relay, "records": _mailcow.check_records(wanted, dns_keeper(zone).records(cloudflare, zone["id"]), _mailcow.Resolver()),
            "settings": cloudflare, "selector": selector, "pending": bool(pending)}


def mail_dkim_convert(mailcow, name):
    """The domain's DKIM key made anew with Harbor's selector (vns): the new key's record made in Cloudflare first, then
    the key put in the place of the old one in mailcow (it signs with it at once), then the old key's record taken out
    (one Harbor changed put back as it was). [what was done]"""
    selector = _mailcow.DKIM_SELECTOR
    old = _mailcow.dkim(mailcow, name)
    if old and old["selector"] == selector:
        raise ValueError(f"{name}'s DKIM key has the selector {selector} already.")
    cloudflare, zone = mail_zone(name)
    if not zone:
        raise ValueError(f"{name} is neither in Cloudflare nor kept at Simply.com: its DKIM key is changed where Harbor keeps its DNS.")
    keeper = dns_keeper(zone)
    private, public = _mailcow.new_dkim_key()
    item = {"kind": "dkim", "type": "TXT", "name": f"{selector}._domainkey.{name}", "content": _mailcow.dkim_txt(public)}
    records = keeper.records(cloudflare, zone["id"])
    # One by that name already (made by hand): changed to the new key, and what it was kept
    there = next((record for record in records if _mailcow.ascii_host(record["name"]) == _mailcow.ascii_host(item["name"]) and record["type"] == "TXT"), None)
    if there:
        made = keeper.update(cloudflare, zone["id"], there["id"], _mailcow.record_body(item))
        entry = {"id": made["id"], "kind": "dkim", "before": mail_record_body(there)}
    else:
        made = keeper.create(cloudflare, zone["id"], _mailcow.record_body(item))
        entry = {"id": made["id"], "kind": "dkim", "before": None}
    try:
        _mailcow.import_dkim(mailcow, name, private)
    except _mailcow.MailcowError:
        # mailcow kept its old key: the new record goes again
        mail_dns_undo(cloudflare, zone, [entry])
        raise
    mail_dns_made(name, [entry])
    _mailcow.drop_pending_dkim(name)
    steps = [f"Made TXT {item['name']} with a new key", f"mailcow signs {name}'s mail with it"]
    if old:
        old_name = _mailcow.ascii_host(f"{old['selector']}._domainkey.{name}")
        kept = {saved["id"]: saved for saved in mail_dns_made(name)}
        for record in records:
            # Only the record of the old key itself: another server's key by the same name is left
            if _mailcow.ascii_host(record["name"]) != old_name or record["type"] != "TXT" or _mailcow.dkim_key(record["content"]) != _mailcow.dkim_key(old["txt"]):
                continue
            saved = kept.get(record["id"])
            try:
                if saved and saved.get("before") is not None:
                    mail_dns_undo(cloudflare, zone, [saved])
                    steps.append(f"Put TXT {record['name']} back as it was")
                else:
                    keeper.delete(cloudflare, zone["id"], record["id"])
                    steps.append(f"Took out TXT {record['name']} with the old key")
                mail_dns_made(name, drop=[record["id"]])
            except (_cloudflare.CloudflareError, ValueError) as exc:
                steps.append(f"Left TXT {record['name']} with the old key: {exc}")
    audit(f"Mail: DKIM of {name} made anew with the selector {selector}: " + "; ".join(steps))
    return steps


def mail_dns_made(name, entries=None, forget=False, drop=()):
    """The records Harbor made or changed for a domain, kept as it does so: [{id, before, replaced}]. before is what a
    record it changed was (None: one it made), so deleting the domain puts it back; replaced: it took the place of one
    of another type (an address where the CNAME goes), which is made again. Read (and forgotten) as the domain goes"""
    with MAIL_LOCK:
        try:
            with open(MAIL_DNS, encoding="utf-8") as stream:
                kept = json.load(stream)
        except (OSError, ValueError):
            kept = {}
        # Kept before as ids alone: records it made
        found = [entry if isinstance(entry, dict) else {"id": entry, "before": None} for entry in kept.get(name, [])]
        if entries:
            for entry in entries:
                # Changed twice: what it was the first time is what it goes back to
                if not any(old["id"] == entry["id"] for old in found):
                    found.append(entry)
            kept[name] = found
        if drop:
            found = [entry for entry in found if entry["id"] not in drop]
            kept[name] = found
        if forget:
            kept.pop(name, None)
        if entries or forget or drop:
            temporary = MAIL_DNS + ".tmp"
            with open(temporary, "w", encoding="utf-8") as stream:
                json.dump(kept, stream)
            os.replace(temporary, MAIL_DNS)
        return found


def mail_record_body(record):
    """A record as Cloudflare has it, as it is sent to make it again or put it back"""
    body = {"type": record["type"], "name": record["name"], "ttl": record.get("ttl") or 1}
    if record.get("data") and record["type"] in ("SRV", "CAA"):
        body["data"] = record["data"]
    else:
        body["content"] = record["content"]
    if record["type"] == "MX" and record.get("priority") is not None:
        body["priority"] = record["priority"]
    if record["type"] in ("A", "AAAA", "CNAME"):
        body["proxied"] = bool(record.get("proxied"))
    return body


# What stays when a domain goes: its SPF (a site may still send its mail through the server)
MAIL_DNS_KEPT = ("spf",)
# What a relay domain does not need: its mail goes to its own server, which its MX and autodiscover are of
MAIL_DNS_MAILBOXES_ONLY = ("mx", "autodiscover", "autoconfig", "srv")


def mail_dns_kind(entry):
    """What a kept record is for: kept with it since 1.0.113; before that told by what it was (an SPF record)"""
    if entry.get("kind"):
        return entry["kind"]
    before = (entry.get("before") or {}).get("content", "")
    return "spf" if str(before).strip('"').lower().startswith("v=spf1") else ""


def mail_dns_undo(cloudflare, zone, entries):
    """What Harbor did to a domain's DNS undone: what it made taken out, what it changed put back: (out, back, ids)"""
    keeper = dns_keeper(zone)
    out = back = 0
    undone = []
    for entry in entries:
        try:
            if entry.get("before") is None:
                keeper.delete(cloudflare, zone["id"], entry["id"])
                out += 1
            elif entry.get("replaced"):
                keeper.delete(cloudflare, zone["id"], entry["id"])
                keeper.create(cloudflare, zone["id"], entry["before"])
                back += 1
            else:
                keeper.update(cloudflare, zone["id"], entry["id"], entry["before"])
                back += 1
            undone.append(entry["id"])
        except (_cloudflare.CloudflareError, ValueError):
            pass
    return out, back, undone


# How many mailboxes a user given a domain may have, unless chosen: as the user window starts them
MAIL_USER_DEFAULT = 5


def dns_domains_known():
    """The domains DNS still has, by punycode: the Cloudflare account's and Simply.com's (an empty set with neither), or
    None when one that is set up cannot be read (then nothing is forgotten by them)"""
    known = set()
    try:
        settings = _cloudflare.load()
        if settings:
            known.update(domain_key(item["name"]) for item in cloudflare_zones(settings))
        simply = _simply.load()
        if simply:
            known.update(domain_key(item["name"]) for item in _simply.products(simply))
    except (_cloudflare.CloudflareError, _simply.SimplyError, OSError, ValueError):
        app.logger.exception("The DNS domains could not be read to forget the ones gone")
        return None
    return known


def mail_domains_known():
    """The domains on the mailcow server, by punycode (an empty set without one), or None when it cannot be read"""
    settings = _mailcow.load()
    if not settings:
        return set()
    try:
        return {domain_key(item["domain"]) for item in _mailcow.domains(settings)}
    except Exception:  # noqa: BLE001  (mailcow's own errors, and the network's)
        app.logger.exception("The mail domains could not be read to forget the ones gone")
        return None


def domains_forgotten():
    """A DNS or mail connection removed (Cloudflare, Simply.com or mailcow): what Harbor kept of the domains no
    connection has any more forgotten, so nothing of them is left behind: each user's and template's DNS and mail
    domains (a part left with none turned off), and whose a domain is (Own, a customer) where neither DNS nor Mail has
    it. A connection that cannot be read keeps what is of its domains. What was forgotten, for the audit"""
    dns, mail = dns_domains_known(), mail_domains_known()
    forgotten = []
    for key, known in (("dns_domains", dns), ("mail_domains", mail)):
        if known is None:
            continue
        with CONFIG_LOCK:
            names = {domain_key(domain) for item in [*cfg.get("users", []), *[template.get("access") or {} for template in cfg.get("user_templates", [])]]
                     for domain in (item.get(key) or [])}
        for name in sorted(names - known):
            grants_forgotten(key, name)
            forgotten.append(name)
    if dns is not None and mail is not None:
        with CONFIG_LOCK:
            owners = cfg.get("domain_owners") or {}
            gone = [name for name in owners if domain_key(name) not in dns | mail]
            for name in gone:
                owners.pop(name, None)
            if gone:
                save_config()
        forgotten += gone
    return sorted(set(forgotten))


def grants_forgotten(key, name):
    """A domain gone (deleted in mailcow: mail_domains; taken out of the Cloudflare account: dns_domains): taken out of
    every user's and template's grants, so no card, menu or filter shows it any more; a part left with none is turned
    off, as saving the user would. On a master the users go to its members again, behind the page. [whose]"""
    name = _mailcow.ascii_host(name)
    changed = []
    with CONFIG_LOCK:
        for item in [*cfg.get("users", []), *[template.get("access") or {} for template in cfg.get("user_templates", [])]]:
            given = item.get(key)
            gone = [domain for domain in (given or []) if _mailcow.ascii_host(domain) == name] if isinstance(given, (dict, list)) else []
            if not gone:
                continue
            if isinstance(given, dict):
                for domain in gone:
                    given.pop(domain, None)
            else:
                item[key] = [domain for domain in given if domain not in gone]
            if not item.get(key):
                item[key.split("_")[0]] = False
            changed.append(item.get("name") or item.get("id") or "a template")
        if changed:
            save_config()
    if changed:
        audit(f"{name} is gone: taken out of what {', '.join(changed)} may keep")
        if has_members():
            threading.Thread(target=push_master_users, daemon=True).start()
    return changed


def mail_grants_reopened(name):
    """A domain that relayed all its mail takes mailboxes again: each user given it with none (as a Relay All domain is
    given) may have the usual number. How many were changed"""
    changed = 0
    with CONFIG_LOCK:
        for user in cfg.get("users", []):
            grant = (user.get("mail_domains") or {}).get(name)
            if isinstance(grant, dict) and grant.get("mailboxes") == 0:
                grant["mailboxes"] = MAIL_USER_DEFAULT
                changed += 1
        if changed:
            save_config()
    if changed:
        audit(f"Mail: {name} takes mailboxes again: {changed} user(s) given it may have {MAIL_USER_DEFAULT}")
    return changed


def mail_dns_access(name):
    """Whether the user sees and keeps a mail domain's DNS: an administrator, or a user with Cloudflare's DNS part and the
    domain's zone given them (as on Cloudflare's page)"""
    user = me()
    if access.is_admin(user):
        return True
    _settings, zone = mail_zone(name)
    if not zone or not access.dns_zone(user, zone["name"]):
        return False
    return access.simply_part(user, "records") if zone.get("simply") else access.cloudflare_part(user, "dns")


def mail_fix(mailcow, name, kinds=None, replace=False, relay=None):
    """The domain's records made in Cloudflare: the missing ones (those of kinds, or all), and with replace the ones
    that differ, changed to what mailcow wants (an SPF record keeps its other senders): [what was done]. What each
    changed one was is kept, to be put back when the domain is deleted"""
    checked = mail_dns(mailcow, name, relay)
    if not checked["zone"]:
        raise ValueError(f"{name} is neither in Cloudflare nor kept at Simply.com: make its records where its DNS is kept.")
    settings, zone_id = checked["settings"], checked["zone"]["id"]
    keeper = dns_keeper(checked["zone"])
    done, kept = [], []
    full = None
    admin = is_admin()
    locks = _cloudflare.load_locks(CLOUDFLARE_LOCKS)
    for item in checked["records"]:
        if item["state"] == "ok" or (kinds and item["kind"] not in kinds) or (item["state"] == "differs" and not replace):
            continue
        current = item["current"][0] if item["current"] else None
        if item["state"] == "differs" and current:
            # What it is now, whole, to put it back later
            if full is None:
                full = {record["id"]: record for record in keeper.records(settings, zone_id)}
            # One an administrator locked is theirs to change, as on Cloudflare's page
            if not admin and current["id"] in full and keeper.is_locked(locks, zone_id, full[current["id"]]):
                done.append(f"Left {item['type']} {item['name']}: it is locked, an administrator changes it")
                continue
            before = mail_record_body(full[current["id"]]) if current["id"] in full else None
            # A CNAME takes the name alone: an address record there (A or AAAA) is changed into it, never put beside it
            if current["type"] != item["type"]:
                keeper.delete(settings, zone_id, current["id"])
                result = keeper.create(settings, zone_id, _mailcow.record_body(item))
                entry = {"kind": item["kind"], "before": before, "replaced": True}
            else:
                result = keeper.update(settings, zone_id, current["id"], _mailcow.record_body(item, current))
                entry = {"kind": item["kind"], "before": before}
            done.append(f"Changed {item['type']} {item['name']}")
        else:
            result = keeper.create(settings, zone_id, _mailcow.record_body(item))
            entry = {"kind": item["kind"], "before": None}
            done.append(f"Made {item['type']} {item['name']}")
        # Kept: one it made (taken out with the domain), and one it changed whose old form was read (put back); one it
        # changed but could not read is left as it is then
        made_new = item["state"] == "missing" or not current
        if isinstance(result, dict) and result.get("id") and (made_new or entry["before"] is not None):
            kept.append({"id": result["id"], **entry})
        # Made or changed by a user: open to them, as their own records on Cloudflare's page
        if isinstance(result, dict) and result.get("id"):
            keeper.keep_open(CLOUDFLARE_LOCKS, zone_id, result["id"], admin)
    if kept:
        mail_dns_made(name, kept)
    if done:
        audit(f"Mail: DNS of {name}: " + "; ".join(done))
    return done


def mail_spf_name(mailcow, name, relay=None):
    """The domain's SPF, right by the server's address (ip4:185.150.199.46), put by its name instead: the address taken
    out and what Harbor writes (a:mailserver.example.com, or mx) put after v=spf1, every other sender kept. What it was is
    kept with the domain's DNS. [what was done]"""
    checked = mail_dns(mailcow, name, relay)
    if not checked["zone"]:
        raise ValueError(f"{name} is neither in Cloudflare nor kept at Simply.com: its SPF is changed where its DNS is kept.")
    item = next((item for item in checked["records"] if item["kind"] == "spf" and item.get("by_address")), None)
    if not item:
        return [f"The SPF of {name} names no address of the server: nothing to change"]
    settings, zone_id = checked["settings"], checked["zone"]["id"]
    keeper = dns_keeper(checked["zone"])
    record = next((record for record in keeper.records(settings, zone_id) if record["id"] == item["by_address_id"]), None)
    if not record:
        raise ValueError("Its SPF record was not found: check its DNS again.")
    before = mail_record_body(record)
    content = _mailcow.spf_named(record["content"], item["by_address"], item["allow"])
    result = keeper.update(settings, zone_id, record["id"], {**before, "content": f'"{content}"'})
    if isinstance(result, dict) and result.get("id"):
        mail_dns_made(name, [{"id": result["id"], "kind": "spf", "before": before}])
    done = f"Changed TXT {item['name']}: {', '.join(item['by_address'])} is {item['allow']} now"
    audit(f"Mail: DNS of {name}: {done}")
    return [done]


@app.route("/api/mail/domains", methods=["GET", "POST"])
def api_mail_domains():
    """The domains the user keeps; POST (an administrator): a new domain with its DKIM key, and its DNS made in
    Cloudflare where it is in the account"""
    mailcow = mail_server()
    if request.method == "GET":
        user = me()
        def listing():
            found = [item for item in _mailcow.domains(mailcow) if access.mail_domain(user, item["domain"])]
            for item in found:
                item["limit"] = access.mail_limit(user, item["domain"])
                # Whose it is, for an administrator: the same register as Cloudflare's
                if access.is_admin(user):
                    item.update(domain_owner(item["domain"]))
            # The alias domains, for an administrator: a Cloudflare domain that is one is in mailcow already
            aliases = [item["domain"] for item in _mailcow.alias_domains(mailcow)] if is_admin() else []
            # The server in Servers it runs on: its Relay (and update) shown only then
            return jsonify(domains=found, alias_domains=aliases, admin=is_admin(), host=mailcow["host"], server=mail_server_name(mailcow) if is_admin() else "")
        return mail_errors(listing)
    require_admin()
    data = request.get_json(silent=True) or {}

    def make():
        name = _mailcow.add_domain(mailcow, data)
        audit(f"Mail: made the domain {name}")
        steps = [f"Made {name} in mailcow, with its DKIM key"]
        try:
            if data.get("dns", True) is not False:
                steps += mail_fix(mailcow, name)
        except ValueError as exc:
            steps.append(str(exc))
        except _cloudflare.CloudflareError as exc:
            steps.append(f"Its DNS was not made: Cloudflare said {exc}")
        return jsonify(domain=name, steps=steps)
    return mail_errors(make)


@app.route("/api/mail/domains/<name>", methods=["GET", "PUT", "DELETE"])
def api_mail_domain(name):
    """A domain with its mailboxes and aliases (and, for an administrator, its DNS checked); PUT its limits; DELETE it
    with its mailboxes, its DKIM key and the records Harbor made for it"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    if request.method == "GET":
        def read():
            found = {"domain": _mailcow.domain(mailcow, name), "mailboxes": _mailcow.mailboxes(mailcow, name), "aliases": _mailcow.aliases(mailcow, name),
                     "alias_domains": [{**item, "dns": mail_dns_access(item["domain"])} for item in _mailcow.alias_domains(mailcow, name)],
                     "limit": access.mail_limit(me(), name), "admin": is_admin(), "host": mailcow["host"], "dns": mail_dns_access(name),
                     "split": bool(mailcow.get("split_delivery")) and is_admin(),
                     "settings": access.mail_settings(me(), name)}
            return jsonify(found)
        return mail_errors(read)
    # Its settings: an administrator's, and a user's given them with the domain; deleting it is an administrator's alone
    if request.method == "PUT":
        if not access.mail_settings(me(), name):
            abort(403, "Its settings are not yours to change.")

        def change():
            data = request.get_json(silent=True) or {}
            was = _mailcow.domain(mailcow, name)["relay"]
            _mailcow.edit_domain(mailcow, name, data)
            audit(f"Mail: changed the settings of {name}")
            steps = []
            # No longer relaying all its mail: the users given it with no mailbox (as a Relay All domain is given) get the
            # usual number, so the mailboxes it may have now can be made
            if was == "all" and "relay" in data and data.get("relay") != "all":
                given = mail_grants_reopened(name)
                if given:
                    steps.append(f"{given} user{'s' if given != 1 else ''} given it may have {MAIL_USER_DEFAULT} mailboxes")
            # Now a relay domain: what only mailboxes here need goes from its DNS (made: out; changed: back as it was,
            # so its MX is its own mail server's again); its DNS only by one who keeps it, else left for an administrator
            if not was and data.get("relay") and mail_dns_access(name):
                made = mail_dns_made(name)
                cloudflare, zone = mail_zone(name)
                mine = [entry for entry in made if mail_dns_kind(entry) in MAIL_DNS_MAILBOXES_ONLY]
                if mine and zone:
                    out, back, undone = mail_dns_undo(cloudflare, zone, mine)
                    mail_dns_made(name, drop=undone)
                    if out:
                        steps.append(f"Took out {out} DNS record{'s' if out != 1 else ''} it no longer needs")
                    if back:
                        steps.append(f"Put {back} DNS record{'s' if back != 1 else ''} back as {'they' if back != 1 else 'it'} were")
                    audit(f"Mail: {name} is a relay domain: {out} DNS records taken out, {back} put back")
            return jsonify(domain=_mailcow.domain(mailcow, name), steps=steps)
        return mail_errors(change)
    require_admin()
    if (request.get_json(silent=True) or {}).get("confirmation") != name:
        return error("Type the domain's name to delete it.")

    def remove():
        count = _mailcow.delete_domain(mailcow, name)
        steps = [f"Deleted {name} in mailcow, with {count} mailbox{'es' if count != 1 else ''} and its mail"]
        made = mail_dns_made(name)
        cloudflare, zone = mail_zone(name)
        if made and zone:
            out, back, _undone = mail_dns_undo(cloudflare, zone, [entry for entry in made if mail_dns_kind(entry) not in MAIL_DNS_KEPT])
            if out:
                steps.append(f"Took out {out} DNS record{'s' if out != 1 else ''} Harbor made for it")
            if back:
                steps.append(f"Put {back} DNS record{'s' if back != 1 else ''} Harbor changed back as {'they' if back != 1 else 'it'} were")
        mail_dns_made(name, forget=True)
        _mailcow.drop_pending_dkim(name)
        # No user keeps it any more: their cards and menus no longer show it
        given = grants_forgotten("mail_domains", name)
        if given:
            steps.append(f"Taken out of what {len(given)} user{'s' if len(given) != 1 else ''} may keep")
        audit(f"Mail: deleted the domain {name} ({count} mailboxes)")
        return jsonify(steps=steps)
    return mail_errors(remove)


@app.route("/api/mail/domains/<name>/dns", methods=["GET", "POST"])
def api_mail_domain_dns(name):
    """A domain's DNS against what mailcow wants; POST: the records made (kinds, or every missing one), and with replace
    those that differ changed. An administrator's, and a user's who keeps the domain's zone in Cloudflare"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    if not mail_dns_access(name):
        abort(403, "Its DNS is not yours.")
    if request.method == "GET":
        def check():
            found = mail_dns(mailcow, name)
            found.pop("settings", None)
            # A key with mailcow's old selector: where Harbor keeps the DNS, an administrator may make it anew as vns at
            # once; where it is kept elsewhere, a new key is made ready beside the old (prepare), and switched to once its
            # record is seen in public DNS
            # An SPF right by the server's address, where Harbor keeps the DNS: an administrator may put it by its name
            found["spf_name"] = bool(is_admin() and found["zone"] and any(item["kind"] == "spf" and item.get("by_address") for item in found["records"]))
            old = bool(is_admin() and found.get("selector") and found["selector"] != _mailcow.DKIM_SELECTOR)
            found["convert"] = old and bool(found["zone"])
            found["prepare"] = old and not found["zone"] and not found["pending"]
            found["switch"] = bool(is_admin() and found["pending"] and any(item["kind"] == "dkim_new" and item["state"] == "ok" for item in found["records"]))
            return jsonify(found)
        return mail_errors(check)
    data = request.get_json(silent=True) or {}
    if data.get("spf_name") is True:
        require_admin()
        return mail_errors(lambda: jsonify(steps=mail_spf_name(mailcow, name)))
    kinds = data.get("kinds") if isinstance(data.get("kinds"), list) else None
    return mail_errors(lambda: jsonify(steps=mail_fix(mailcow, name, kinds, replace=data.get("replace") is True)))


def mail_alias_domain_of(mailcow, name, alias):
    """An alias domain of the domain, by its name"""
    try:
        alias = _mailcow.domain_name(alias)
    except ValueError:
        abort(404, "No such alias domain.")
    if not any(item["domain"] == alias for item in _mailcow.alias_domains(mailcow, name)):
        abort(404, "No such alias domain.")
    return alias


@app.route("/api/mail/domains/<name>/alias-domains", methods=["POST"])
@app.route("/api/mail/domains/<name>/alias-domains/<alias>", methods=["DELETE"])
def api_mail_alias_domains(name, alias=None):
    """POST: another name of the domain (an alias domain) made in mailcow with its DKIM key, and its DNS made in
    Cloudflare where it is in the account; DELETE: it goes, with its key and the records Harbor made for it. An
    administrator's"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    require_admin()
    data = request.get_json(silent=True) or {}
    if request.method == "POST":
        def make():
            made = _mailcow.add_alias_domain(mailcow, data.get("alias"), name)
            audit(f"Mail: made {made} an alias domain of {name}")
            steps = [f"Made {made} an alias domain of {name}, with its DKIM key"]
            if data.get("dns", True) is not False:
                try:
                    steps += mail_fix(mailcow, made, relay="")
                except ValueError as exc:
                    steps.append(str(exc))
                except _cloudflare.CloudflareError as exc:
                    steps.append(f"Its DNS was not made: Cloudflare said {exc}")
            return jsonify(alias=made, steps=steps)
        return mail_errors(make)

    def remove():
        gone = mail_alias_domain_of(mailcow, name, alias)
        if data.get("confirmation") != gone:
            raise ValueError("Type the alias domain's name to delete it.")
        _mailcow.delete_alias_domain(mailcow, gone)
        steps = [f"Deleted the alias domain {gone} and its DKIM key"]
        made = mail_dns_made(gone)
        cloudflare, zone = mail_zone(gone)
        if made and zone:
            out, back, _undone = mail_dns_undo(cloudflare, zone, [entry for entry in made if mail_dns_kind(entry) not in MAIL_DNS_KEPT])
            if out:
                steps.append(f"Took out {out} DNS record{'s' if out != 1 else ''} Harbor made for it")
            if back:
                steps.append(f"Put {back} DNS record{'s' if back != 1 else ''} Harbor changed back as {'they' if back != 1 else 'it'} were")
        mail_dns_made(gone, forget=True)
        audit(f"Mail: deleted the alias domain {gone} of {name}")
        return jsonify(steps=steps)
    return mail_errors(remove)


@app.route("/api/mail/domains/<name>/alias-domains/<alias>/dns", methods=["GET", "POST"])
def api_mail_alias_domain_dns(name, alias):
    """An alias domain's DNS against what mailcow wants (its mail comes here, as the domain's); POST: its records made,
    as the domain's are. One who keeps the domain and the alias domain's zone"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    alias = mail_alias_domain_of(mailcow, name, alias)
    if not mail_dns_access(alias):
        abort(403, "Its DNS is not yours.")
    if request.method == "GET":
        def check():
            found = mail_dns(mailcow, alias, "")
            found.pop("settings", None)
            found["convert"] = found["prepare"] = found["switch"] = False
            found["spf_name"] = bool(is_admin() and found["zone"] and any(item["kind"] == "spf" and item.get("by_address") for item in found["records"]))
            return jsonify(found)
        return mail_errors(check)
    data = request.get_json(silent=True) or {}
    if data.get("spf_name") is True:
        require_admin()
        return mail_errors(lambda: jsonify(steps=mail_spf_name(mailcow, alias, "")))
    kinds = data.get("kinds") if isinstance(data.get("kinds"), list) else None
    return mail_errors(lambda: jsonify(steps=mail_fix(mailcow, alias, kinds, replace=data.get("replace") is True, relay="")))


@app.route("/api/mail/domains/<name>/dkim", methods=["POST"])
def api_mail_domain_dkim(name):
    """The domain's DKIM key made anew with Harbor's selector: an administrator's. Where its DNS is in Cloudflare, at once
    (convert); where it is kept elsewhere, a new key made ready beside the old one (prepare), switched to in mailcow once
    its record is seen in public DNS (switch), or forgotten (discard)"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    require_admin()
    mode = (request.get_json(silent=True) or {}).get("mode") or "convert"
    if mode == "prepare":
        return mail_errors(lambda: jsonify(steps=mail_dkim_prepare(mailcow, name)))
    if mode == "switch":
        return mail_errors(lambda: jsonify(steps=mail_dkim_switch(mailcow, name)))
    if mode == "discard":
        _mailcow.drop_pending_dkim(name)
        audit(f"Mail: the new DKIM key made ready for {name} is discarded")
        return jsonify(steps=["The new key is discarded: mailcow goes on signing with the old one"])
    return mail_errors(lambda: jsonify(steps=mail_dkim_convert(mailcow, name)))


def mail_dkim_prepare(mailcow, name):
    """A new key with Harbor's selector made ready for a domain whose DNS is kept elsewhere: mailcow goes on signing with
    the old key until its record is there"""
    old = _mailcow.dkim(mailcow, name)
    if old and old["selector"] == _mailcow.DKIM_SELECTOR:
        raise ValueError(f"{name}'s DKIM key has the selector {_mailcow.DKIM_SELECTOR} already.")
    private, public = _mailcow.new_dkim_key()
    _mailcow.save_pending_dkim(name, private, public)
    audit(f"Mail: a new DKIM key made ready for {name} ({_mailcow.DKIM_SELECTOR})")
    return [f"A new key is made ready: send {_mailcow.DKIM_SELECTOR}._domainkey.{name} to whoever keeps its DNS. mailcow signs with the old key until it is switched to"]


def mail_dkim_switch(mailcow, name):
    """The key made ready put in mailcow's place of the old one, once its record is seen in public DNS"""
    pending = _mailcow.pending_dkim(name)
    if not pending:
        raise ValueError(f"No new DKIM key is made ready for {name}.")
    checked = mail_dns(mailcow, name)
    if not any(item["kind"] == "dkim_new" and item["state"] == "ok" for item in checked["records"]):
        raise ValueError(f"{pending['selector']}._domainkey.{name} is not seen in its DNS yet: it is switched to once it is there.")
    old = _mailcow.dkim(mailcow, name)
    _mailcow.import_dkim(mailcow, name, pending["private"], pending["selector"])
    _mailcow.drop_pending_dkim(name)
    steps = [f"mailcow signs {name}'s mail with {pending['selector']}._domainkey now"]
    if old and old["selector"] != pending["selector"]:
        steps.append(f"{old['selector']}._domainkey.{name} is no longer used: it can be taken out of its DNS")
    audit(f"Mail: DKIM of {name} switched to the selector {pending['selector']}")
    return steps


def mail_mailbox_of(address):
    """A mailbox the user may keep (its domain is theirs), by its address"""
    try:
        address = _mailcow.address(address)
    except ValueError:
        abort(404, "No such mailbox.")
    mail_domain_of(address.rpartition("@")[2])
    return address


@app.route("/api/mail/domains/<name>/mailboxes", methods=["POST"])
def api_mail_mailboxes(name):
    """A new mailbox: as many as the user may have in the domain (mailcow keeps the domain's own limit too)"""
    mailcow = mail_server()
    name = mail_domain_of(name)

    def make():
        # A Relay All domain passes every address on to its own mail server: no mailbox here
        if _mailcow.domain(mailcow, name)["relay"] == "all":
            return error(f"{name} relays all its mail to its own mail server: it has no mailboxes here.", 400)
        limit = access.mail_limit(me(), name)
        if limit is not None and len(_mailcow.mailboxes(mailcow, name)) >= limit:
            return error(f"You have as many mailboxes in {name} as you may ({limit}).", 403)
        made = _mailcow.add_mailbox(mailcow, name, request.get_json(silent=True) or {})
        audit(f"Mail: made the mailbox {made}")
        return jsonify(address=made)
    return mail_errors(make)


@app.route("/api/mail/mailboxes/<address>", methods=["PUT", "DELETE"])
def api_mail_mailbox(address):
    """A mailbox changed (name, quota, password, on or off), or deleted with its mail"""
    mailcow = mail_server()
    address = mail_mailbox_of(address)
    if request.method == "DELETE":
        if (request.get_json(silent=True) or {}).get("confirmation") != address:
            return error("Type the address to delete the mailbox.")

        def remove():
            _mailcow.delete_mailbox(mailcow, address)
            audit(f"Mail: deleted the mailbox {address}")
            return jsonify(ok=True)
        return mail_errors(remove)

    def change():
        _mailcow.edit_mailbox(mailcow, address, request.get_json(silent=True) or {})
        audit(f"Mail: changed the mailbox {address}")
        return jsonify(ok=True)
    return mail_errors(change)


# What lets a mail program find the server by the address alone: Outlook's autodiscover (with its service record) and
# Thunderbird's autoconfig
MAIL_AUTOMATIC = ("autodiscover", "autoconfig", "srv")


def mail_automatic(mailcow, name):
    """Whether a domain's mailboxes are set up by their address alone: its autodiscover and autoconfig records point
    to the server (in Cloudflare, or in public DNS where it is kept elsewhere). {ready, missing: [kinds]}"""
    try:
        records = mail_dns(mailcow, name)["records"]
    except (_mailcow.MailcowError, _cloudflare.CloudflareError, ValueError):
        return {"ready": False, "missing": list(MAIL_AUTOMATIC), "unknown": True}
    wanted = [item for item in records if item["kind"] in MAIL_AUTOMATIC]
    missing = [item["kind"] for item in wanted if item["state"] != "ok"]
    return {"ready": bool(wanted) and not missing, "missing": missing}


@app.route("/api/mail/domains/<name>/automatic")
def api_mail_automatic(name):
    """Whether its mailboxes are set up by their address alone (for the setup shown to whoever keeps them)"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    return jsonify(mail_automatic(mailcow, name))


@app.route("/api/mail/mailboxes/<address>/setup", methods=["POST"])
def api_mail_mailbox_setup(address):
    """A mailbox's setup mailed to another address of its user (the new one is not set up yet), through Harbor's mail
    server; its password in it only when given here, and never in the audit log"""
    mailcow = mail_server()
    address = mail_mailbox_of(address)
    data = request.get_json(silent=True) or {}
    to = str(data.get("to") or "").strip()
    if not re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+", to) or len(to) > 254:
        return error("Give the address to send it to.")
    if to.lower() == address.lower():
        return error("Send it to another address of theirs: this one is not set up yet.")
    secret = str(data.get("password") or "")
    if len(secret) > 256 or any(char in secret for char in "\0\r\n"):
        return error("That password cannot be sent.")
    report = _keep_alive_module.report
    settings = report.load_mail()
    if not settings.get("host"):
        return error("Harbor has no mail server to send it with (Settings, Notifications).", 400)
    host = socket.getfqdn()
    try:
        # The automatic setup only where the domain's DNS lets a program find the server
        automatic = mail_automatic(mailcow, address.rpartition("@")[2])["ready"]
        report.send(settings, [to], f"Your mailbox {address}", report.mailbox_setup_text(address, mailcow["host"], secret, automatic),
                    html=report.mailbox_setup_html(host, address, mailcow["host"], secret, automatic=automatic))
    except Exception as exc:  # noqa: BLE001 - the mail server's own refusal, said as it is
        return error(f"It was not sent: {exc}", 502)
    audit(f"Mail: sent the setup of {address} to {to}" + (" with its password" if secret else ""))
    return jsonify(sent=to)


@app.route("/api/mail/domains/<name>/sync")
def api_mail_sync(name):
    """A domain's sync jobs (mail fetched from another IMAP server into a mailbox), and the servers they may fetch from"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    def read():
        jobs = _mailcow.sync_jobs(mailcow, name)
        # A running one's progress, about: its mailbox now against what its last log (the dry run's) found to copy
        running = [job for job in jobs if job["running"]]
        if running:
            boxes = {item["address"]: item for item in _mailcow.mailboxes(mailcow, name)}
            for job in running:
                try:
                    log = _mailcow.sync_job(mailcow, job["mailbox"], job["id"]).get("log", "")
                except (ValueError, _mailcow.MailcowError):
                    log = ""
                job["progress"] = _mailcow.sync_progress(_mailcow.sync_totals(log), boxes.get(job["mailbox"], {}))
        return jsonify(jobs=jobs, sources=_mailcow.sync_sources(mailcow))
    return mail_errors(read)


@app.route("/api/mail/mailboxes/<address>/sync", methods=["POST"])
@app.route("/api/mail/mailboxes/<address>/sync/<int:job>", methods=["GET", "PUT", "DELETE"])
def api_mail_sync_job(address, job=None):
    """A sync job of a mailbox: made (a dry run to start with), read with its last run's log, changed (on or off, the
    dry run or the real one, run now, its login) or deleted. Its password is sent on to mailcow, never kept here"""
    mailcow = mail_server()
    address = mail_mailbox_of(address)

    def work():
        if job is None:
            data = request.get_json(silent=True) or {}
            if _mailcow.domain(mailcow, address.rpartition("@")[2])["relay"] == "all":
                return error("A Relay All domain keeps no mail here to fetch into.", 400)
            # A server not in mailcow's list yet: made as a source for every mailbox, or the one there for it taken
            source = data.get("source") if isinstance(data.get("source"), dict) else None
            source_id = _mailcow.add_sync_source(mailcow, source) if source else int(data.get("source_id") or 0)
            made = _mailcow.add_sync_job(mailcow, address, {**data, "source_id": source_id})
            audit(f"Mail: made a dry run sync job for {address}")
            return jsonify(id=made)
        found = _mailcow.sync_job(mailcow, address, job)
        if request.method == "GET":
            return jsonify(found)
        if request.method == "DELETE":
            _mailcow.delete_sync_job(mailcow, job)
            audit(f"Mail: deleted the sync job of {address} from {found['user1']}")
            return jsonify(ok=True)
        data = request.get_json(silent=True) or {}
        _mailcow.edit_sync_job(mailcow, job, data)
        what = "started the sync" if data.get("dry") is False else "ran" if data.get("run") else "changed"
        audit(f"Mail: {what} the sync job of {address} from {found['user1']}")
        return jsonify(ok=True)
    return mail_errors(work)


@app.route("/api/mail/domains/<name>/aliases", methods=["POST"])
@app.route("/api/mail/domains/<name>/aliases/<int:alias>", methods=["PUT", "DELETE"])
def api_mail_aliases(name, alias=None):
    """A new alias (or forward) in the domain, one changed (its address, where it goes), or one deleted"""
    mailcow = mail_server()
    name = mail_domain_of(name)
    if request.method in ("PUT", "DELETE"):
        def change():
            # Only an alias of this domain
            found = next((item for item in _mailcow.aliases(mailcow, name) if str(item["id"]) == str(alias)), None)
            if not found:
                return error("No such alias.", 404)
            if request.method == "PUT":
                changed = _mailcow.edit_alias(mailcow, name, alias, request.get_json(silent=True) or {})
                audit(f"Mail: changed the alias {found['address']}" + (f" to {changed}" if changed != found["address"] else ""))
                return jsonify(address=changed)
            _mailcow.delete_alias(mailcow, alias)
            audit(f"Mail: deleted the alias {found['address']}")
            return jsonify(ok=True)
        return mail_errors(change)

    def make():
        made = _mailcow.add_alias(mailcow, name, request.get_json(silent=True) or {})
        audit(f"Mail: made the alias {made}")
        return jsonify(address=made)
    return mail_errors(make)


def forget_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


@app.route("/api/dns/settings", methods=["GET", "PUT", "DELETE"])
def api_dns_settings():
    """The Cloudflare account DNS uses: its kind and email (never its key or token), tried before it is kept"""
    require_admin()
    current = _cloudflare.load()
    if request.method == "DELETE":
        _cloudflare.remove()
        # Nothing of the account left behind: its domains, the records' locks and the accounts new domains may go in,
        # so an account set up again starts as a new one
        _cloudflare.forget_zones(CLOUDFLARE_ZONES)
        _cloudflare.forget_locks(CLOUDFLARE_LOCKS)
        forget_file(CLOUDFLARE_ACCOUNTS)
        CLOUDFLARE_NAMES.update(until=0, names={})
        gone = domains_forgotten()
        audit("Removed the Cloudflare account" + (f"; forgot {', '.join(gone)}" if gone else ""))
        return jsonify(_cloudflare.shown({}))
    if request.method == "PUT":
        try:
            settings = _cloudflare.validate(request.get_json(silent=True), current)
            count = _cloudflare.verify(settings)
        except ValueError as exc:
            return error(str(exc))
        except _cloudflare.CloudflareError as exc:
            return error(f"Cloudflare did not take it: {exc}")
        _cloudflare.save(settings)
        # The domains read again for the account now set
        try:
            _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)
        except _cloudflare.CloudflareError:
            pass
        audit("Set the Cloudflare account")
        return jsonify(**_cloudflare.shown(settings), zones=count)
    # With how many domains are kept and when they were read, for Refresh domains
    shown = _cloudflare.shown(current)
    if current:
        try:
            kept = json.loads(open(CLOUDFLARE_ZONES, encoding="utf-8").read())
            shown.update(zones=len(kept.get("zones") or []), zones_read=kept.get("read"))
        except (OSError, ValueError):
            pass
    return jsonify(shown)


CLOUDFLARE_LOCKS = os.path.join(DATA, "cloudflare-locks.json")
# Records at Simply.com locked for users, by domain and record id
SIMPLY_LOCKS = os.path.join(DATA, "simply-locks.json")
# The account's domains, kept until refreshed under Settings, DNS: every call needs them, and they seldom change
CLOUDFLARE_ZONES = os.path.join(DATA, "cloudflare-zones.json")


def cloudflare_zones(settings, fresh=False):
    return _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=fresh)["zones"]


def dns_zone_names():
    """The domains of the Cloudflare account, by name, for the user dialog; None without an account (no DNS part)"""
    settings = _cloudflare.load()
    if not settings:
        return None
    try:
        return [item["name"] for item in cloudflare_zones(settings)]
    except _cloudflare.CloudflareError:
        app.logger.exception("Could not read the Cloudflare zones")
        return []


def simply_zone_names():
    """The domains at Simply.com, by name (punycode), for the user dialog; None without an account"""
    simply = _simply.load()
    if not simply:
        return None
    try:
        return [item["name"] for item in _simply.products(simply)]
    except _simply.SimplyError:
        app.logger.exception("Could not read the Simply.com domains")
        return []


def dns_account():
    settings = _cloudflare.load()
    if not settings:
        abort(404, "No Cloudflare account is set up.")
    if not access.has_dns(me()):
        abort(403, "DNS is not yours.")
    return settings


def dns_zone_of(settings, zone):
    """The zone, by its id, where the user may keep it: {id, name}"""
    found = next((item for item in cloudflare_zones(settings) if item["id"] == zone), None)
    # One added in Cloudflare since they were read: read again once
    if not found and _cloudflare.ZONE_ID.fullmatch(zone or ""):
        found = next((item for item in cloudflare_zones(settings, fresh=True) if item["id"] == zone), None)
    if not found or not access.dns_zone(me(), found["name"]):
        abort(404, "No such domain.")
    return found


@app.route("/api/dns/zones")
def api_dns_zones():
    """The domains of the account the user may keep: every one for an administrator"""
    settings = dns_account()
    try:
        found = cloudflare_zones(settings)
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    user = me()
    # None of Cloudflare's parts given: none of its domains either
    if not any(access.cloudflare_part(user, part) for part in access.CLOUDFLARE_PARTS):
        return jsonify(zones=[])
    zones = [item for item in found if access.dns_zone(user, item["name"])]
    # An administrator sees whose each is: the users it is given to, else what was noted (our own, or a customer's)
    if access.is_admin(user):
        zones = [{**item, **domain_owner(item["name"])} for item in zones]
    return jsonify(zones=zones)


# Whose a domain is, one register for Cloudflare and Mail alike (noted once, shown in both): the users it is given to
# (its DNS or its mail), else what an administrator noted, our own or a customer's by name. By the domain's name as DNS
# has it (punycode), so tømrerentreprisen.dk in Cloudflare and xn--… in mailcow are the same
def domain_key(name):
    try:
        return str(name or "").strip().rstrip(".").lower().encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return str(name or "").strip().lower()


def domain_owners():
    """The register, {key: {kind, customer}}: what Cloudflare noted on its own before (1.0.164, dns_owners) moved in"""
    with CONFIG_LOCK:
        if "dns_owners" in cfg:
            owners = cfg.setdefault("domain_owners", {})
            for name, item in (cfg.pop("dns_owners") or {}).items():
                owners.setdefault(domain_key(name), item)
            save_config()
        return cfg.get("domain_owners") or {}


def domain_given_to(name):
    """The users a domain is given to, by its DNS or its mail"""
    key = domain_key(name)
    mine = lambda names: any(domain_key(item) == key for item in names)  # noqa: E731
    return given_to(lambda person: (access.has_dns(person) and mine(person.get("dns_domains") or []))
                    or (access.has_mail(person) and mine(person.get("mail_domains") or {})))


def domain_owner(name):
    """{given_to, owner} of a domain, for an administrator's list"""
    return {"given_to": domain_given_to(name), "owner": domain_owners().get(domain_key(name))}


@app.route("/api/domains/owners")
def api_domain_owners():
    """Whose each domain is that something is known of (an administrator's): {domain: {given_to, owner}}, by its
    punycode. A site whose binding is in one of them shows it (app.js siteDomainOwner)"""
    require_admin()
    names = set(domain_owners())
    for person in cfg.get("users", []):
        if isinstance(person, dict):
            names.update(domain_key(name) for name in [*(person.get("dns_domains") or []), *(person.get("mail_domains") or {})])
    found = {name: domain_owner(name) for name in sorted(names)}
    return jsonify(domains={name: item for name, item in found.items() if item["given_to"] or item["owner"]})


@app.route("/api/domains/<name>/owner", methods=["PUT"])
def api_domain_owner(name):
    """Whose a domain is, noted by an administrator until it is given to a user: our own, or a customer's by name
    ({"kind": "own"|"customer"|"", "customer": name}; "" forgets it). Cloudflare and Mail both show it"""
    require_admin()
    if not access.domain_name(name):
        return error("Not a domain name")
    data = request.get_json(silent=True) or {}
    kind, customer = data.get("kind", ""), " ".join(str(data.get("customer", "")).split())
    if kind not in ("own", "customer", "") or (kind == "customer" and not customer) or len(customer) > 80:
        return error("Choose our own, or a customer by name (80 characters at most)")
    # Given to a user: whose it is follows them, and is not noted here
    users = domain_given_to(name)
    if users:
        return error(f"{name} is given to {', '.join(users)}: whose it is follows them")
    owners = domain_owners()
    with CONFIG_LOCK:
        owners = cfg.setdefault("domain_owners", owners)
        if kind:
            owners[domain_key(name)] = {"kind": kind, **({"customer": customer} if kind == "customer" else {})}
        else:
            owners.pop(domain_key(name), None)
        save_config()
    audit(f"Domains: {name} is " + ("our own" if kind == "own" else f"{customer}'s" if kind else "no one's noted"))
    return jsonify(owner=owners.get(domain_key(name)))


# The Cloudflare accounts a domain may be added to (Settings, DNS, Accounts…): {"allowed": [ids]}; none kept, every one
CLOUDFLARE_ACCOUNTS = os.path.join(DATA, "cloudflare-accounts.json")


def cloudflare_allowed():
    """The account ids domains may be added to, or None for every one"""
    try:
        with open(CLOUDFLARE_ACCOUNTS, encoding="utf-8") as stream:
            found = json.load(stream).get("allowed")
    except (OSError, ValueError, AttributeError):
        return None
    return found if isinstance(found, list) and found else None


@app.route("/api/dns/accounts", methods=["GET", "PUT"])
def api_dns_accounts():
    """The Cloudflare accounts the login reaches, each with whether domains may be added to it; PUT: which may"""
    require_admin()
    settings = _cloudflare.load()
    if not settings:
        return error("No Cloudflare account is set up.", 404)
    try:
        found = _cloudflare.accounts(settings)
    except _cloudflare.CloudflareError as exc:
        return error(f"{exc} (the API token needs Account, Account Settings, Read)", 502)
    if request.method == "PUT":
        chosen = (request.get_json(silent=True) or {}).get("allowed")
        known = {item["id"] for item in found}
        if not isinstance(chosen, list) or not chosen or any(item not in known for item in chosen):
            return error("Choose at least one account.")
        temporary = CLOUDFLARE_ACCOUNTS + ".tmp"
        with open(temporary, "w", encoding="utf-8") as stream:
            json.dump({"allowed": sorted(set(chosen))}, stream)
        os.replace(temporary, CLOUDFLARE_ACCOUNTS)
        audit("Cloudflare: domains may be added to " + ", ".join(item["name"] for item in found if item["id"] in chosen))
    allowed = cloudflare_allowed()
    return jsonify(accounts=[{**item, "allowed": allowed is None or item["id"] in allowed} for item in found])


@app.route("/api/dns/zones", methods=["POST"])
def api_dns_zone_add():
    """A domain added to the Cloudflare account (an administrator's): its records read from its DNS now, and the name
    servers to set at its registrar"""
    require_admin()
    settings = _cloudflare.load()
    if not settings:
        return error("No Cloudflare account is set up.", 404)
    data = request.get_json(silent=True) or {}
    try:
        zone = dns_add_zone(settings, data.get("name"), data.get("account") or "", data.get("jump_start", True) is not False)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(f"Cloudflare did not add it: {exc}", 502)
    return jsonify(zone=zone)


def dns_new_account(settings, account):
    """The Cloudflare account a new domain goes in: the one chosen where new domains may go in it, or the only one"""
    allowed = cloudflare_allowed()
    if not account:
        found = [item for item in _cloudflare.accounts(settings) if allowed is None or item["id"] in allowed]
        if len(found) != 1:
            raise ValueError("Choose the Cloudflare account to add it to.")
        account = found[0]["id"]
    if allowed is not None and account not in allowed:
        raise ValueError("Domains are not added to that account (Settings, DNS, Accounts…).")
    return account


def dns_add_zone(settings, name, account, jump_start=True):
    """A domain added to the Cloudflare account, in the account chosen (or the only one new domains may go in)"""
    account = dns_new_account(settings, account)
    zone = _cloudflare.add_zone(settings, name, account, jump_start)
    _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)
    audit(f"Cloudflare: added the domain {zone['name']}")
    return zone


@app.route("/api/dns/zones/<zone>", methods=["DELETE"])
def api_dns_zone_remove(zone):
    """A domain taken out of the Cloudflare account with all its records (its name typed to confirm)"""
    require_admin()
    settings = dns_account()
    found = dns_zone_of(settings, zone)
    if (request.get_json(silent=True) or {}).get("confirmation") != found["name"]:
        return error("Type the domain's name to remove it.")
    try:
        _cloudflare.remove_zone(settings, zone)
        _cloudflare.forget_locks(CLOUDFLARE_LOCKS, zone)
        _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)
    except (ValueError, _cloudflare.CloudflareError) as exc:
        return error(f"Cloudflare did not remove it: {exc}", 502)
    audit(f"Cloudflare: removed the domain {found['name']}")
    # No user keeps it any more: their cards and menus no longer show it. Whose it is stays: Mail may have it too
    # (one at Simply.com too stays given: it is still in their DNS list)
    try:
        at_simply = bool(_simply.load() and _simply.product_of(_simply.load(), found["name"]))
    except _simply.SimplyError:
        at_simply = True
    if not at_simply:
        grants_forgotten("dns_domains", found["name"])
    return jsonify(ok=True)


@app.route("/api/dns/zones/<zone>/activation", methods=["POST"])
def api_dns_zone_activation(zone):
    """A pending domain's name servers looked at again by Cloudflare now"""
    require_admin()
    settings = dns_account()
    dns_zone_of(settings, zone)
    try:
        _cloudflare.activation_check(settings, zone)
        found = next((item for item in _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)["zones"] if item["id"] == zone), None)
    except (ValueError, _cloudflare.CloudflareError) as exc:
        return error(f"Cloudflare: {exc}", 502)
    return jsonify(zone=found)


# Where each domain's name servers point at its registry, by name, kept a few minutes: asked each time a domain is opened
DELEGATIONS = {}
DELEGATION_KEPT = 5 * 60


def zone_delegation(zone, parents=None):
    """Where a Cloudflare zone's domain is delegated now: {name_servers (None when not known), cloudflare (whether it
    is this zone that answers; None when not known)}. Its registry is asked (dig); where dig cannot tell, Simply.com's
    registry for a domain registered there"""
    name = zone["name"].lower()
    kept = DELEGATIONS.get(name)
    if kept and time.time() - kept[0] < DELEGATION_KEPT:
        servers = kept[1]
    else:
        try:
            servers = _cloudflare.delegation(name, parents=parents)
        except ValueError:
            servers = None
        if servers is None:
            simply = _simply.load()
            try:
                product = simply and _simply.product_of(simply, name)
                servers = sorted(_simply.name_servers(simply, product["object"])) if product else None
            except (_simply.SimplyError, UnicodeError):
                servers = None
        if servers is not None:
            DELEGATIONS[name] = (time.time(), servers)
    return {"name_servers": servers, "cloudflare": _cloudflare.serves(zone, servers)}


@app.route("/api/dns/zones/delegations")
def api_dns_zone_delegations():
    """Where each active (or moved) domain the user keeps is delegated now, by zone id, for DNS's list to mark those not
    in use without each being opened: the registries asked side by side, their own servers once each"""
    import concurrent.futures
    settings = dns_account()
    try:
        zones = [item for item in cloudflare_zones(settings) if access.dns_zone(me(), item["name"]) and item.get("status", "active") in ("active", "moved")]
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    parents = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        found = dict(zip((item["id"] for item in zones), pool.map(lambda item: zone_delegation(item, parents), zones)))
    return jsonify(delegations=found)


@app.route("/api/dns/zones/<zone>/delegation")
def api_dns_zone_delegation(zone):
    """Where the domain's name servers point at its registry now: Cloudflare marks one moved away only after a while,
    and until then what is changed in it makes no difference"""
    settings = dns_account()
    found = dns_zone_of(settings, zone)
    return jsonify(zone_delegation(found))


@app.route("/api/dns/zones/<zone>/dnssec", methods=["GET", "PUT"])
def api_dns_zone_dnssec(zone):
    """A Cloudflare zone's DNSSEC (its DNSSEC tab, for one given it): its state and the DS record to give its registrar;
    PUT {on} turns Cloudflare's signing on or off. One registered at Simply.com is turned on and off through Simply.com
    instead, which puts the DS record at the registry as well: its state is read here for one whose DNSSEC it is there"""
    settings = dns_account()
    if not access.cloudflare_part(me(), "dnssec"):
        # One registered at Simply.com, its DNSSEC theirs there: its state seen, turned on and off through Simply.com
        found = dns_zone_of(settings, zone)
        simply = _simply.load()
        try:
            registered = bool(simply and _simply.product_of(simply, found["name"]))
        except _simply.SimplyError:
            registered = False
        if request.method != "GET" or not registered or not access.simply_part(me(), "dnssec"):
            abort(403, "DNSSEC is not yours.")
    dns_zone_of(settings, zone)
    try:
        if request.method == "PUT":
            found = _cloudflare.set_dnssec(settings, zone, (request.get_json(silent=True) or {}).get("on") is True)
            audit(f"Cloudflare: DNSSEC of zone {zone} turned {'on' if found['status'] != 'disabled' else 'off'}")
            return jsonify(found)
        return jsonify(_cloudflare.dnssec(settings, zone))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(f"Cloudflare: {exc}", 502)


@app.route("/api/dns/simply", methods=["GET", "PUT", "DELETE"])
def api_dns_simply():
    """The Simply.com account (the registrar Danish domains are bought through): whether there is one, never its key,
    tried before it is kept"""
    require_admin()
    current = _simply.load()
    if request.method == "DELETE":
        _simply.remove()
        # Its records' locks and its domains read go with it
        forget_file(SIMPLY_LOCKS)
        SIMPLY_PRODUCTS.update(until=0, key=None, products=[])
        gone = domains_forgotten()
        audit("Removed the Simply.com account" + (f"; forgot {', '.join(gone)}" if gone else ""))
        return jsonify(_simply.shown({}))
    if request.method == "PUT":
        try:
            settings = _simply.validate(request.get_json(silent=True), current)
            count = _simply.verify(settings)
        except ValueError as exc:
            return error(str(exc))
        except _simply.SimplyError as exc:
            return error(f"Simply.com did not take it: {exc}")
        _simply.save(settings)
        audit("Set the Simply.com account")
        return jsonify(**_simply.shown(settings), domains=count)
    return jsonify(_simply.shown(current))


@app.route("/api/dns/zones/<zone>/simply", methods=["GET", "POST"])
def api_dns_zone_simply(zone):
    """A pending domain whose DNS is at Simply.com: GET says whether it can be moved from there (and what a move makes
    in Cloudflare); POST moves it: its records made in Cloudflare, DNSSEC off and its name servers Cloudflare's at
    the registry, then Cloudflare asked to look at once"""
    simply_may("move")
    settings = dns_account()
    found = dns_zone_of(settings, zone)
    simply = _simply.load()
    if not simply:
        return jsonify(available=False, reason="No Simply.com account is set up.")
    try:
        product = _simply.product_of(simply, found["name"])
        if not product:
            return jsonify(available=False, reason=f"{found['name']} is not in the Simply.com account.")
        if request.method == "GET":
            servers = _simply.name_servers(simply, product["object"])
            # Its name servers set to Cloudflare's at the registry already (moved): nothing to do but wait for Cloudflare
            if servers and sorted(servers) == sorted(item.lower() for item in found.get("name_servers") or []):
                return jsonify(available=True, set=True, name_servers=servers)
            make, there, left = _simply.plan(_simply.records(simply, product["object"]), _cloudflare.records(settings, zone), found["name"])
            return jsonify(available=True, make=len(make), there=len(there), left=[f"{item.get('type')} {item.get('name') or '@'}" for item in left],
                           name_servers=servers, dnssec=bool(_simply.dnssec_keys(simply, product["object"])))
        return jsonify(available=True, **simply_move(simply, settings, found))
    except ValueError as exc:
        return error(str(exc))
    except (_simply.SimplyError, _cloudflare.CloudflareError) as exc:
        return error(str(exc), 502)


def simply_move(simply, settings, zone):
    """A Cloudflare zone's DNS moved from Simply.com (lib/simply.py), then Cloudflare asked to look at once: the registry
    may take a little while, so it is not an error that it is still pending. {zone, steps, left}"""
    steps = []
    done = _simply.move_to_cloudflare(simply, _cloudflare, settings, zone, step=steps.append)
    audit(f"Simply.com: moved the DNS of {zone['name']} to Cloudflare ({done['made']} records made, name servers {', '.join(done['servers'])})")
    try:
        _cloudflare.activation_check(settings, zone["id"])
    except (ValueError, _cloudflare.CloudflareError):
        pass
    try:
        zone = next((item for item in _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)["zones"] if item["id"] == zone["id"]), zone)
    except _cloudflare.CloudflareError:
        pass
    return {"zone": zone, "steps": steps, "left": done["left"]}


@app.route("/api/dns/simply/domains")
def api_dns_simply_domains():
    """The Simply.com account's domains, each with where its DNS is: at Simply.com, or the Cloudflare zone it is (and
    whether that is active). A user's: those given them, where something at Simply.com is theirs"""
    if not access.has_dns(me()):
        abort(403, "DNS is not yours.")
    if not any(access.simply_part(me(), part) for part in access.SIMPLY_PARTS):
        return jsonify(domains=[])
    settings = _cloudflare.load()
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    try:
        products = _simply.products(simply)
        zones = {}
        for item in cloudflare_zones(settings) if settings else []:
            # Cloudflare names a domain in punycode, Simply.com in either: both kept
            zones[item["name"].lower()] = item
            try:
                zones[item["name"].encode("ascii").decode("idna").lower()] = item
            except UnicodeError:
                pass
    except (_simply.SimplyError, _cloudflare.CloudflareError) as exc:
        return error(str(exc), 502)
    domains = []
    for item in products:
        if not (access.dns_zone(me(), item["name"]) or item["name_idn"] and access.dns_zone(me(), item["name_idn"])):
            continue
        zone = zones.get(item["name"]) or zones.get(item["name_idn"])
        domains.append({"name": item["name_idn"] or item["name"], "ascii": item["name"], "name_servers": item["name_servers"],
                        "at_simply": _simply.keeps_dns(item["name_servers"]), "managed": item["managed"],
                        "zone": {"id": zone["id"], "status": zone["status"]} if zone else None,
                        # Whose it is, for an administrator, as Cloudflare's domains have it (one register for both)
                        **(domain_owner(item["name"]) if access.is_admin(me()) else {})})
    return jsonify(domains=sorted(domains, key=lambda item: item["name"]))


def simply_may(part):
    """A part of Simply.com's the user may do (records, move), or a 403"""
    if not access.simply_part(me(), part):
        abort(403, "That is not yours at Simply.com.")


def simply_domain(simply, name):
    """The Simply.com product of a domain, by its name, where the user may keep it, or a 404"""
    try:
        product = _simply.product_of(simply, name)
    except UnicodeError:
        product = None
    if product and not (access.dns_zone(me(), product["name"]) or product["name_idn"] and access.dns_zone(me(), product["name_idn"])):
        product = None
    if not product:
        abort(404, f"{name} is not in the Simply.com account.")
    return product


def cloudflare_zone_named(settings, name, fresh=False):
    """The Cloudflare zone of a domain, by its name (punycode or as it reads), or None"""
    if not settings:
        return None
    try:
        ascii_name = _cloudflare.zone_name(name)
    except ValueError:
        return None
    return next((item for item in cloudflare_zones(settings, fresh=fresh) if item["name"].lower() in (ascii_name, name.lower())), None)


@app.route("/api/dns/simply/domains/<name>")
def api_dns_simply_domain(name):
    """A domain at Simply.com: where its DNS is (the name servers its registry has), DNSSEC, the records Simply.com
    keeps for it (for one who may see them), and its Cloudflare zone if it has one"""
    if not access.has_dns(me()) or not any(access.simply_part(me(), part) for part in access.SIMPLY_PARTS):
        abort(403, "DNS is not yours.")
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    try:
        servers = _simply.name_servers(simply, product["object"])
        keys = _simply.dnssec_keys(simply, product["object"])
        records = _simply.records(simply, product["object"]) if access.simply_part(me(), "records") else []
        zone = cloudflare_zone_named(_cloudflare.load(), product["name"])
        # Its name servers Cloudflare's at the registry, and no zone of it kept here: added since (by another Harbor,
        # a master, say), so Cloudflare's domains are read again
        if not zone and servers and all(item.endswith(".ns.cloudflare.com") for item in servers):
            zone = cloudflare_zone_named(_cloudflare.load(), product["name"], fresh=True)
    except (_simply.SimplyError, _cloudflare.CloudflareError) as exc:
        return error(str(exc), 502)
    # What the user may do with it, for its buttons
    may = {part: access.simply_part(me(), part) for part in access.SIMPLY_PARTS}
    locks = _simply.load_locks(SIMPLY_LOCKS)
    served = "simply" if _simply.keeps_dns(servers) else "cloudflare" if servers and all(item.endswith(".ns.cloudflare.com") for item in servers) else "elsewhere"
    # Its name servers only for one who may move it, its DNSSEC for one who may turn it on or off
    if not may["move"]:
        servers = []
    if not may["dnssec"]:
        keys = []
    return jsonify(name=product["name_idn"] or product["name"], ascii=product["name"], name_servers=servers, served=served, may=may,
                   dnssec=[item.get("type", "") for item in keys],
                   records=sorted((dict(shown, locked=_simply.is_locked(locks, product["name"], shown["id"])) for shown in (_simply.shown_record(item, product["name"]) for item in records)),
                                  key=lambda item: (item["type"], item["name"])), admin=is_admin(),
                   zone={"id": zone["id"], "status": zone["status"], "name_servers": zone["name_servers"]} if zone else None)


@app.route("/api/dns/simply/domains/<name>/records", methods=["POST"])
@app.route("/api/dns/simply/domains/<name>/records/<record_id>", methods=["PUT", "DELETE"])
def api_dns_simply_record(name, record_id=None):
    """A record of a domain kept at Simply.com made, changed or deleted, from the same dialog as Cloudflare's: checked as
    Cloudflare's are, then written as Simply.com takes it (TTL Auto is an hour there)"""
    simply_may("records")
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    if record_id is not None and not str(record_id).isdigit():
        return error("Unknown record", 404)
    try:
        # Its name servers not Simply.com's: its records here are not used, and not changed from Harbor
        if not _simply.keeps_dns(_simply.name_servers(simply, product["object"])):
            return error(f"{product['name']}'s name servers are not Simply.com's: change its records where its DNS is answered from.", 409)
        there = _simply.records(simply, product["object"])
        current = next((item for item in there if str(item.get("record_id")) == str(record_id)), None) if record_id else None
        if record_id and not current:
            return error("No such record.", 404)
        if record_id and not is_admin() and _simply.is_locked(_simply.load_locks(SIMPLY_LOCKS), product["name"], record_id):
            return error("An administrator has locked it.", 403)
        if request.method == "DELETE":
            _simply.delete_record(simply, product["object"], record_id)
            _simply.set_lock(SIMPLY_LOCKS, product["name"], record_id, None)
            audit(f"Simply.com: deleted {current.get('type')} {current.get('name') or '@'} in {product['name']}")
            return jsonify(ok=True)
        data = request.get_json(silent=True) or {}
        if current:
            data["type"] = str(current.get("type") or "").upper()
        if str(data.get("type") or "").upper() not in _simply.EDITABLE:
            raise ValueError("Choose the record's type.")
        checked = _cloudflare.record_body(data, product["name"], True)
        body = _simply.simply_body(checked, product["name"], _simply.writes_full_names(there, product["name"]))
        if body is None:
            raise ValueError("Simply.com keeps the domain's own name servers itself.")
        if request.method == "PUT":
            _simply.update_record(simply, product["object"], record_id, body)
            made = {"id": str(record_id)}
        else:
            made = {"id": str(((_simply.create_record(simply, product["object"], body) or {}).get("record") or {}).get("id", ""))}
    except ValueError as exc:
        return error(str(exc))
    except _simply.SimplyError as exc:
        return error(str(exc), 502)
    audit(f"Simply.com: {'changed' if record_id else 'made'} {body['type']} {body['name']} in {product['name']}")
    return jsonify(made)


@app.route("/api/dns/simply/domains/<name>/dnssec", methods=["POST"])
def api_dns_simply_dnssec(name):
    """DNSSEC of a domain registered at Simply.com, turned on or off at its registry. With its name servers Cloudflare's,
    on is Cloudflare signing the zone and its DS record put at the registry; off takes the DS record away first, then
    Cloudflare stops signing. With them Simply.com's, it is turned off here; on, in Simply.com's control panel (its API
    does not sign the zone)"""
    simply_may("dnssec")
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    on = (request.get_json(silent=True) or {}).get("on") is True
    steps = []
    try:
        servers = _simply.name_servers(simply, product["object"])
        at_cloudflare = bool(servers) and all(item.endswith(".ns.cloudflare.com") for item in servers)
        settings = _cloudflare.load()
        zone = cloudflare_zone_named(settings, product["name"]) if at_cloudflare else None
        if on:
            if not zone:
                return error("Turn DNSSEC on in Simply.com's control panel: its API does not sign the domain's zone.")
            signed = _cloudflare.set_dnssec(settings, zone["id"], True)
            steps.append("Cloudflare signs the zone")
            if not signed["ds"]:
                return error("Cloudflare has not made the key yet: try again in a minute.", 409)
            _simply.add_ds(simply, product["object"], signed["ds"])
            steps.append("Its DS record is put at the registry")
        else:
            if _simply.dnssec_keys(simply, product["object"]):
                _simply.remove_dnssec(simply, product["object"])
                steps.append("DNSSEC taken off at the registry")
            if zone:
                _cloudflare.set_dnssec(settings, zone["id"], False)
                steps.append("Cloudflare stops signing the zone")
    except ValueError as exc:
        return error(str(exc))
    except (_simply.SimplyError, _cloudflare.CloudflareError) as exc:
        return error(str(exc), 502)
    audit(f"Simply.com: DNSSEC of {product['name']} turned {'on' if on else 'off'} ({'; '.join(steps) or 'nothing to do'})")
    return jsonify(steps=steps)


@app.route("/api/dns/simply/domains/<name>/records/<record_id>/lock", methods=["PUT"])
def api_dns_simply_record_lock(name, record_id):
    """A record at Simply.com locked or opened for users: an administrator's choice, kept by Harbor"""
    require_admin()
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    locked = (request.get_json(silent=True) or {}).get("locked")
    if not isinstance(locked, bool):
        return error("Locked is true or false.")
    try:
        current = next((item for item in _simply.records(simply, product["object"]) if str(item.get("record_id")) == str(record_id)), None)
        if not current:
            return error("No such record.", 404)
        _simply.set_lock(SIMPLY_LOCKS, product["name"], record_id, locked)
    except ValueError as exc:
        return error(str(exc))
    except _simply.SimplyError as exc:
        return error(str(exc), 502)
    audit(f"DNS: {'locked' if locked else 'opened'} {current.get('type')} {current.get('name') or '@'} in {product['name']} at Simply.com for users")
    return jsonify(locked=locked)


def dns_zones_reread():
    try:
        settings = _cloudflare.load()
        if settings:
            _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)
    except _cloudflare.CloudflareError:
        app.logger.exception("Could not read the Cloudflare zones after a move")


def dns_move_command(data):
    """A domain's DNS moved to Cloudflare or back to Simply.com, as a task with its steps (harbor dns move): checked here,
    the Cloudflare account a domain not there yet goes in chosen here"""
    name, to = data.get("domain"), data.get("to")
    if not isinstance(name, str) or not access.domain_name(name.strip().lower()) or to not in ("cloudflare", "simply"):
        abort(400, "Choose the domain and where it goes")
    simply, settings = _simply.load(), _cloudflare.load()
    if not simply or not settings:
        abort(404, "Moving a domain needs both a Simply.com and a Cloudflare account (Settings, DNS).")
    product = simply_domain(simply, name.strip().lower())
    extra = []
    if to == "cloudflare" and not cloudflare_zone_named(settings, product["name"], fresh=True):
        try:
            extra = ["--account", dns_new_account(settings, str(data.get("account") or ""))]
        except ValueError as exc:
            abort(400, str(exc))
        except _cloudflare.CloudflareError as exc:
            abort(502, str(exc))
    audit(f"DNS: moving {product['name']} to {'Cloudflare' if to == 'cloudflare' else 'Simply.com'}")
    return (f"Move {product['name']} to {'Cloudflare' if to == 'cloudflare' else 'Simply.com'}",
            ["/usr/bin/python3", HARBOR_COMMAND, "dns", "move", product["name"], "--to", to, *extra], "/")


@app.route("/api/dns/simply/domains/<name>/back", methods=["POST"])
def api_dns_simply_back(name):
    """A domain whose DNS is in Cloudflare moved back to Simply.com's: Cloudflare's records made there, its DNSSEC off and
    Simply.com's name servers set at the registry. Its Cloudflare zone is left, to be removed once that is seen to work"""
    simply_may("move")
    settings = dns_account()
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    zone = cloudflare_zone_named(settings, product["name"])
    if not zone:
        return error(f"{product['name']} is not in Cloudflare.")
    try:
        steps = []
        done = _simply.move_to_simply(simply, _cloudflare, settings, zone, step=steps.append)
    except ValueError as exc:
        return error(str(exc))
    except (_simply.SimplyError, _cloudflare.CloudflareError) as exc:
        return error(str(exc), 502)
    audit(f"Simply.com: moved the DNS of {zone['name']} back from Cloudflare ({done['made']} records made, name servers {', '.join(done['servers'])})")
    return jsonify(steps=steps, left=done["left"])


@app.route("/api/dns/simply/domains/<name>/move", methods=["POST"])
def api_dns_simply_move(name):
    """A Simply.com domain moved to Cloudflare in one go: added there (its records read), the records Simply.com has made
    in it, DNSSEC off and its name servers set to Cloudflare's at the registry"""
    simply_may("move")
    settings = dns_account()
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    data = request.get_json(silent=True) or {}
    simply_domain(simply, name)
    try:
        ascii_name = _cloudflare.zone_name(name)
        zone = cloudflare_zone_named(settings, name, fresh=True)
        if zone and zone["status"] == "active":
            return error(f"{zone['name']} is in Cloudflare already, and active.")
        if not zone:
            zone = dns_add_zone(settings, ascii_name, data.get("account") or "", True)
        return jsonify(**simply_move(simply, settings, zone))
    except ValueError as exc:
        return error(str(exc))
    except (_simply.SimplyError, _cloudflare.CloudflareError) as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/refresh", methods=["POST"])
def api_dns_zones_refresh():
    """The account's domains read again from Cloudflare (Settings, DNS): one added or removed there is seen"""
    require_admin()
    settings = _cloudflare.load()
    if not settings:
        return error("No Cloudflare account is set up.", 404)
    try:
        kept = _cloudflare.kept_zones(settings, CLOUDFLARE_ZONES, fresh=True)
        # Where their name servers point is asked again too
        DELEGATIONS.clear()
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    audit(f"Refreshed the Cloudflare domains: {len(kept['zones'])}")
    return jsonify(zones=len(kept["zones"]), read=kept["read"])


@app.route("/api/dns/zones/<zone>/records", methods=["GET", "POST"])
def api_dns_records(zone):
    """A domain's records; POST: a new one, proxied by anyone who may make it"""
    settings = dns_account()
    try:
        found = dns_zone_of(settings, zone)
        if request.method == "POST":
            cloudflare_part_of("dns")
            # Proxied for anyone on a record open to them: a new one is theirs, open also when it is proxied
            data = request.get_json(silent=True)
            body = _cloudflare.record_body(data, found["name"], True)
            made = _cloudflare.create(settings, zone, body)
            if made.get("id"):
                if is_admin():
                    # An administrator's new record: locked for users as chosen in its dialog, open unless so chosen
                    # (not locked because it is proxied, which is for records made outside Harbor)
                    _cloudflare.set_lock(CLOUDFLARE_LOCKS, zone, made["id"], isinstance(data, dict) and data.get("locked") is True)
                else:
                    _cloudflare.keep_open(CLOUDFLARE_LOCKS, zone, made["id"], False)
            audit(f"DNS: made {body['type']} {body['name']} in {found['name']}")
            return jsonify(id=made.get("id"))
        # The records only for one who has DNS; the parts they have, for the page's tabs
        # Each record with whether it is locked for users
        locks = _cloudflare.load_locks(CLOUDFLARE_LOCKS)
        records = [dict(item, locked=_cloudflare.is_locked(locks, zone, item)) for item in _cloudflare.records(settings, zone)] \
            if access.cloudflare_part(me(), "dns") else []
        return jsonify(zone=found, records=records, admin=is_admin(),
                       parts=[part for part in _cloudflare.PARTS if access.cloudflare_part(me(), part)])
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/records/<record>", methods=["PUT", "DELETE"])
def api_dns_record(zone, record):
    """A record changed or deleted. A locked record is an administrator's: a user cannot change or delete it"""
    settings = cloudflare_part_of("dns")
    try:
        found = dns_zone_of(settings, zone)
        current = _cloudflare.record(settings, zone, record)
        if not is_admin() and _cloudflare.is_locked(_cloudflare.load_locks(CLOUDFLARE_LOCKS), zone, current):
            return error("This record is locked: only an administrator changes it.", 403)
        if request.method == "DELETE":
            _cloudflare.delete(settings, zone, record)
            _cloudflare.set_lock(CLOUDFLARE_LOCKS, zone, record, None)
            audit(f"DNS: deleted {current['type']} {current['name']} in {found['name']}")
            return jsonify(ok=True)
        body = _cloudflare.record_body(request.get_json(silent=True), found["name"], True, current)
        _cloudflare.update(settings, zone, record, body)
        # A record open to a user stays open when they proxy it, as a new one of theirs: never locked by their own click
        _cloudflare.keep_open(CLOUDFLARE_LOCKS, zone, record, is_admin())
        audit(f"DNS: changed {body['type']} {body['name']} in {found['name']}")
        return jsonify(ok=True)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


def cloudflare_part_of(part):
    """The account, where the user may use this part of Cloudflare"""
    settings = dns_account()
    if not access.cloudflare_part(me(), part):
        abort(403, f"{_cloudflare.PART_NAMES.get(part, part)} is not yours.")
    return settings


@app.route("/api/dns/zones/<zone>/records/<record>/lock", methods=["PUT"])
def api_dns_record_lock(zone, record):
    """A record locked or opened for users: an administrator's choice, kept by Harbor"""
    require_admin()
    settings = dns_account()
    locked = (request.get_json(silent=True) or {}).get("locked")
    if not isinstance(locked, bool):
        return error("Locked is true or false.")
    try:
        found = dns_zone_of(settings, zone)
        current = _cloudflare.record(settings, zone, record)
        _cloudflare.set_lock(CLOUDFLARE_LOCKS, zone, record, locked)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    audit(f"DNS: {'locked' if locked else 'opened'} {current['type']} {current['name']} in {found['name']} for users")
    return jsonify(locked=locked)


# Export and Import on a domain's DNS: its records as a zone file (lib/zonefile.py), for Cloudflare's domains and for
# those whose DNS Simply.com keeps. Import makes what the file has and the domain has not; the rest is said, not made
ZONE_FILE_MAX = 1024 * 1024
ZONE_FILE_RECORDS = 1000


def dns_zone_file(records, zone_name):
    """A domain's records as a zone file, for Export: {name (the file's), text}. Without the domain's own name servers
    (NS on the domain itself): they are its DNS host's, which the host it is imported into sets itself and an import
    leaves out (1.0.195). NS of a name under it, a part handed elsewhere, stays"""
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    own = zone_name.rstrip(".").lower()
    records = [record for record in records if not (record.get("type") == "NS" and str(record.get("name") or "").rstrip(".").lower() in ("", "@", own))]
    return {"name": f"{zone_name}.zone", "text": _zonefile.export(records, zone_name, stamp)}


def dns_import_plan(text, zone_name, existing, ttls=None):
    """What an import makes: (bodies to make, as record_body checks them, those the domain has already, [{line, text,
    why}] left out). A record the file has twice is made once, and said there once"""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Paste a zone file, or choose one.")
    if len(text) > ZONE_FILE_MAX:
        raise ValueError("The zone file is larger than 1 MB.")
    entries, left = _zonefile.parse(text, zone_name, ttls or _cloudflare.TTLS, _cloudflare.TYPES)
    if len(entries) > ZONE_FILE_RECORDS:
        raise ValueError(f"The zone file has more than {ZONE_FILE_RECORDS} records.")
    make, there = [], []
    for entry in entries:
        try:
            body = _cloudflare.record_body(entry, zone_name, True)
        except ValueError as exc:
            left.append({"line": entry["line"], "text": entry["text"], "why": str(exc)})
            continue
        if any(_zonefile.same(body, item) for item in existing):
            if not any(_zonefile.same(body, item) for item in there):
                there.append(body)
        elif not any(_zonefile.same(body, item) for item in make):
            make.append(body)
    return make, there, sorted(left, key=lambda item: item["line"])


def dns_import_shown(body):
    """A record an import makes, as the page lists it"""
    return {"type": body["type"], "name": body["name"], "content": _zonefile.rdata(body) or "", "ttl": body["ttl"], "proxied": bool(body.get("proxied"))}


def dns_import_answer(make, there, left, made=None, failed=None):
    answer = {"make": [dns_import_shown(body) for body in make], "there": [dns_import_shown(body) for body in there], "left": left}
    if made is not None:
        answer.update(made=made, failed=failed or [])
    return jsonify(answer)


@app.route("/api/dns/zones/<zone>/export")
def api_dns_export(zone):
    """A domain's records in Cloudflare as a zone file"""
    settings = cloudflare_part_of("dns")
    try:
        found = dns_zone_of(settings, zone)
        records = _cloudflare.records(settings, zone)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    audit(f"DNS: exported {found['name']}")
    return jsonify(dns_zone_file(records, found["name"]))


@app.route("/api/dns/zones/<zone>/import", methods=["POST"])
def api_dns_import(zone):
    """A zone file's records made in a domain in Cloudflare: dry, what would be made; else made, each open to users as
    a new record of the dialog's is (an administrator's not locked), and what Cloudflare would not take said"""
    settings = cloudflare_part_of("dns")
    data = request.get_json(silent=True) or {}
    try:
        found = dns_zone_of(settings, zone)
        make, there, left = dns_import_plan(data.get("text"), found["name"], _cloudflare.records(settings, zone))
        if data.get("dry") is not False:
            return dns_import_answer(make, there, left)
        made, failed = 0, []
        for body in make:
            try:
                created = _cloudflare.create(settings, zone, body)
            except _cloudflare.CloudflareError as exc:
                failed.append(f"{body['type']} {body['name']}: {exc}")
                continue
            made += 1
            if created.get("id"):
                if is_admin():
                    _cloudflare.set_lock(CLOUDFLARE_LOCKS, zone, created["id"], False)
                else:
                    _cloudflare.keep_open(CLOUDFLARE_LOCKS, zone, created["id"], False)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    audit(f"DNS: imported {made} record{'' if made == 1 else 's'} into {found['name']}" + (f" ({len(failed)} not taken)" if failed else ""))
    return dns_import_answer(make, there, left, made, failed)


@app.route("/api/dns/simply/domains/<name>/export")
def api_dns_simply_export(name):
    """A domain's records at Simply.com as a zone file"""
    simply_may("records")
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    try:
        records = [_simply.shown_record(item, product["name"]) for item in _simply.records(simply, product["object"])]
    except _simply.SimplyError as exc:
        return error(str(exc), 502)
    audit(f"Simply.com: exported {product['name']}")
    return jsonify(dns_zone_file(records, product["name"]))


@app.route("/api/dns/simply/domains/<name>/import", methods=["POST"])
def api_dns_simply_import(name):
    """A zone file's records made at Simply.com, where it keeps the domain's DNS: as Cloudflare's import, written as
    Simply.com takes them (no proxy there; PTR it has no place for)"""
    simply_may("records")
    simply = _simply.load()
    if not simply:
        return error("No Simply.com account is set up.", 404)
    product = simply_domain(simply, name)
    data = request.get_json(silent=True) or {}
    try:
        if not _simply.keeps_dns(_simply.name_servers(simply, product["object"])):
            return error(f"{product['name']}'s name servers are not Simply.com's: import its records where its DNS is answered from.", 409)
        there_now = _simply.records(simply, product["object"])
        existing = [_simply.shown_record(item, product["name"]) for item in there_now]
        make, there, left = dns_import_plan(data.get("text"), product["name"], existing)
        full_names = _simply.writes_full_names(there_now, product["name"])
        # Simply.com has no proxy, and no place for some types: those said as left out, not tried
        bodies = []
        for body in make:
            written = _simply.simply_body(dict(body, proxied=False), product["name"], full_names)
            if written is None:
                left.append({"line": 0, "text": f"{body['type']} {body['name']}", "why": f"Simply.com has no place for {body['type']} records"})
            else:
                bodies.append((dict(body, proxied=False), written))
        make = [body for body, _ in bodies]
        if data.get("dry") is not False:
            return dns_import_answer(make, there, left)
        made, failed = 0, []
        for body, written in bodies:
            try:
                _simply.create_record(simply, product["object"], written)
                made += 1
            except _simply.SimplyError as exc:
                failed.append(f"{body['type']} {body['name']}: {exc}")
    except ValueError as exc:
        return error(str(exc))
    except _simply.SimplyError as exc:
        return error(str(exc), 502)
    audit(f"Simply.com: imported {made} record{'' if made == 1 else 's'} into {product['name']}" + (f" ({len(failed)} not taken)" if failed else ""))
    return dns_import_answer(make, there, left, made, failed)


@app.route("/api/dns/zones/<zone>/purge", methods=["POST"])
def api_dns_purge(zone):
    """Cloudflare's cache of a domain emptied: all of it, or the addresses given (files)"""
    settings = cloudflare_part_of("cache")
    files = (request.get_json(silent=True) or {}).get("files")
    try:
        found = dns_zone_of(settings, zone)
        if files:
            _cloudflare.purge_urls(settings, zone, files if isinstance(files, list) else str(files).split())
        else:
            _cloudflare.purge(settings, zone)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)
    audit(f"Cloudflare: purged the cache of {found['name']}" + (f" ({len(files)} addresses)" if files else ""))
    return jsonify(ok=True)


@app.route("/api/dns/zones/<zone>/settings/<part>", methods=["GET", "PATCH"])
def api_cloudflare_settings(zone, part):
    """A part's zone settings (Cache, SSL/TLS, Security): read, or one changed"""
    if part not in _cloudflare.SETTINGS_OF:
        abort(404)
    settings = cloudflare_part_of(part)
    try:
        found = dns_zone_of(settings, zone)
        if request.method == "PATCH":
            data = request.get_json(silent=True) or {}
            _cloudflare.change_setting(settings, zone, part, str(data.get("setting", "")), data.get("value"))
            audit(f"Cloudflare: {data.get('setting')} of {found['name']} set to {data.get('value')}")
        return jsonify(settings=_cloudflare.zone_settings(settings, zone, part))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/analytics")
def api_cloudflare_analytics(zone):
    """A domain's traffic a day, and what it was made of: the last 7 days, or ?days=30 (or 1)"""
    settings = cloudflare_part_of("analytics")
    try:
        dns_zone_of(settings, zone)
        days = int(request.args.get("days") or 7)
        found = _cloudflare.analytics(settings, zone, days)
        # What it was made of: left out, with why, where the plan or token does not give it
        try:
            parts, why = _cloudflare.breakdown(settings, zone, days), ""
        except _cloudflare.CloudflareError as exc:
            parts, why = None, str(exc)
        # Its DNS queries too (Cloudflare's DNS analytics): left out, with why, where it is not given
        try:
            queries, dns_why = _cloudflare.dns_analytics(settings, zone, days), ""
        except _cloudflare.CloudflareError as exc:
            queries, dns_why = None, str(exc)
        return jsonify(days=found, breakdown=parts, breakdown_error=why, dns=queries, dns_error=dns_why)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/rule-limits")
def api_cloudflare_rule_limits(zone):
    """How many redirect rules and page rules the domain may have"""
    settings = cloudflare_part_of("rules")
    try:
        dns_zone_of(settings, zone)
        return jsonify(_cloudflare.rule_limits(settings, zone))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/managed-headers", methods=["GET", "PATCH"])
def api_cloudflare_managed_headers(zone):
    """The domain's Managed Transforms: read, or one turned on or off ({header, enabled})"""
    settings = cloudflare_part_of("rules")
    try:
        found = dns_zone_of(settings, zone)
        if request.method == "PATCH":
            data = request.get_json(silent=True) or {}
            headers = _cloudflare.set_managed_header(settings, zone, str(data.get("header") or ""), data.get("enabled") is True)
            audit(f"Cloudflare: {data.get('header')} turned {'on' if data.get('enabled') is True else 'off'} for {found['name']}")
            return jsonify(headers)
        return jsonify(_cloudflare.managed_headers(settings, zone))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/pagerules", methods=["GET", "POST"])
@app.route("/api/dns/zones/<zone>/pagerules/<rule>", methods=["PUT", "PATCH", "DELETE"])
def api_cloudflare_page_rules(zone, rule=None):
    """A domain's page rules: read, a forwarding one made (POST) or changed (PUT), any one on or off (PATCH) or deleted"""
    settings = cloudflare_part_of("rules")
    try:
        found = dns_zone_of(settings, zone)
        data = request.get_json(silent=True) or {}
        if request.method in ("POST", "PUT"):
            _cloudflare.save_page_rule(settings, zone, rule, data)
            audit(f"Cloudflare: {'made' if rule is None else 'changed'} a page rule of {found['name']}: {data.get('pattern')}")
        elif request.method == "PATCH":
            _cloudflare.page_rule_state(settings, zone, rule, data.get("enabled") is True)
            audit(f"Cloudflare: page rule of {found['name']} turned {'on' if data.get('enabled') else 'off'}")
        elif request.method == "DELETE":
            _cloudflare.delete_page_rule(settings, zone, rule)
            audit(f"Cloudflare: deleted a page rule of {found['name']}")
        return jsonify(rules=_cloudflare.page_rules(settings, zone))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/pagerules/<rule>/convert", methods=["GET", "POST"])
def api_cloudflare_page_rule_convert(zone, rule):
    """A page rule made into the newer rules: what it would become (GET), or made so and the page rule turned off (POST)"""
    settings = cloudflare_part_of("rules")
    try:
        found = dns_zone_of(settings, zone)
        if request.method == "GET":
            page_rule = next((item for item in _cloudflare.page_rules(settings, zone) if item["id"] == rule), None)
            if page_rule is None:
                return error("Unknown page rule")
            return jsonify(plan=_cloudflare.page_rule_plan(page_rule))
        plan = _cloudflare.convert_page_rule(settings, zone, rule)
        made = [name for name, key in (("a redirect", "redirect"), ("a cache rule", "cache"), ("a configuration rule", "config")) if plan[key]]
        audit(f"Cloudflare: converted a page rule of {found['name']} to {' and '.join(made) or 'nothing'}, and turned it off")
        return jsonify(plan=plan)
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/rules/<kind>", methods=["GET", "PUT"])
def api_cloudflare_settings_rules(zone, kind):
    """A domain's cache rules or configuration rules: read, or put as given"""
    if kind not in _cloudflare.SETTINGS_PHASES:
        abort(404)
    settings = cloudflare_part_of("rules")
    try:
        found = dns_zone_of(settings, zone)
        if request.method == "PUT":
            rules = (request.get_json(silent=True) or {}).get("rules")
            if not isinstance(rules, list) or len(rules) > 300:
                return error("Expected the rules.")
            _cloudflare.save_settings_rules(settings, zone, kind, rules)
            audit(f"Cloudflare: saved {len(rules)} {'cache' if kind == 'cache' else 'configuration'} rule{'' if len(rules) == 1 else 's'} of {found['name']}")
        return jsonify(rules=_cloudflare.settings_rules(settings, zone, kind))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/dns/zones/<zone>/redirects", methods=["GET", "PUT"])
def api_cloudflare_redirects(zone):
    """A domain's redirect rules: read, or put as given"""
    settings = cloudflare_part_of("rules")
    try:
        found = dns_zone_of(settings, zone)
        if request.method == "PUT":
            rules = (request.get_json(silent=True) or {}).get("rules")
            if not isinstance(rules, list) or len(rules) > 125:
                return error("Expected the redirect rules.")
            _cloudflare.save_redirects(settings, zone, rules)
            audit(f"Cloudflare: saved {len(rules)} redirect rule{'' if len(rules) == 1 else 's'} of {found['name']}")
        return jsonify(rules=_cloudflare.redirect_rules(settings, zone))
    except ValueError as exc:
        return error(str(exc))
    except _cloudflare.CloudflareError as exc:
        return error(str(exc), 502)


@app.route("/api/usage/over")
def api_usage_over():
    """What is past its limit at the last check, as /api/me has it: the page follows a check that ran since it loaded
    (behind a change here, or a limit sent from another server)"""
    return jsonify(over=usage_over(me()))


@app.route("/api/usage/mine")
def api_usage_mine():
    """What the user logged in has made, and how big each is, beside their limits"""
    user = me()
    if not _usage.shows_usage(user):
        abort(404, "There is no usage of yours to show.")
    return jsonify(user_usage(user))


@app.route("/api/users/<user_id>/usage")
def api_user_usage(user_id):
    """A user's usage, as an administrator sees it from Users"""
    require_admin()
    user = access.find(cfg, user_id)
    if user is None:
        abort(404, "Unknown user")
    return jsonify(user_usage(user))


@app.route("/api/usage/check", methods=["POST"])
def api_usage_check():
    """What is over its limit now, measured at once: shown, not mailed"""
    require_admin()
    try:
        result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "usage.py"), "--data", DATA, "--json"],
                                capture_output=True, text=True, timeout=900)
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("usage check")
        return error("The check could not be made. Inspect the admin app log.", 502)


@app.route("/api/usage/test", methods=["POST"])
def api_usage_test():
    """A test of the usage alerts: everything measured now, and their mail sent to the addresses typed, not saved"""
    require_admin()
    emails = (request.get_json(silent=True) or {}).get("emails")
    if not isinstance(emails, list) or not emails:
        return error("Enter the address to send the test to.")
    try:
        result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "usage.py"), "--data", DATA, "--test-report"],
                                input=json.dumps(emails), capture_output=True, text=True, timeout=900)
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("usage test")
        return error("The test could not be made. Inspect the admin app log.", 502)
    if "subject" not in found:
        return error(found.get("error") or "The test could not be made.")
    audit("Sent a test of the usage alerts")
    return jsonify(found)


@app.route("/api/sign-in", methods=["GET", "PUT"])
def api_sign_in():
    """The sign-in page's settings: the addresses Harbor took over, whose visitors are told to set a new password, and
    whether Forgot password can be offered (it needs the mail server)"""
    require_admin()
    if request.method == "PUT":
        given = (request.get_json(silent=True) or {}).get("moved_from") or []
        if not isinstance(given, list) or len(given) > 10:
            return error("Up to 10 addresses.")
        hosts = []
        for value in given:
            try:
                host = _normalize_dns_name(str(value).strip(), fully_qualified=True).lower()
            except ValueError as exc:
                return error(f"{value}: {exc}")
            if host not in hosts:
                hosts.append(host)
        with CONFIG_LOCK:
            cfg["moved_from"] = hosts
            save_config()
        audit("Set the addresses Harbor took over: " + (", ".join(hosts) or "none"))
    # Those given here, and the admin site's aliases, which count by themselves
    aliases = admin_aliases()
    return jsonify(moved_from=[host for host in moved_from() if host not in aliases or host in cfg.get("moved_from", [])], aliases=aliases,
                   forgot=can_mail(), admin_site=ADMIN_SITE)


@app.route("/api/mail", methods=["GET", "PUT"])
def api_mail():
    """The mail server all of Harbor's mail goes through (root only on disk): its password is never sent back"""
    require_admin()
    site_report = _keep_alive_module.report
    current = site_report.load_mail()
    if request.method == "PUT":
        try:
            current = save_mail_server(request.get_json(silent=True))
        except ValueError as exc:
            return error(str(exc))
        except OSError:
            app.logger.exception("Could not save the mail server")
            return error("The mail server could not be saved.", 500)
        audit("Changed the mail server")
    return jsonify(**{key: current.get(key, default) for key, default in (("host", ""), ("port", 587), ("security", "starttls"), ("user", ""), ("sender", ""), ("to", []))},
                   password_set=bool(current.get("password")), **pushed_notification("mail"))


def mail_error_shown(error, at=None):
    """A mail that could not be sent, as the page tells it: left out once the mail server has been saved since (it was
    put right, or set up where there was none), so no badge stays for a mail server that works now. at: when it failed,
    where the error does not say it ({at, error} does)"""
    if not error:
        return None
    when = error.get("at") if isinstance(error, dict) else at
    try:
        saved = os.path.getmtime(_keep_alive_module.report.MAIL)
    except OSError:
        return error
    if isinstance(when, (int, float)) and when < saved:
        return None
    # From before its time was kept: "no mail server" is wrong once there is one
    if when is None and "no mail server" in str(error).lower():
        return None
    return error


def save_mail_server(data):
    """The mail server saved (an empty password keeps the one saved): what is saved now"""
    site_report = _keep_alive_module.report
    current = site_report.validate_mail(data, site_report.load_mail())
    site_report.save_mail(current)
    return current


@app.route("/api/mail/test", methods=["POST"])
def api_mail_test():
    """A test mail through the mail server, to an address given"""
    require_admin()
    data = request.get_json(silent=True) or {}
    to = str(data.get("to", "")).strip()
    site_report = _keep_alive_module.report
    if not site_report.EMAIL.fullmatch(to):
        return error("Enter the address to send the test to.")
    # With settings, those (as typed, not saved yet; an empty password is the one saved); without, the saved ones
    try:
        settings = site_report.validate_mail(data["settings"], site_report.load_mail()) if isinstance(data.get("settings"), dict) else site_report.load_mail()
    except ValueError as exc:
        return error(str(exc))
    try:
        site_report.send(settings, [to], f"[{socket.gethostname()}] \u2705 Test from Harbor",
                         "This is a test from Harbor. Harbor's mail, such as keep-alive's reports, comes through this mail server.\n",
                         html=site_report.test_mail_html(socket.gethostname()))
    except Exception as exc:  # noqa: BLE001  (smtplib, ssl and socket each have their own; the user is told which)
        return error(f"The test mail could not be sent: {exc}", 502)
    return jsonify(ok=True)


# ---------------------------------------------------------------- security

FAILS = {}
FAIL_LOCK = threading.Lock()
WINDOW = 15 * 60
# So many failed sign-ins (a password, a code) from one address in WINDOW, and it is blocked until an administrator
# opens it again (Users, Blocked IPs): ten with one name (someone who forgot their own password, or an office behind
# one address), five once more than one name is tried (someone guessing names)
MAX_FAILS_PER_IP = 10
MAX_FAILS_GUESSING = 5
# The blocked addresses: {address: {"at": when, "attempts": [{"at": when, "username": the name tried}]}}
BLOCKED_IPS = os.path.join(DATA, "blocked-ips.json")
BLOCKED_CACHE = {"mtime": None, "value": {}}


def blocked_ips():
    """The blocked addresses as kept, read again when the file changes"""
    try:
        mtime = os.path.getmtime(BLOCKED_IPS)
    except OSError:
        BLOCKED_CACHE.update(mtime=None, value={})
        return {}
    if BLOCKED_CACHE["mtime"] != mtime:
        try:
            found = json.loads(Path(BLOCKED_IPS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        BLOCKED_CACHE.update(mtime=mtime, value=found if isinstance(found, dict) else {})
    return BLOCKED_CACHE["value"]


# A site's own Blocking: its rules in /var/lib/harbor/gate/<site>.json (read by lib/gate.py, which Apache asks about
# each request to it), and a few lines in its Apache config while it has any (harbor site gate). The admin site's are
# Harbor's own: Reached from is its Apache config (harbor admin access), the rest Harbor keeps itself (protect)
GATE_DIR = "/var/lib/harbor/gate"
GATE_START = "# Harbor: who may reach this site (Blocking on its card)"
NO_ACCESS_PAGE = "/vns-offline/no-access.html"
KEPT_OUT = ("page", "forbidden", "notfound", "redirect")


class BlockingError(Exception):
    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


def site_conf_text(site):
    try:
        with open(os.path.join(APACHE_SITES, site + ".conf"), encoding="utf-8", errors="replace") as stream:
            return stream.read()
    except OSError:
        return ""


def site_gated(site):
    """Kept to its rules by this Harbor's lines (the server-wide HarborGate macro); older lines are put in again"""
    text = site_conf_text(site)
    return GATE_START in text and "Use HarborGate " in text


def site_gate_page(site):
    return NO_ACCESS_PAGE in site_conf_text(site)


def site_gate_rules(site):
    try:
        with open(os.path.join(GATE_DIR, site + ".json"), encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {"mode": "only" if data.get("mode") == "only" else "everywhere", "only": list(data.get("only") or []),
            "countries": list(data.get("countries") or []), "continents": list(data.get("continents") or []),
            "exempt": list(data.get("exempt") or []), "allow": list(data.get("allow") or []), "block": [item for item in data.get("block") or [] if isinstance(item, dict)],
            "response": data.get("response") if data.get("response") in KEPT_OUT else "forbidden",
            "target": str(data.get("target") or "")}


def has_blocking(rules):
    return bool(rules["mode"] == "only" or rules["countries"] or rules["continents"] or rules["block"])


def blocking_summary(site):
    """A site's rules counted, for its card: None when it keeps no one out. The admin site's are Harbor's own"""
    if site == ADMIN_SITE:
        rules = admin_blocking_cached()
    elif not os.path.isfile(os.path.join(GATE_DIR, site + ".json")):
        return None
    else:
        rules = site_gate_rules(site)
    if not rules:
        return None
    if not has_blocking(rules):
        return None
    if rules["mode"] == "only":
        return {"only": len(rules["only"])}
    return {"countries": len(rules["countries"]), "continents": len(rules["continents"]), "block": len(rules["block"]), "allow": len(rules["allow"]),
            "exempt": len(rules.get("exempt") or [])}


def blocking_target(site):
    """The Apache site a request's Blocking is about, and the environment it is: the main site, or (?target=) one of
    its environments on this server, which has an Apache site of its own"""
    if site not in site_dirs() or site == ADMIN_SITE:
        abort(404)
    target = request.args.get("target") or ""
    if not target:
        return site, "main"
    target = target_arg(site, {"target": target})
    prod = parse_prod(os.path.join(WEB_ROOT, site), target)
    name = (prod or {}).get("PROD_FOLDER") or ""
    if not prod or prod.get("PROD_TARGET") == "windows" or not prod.get("PROD_LOCAL_PATH") or not NAME_RE.fullmatch(name) \
            or not os.path.isfile(os.path.join(APACHE_SITES, name + ".conf")):
        abort(404)
    return name, target


def parse_blocking(data, mine, names, single=False):
    """The rules a Blocking form sent, checked: (rules, whether the sender's own address was let in with them). Never
    rules that keep out the one setting them: their address is let in with them. names: the site's own names, which a
    redirect may not go to. single: blocked addresses one by one (the admin site's), not ranges."""
    def networks(items, field):
        found = []
        for item in items:
            text = str(item.get("address") if isinstance(item, dict) else item).strip()
            try:
                network = ipaddress.ip_network(text, strict=False)
            except ValueError:
                raise BlockingError(f"{text} is not an IP address or range (such as 203.0.113.7 or 203.0.113.0/24).", field) from None
            found.append((network, item))
        return found

    def written(network):
        return str(network.network_address) if network.num_addresses == 1 else str(network)

    mode = data.get("mode") or "everywhere"
    lists = [data.get(key) or [] for key in ("only", "countries", "continents", "exempt", "allow", "block")]
    if mode not in ("everywhere", "only") or not all(isinstance(item, list) for item in lists) or any(len(item) > MAX_ALLOWED for item in lists):
        raise BlockingError("Expected lists of countries, regions and addresses.")
    only, countries, continents, exempt, allow, block = lists
    # Only what the way chosen uses is kept: from these addresses only, no country, region or address list beside them
    # (the admin site's would still keep its countries out); from everywhere, no list of the only addresses
    if mode == "only":
        countries, continents, exempt, allow, block = [], [], [], [], []
    else:
        only = []
    if any(code not in _geoip.COUNTRY_CODES for code in countries + exempt) or any(code not in _geoip.CONTINENTS for code in continents):
        raise BlockingError("Unknown country or region.")
    region_of = {item["code"]: item["continent"] for item in _geoip.countries()}
    rules = {"mode": mode, "only": [], "countries": sorted({code for code in countries if region_of.get(code) not in continents}),
             "continents": sorted(set(continents)), "allow": [], "block": []}
    # Countries let in from a region kept out (taken off again in it); one outside the regions chosen means nothing
    rules["exempt"] = sorted({code for code in exempt if region_of.get(code) in continents})
    try:
        yours = ipaddress.ip_address(mine)
        yours = yours.ipv4_mapped or yours if yours.version == 6 else yours
    except ValueError:
        yours = None
    for network, _ in networks(only, "only"):
        if written(network) not in rules["only"]:
            rules["only"].append(written(network))
    for network, _ in networks(allow, "allow"):
        if written(network) not in rules["allow"]:
            rules["allow"].append(written(network))
    for network, item in networks(block, "block"):
        if single and network.num_addresses != 1:
            raise BlockingError(f"{network}: one address at a time here, not a range.", "block")
        if yours is not None and yours.version == network.version and yours in network:
            raise BlockingError(f"{written(network)} is your own address now: you would keep yourself out.", "block")
        reason = re.sub(r"[\x00-\x1f]+", " ", str(item.get("reason") or "") if isinstance(item, dict) else "").strip()[:500]
        if all(entry["address"] != written(network) for entry in rules["block"]):
            rules["block"].append({"address": written(network), "reason": reason})
    if mode == "only" and not rules["only"] and yours is None:
        raise BlockingError("Add the addresses that may reach it.", "only")
    # What a visitor kept out gets: the No access page, 403, 404, or sent to another address (never this site itself,
    # which would send them round and round)
    rules["response"] = data.get("response") or "page"
    rules["target"] = str(data.get("target") or "").strip() if rules["response"] == "redirect" else ""
    if rules["response"] not in KEPT_OUT:
        raise BlockingError("Choose what a visitor kept out gets.", "response")
    if rules["response"] == "redirect":
        if not re.fullmatch(r"https?://[^\s\"'<>\\]+", rules["target"]) or len(rules["target"]) > 2000:
            raise BlockingError("Redirect to a whole address, like https://www.example.com/.", "target")
        if (urllib.parse.urlsplit(rules["target"]).hostname or "").lower() in {name.lower() for name in names if name}:
            raise BlockingError("Not to the site itself: a visitor kept out would be sent round and round.", "target")
    # Never the branch they sit on: their own address let in, among these only or always allowed past a country
    added_you = False
    if yours is not None and not yours.is_loopback:
        inside = lambda items: any(yours in ipaddress.ip_network(item) for item in items if ipaddress.ip_network(item).version == yours.version)
        if mode == "only" and not inside(rules["only"]):
            rules["only"].append(str(yours))
            added_you = True
        elif mode == "everywhere" and not inside(rules["allow"]):
            country, continent = _geoip.where(str(yours))
            # Not known yet (no database: it is fetched as these are saved) counts as kept out, as it will be once known
            unknown = not country and (rules["countries"] or rules["continents"])
            if unknown or (country and country in rules["countries"]) or (continent and continent in rules["continents"] and country not in rules["exempt"]):
                rules["allow"].append(str(yours))
                added_you = True
    return rules, added_you


def blocking_answer(rules, added_you, active, mine):
    country, continent = _geoip.where(mine) if mine else ("", "")
    return jsonify(added_you=added_you, **rules, active=active, database=_geoip.state(),
                   known_countries=_geoip.countries(), known_continents=[{"code": code, "name": name} for code, name in _geoip.CONTINENTS.items()],
                   you={"address": mine, "country": country, "continent": continent})


def fetch_geoip_when_needed(rules):
    """Countries to check: the database fetched now, and each month, when it is not here yet"""
    if rules["mode"] == "everywhere" and (rules["countries"] or rules["continents"]) \
            and (not _geoip.state()["ready"] or not os.path.isfile("/etc/cron.d/vns-geoip")):
        subprocess.Popen(["/usr/bin/python3", HARBOR_COMMAND, "server", "geoip"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, cwd="/")


def audit_blocking(site, rules):
    audit(f"Set who may reach {site}: " + ("; ".join(part for part in (
        f"only from {', '.join(rules['only'])}" if rules["mode"] == "only" else "",
        f"countries kept out: {', '.join(rules['countries'])}" if rules["mode"] == "everywhere" and rules["countries"] else "",
        f"regions kept out: {', '.join(rules['continents'])}" if rules["mode"] == "everywhere" and rules["continents"] else "",
        f"but let in: {', '.join(rules['exempt'])}" if rules["mode"] == "everywhere" and rules.get("exempt") else "",
        f"blocked: {', '.join(item['address'] for item in rules['block'])}" if rules["block"] else "",
        f"always allowed: {', '.join(rules['allow'])}" if rules["allow"] else "") if part) or "everyone")
        + f"; those kept out get {rules['response']}{' ' + rules['target'] if rules['target'] else ''}")


def admin_apache_access():
    """Who may reach the admin site in its Apache config (harbor admin access): addresses ([] for everyone) and what
    others get"""
    result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "admin", "access", ADMIN_SITE], capture_output=True, text=True, timeout=30)
    settings = json.loads(result.stdout)
    return {"addresses": list(settings.get("addresses") or []), "response": settings.get("response") or "forbidden", "target": settings.get("target") or ""}


ADMIN_BLOCKING_CACHE = {"stamp": None, "value": None}


def admin_blocking_cached():
    """The admin site's Blocking for its card, asked of Apache again only when its config or Harbor's rules change"""
    stamp = []
    for path in (os.path.join(APACHE_SITES, ADMIN_SITE + ".conf"), ACCESS_RULES, BLOCKED_IPS):
        try:
            stamp.append(os.path.getmtime(path))
        except OSError:
            stamp.append(None)
    if ADMIN_BLOCKING_CACHE["stamp"] != stamp:
        ADMIN_BLOCKING_CACHE.update(stamp=stamp, value=admin_blocking_rules())
    return ADMIN_BLOCKING_CACHE["value"]


def admin_blocking_rules():
    """The admin site's Blocking as the form shows it: Reached from from its Apache config, the countries, regions and
    addresses always let in Harbor keeps (access-rules.json), and the addresses an administrator blocked"""
    kept = access_rules()
    try:
        apache = admin_apache_access()
    except (OSError, subprocess.SubprocessError, ValueError):
        apache = {"addresses": [], "response": "forbidden", "target": ""}
    manual = [{"address": address, "reason": str(item.get("reason") or "")} for address, item in blocked_ips().items()
              if isinstance(item, dict) and item.get("by")]
    return {"mode": "only" if apache["addresses"] else "everywhere", "only": apache["addresses"],
            "countries": kept["countries"], "continents": kept["continents"], "exempt": kept.get("exempt", []), "allow": kept["allow"], "block": manual,
            "response": kept.get("response") or "page", "target": kept.get("target") or ""}


def save_admin_blocking(rules):
    """The admin site's Blocking saved: Reached from to its Apache config (only when it changes), the rest where Harbor
    reads it, the addresses blocked by hand beside those blocked after failed sign-ins"""
    # Never this server's own addresses: checked before anything is saved
    for entry in rules["block"]:
        if never_blocked(entry["address"]) or entry["address"] in server_addresses():
            raise BlockingError(f"{entry['address']} is this server's own address, which is never blocked.", "block")
    addresses = rules["only"] if rules["mode"] == "only" else []
    try:
        apache = admin_apache_access()
    except (OSError, subprocess.SubprocessError, ValueError):
        apache = None
    wanted = {"addresses": addresses, "response": rules["response"], "target": rules["target"]} if addresses else None
    changed = apache is None or (apache != wanted if wanted else bool(apache["addresses"]))
    if changed:
        argv = ["/usr/bin/python3", HARBOR_COMMAND, "admin", "access", ADMIN_SITE,
                *(["--allow", *addresses, "--others", rules["response"], *(["--redirect-to", rules["target"]] if rules["response"] == "redirect" else [])]
                  if addresses else ["--everyone"])]
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            app.logger.error("harbor admin access: %s", exc)
            raise BlockingError("Who may reach the admin site could not be saved.") from None
        if result.returncode:
            lines = (result.stderr or result.stdout).strip().splitlines()
            raise BlockingError(lines[-1] if lines else "Who may reach the admin site could not be saved.")
    fd = os.open(ACCESS_RULES + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump({key: rules[key] for key in ("countries", "continents", "exempt", "allow", "response", "target")}, stream, indent=1)
    os.replace(ACCESS_RULES + ".tmp", ACCESS_RULES)
    RULES_CACHE["mtime"] = None
    # Those blocked by hand as the form lists them (each kept with who blocked it and when); those blocked after
    # failed sign-ins as they are
    with FAIL_LOCK:
        before = blocked_ips()
        blocked = {address: item for address, item in before.items() if not (isinstance(item, dict) and item.get("by"))}
        for entry in rules["block"]:
            earlier = before.get(entry["address"])
            kept = earlier if isinstance(earlier, dict) and earlier.get("by") else {"at": int(time.time()), "by": me().get("username", ""), "attempts": []}
            blocked[entry["address"]] = {**kept, "reason": entry["reason"]}
        write_blocked(blocked)


@app.route("/api/sites/<site>/blocking", methods=["GET", "PUT"])
def api_site_blocking(site):
    """Who may reach a site (those with Blocking on it; the admin site's, an administrator): from everywhere but the
    countries, regions and addresses kept out, or from some addresses only; and what those kept out get. A site's
    Apache config is changed only when it gets its first rules, loses its last, or starts or stops showing the No
    access page"""
    mine = client_ip()
    if site == ADMIN_SITE:
        require_admin()
        if request.method == "PUT":
            try:
                rules, added_you = parse_blocking(request.get_json(silent=True) or {}, mine, [ADMIN_SITE, request.host.split(":")[0]], single=True)
                save_admin_blocking(rules)
            except BlockingError as failure:
                return error(str(failure), field=failure.field)
            audit_blocking(site, rules)
            fetch_geoip_when_needed(rules)
            return blocking_answer(admin_blocking_rules(), added_you, True, mine)
        return blocking_answer(admin_blocking_rules(), False, True, mine)
    owner = site
    site, env = blocking_target(owner)
    if not access.can(me(), owner, env, "blocking"):
        abort(403)
    added_you = False
    if request.method == "PUT":
        try:
            rules, added_you = parse_blocking(request.get_json(silent=True) or {}, mine, [site, owner])
        except BlockingError as failure:
            return error(str(failure), field=failure.field)
        os.makedirs(GATE_DIR, mode=0o755, exist_ok=True)
        path = os.path.join(GATE_DIR, site + ".json")
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(rules, stream, indent=1)
        os.chmod(path + ".tmp", 0o644)
        os.replace(path + ".tmp", path)
        keeps_out = has_blocking(rules)
        if keeps_out != site_gated(site) or (keeps_out and (rules["response"] == "page") != site_gate_page(site)):
            try:
                result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "site", "gate", site, *([] if keeps_out else ["--off"])],
                                        capture_output=True, text=True, timeout=60)
            except (OSError, subprocess.SubprocessError) as exc:
                app.logger.error("harbor site gate: %s", exc)
                return error("The rules are saved, but the site's Apache config could not be changed.", 502)
            if result.returncode:
                lines = (result.stderr or result.stdout).strip().splitlines()
                return error(lines[-1] if lines else "The rules are saved, but the site's Apache config could not be changed.", 502)
        audit_blocking(site, rules)
        fetch_geoip_when_needed(rules)
    return blocking_answer(site_gate_rules(site), added_you, site_gated(site), mine)


@app.route("/api/security/blocked", methods=["GET", "POST", "DELETE"])
def api_blocked_ips():
    """(An administrator) the blocked addresses, each with the names it tried (how often, and last), or blocked by hand
    with a reason: POST blocks one ({address, reason}), DELETE opens one"""
    require_admin()
    if request.method == "POST":
        import ipaddress
        data = request.get_json(silent=True) or {}
        try:
            address = str(ipaddress.ip_address(str(data.get("address") or "").strip()))
        except ValueError:
            return error("Type an IP address, such as 203.0.113.7.", field="address")
        reason = re.sub(r"[\x00-\x1f]+", " ", str(data.get("reason") or "")).strip()[:500]
        if never_blocked(address) or address in server_addresses():
            return error("This server's own address is never blocked.", field="address")
        if address == client_ip():
            return error("That is your own address: blocked, you could not reach Harbor either.", field="address")
        with FAIL_LOCK:
            blocked = dict(blocked_ips())
            if address in blocked:
                return error("That address is blocked already.", field="address")
            blocked[address] = {"at": int(time.time()), "by": me().get("username", ""), "reason": reason, "attempts": []}
            write_blocked(blocked)
        audit(f"Blocked {address} by hand" + (f": {reason}" if reason else ""))
    if request.method == "DELETE":
        address = str((request.get_json(silent=True) or {}).get("address") or "")
        with FAIL_LOCK:
            blocked = dict(blocked_ips())
            if address not in blocked:
                return error("That address is not blocked.", 404)
            blocked.pop(address)
            FAILS.pop(address, None)
            write_blocked(blocked)
        audit(f"Opened {address} again (it was blocked after failed sign-ins)")
    listed = []
    for address, item in blocked_ips().items():
        if not isinstance(item, dict):
            continue
        names = {}
        for attempt in item.get("attempts") or []:
            if not isinstance(attempt, dict):
                continue
            name = str(attempt.get("username") or "")
            entry = names.setdefault(name, {"username": name, "count": 0, "last": 0})
            entry["count"] += 1
            entry["last"] = max(entry["last"], int(attempt.get("at") or 0))
        listed.append({"address": address, "at": int(item.get("at") or 0), "attempts": sum(entry["count"] for entry in names.values()),
                       # Blocked by an administrator, not by failed sign-ins: who, and why
                       "by": str(item.get("by") or ""), "reason": str(item.get("reason") or ""),
                       # The name a user has here said, so one who forgot their password is told from a stranger guessing
                       "names": sorted(({**entry, "known": bool(entry["username"]) and access.by_username(cfg, entry["username"]) is not None}
                                        for entry in names.values()), key=lambda entry: (not entry["known"], -entry["count"], entry["username"]))})
    return jsonify(blocked=sorted(listed, key=lambda item: -item["at"]))


def write_blocked(blocked):
    fd = os.open(BLOCKED_IPS + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(blocked, stream, indent=1)
    os.replace(BLOCKED_IPS + ".tmp", BLOCKED_IPS)
    BLOCKED_CACHE["mtime"] = None


def never_blocked(ip):
    """This server itself (a request not through Apache), no address at all, and one Always allowed: never blocked,
    neither after failed sign-ins nor by hand or by its country"""
    return not ip or ip in ("127.0.0.1", "::1") or always_allowed(ip)


# Who may reach Harbor besides: countries and regions kept out, and addresses always let in (Settings, Blocking)
#   {"countries": ["RU", ...], "continents": ["AS", ...], "exempt": ["DK", ...], "allow": ["203.0.113.0/24", ...]}
ACCESS_RULES = os.path.join(DATA, "access-rules.json")
RULES_CACHE = {"mtime": None, "value": {}}
MAX_ALLOWED = 500


def access_rules():
    """The rules as kept, read again when the file changes: countries and continents (codes), allow (networks)"""
    try:
        mtime = os.path.getmtime(ACCESS_RULES)
    except OSError:
        RULES_CACHE.update(mtime=None, value={"countries": [], "continents": [], "exempt": [], "allow": [], "networks": [], "response": "page", "target": ""})
        return RULES_CACHE["value"]
    if RULES_CACHE["mtime"] != mtime:
        try:
            found = json.loads(Path(ACCESS_RULES).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        found = found if isinstance(found, dict) else {}
        rules = {"countries": [str(code) for code in found.get("countries") or [] if str(code) in _geoip.COUNTRY_CODES],
                 "continents": [str(code) for code in found.get("continents") or [] if str(code) in _geoip.CONTINENTS],
                 "exempt": [str(code) for code in found.get("exempt") or [] if str(code) in _geoip.COUNTRY_CODES],
                 "allow": [], "networks": [],
                 # What those kept out get: the No access page (the sign-in page's), 403, 404, or sent elsewhere
                 "response": found.get("response") if found.get("response") in ("page", "forbidden", "notfound", "redirect") else "page",
                 "target": str(found.get("target") or "") if found.get("response") == "redirect" else ""}
        for item in found.get("allow") or []:
            try:
                network = ipaddress.ip_network(str(item), strict=False)
            except ValueError:
                continue
            # One address as it is written (and as Add mine adds it), not as 203.0.113.7/32
            rules["allow"].append(str(network.network_address) if network.num_addresses == 1 else str(network))
            rules["networks"].append(network)
        RULES_CACHE.update(mtime=mtime, value=rules)
    return RULES_CACHE["value"]


def always_allowed(ip, rules=None):
    """Whether the address is in one of the networks always let in"""
    networks = (rules or access_rules())["networks"]
    if not networks:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return any(address.version == network.version and address in network for network in networks)


def country_refused(ip, rules=None):
    """The country (code) of an address its country or region keeps out, else "". One whose country is not known (a
    private address, or no database yet) is let in"""
    rules = rules or access_rules()
    if not rules["countries"] and not rules["continents"]:
        return ""
    country, continent = _geoip.where(ip)
    if country and country in rules["countries"] or continent and continent in rules["continents"] and country not in rules.get("exempt", []):
        return country or continent
    return ""


def client_ip():
    # Asked by the master: where the one on its page comes from, as it says (only the master's call says it)
    if getattr(g, "from_master", False) and request.headers.get("X-Harbor-Client"):
        from harbor.server.master import client_address
        return client_address(request.headers["X-Harbor-Client"]) or request.remote_addr or ""
    ip = request.remote_addr or ""
    if ip in ("127.0.0.1", "::1"):
        # Apache appends the real client address as the last X-Forwarded-For entry
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            ip = forwarded.split(",")[-1].strip()
    return ip


def kept_out_answer():
    """What the admin site's Blocking says one kept out gets, other than the No access page: 403, 404, or a redirect"""
    rules = access_rules()
    if rules["response"] == "redirect" and rules["target"]:
        return redirect(rules["target"], 302)
    if rules["response"] == "notfound":
        return "Not Found", 404, {"Content-Type": "text/plain; charset=utf-8"}
    return "Forbidden", 403, {"Content-Type": "text/plain; charset=utf-8"}


def login_locked(ip):
    """Whether the address is blocked (it failed too often to sign in)"""
    return not never_blocked(ip) and ip in blocked_ips()


def record_failure(ip, username=""):
    """A failed sign-in (or a code) from the address, with the name it tried: the tenth in WINDOW blocks the address,
    the fifth when it tried more than one name, with every name it tried, so an administrator sees whether it is one
    user who forgot their password"""
    now = time.time()
    with FAIL_LOCK:
        recent = [item for item in FAILS.get(ip, []) if now - item[0] < WINDOW]
        recent.append((now, str(username or "")[:80]))
        FAILS[ip] = recent[-50:]
        guessing = len({name.lower() for _at, name in recent if name}) > 1
        if len(recent) < (MAX_FAILS_GUESSING if guessing else MAX_FAILS_PER_IP) or never_blocked(ip):
            return
        blocked = dict(blocked_ips())
        if ip in blocked:
            return
        blocked[ip] = {"at": int(now), "attempts": [{"at": int(at), "username": name} for at, name in recent[-50:]]}
        FAILS.pop(ip, None)
        write_blocked(blocked)
    names = sorted({name for _at, name in recent if name})
    audit(f"Blocked {ip} after {len(recent)} failed sign-ins" + (f" ({', '.join(names)})" if names else ""))


HARBOR_API = "/api/harbor/v1/"
HARBOR_SECRETS = "/etc/harbor/secrets/sites"


def harbor_token_site(header):
    """(site, environment) of the site whose VNS.Harbor token this is (harbor/umbraco/backoffice.py), or None"""
    if not header.startswith("Bearer ") or len(header) > 200:
        return None
    token = header[len("Bearer "):].strip()
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        return None
    for path in glob.glob(os.path.join(HARBOR_SECRETS, "*", "connection", "*.json")):
        try:
            with open(path, encoding="utf-8") as stream:
                known = json.load(stream).get("token", "")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(known, str) and known and hmac.compare_digest(known, token):
            return os.path.basename(os.path.dirname(os.path.dirname(path))), os.path.splitext(os.path.basename(path))[0]
    return None


HARBOR_NONCE = re.compile(r"[0-9a-f]{32,64}")


def harbor_signature(token, nonce, body):
    """Harbor's signature of an answer to a site (X-Harbor-Signature): HMAC-SHA256 with the site's own token, over the
    nonce it sent and the answer's bytes, so the package takes only what Harbor itself answered to that very request,
    never a page from elsewhere (a redirect, a proxy's error) or an earlier answer"""
    return hmac.new(token.encode(), nonce.encode() + b"\n" + body, hashlib.sha256).hexdigest()


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


MASTER_TOKEN = "/etc/harbor/secrets/master-token"
# On a member: the master it belongs to ({name, address, joined}), written by the master when it joins it
MEMBERSHIP = "/var/lib/harbor/master.json"


def member_of():
    """The master this server is a member of: {name, address}, or None"""
    try:
        with open(MEMBERSHIP, encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and found.get("address") else None


def users_from_master():
    """On a member, users are made on the master: only its own calls change them here"""
    master = member_of()
    if master and not g.get("from_master"):
        abort(403, f"Users are made on {master.get('name') or 'the master'} ({master['address']}), as this server is its member.")


@app.route("/api/membership/users", methods=["PUT"])
def api_membership_users():
    """(On a member) the master's users that have something here, as the master sends them: each with what it may here,
    checked against this server's own sites and connections. Those it sent before and no longer sends go. Its users
    log in on the master; an administrator also here (with the master's password), should the master be down"""
    if not g.get("from_master") or not access.is_admin(me()):
        abort(403, "Only the master sends its users.")
    body = request.get_json(silent=True) or {}
    given = body.get("users")
    if not isinstance(given, list) or len(given) > 2000:
        return error("Expected the users.")
    # Each server's colour as the master gives it: this page shows them as the master's does (server_tones)
    tones = body.get("server_tones")
    if isinstance(tones, dict) and len(tones) <= 1000:
        kept_tones = {str(name): slot for name, slot in tones.items() if isinstance(slot, int) and not isinstance(slot, bool)
                      and 0 <= slot < 1000 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}", str(name))}
        if kept_tones:
            with CONFIG_LOCK:
                cfg["master_server_tones"] = kept_tones
                save_config()
    skipped = []
    with CONFIG_LOCK:
        users = cfg.setdefault("users", [])
        own = {user["username"].lower() for user in users if not user.get("from_master")}
        kept = {user["id"]: user for user in users if user.get("from_master")}
        sent = []
        for data in given:
            if not isinstance(data, dict) or not re.fullmatch(r"u_[0-9a-f]{6,32}", str(data.get("id", ""))):
                continue
            if str(data.get("username", "")).lower() in own:
                # One of this server's own users has the name: kept, and said
                skipped.append(str(data.get("username")))
                continue
            try:
                user = access.clean(data, kept.get(data["id"]), sites=site_environments(), connections=sql_connection_ids())
            except ValueError as exc:
                skipped.append(f"{data.get('username')}: {exc}")
                continue
            user["id"] = data["id"]
            user["from_master"] = True
            user["version"] = int(data.get("version") or 1)
            user["password_hash"] = str(data.get("password_hash") or "") if user["role"] == "admin" else ""
            # An administrator's two-step sign-in, as the master has it (its app, email and recovery codes): asked here
            # too when they sign in on this server
            user["two_factor"] = _two_factor.from_master(data.get("two_factor"), (kept.get(data["id"]) or {}).get("two_factor")) if user["role"] == "admin" else {}
            sent.append(user)
        cfg["users"] = [user for user in users if not user.get("from_master")] + sent
        save_config()
    linux_users_changed()
    audit(f"The master sent {len(sent)} user{'' if len(sent) == 1 else 's'}" + (f"; kept out: {', '.join(skipped)}" if skipped else ""))
    return jsonify(users=len(sent), skipped=skipped)


# What one of a joining server's own users may be given on its own: imported (unlocked), merged into the user of its
# name on the master, locked or deleted there, or left there as it is
OWN_USER_EACH = ("import", "merge", "admin", "lock", "delete", "leave")
# A server's own users (made on it, not sent by a master), as it joins a master: imported there, locked or deleted.
# Asked by the master only (harbor master call): what it reads of them goes to its own admin, never to a page
OWN_USER_ACTIONS = ("lock", "delete")


def own_users():
    return [user for user in cfg.get("users", []) if isinstance(user, dict) and not user.get("from_master")]


@app.route("/api/membership/own-users", methods=["GET", "POST"])
def api_membership_own_users():
    """(Asked by a master) this server's own users: GET, each as the master imports it (its login, its two-step sign-in
    but its passkeys, which are bound to this address, and what it may here); POST {action: lock|delete, ids}, those
    locked or deleted here, their Linux users with them"""
    if not g.get("from_master") or not access.is_admin(me()):
        abort(403, "Only a master asks for a server's own users.")
    if request.method == "GET":
        found = []
        for user in own_users():
            factors = user.get("two_factor") or {}
            found.append({**{key: user[key] for key in ("id", "username", "name", "email", "role", "disabled", "require_two_factor", "password_hash") if key in user},
                          "two_factor": {key: factors[key] for key in ("totp", "email", "recovery") if factors.get(key)},
                          "access": {key: user[key] for key in access.SERVER_PARTS if key in user}})
        return jsonify(users=found)
    data = request.get_json(silent=True) or {}
    action, ids = data.get("action"), data.get("ids")
    if action not in OWN_USER_ACTIONS or not isinstance(ids, list):
        return error("Choose lock or delete, and the users.")
    done = []
    with CONFIG_LOCK:
        users = cfg.setdefault("users", [])
        for user in [item for item in own_users() if item.get("id") in ids]:
            if action == "delete":
                users.remove(user)
            else:
                user["disabled"] = True
                user["version"] = int(user.get("version") or 1) + 1
            done.append(user["username"])
        if done:
            save_config()
    if done:
        linux_users_changed()
        audit(f"Joining a master: {'deleted' if action == 'delete' else 'locked'} {', '.join(done)}")
    return jsonify(done=done)


def member_own_users(name, member=False):
    """A server's own users, as it answers the master: [{id, username, …, access}] (member: it is one already)"""
    from harbor.core.system import System, Stop
    from harbor.server import master, servers
    system = System()
    try:
        entry = master.members(system).get(name) if member else servers.server(system, name)
        if not entry:
            raise ValueError(f"{name} is not a member.")
        answer = master.ask(system, name, entry, "GET", "/api/membership/own-users")
    except Stop as exc:
        raise ValueError(str(exc)) from None
    if answer.get("status") == 404:
        raise ValueError(f"{name} runs a Harbor that cannot say its own users: update it (Servers, Update) first.")
    if answer.get("status") != 200:
        raise ValueError(f"{name} did not say its own users: {(answer.get('body') or {}).get('error') or answer.get('status')}")
    return [item for item in (answer.get("body") or {}).get("users") or [] if isinstance(item, dict) and item.get("username")], system, entry


@app.route("/api/servers/<name>/own-users")
def api_server_own_users(name):
    """(A master's administrator, before Make member) the server's own users, as the dialog lists them"""
    require_admin()
    if member_of():
        return error("This server is a member of a master: only the master makes members.")
    try:
        found, _system, _entry = member_own_users(name)
    except ValueError as exc:
        return error(str(exc), 502)
    def here(username):
        """The role of the user here of the name (root's is an administrator's), or "" for none"""
        if username == cfg.get("user"):
            return "admin"
        same = next((user for user in cfg.get("users", []) if user.get("username", "").lower() == username.lower()), None)
        return (same.get("role") or "user") if same else ""
    return jsonify(users=[{"id": item.get("id", ""), "username": item["username"], "name": item.get("name", ""), "role": item.get("role", "user"),
                           "disabled": bool(item.get("disabled")), "taken": access.taken(cfg, item["username"]), "here_role": here(item["username"])}
                          for item in found])


def import_own_user(item, member, admin=False):
    """One of a member's own users made a user here, with what it may there (under servers): one of the same name
    here is the same person, given that access on the member and keeping their own login. An administrator there
    merged into a user here: made an administrator here (admin), or kept a user, given nothing there yet. (said, user id)"""
    username = item["username"]
    same = next((user for user in cfg.get("users", []) if user.get("username", "").lower() == username.lower()), None)
    if username == cfg.get("user") or same and access.is_admin(same):
        return f"{username} is here already, with access everywhere", None
    parts = item.get("access") or {}
    if same:
        same["version"] = int(same.get("version") or 1) + 1
        if admin:
            # An administrator everywhere: what they had per server is an administrator's anyway
            same["role"] = "admin"
            same["require_two_factor"] = True
            return f"{username} is here already: made an administrator, as they were on {member}", same["id"]
        servers_now = dict(same.get("servers") or {})
        servers_now[member] = {} if item.get("role") == "admin" else parts
        same["servers"] = access.clean_servers(servers_now)
        if item.get("role") == "admin":
            return f"{username} is here already, a user: given nothing on {member} yet, where they were an administrator", same["id"]
        return f"{username} is here already: given their access on {member}", same["id"]
    # Imported, they sign in here: one locked there is open here (it was chosen to be imported). An administrator there
    # is one here (of every server) only when that was chosen for them (admin); imported, a user, given nothing there yet
    there_admin = item.get("role") == "admin"
    user = access.clean({"username": username, "name": item.get("name", ""), "email": item.get("email", ""), "role": "admin" if admin else "user",
                         "disabled": False, "require_two_factor": admin or bool(item.get("require_two_factor")),
                         "servers": {} if admin else {member: {} if there_admin else parts}})
    if re.fullmatch(r"u_[0-9a-f]{6,32}", str(item.get("id", ""))) and not any(other.get("id") == item["id"] for other in cfg.get("users", [])):
        user["id"] = item["id"]
    hosts_nothing(user)
    user["password_hash"] = str(item.get("password_hash") or "")
    user["two_factor"] = _two_factor.from_master(item.get("two_factor"))
    user["created_by"] = me()["id"]
    cfg.setdefault("users", []).append(user)
    if admin:
        return f"{username} imported, an administrator", user["id"]
    if there_admin:
        return f"{username} imported, a user: given nothing on {member} yet, where they were an administrator", user["id"]
    return f"{username} imported", user["id"]


@app.route("/api/master/own-users", methods=["POST"])
def api_master_own_users():
    """(On a master, as a server joins: harbor servers join --own-users) its own users handled: {member, action:
    import|lock|delete for them all, users: {id: import|merge|admin|lock|delete|leave} for one otherwise}. Imported (or merged
    into the user of its name here) they are deleted there, so they sign in here. What was done, a line each"""
    require_admin()
    data = request.get_json(silent=True) or {}
    member, action, each = data.get("member"), data.get("action"), data.get("users") or {}
    if member not in member_names() or action not in ("import", "lock", "delete") or not isinstance(each, dict) \
            or any(value not in OWN_USER_EACH for value in each.values()):
        return error("Choose a member, and import, lock or delete.")
    try:
        found, system, entry = member_own_users(member, member=True)
    except ValueError as exc:
        return error(str(exc), 502)
    if not found:
        return jsonify(said=[])
    # Each its own choice where one was made, else the one for them all; imported, one of a name here is merged
    plan = {item["id"]: each.get(item["id"], action) for item in found if item.get("id")}
    said = []
    taken = [item for item in found if plan.get(item.get("id")) in ("import", "merge", "admin")]
    if taken:
        with CONFIG_LOCK:
            for item in taken:
                said.append(import_own_user(item, member, admin=plan[item["id"]] == "admin")[0])
            save_config()
        linux_users_changed()
        audit(f"Imported the own users of {member}: " + "; ".join(said))
    from harbor.core.system import Stop
    from harbor.server import master
    for kind, picked in (("delete", ("import", "merge", "admin", "delete")), ("lock", ("lock",))):
        ids = [user_id for user_id, chosen in plan.items() if chosen in picked]
        if not ids:
            continue
        try:
            answer = master.ask(system, member, entry, "POST", "/api/membership/own-users", body={"action": kind, "ids": ids})
        except Stop as exc:
            return error(f"{member} did not take it: {exc}", 502)
        if answer.get("status") != 200:
            return error(f"{member} did not take it: {(answer.get('body') or {}).get('error') or answer.get('status')}", 502)
        names = [item["username"] for item in found if plan.get(item.get("id")) in picked and plan.get(item.get("id")) not in ("import", "merge", "admin")]
        if names:
            said.append(f"{'Locked' if kind == 'lock' else 'Deleted'} on {member}: {', '.join(names)}")
    left = [item["username"] for item in found if plan.get(item.get("id")) == "leave"]
    if left:
        said.append(f"Left on {member} as they are: {', '.join(left)}")
    if taken:
        said.append(f"Imported, they no longer sign in on {member}")
        pushed = pushed_said(push_master_users())
        if pushed:
            said.append(f"Not all sent to the members: {pushed}")
    return jsonify(said=said)


def left_master():
    """(On a member that leaves its master) the master's users go, their Linux users with them: they log in on the
    master, and have nothing here now. Its administrators stay only where this server has no administrator of its own,
    as its own then, so it is never left with no one to log in. What the master set (notifications kept or not) goes
    too. The names of the users taken away."""
    with CONFIG_LOCK:
        users = cfg.setdefault("users", [])
        own_admin = any(access.is_admin(user) and not user.get("from_master") for user in users)
        kept, gone = [], []
        for user in users:
            if not user.get("from_master"):
                kept.append(user)
            elif access.is_admin(user) and not own_admin and user.get("password_hash"):
                kept.append({key: value for key, value in user.items() if key != "from_master"})
            else:
                gone.append(user.get("username") or user.get("id"))
        cfg["users"] = kept
        save_config()
    try:
        os.remove(NOTIFICATIONS_OWN)
    except FileNotFoundError:
        pass
    linux_users_changed()
    return gone


@app.route("/api/master/forget-member", methods=["POST"])
def api_master_forget_member():
    """(On a master) a member that left or is removed: its access is taken off every user and template, so no one is
    said to have something there, and nothing is sent there again"""
    require_admin()
    name = str((request.get_json(silent=True) or {}).get("member") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", name):
        return error("Not a server.")
    changed = 0
    with CONFIG_LOCK:
        for item in [*cfg.get("users", []), *[template.get("access") or {} for template in cfg.get("user_templates", [])]]:
            servers = item.get("servers")
            if isinstance(servers, dict) and name in servers:
                del servers[name]
                changed += 1
        if changed:
            save_config()
    audit(f"{name} is no longer a member: its access taken off {changed} user{'' if changed == 1 else 's'} and template{'' if changed == 1 else 's'}")
    return jsonify(changed=changed)


@app.route("/api/membership", methods=["GET", "PUT", "DELETE"])
def api_membership():
    """(On a member) the master it belongs to: set by the master when it joins it (PUT), taken away when it leaves"""
    require_admin()
    if request.method != "GET":
        if not g.get("from_master"):
            abort(403, "Only the master makes this server its member.")
        if request.method == "DELETE":
            try:
                os.remove(MEMBERSHIP)
            except FileNotFoundError:
                pass
            gone = left_master()
            audit("Left the master: users are made here again" + (f"; its users taken away: {', '.join(gone)}" if gone else ""))
        else:
            data = request.get_json(silent=True) or {}
            name, address = str(data.get("name") or "")[:80], str(data.get("address") or "")[:300]
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?/?", address):
                return error("The master's address starts with https://")
            os.makedirs(os.path.dirname(MEMBERSHIP), exist_ok=True)
            with open(MEMBERSHIP, "w", encoding="utf-8") as stream:
                json.dump({"name": name, "address": address.rstrip("/"), "joined": int(time.time())}, stream)
            audit(f"Joined the master {name} ({address}): users are made there")
    return jsonify(member_of=member_of())


def master_call():
    """Whether this request is the master's (harbor master call, run here over SSH by the master): from this server
    itself, not through Apache (which adds X-Forwarded-For), with the token only root here can read"""
    sent = request.headers.get("X-Harbor-Master", "")
    if not sent or request.remote_addr not in ("127.0.0.1", "::1") or request.headers.get("X-Forwarded-For"):
        return False
    try:
        with open(MASTER_TOKEN, encoding="utf-8") as stream:
            expected = stream.read().strip()
    except OSError:
        return False
    return len(expected) >= 32 and hmac.compare_digest(sent, expected)


@app.before_request
def protect():
    # An AI chat's Harbor tools (its MCP server, harbor-ai): as the user who started it, with its key, from this server
    # only. A site's AI to its own site's tasks (ai_token_allows); Solution AI, an administrator's, to all of Harbor's API
    # they may use, but its own chats and keys (ai_key_reaches)
    if request.path.startswith(AI_CLAUDE_PREFIX):
        # Claude Code of a chat on Harbor's Claude (ANTHROPIC_BASE_URL here): its chat's key, as Claude sends a token
        sent = request.headers.get("Authorization", "").removeprefix("Bearer ").strip() or request.headers.get("X-Api-Key", "")
        key = AI_TOKENS.get(sent) or {}
        user = access.find(cfg, key.get("user")) if key.get("user") else None
        if (not key.get("claude") or user is None or not access.ai_harbor(user) or request.remote_addr not in ("127.0.0.1", "::1")
                or request.headers.get("X-Forwarded-For")):
            return jsonify(type="error", error={"type": "authentication_error", "message": "Not a key Harbor gave its AI"}), 401
        g.user = user
        g.ai_claude = True
        return None
    if request.headers.get("X-Harbor-AI") is not None:
        # As that user, so Harbor's own checks decide what it may (what they may not do, it may not either)
        key = AI_TOKENS.get(request.headers.get("X-Harbor-AI", "")) or {}
        user = access.find(cfg, key.get("user")) if key.get("user") else None
        if (user is None or request.remote_addr not in ("127.0.0.1", "::1")
                or request.headers.get("X-Forwarded-For") or not ai_key_reaches(key, user)):
            return jsonify(error="Not a key Harbor gave its AI, or not for this"), 401
        g.user = user
        g.from_ai = True
        return None
    # The master asking a member (phase 13): as root here, no session or CSRF token, its token instead
    if request.headers.get("X-Harbor-Master") is not None:
        if not master_call():
            return jsonify(error="Not the master"), 401
        g.from_master = True
        # For one of its users (the master sends them here): as that user, so what they may here decides
        acting = request.headers.get("X-Harbor-As", "")
        if acting:
            user = access.find(cfg, acting)
            if user is None or not user.get("from_master"):
                return jsonify(error="Not a user the master gave this server"), 403
            g.user = user
        else:
            g.user = access.root_user(cfg)
        return None
    # An address blocked for failing to sign in too often: nothing here answers it but the page that says so, until an
    # administrator opens it again (its CSS too, so the page looks as the sign-in page does)
    if not request.path.startswith("/static/") and login_locked(client_ip()):
        if request.path.startswith(("/api/", "/ws/")):
            return jsonify(error="This address is blocked after too many failed sign-ins. Ask an administrator to open it again."), 403
        by_hand = bool((blocked_ips().get(client_ip()) or {}).get("by"))
        # Blocked by hand: what the admin site's Blocking says those kept out get (after failed sign-ins, always the
        # page that says so)
        if by_hand and access_rules()["response"] != "page":
            return kept_out_answer()
        return render_template("login.html", csrf="", mode="blocked", address=client_ip(), by_hand=by_hand, **sign_in_page()), 403
    # A country or region kept out (Settings, Blocking), but for an address always let in
    refused = "" if request.path.startswith("/static/") or never_blocked(client_ip()) else country_refused(client_ip())
    if refused:
        where = next((item["name"] for item in _geoip.countries() if item["code"] == refused), _geoip.CONTINENTS.get(refused, refused))
        if request.path.startswith(("/api/", "/ws/")):
            return jsonify(error=f"Harbor is not open to addresses in {where}."), 403
        if access_rules()["response"] != "page":
            return kept_out_answer()
        return render_template("login.html", csrf="", mode="blocked", address=client_ip(), country=where, **sign_in_page()), 403
    # The VNS.Harbor package in a site: its own token, no session (harbor_api below)
    if request.path.startswith("/api/harbor/v1/"):
        g.harbor_site = harbor_token_site(request.headers.get("Authorization", ""))
        if g.harbor_site is None:
            return jsonify(error="Not a site Harbor knows"), 401
        g.harbor_token = request.headers["Authorization"][len("Bearer "):].strip()
        return None
    # A publish from a machine without SSH: a user's publish token, no session (publish_api below)
    if request.path.startswith("/api/publish/"):
        user_id = _publish_tokens.user_for(request.headers.get("Authorization", ""))
        g.user = access.find(cfg, user_id) if user_id else None
        if g.user is None:
            return jsonify(error="Not a publish token Harbor knows. Make one with Publish from your machine on the site in Harbor."), 401
        return None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
        expected = session.get("csrf", "")
        if not (expected and hmac.compare_digest(sent, expected)):
            # A sign-in page left open past the session's idle timeout, or one from before a sign-in in another tab,
            # sends a token the session no longer has. A form sent from this site's own page is no forgery: the
            # browser says so in Sec-Fetch-Site, which no other site can set. Any other gets a fresh sign-in page.
            if request.path in ("/login", "/forgot", "/reset"):
                if request.headers.get("Sec-Fetch-Site") != "same-origin":
                    session.clear()
                    return render_template("login.html", csrf=csrf_token(), error="The sign-in page had expired. Sign in again.", **sign_in_page()), 400
            elif request.path.startswith("/login/"):
                # The second step's page (or a passkey's call from a sign-in page) left open past its session: the
                # sign-in starts again; never a step given without the password before it in the same session
                session.clear()
                if request.is_json:
                    return jsonify(error="The sign-in page had expired. Reload it and sign in again."), 401
                session["login_said"] = "The sign-in page had expired. Sign in again."
                return redirect("/login")
            elif request.path == "/logout" and not session.get("uid"):
                return redirect("/login")
            elif not expected:
                # The session ran out: back to the sign-in page, as for any request without one
                session.clear()
                return jsonify(error="Not logged in"), 401
            else:
                return jsonify(error="Invalid CSRF token"), 403
    if request.path.startswith("/ws/") and urlparse(request.headers.get("Origin", "")).netloc != request.headers.get("Host", ""):
        return jsonify(error="Bad origin"), 403
    # An export's zip, by its link's secret (Settings, Export): what a customer is sent, without a login
    # The second step after the password, and a passkey's sign-in, check the session themselves (pending_user)
    public = request.path in ("/login", "/forgot", "/reset") or request.path.startswith("/login/") or request.path.startswith("/static/") or request.path.startswith("/download/") and request.method in ("GET", "HEAD")
    g.user = session_user()
    if not public and g.user is None:
        session.clear()
        if request.path.startswith("/api/") or request.path.startswith("/ws/"):
            return jsonify(error="Not logged in"), 401
        # Sent here from an address Harbor took over (?from=): the sign-in page is told so too
        came = request.args.get("from", "")
        return redirect("/login" + (f"?from={urllib.parse.quote(came)}" if re.fullmatch(r"[A-Za-z0-9.-]{1,253}", came) else ""))


def session_user():
    """The user of this session, or None when it has none, or its user was removed, disabled or given a new
    password since (each of those changes the user's version, which the session keeps)"""
    user_id = session.get("uid")
    if user_id is None and session.get("user") and session.get("user") == cfg.get("user"):
        user_id = access.ROOT  # a session from before there were more users
    user = access.find(cfg, user_id) if user_id else None
    if user is None or user.get("id") != access.ROOT and session.get("version") != user.get("version", 1):
        return None
    return user


def me():
    return getattr(g, "user", None) or session_user()


def is_admin():
    return access.is_admin(me())


def require_admin():
    if not is_admin():
        abort(403, "Only an administrator can do this.")


def require_site(site, env, action):
    """Stop the request unless the user may do action on this environment of the site"""
    if not access.can(me(), site, env, action):
        abort(403, "You do not have access to do this here.")


@app.after_request
def headers(response):
    # An answer to the VNS.Harbor package, signed for the nonce it sent (harbor_signature)
    nonce = request.headers.get("X-Harbor-Nonce", "")
    if g.get("harbor_token") and HARBOR_NONCE.fullmatch(nonce) and not response.direct_passthrough:
        response.headers["X-Harbor-Signature"] = harbor_signature(g.harbor_token, nonce, response.get_data())
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if response.headers.pop("X-Harbor-Preview", None):
        # A picture or PDF shown in the file browser's preview: framed by the admin only, and nothing of it runs
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"
        response.headers["Cache-Control"] = "no-store"
        return response
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; "
        "worker-src 'self' blob:; connect-src 'self' ws: wss:; frame-ancestors 'none'"
    )
    if not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.after_request
def past_cloudflare(response):
    """An API's 502 or 504 (another server, mailcow or Cloudflare refused or did not answer) sent as 424 when the admin
    is behind Cloudflare's proxy: Cloudflare puts its own page in place of the body of either, and the page then reads
    no error of its own and says the admin site is starting"""
    if response.status_code in (502, 504) and request.path.startswith("/api/") and request.headers.get("CF-Ray"):
        response.status_code = 424
    return response


@app.context_processor
def asset_version():
    """A version in the address of app.js and style.css that changes with them, so a browser never keeps an old copy"""
    static = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    try:
        version = max(int(os.path.getmtime(os.path.join(static, name))) for name in ("app.js", "style.css"))
    except OSError:
        version = 0
    return {"asset_version": version}


# ---- the sign-in page: where it was before (an address Harbor took over), and a forgotten password

RESET_LINKS = os.path.join(DATA, "password-resets.json")
# When each user last signed in: kept apart from the config, which is not written at every sign-in
LOGINS = os.path.join(DATA, "logins.json")
LOGINS_LOCK = threading.Lock()


def last_logins():
    """{user id: when they last signed in (seconds)}"""
    try:
        found = json.loads(Path(LOGINS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {key: value for key, value in found.items() if isinstance(value, (int, float))} if isinstance(found, dict) else {}


def note_login(user_id):
    """A sign-in noted for the user's card (Users): a failure to write it never stops the sign-in"""
    try:
        with LOGINS_LOCK:
            logins = last_logins()
            logins[user_id] = int(time.time())
            temporary = f"{LOGINS}.{os.getpid()}"
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(logins, stream)
            os.replace(temporary, LOGINS)
    except OSError:
        app.logger.exception("Could not note the sign-in")
RESET_ASKED = {}
RESET_PER_IP = 5           # asked from one address in WINDOW
RESET_PER_USER = 3         # mails to one user in an hour


def moved_from():
    """The addresses Harbor took over: those given in Settings (General, Sign-in), and the admin site's own aliases (an
    old address pointed at Harbor, as account.vns.dk). One who comes from them is told to set a new password"""
    given = [host for host in cfg.get("moved_from", []) if isinstance(host, str)]
    return given + [host for host in admin_aliases() if host not in given]


def admin_aliases():
    """The admin site's other names in Apache (ServerAlias): not its own"""
    if not ADMIN_SITE:
        return []
    try:
        with open(f"/etc/apache2/sites-available/{ADMIN_SITE}.conf", encoding="utf-8") as stream:
            text = stream.read()
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0].lower() == "serveralias":
            found.extend(host.lower() for host in parts[1:] if re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) and host.lower() != ADMIN_SITE.lower())
    return list(dict.fromkeys(found))


def came_from_moved():
    """The address Harbor took over that this visit came from: it is that address (a binding), it was sent here from it
    (?from=, as a redirect is best made, since a browser seldom says where it came from), or a page there linked here"""
    hosts = {host.lower() for host in moved_from()}
    for host in ((request.host or "").split(":")[0], request.args.get("from", ""), urlparse(request.referrer or "").hostname or ""):
        if host and host.lower() in hosts:
            return host.lower()
    # Sent on by a redirect (?from=) from another name under Harbor's own domain (account.example.com to
    # harbor.example.com): that is an address it took over, though none is given in Settings
    came = request.args.get("from", "").lower()
    if ADMIN_SITE and came != ADMIN_SITE.lower() and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", came) and "." in ADMIN_SITE:
        domain = ".".join(ADMIN_SITE.lower().split(".")[-2:])
        if came.endswith("." + domain):
            return came
    return ""


def can_mail():
    return bool(_keep_alive_module.report.load_mail().get("host"))


def sign_in_page():
    """What every sign-in page has: whether Forgot password can be offered (a mail server to send the link)"""
    return {"forgot": can_mail()}


def reset_allowed(ip, user_id):
    """A forgotten password may be asked for: not too often from one address, nor mailed too often to one user"""
    now = time.time()
    with FAIL_LOCK:
        asked = RESET_ASKED.setdefault(ip, [])
        asked[:] = [when for when in asked if now - when < WINDOW]
        asked.append(now)
        if len(asked) > RESET_PER_IP:
            return False
        if user_id:
            mailed = RESET_ASKED.setdefault("user:" + user_id, [])
            mailed[:] = [when for when in mailed if now - when < 3600]
            if len(mailed) >= RESET_PER_USER:
                return False
            mailed.append(now)
    return True


def reset_link(token):
    """The link in the mail: to Harbor's own address, never one taken from the request (a forged Host header)"""
    return f"https://{ADMIN_SITE}/reset?token={token}" if ADMIN_SITE else f"{request.host_url.rstrip('/')}/reset?token={token}"


@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    """Forgot password: a link mailed to the user to set a new one. The answer is the same whether the user exists or
    not, so it cannot be used to find out who has an account"""
    said = ""
    error = ""
    if request.method == "POST":
        if not can_mail():
            error = "Harbor cannot send mail yet: ask an administrator to set a new password for you."
        else:
            asked = request.form.get("username", "")
            user = access.for_reset(cfg, asked)
            to = access.mail_of(user) if user else ""
            if reset_allowed(client_ip(), user["id"] if user and to else None) and user and to:
                token = _password_reset.make(RESET_LINKS, user["id"])
                link = reset_link(token)
                host = ADMIN_SITE or request.host
                body = (f"Someone asked to set a new password for {user['username']} on Harbor ({host}).\n\n"
                        f"Open this link to choose a new password. It works once, within {_password_reset.TRY_MINUTES} minutes:\n{link}\n\n"
                        "If it was not you, do nothing: your password stays as it is, and the link runs out by itself.\n")
                try:
                    _keep_alive_module.report.send(_keep_alive_module.report.load_mail(), [to], "Set a new password for Harbor", body,
                                                   html=_keep_alive_module.report.reset_mail_html(host, user["username"], link, _password_reset.TRY_MINUTES))
                    audit(f"Mailed a link to set a new password to {user['username']}")
                except Exception:  # noqa: BLE001  (smtplib, ssl and socket each have their own: logged, the answer is the same)
                    app.logger.exception("Could not mail the password link")
            time.sleep(1)
            said = (f"If there is an account with that username or email, a link to set a new password is on its way to its email. "
                    f"It works once, within {_password_reset.TRY_MINUTES} minutes.")
    return render_template("login.html", csrf=csrf_token(), mode="forgot", said=said, error=error, **sign_in_page())


@app.route("/reset", methods=["GET", "POST"])
def reset_password():
    """The link from the mail: a new password, twice. The link's secret goes from the address into the session at once,
    so it is not left in the browser's history"""
    token = request.args.get("token")
    if token:
        session["reset_token"] = token
        return redirect("/reset")
    token = session.get("reset_token", "")
    user_id = _password_reset.peek(RESET_LINKS, token)
    user = access.find(cfg, user_id) if user_id else None
    if user is None or user.get("disabled") or user.get("id") == access.ROOT:
        session.pop("reset_token", None)
        return render_template("login.html", csrf=csrf_token(), mode="reset", expired=True, **sign_in_page())
    error = ""
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < 12 or len(password) > 128:
            error = "The password must be 12 to 128 characters."
        elif password != request.form.get("again", ""):
            error = "The two passwords are not the same."
        elif _password_reset.use(RESET_LINKS, token) != user["id"]:
            session.pop("reset_token", None)
            return render_template("login.html", csrf=csrf_token(), mode="reset", expired=True, **sign_in_page())
        else:
            with CONFIG_LOCK:
                user = access.find(cfg, user_id)
                user["password_hash"] = generate_password_hash(password)
                # Every session they had ends: whoever had their old password is out
                user["version"] = user.get("version", 1) + 1
                save_config()
            linux_users_changed()
            audit(f"{user['username']} set a new password from a mailed link")
            session.clear()
            session["login_said"] = "Your new password is set. Sign in with it."
            return redirect("/login")
    return render_template("login.html", csrf=csrf_token(), mode="reset", username=user["username"], error=error, **sign_in_page())


@app.route("/login", methods=["GET", "POST"])
def login():
    """Sign in a step at a time: the username first, then what the account signs in with (its passkey, or the
    password), then a second step when it has one. A name not known gets the password's step, as an account without
    a passkey does, so the page does not tell which names exist"""
    error = ""
    came = request.args.get("from", "")
    again = f"?from={urllib.parse.quote(came)}" if re.fullmatch(r"[A-Za-z0-9.-]{1,253}", came) else ""
    if request.args.get("change"):
        session.pop("sign_in_name", None)
        return redirect("/login" + again)
    if request.method == "POST" and "password" not in request.form:
        # The first step: the name, kept for the next (in the session's cookie: it is no secret)
        name = request.form.get("username", "").strip()
        if not name or len(name) > 254:
            error = "Type your username."
        else:
            session["sign_in_name"] = name
            return redirect("/login" + again)
    elif request.method == "POST":
        ip = client_ip()
        if login_locked(ip):
            error = "Too many failed attempts. Try again later."
        else:
            found = access.by_username(cfg, request.form.get("username", "") or session.get("sign_in_name", ""))
            # The same work whether the name exists or not, so a wrong name cannot be told from a wrong password
            password_hash = found[1] if found else cfg["password_hash"]
            password_ok = check_password_hash(password_hash, request.form.get("password", "")) and found is not None
            if password_ok:
                user = access.find(cfg, found[0])
                offered = _two_factor.methods(factors_of(found[0]))
                # A second step to go, or one to set up first (Settings, Users: required of this user)
                if offered or two_factor_required(user):
                    session.clear()
                    session["pending"] = {"uid": found[0], "version": user.get("version", 1), "at": time.time(), "key": secrets.token_hex(16)}
                    csrf_token()
                    return redirect("/login/second" if offered else "/login/setup")
                start_session(found[0])
                return redirect("/")
            record_failure(ip, request.form.get("username", "") or session.get("sign_in_name", ""))
            time.sleep(1)
            error = "Wrong password." if session.get("sign_in_name") else "Wrong username or password."
    name = session.get("sign_in_name", "")
    step = ""
    if name:
        step = "passkey" if passkeys_ready() and named_passkeys(name) and request.args.get("step") != "password" and not error else "password"
    return render_template("login.html", csrf=csrf_token(), error=error, said=session.pop("login_said", ""), moved=came_from_moved(),
                           passkeys=passkeys_ready(), step=step, username=name, again=again, **sign_in_page()), (429 if "Too many" in error else 200)


def named_passkeys(name):
    """The passkeys for this address of the account with this username: none for a name not known"""
    found = access.by_username(cfg, name)
    if not found or access.find(cfg, found[0]) is None:
        return []
    rp_id = passkey_site()[0]
    return [item for item in factors_of(found[0]).get("passkeys") or [] if item.get("rp_id") == rp_id]


# ---- two-step sign-in (lib/two_factor.py): a passkey alone, or the password and a code (app, email or recovery)

# Kept in the admin's data too (root only): a code mailed just before an update's restart still works after it
TWO_FACTOR_PENDING = _two_factor.Pending(os.path.join(DATA, "two-factor-pending.json"))
# How long after the password the second step may be given
PENDING_MINUTES = 10
# A code mailed at most this often, and this many times, for one sign-in
MAIL_EVERY = 30
MAIL_TIMES = 5


def factors_of(user_id):
    """A user's two-step methods as kept, to read or change under CONFIG_LOCK (root's in the config itself); {} for a
    user that is not there"""
    if user_id == access.ROOT:
        return cfg.setdefault("two_factor", {})
    for user in cfg.get("users", []):
        if user.get("id") == user_id:
            return user.setdefault("two_factor", {})
    return {}


def passkeys_ready():
    """Whether passkeys can be used here: the webauthn package installed (the admin's requirements.txt)"""
    try:
        import webauthn  # noqa: F401
    except ImportError:
        return False
    return True


def passkey_site():
    """(rp_id, origin): a passkey is bound to the address the admin is opened on (Apache keeps the Host)"""
    host = (request.host or "").lower()
    return host.split(":")[0], f"https://{host}"


def start_session(user_id):
    """Signed in: a new session for the user, its failures forgotten"""
    user = access.find(cfg, user_id)
    ip = client_ip()
    session.clear()
    session.permanent = True
    session["uid"] = user_id
    session["user"] = user["username"]
    session["version"] = user.get("version", 1)
    csrf_token()
    with FAIL_LOCK:
        FAILS.pop(ip, None)
    note_login(user_id)


def pending_user():
    """The user who gave their password and has the second step to go (or a method to set up): None when there is
    none, it ran out, or the user was changed since"""
    pending = session.get("pending") or {}
    if not pending or time.time() - float(pending.get("at") or 0) > PENDING_MINUTES * 60:
        return None
    user = access.find(cfg, pending.get("uid"))
    if user is None or (user["id"] != access.ROOT and user.get("version", 1) != pending.get("version")):
        return None
    return user


def masked_mail(address):
    """An address as the sign-in page shows it before the second step: m***@example.com"""
    local, _, domain = str(address or "").partition("@")
    return f"{local[:1]}***@{domain}" if domain else ""


def mail_code(user, code, purpose):
    """A code mailed to the user (to sign in, or to turn email codes on); raises when it cannot be sent"""
    to = access.mail_of(user)
    if not to or not can_mail():
        raise RuntimeError("Harbor cannot mail a code to this account.")
    host = ADMIN_SITE or request.host
    report = _keep_alive_module.report
    body = (f"Your code {purpose} for {user['username']} on Harbor ({host}):\n\n    {code}\n\n"
            f"It works for {_two_factor.EMAIL_MINUTES} minutes. If it was not you, someone has your password: change it under Profile in Harbor.\n")
    report.send(report.load_mail(), [to], f"{code} is your Harbor code", body,
                html=report.code_mail_html(host, user["username"], code, _two_factor.EMAIL_MINUTES, purpose))


def mail_pending_code(user, purpose):
    """A code mailed for the sign-in going on: "" when it went, else why not (too often, no mail)"""
    pending = session.get("pending") or {}
    mailed = [when for when in pending.get("mailed", []) if time.time() - when < PENDING_MINUTES * 60]
    if mailed and time.time() - mailed[-1] < MAIL_EVERY:
        return f"A code was mailed a moment ago. Wait {MAIL_EVERY} seconds before asking for another."
    if len(mailed) >= MAIL_TIMES:
        return "Enough codes were mailed for this sign-in. Sign in again."
    try:
        mail_code(user, TWO_FACTOR_PENDING.new_code("email:" + pending["key"]), purpose)
    except Exception:  # noqa: BLE001  (smtplib, ssl and socket each have their own: logged, said in a line)
        app.logger.exception("Could not mail a sign-in code")
        return "The code could not be mailed. Use another way, or ask an administrator."
    pending["mailed"] = mailed + [time.time()]
    session["pending"] = pending
    return ""


def find_passkey(credential, rp_id):
    """(user id, the passkey as kept) of a passkey of this address, of a user that may sign in; None when unknown"""
    owners = [(access.ROOT, cfg.get("two_factor") or {})] + [(user.get("id"), user.get("two_factor") or {}) for user in cfg.get("users", [])]
    for user_id, factors in owners:
        for passkey in factors.get("passkeys") or []:
            if passkey.get("id") == credential and passkey.get("rp_id") == rp_id and access.find(cfg, user_id) is not None:
                return user_id, passkey
    return None


def json_answer(text):
    """JSON as the webauthn package wrote it, answered as it is"""
    return app.response_class(text, mimetype="application/json")


def factors_changed(user_id):
    """After a user's methods changed: saved, and an administrator's sent to the master's members (their app, email
    and recovery codes), in the background so the page does not wait on them"""
    save_config()
    user = access.find(cfg, user_id)
    if user_id != access.ROOT and access.is_admin(user) and has_members():
        threading.Thread(target=push_master_users, daemon=True).start()


def add_method(user_id, kind, value):
    """A method turned on (totp, email, or a passkey added): the user's first gets recovery codes too, returned to
    be shown once (else None)"""
    with CONFIG_LOCK:
        factors = factors_of(user_id)
        if kind == "passkey":
            factors.setdefault("passkeys", []).append(value)
        else:
            factors[kind] = value
        codes = None
        if not (factors.get("recovery") or {}).get("hashes"):
            codes, hashes = _two_factor.new_recovery_codes()
            factors["recovery"] = {"hashes": hashes, "added": int(time.time())}
        factors_changed(user_id)
    return codes


def show_recovery(codes):
    """Recovery codes to be shown once on the sign-in page (/login/recovery): kept here, not in the session cookie"""
    if codes:
        key = secrets.token_hex(16)
        TWO_FACTOR_PENDING.new_challenge("recovery:" + key, codes)
        session["recovery_key"] = key


def finish_second(user, way):
    """The second step given: signed in, and said in the history when it was a recovery code"""
    if way == "recovery":
        left = len((factors_of(user["id"]).get("recovery") or {}).get("hashes") or [])
        audit(f"{user['username']} signed in with a recovery code ({left} left)")
    start_session(user["id"])


@app.route("/login/second", methods=["GET", "POST"])
def login_second():
    """The second step after the password: a passkey, the app's code, a mailed code, or a recovery code"""
    user = pending_user()
    if user is None:
        # Opened with no second step to go (another tab, the back button): one signed in stays so, else the sign-in
        if session_user() is not None:
            return redirect("/")
        session.pop("pending", None)
        session["login_said"] = "The second step ran out. Sign in again."
        return redirect("/login")
    factors = factors_of(user["id"])
    offered = _two_factor.methods(factors)
    if not offered:
        return redirect("/login/setup")
    pending = session["pending"]
    way = request.form.get("method") or request.args.get("method") or next((item for item in offered if item != "passkey" or passkeys_ready()), offered[0])
    error = said = ""
    status = 200
    if request.method == "POST":
        ip = client_ip()
        if login_locked(ip):
            error, status = "Too many failed attempts. Try again later.", 429
        elif request.form.get("send") == "email" and "email" in offered:
            way = "email"
            error = mail_pending_code(user, "to sign in")
            said = "" if error else f"A new code is on its way to {masked_mail(access.mail_of(user))}. It works for {_two_factor.EMAIL_MINUTES} minutes."
        else:
            code = request.form.get("code", "")
            right = False
            with CONFIG_LOCK:
                factors = factors_of(user["id"])
                # This sign-in's second step given already, by the same form sent twice at once (a password manager
                # sends it, and Enter too): in, as the first was, not refused because its code was just used
                if TWO_FACTOR_PENDING.peek("done:" + pending["key"]) == user["id"]:
                    right, way = True, "again"
                elif way == "totp" and "totp" in offered:
                    step = _two_factor.check_totp(factors.get("totp"), code)
                    if step:
                        factors["totp"]["last_step"] = step
                        right = True
                elif way == "email" and "email" in offered:
                    right = TWO_FACTOR_PENDING.check_code("email:" + pending["key"], code)
                elif way == "recovery":
                    right = _two_factor.use_recovery(factors.get("recovery"), code)
                if right and way in ("totp", "recovery"):
                    save_config()
                if right:
                    TWO_FACTOR_PENDING.mark("done:" + pending["key"], user["id"])
            if right:
                finish_second(user, way)
                return redirect("/")
            record_failure(ip, user["username"])
            time.sleep(1)
            error = "That code is not right, or it was used already." if way != "email" else "That code is not right, or it ran out. Ask for a new one."
    # Email chosen (or the way offered first): the code is mailed as the step is shown, once for this sign-in; a new
    # one only by Mail a new code
    if way == "email" and "email" in offered and not error and not said and not (session.get("pending") or {}).get("mailed"):
        error = mail_pending_code(user, "to sign in")
        said = "" if error else f"A code is on its way to {masked_mail(access.mail_of(user))}. It works for {_two_factor.EMAIL_MINUTES} minutes."
    return render_template("login.html", csrf=csrf_token(), mode="second", way=way, offered=offered, username=user["username"],
                           email=masked_mail(access.mail_of(user)), passkeys=passkeys_ready(), error=error, said=said,
                           recovery=bool((factors.get("recovery") or {}).get("hashes")), **sign_in_page()), status


@app.route("/login/setup", methods=["GET", "POST"])
def login_setup():
    """Two-step sign-in required (Settings, Users) of one who has none yet: one way set up here, after the password,
    before they are in. Then their recovery codes, once"""
    user = pending_user()
    if user is None:
        if session_user() is not None:
            return redirect("/")
        session.pop("pending", None)
        session["login_said"] = "Setting up the second step ran out. Sign in again."
        return redirect("/login")
    if _two_factor.methods(factors_of(user["id"])):
        return redirect("/login/second")
    pending = session["pending"]
    way = request.form.get("method") or request.args.get("method") or ""
    error = said = ""
    secret = ""
    can_email = bool(access.mail_of(user)) and can_mail()
    if request.method == "POST":
        ip = client_ip()
        if login_locked(ip):
            error = "Too many failed attempts. Try again later."
        elif way == "totp":
            # The secret is kept here while the code is typed, never in the session's cookie
            _, secret = TWO_FACTOR_PENDING.take_challenge("totp:" + pending["key"])
            code = request.form.get("code", "")
            if secret and code:
                step = _two_factor.check_totp({"secret": secret}, code)
                if step:
                    codes = add_method(user["id"], "totp", {"secret": secret, "added": int(time.time()), "last_step": step})
                    audit(f"{user['username']} set up an authenticator app at sign-in")
                    start_session(user["id"])
                    show_recovery(codes)
                    return redirect("/login/recovery")
                record_failure(ip, user["username"])
                error = "That code is not right. Type the one the app shows now."
            secret = secret or _two_factor.new_secret()
            TWO_FACTOR_PENDING.new_challenge("totp:" + pending["key"], secret)
        elif request.form.get("send") == "email" and can_email:
            way = "email"
            error = mail_pending_code(user, "to turn on email codes")
            said = "" if error else f"A code is on its way to {masked_mail(access.mail_of(user))}."
        elif way == "email" and can_email:
            if TWO_FACTOR_PENDING.check_code("email:" + pending["key"], request.form.get("code", "")):
                codes = add_method(user["id"], "email", {"on": True, "added": int(time.time())})
                audit(f"{user['username']} turned on email codes at sign-in")
                start_session(user["id"])
                show_recovery(codes)
                return redirect("/login/recovery")
            record_failure(ip, user["username"])
            error = "That code is not right, or it ran out. Ask for a new one."
    qr = uri = ""
    if way == "totp" and not secret:
        way = ""
    if way == "totp":
        uri = _two_factor.otpauth_uri(secret, user["username"], f"Harbor {ADMIN_SITE or request.host}")
        try:
            qr = _two_factor.qr_svg(uri)
        except ImportError:
            qr = ""
    return render_template("login.html", csrf=csrf_token(), mode="setup", way=way, username=user["username"], admin=access.is_admin(user), secret=secret, qr=qr, uri=uri,
                           email=masked_mail(access.mail_of(user)), can_email=can_email, passkeys=passkeys_ready(), error=error, said=said,
                           **sign_in_page())


@app.route("/login/recovery", methods=["GET"])
def login_recovery():
    """The recovery codes of one who just set up their first way, shown once; then on to Harbor"""
    if session_user() is None:
        return redirect("/login")
    _, codes = TWO_FACTOR_PENDING.take_challenge("recovery:" + session.pop("recovery_key", ""))
    if not codes:
        return redirect("/")
    return render_template("login.html", csrf=csrf_token(), mode="recovery", codes=codes, **sign_in_page())


@app.route("/login/passkey/options", methods=["POST"])
def login_passkey_options():
    """What the browser needs to sign in with a passkey: any of this address's (the first page), or the user's own
    (the second step, after the password). The first page's Continue sends the name typed: an account without one
    answers none, as a name not known does, and the page goes on to the next step as before"""
    if not passkeys_ready():
        return error("Passkeys are not available on this server yet.", 501)
    rp_id, _ = passkey_site()
    asked = (request.get_json(silent=True) or {}).get("for")
    typed = str((request.get_json(silent=True) or {}).get("username") or "").strip()[:254] if asked == "named" else ""
    # The first page's autofill: any passkey of this address, whatever sign-in was begun before
    user = pending_user() if asked == "second" else None
    allowed = None
    if asked == "named" and (typed or session.get("sign_in_name")):
        # The name given first: that account's passkeys only
        found = access.by_username(cfg, typed or session["sign_in_name"])
        user = access.find(cfg, found[0]) if found else None
        if user is None:
            return jsonify(none=True) if typed else error("This account has no passkey for this address.")
    if user is not None:
        allowed = [item for item in factors_of(user["id"]).get("passkeys") or [] if item.get("rp_id") == rp_id]
        if not allowed:
            return jsonify(none=True) if typed else error("This account has no passkey for this address.")
    key = secrets.token_hex(16)
    session["passkey_key"] = key
    challenge = TWO_FACTOR_PENDING.new_challenge("signin:" + key, user["id"] if user else None)
    return json_answer(_two_factor.authentication_options(rp_id, challenge, allowed))


@app.route("/login/passkey", methods=["POST"])
def login_passkey():
    """Signed in with a passkey: the browser's answer checked against the passkey it names"""
    ip = client_ip()
    if login_locked(ip):
        return error("Too many failed attempts. Try again later.", 429)
    challenge, for_user = TWO_FACTOR_PENDING.take_challenge("signin:" + session.pop("passkey_key", ""))
    if challenge is None:
        return error("The passkey request ran out. Try again.")
    rp_id, origin = passkey_site()
    credential = request.get_json(silent=True)
    try:
        with CONFIG_LOCK:
            found = find_passkey(_two_factor.credential_id(credential), rp_id)
            if found is None or (for_user and found[0] != for_user):
                raise ValueError("This passkey is not one Harbor knows for this address.")
            _two_factor.verify_authentication(credential, challenge, rp_id, origin, found[1])
            save_config()
    except ValueError as exc:
        record_failure(ip)
        time.sleep(1)
        return error(str(exc), 403)
    start_session(found[0])
    return jsonify(ok=True, next="/")


@app.route("/login/setup/passkey/options", methods=["POST"])
def login_setup_passkey_options():
    """A passkey made as the way required, at sign-in"""
    user = pending_user()
    if user is None:
        return error("Sign in again: setting up ran out.", 401)
    return passkey_registration_options(user)


@app.route("/login/setup/passkey", methods=["POST"])
def login_setup_passkey():
    user = pending_user()
    if user is None:
        return error("Sign in again: setting up ran out.", 401)
    try:
        codes = save_new_passkey(user)
    except ValueError as exc:
        return error(str(exc))
    audit(f"{user['username']} added a passkey at sign-in")
    start_session(user["id"])
    show_recovery(codes)
    return jsonify(ok=True, next="/login/recovery")


def passkey_registration_options(user):
    """What the browser needs to make a passkey for the user, for this address"""
    if not passkeys_ready():
        return error("Passkeys are not available on this server yet.", 501)
    rp_id, _ = passkey_site()
    key = secrets.token_hex(16)
    session["passkey_new"] = key
    challenge = TWO_FACTOR_PENDING.new_challenge("register:" + key, user["id"])
    return json_answer(_two_factor.registration_options(rp_id, user["id"], user["username"], user.get("name", ""),
                                                        factors_of(user["id"]).get("passkeys") or [], challenge))


def save_new_passkey(user):
    """The passkey the browser made, checked and kept: the recovery codes made with it (the user's first way), or
    None; ValueError when it is not right"""
    data = request.get_json(silent=True) or {}
    challenge, for_user = TWO_FACTOR_PENDING.take_challenge("register:" + session.pop("passkey_new", ""))
    if challenge is None or for_user != user["id"]:
        raise ValueError("Making the passkey ran out. Try again.")
    rp_id, origin = passkey_site()
    passkey = _two_factor.verify_registration(data.get("credential"), challenge, rp_id, origin, data.get("name") or "")
    return add_method(user["id"], "passkey", passkey)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/login")


@app.route("/")
def index():
    user = me()
    start = cfg.get("start_view", "sites") if user.get("id") == access.ROOT else user.get("start_view", cfg.get("start_view", "sites"))
    # A user without the Web Server starts on SQL Server, and the other way round
    if not access.is_admin(user):
        shown = top_menu(user)
        start = "sql" if (start == "sql" and shown["sql"]) or not shown["sites"] else "sites"
    else:
        # An administrator starts where the top menu leads: on SQL Server when Web Server is not in it, and the other way
        shown = menu_shown()
        start = "sql" if not shown["web"] else "sites" if not shown["sql"] else start
    return render_template("index.html", csrf=csrf_token(), admin_site=ADMIN_SITE, hostname=socket.gethostname(), user=user.get("name") or user["username"],
                           start_view=start, role="admin" if access.is_admin(user) else "user", header=header_shown(user), site_tools=site_tools(),
                           ai_solution=access.ai_solution(user),
                           menu=top_menu(user))


def site_tools():
    """Settings' Sites group: Convert DB with sites here, Export Site with sites or exports kept here (one of a site deleted
    with its export is restored from there). A master's are its members': it has them while it has members"""
    if has_members():
        return {"convert": True, "export": True, "changes": True}
    sites = has_sites()
    return {"convert": sites, "export": sites or bool(glob.glob(os.path.join(EXPORTS_DIR, "*", "meta.json"))), "changes": sites}


@app.route("/api/site-tools")
def api_site_tools():
    """Settings' Sites group of this server: asked by a master's page working on it (the page itself has the master's)"""
    require_admin()
    return jsonify(site_tools())


MENU_SETTINGS = ("auto", "show", "hide")
# What an administrator sees in the header beside the menu: the site search, the server's addresses, Files and Terminal;
# each their own
HEADER_PARTS = ("search", "addresses", "files", "terminal")


def header_shown(user):
    saved = (cfg.get("header") if user.get("id") == access.ROOT else user.get("header")) or {}
    return {part: saved.get(part) is not False for part in HEADER_PARTS}


def has_sites():
    """Whether this server has sites of its own: a folder in the web root that is not the admin's"""
    try:
        names = site_dirs()
    except OSError:
        return True
    return any(name not in (ADMIN_SITE, "html") and not os.path.isfile(os.path.join(WEB_ROOT, name, "app", "config.json")) for name in names)


def menu_shown():
    """Web Server and SQL Server in the top menu for an administrator, {"web": bool, "sql": bool}: as set, or (auto)
    Web Server while there are sites here, SQL Server while SQL Server is installed here or there is a SQL connection.
    One of them is always shown: the admin has a start page."""
    # A master (phase 13) shows its members' sites and SQL connections on them: on auto, both are there
    master = has_members()
    shown = {"web": menu_part_shown("web_menu", lambda: master or (has_sites() and not os.path.exists(NO_WEB))), "sql": menu_part_shown("sql_menu", lambda: master or sql_in_use())}
    if not shown["web"] and not shown["sql"]:
        shown["web" if cfg.get("web_menu", "auto") != "hide" or cfg.get("sql_menu", "auto") == "hide" else "sql"] = True
    return shown


def top_menu(user):
    """What the top menu has for this user, as the page shows it once it knows them (applyAccess): in the page from the
    start, so a reload never shows a part they do not have before it is taken away"""
    admin = access.is_admin(user)
    if admin:
        menu = menu_shown()
    else:
        # A master's user: also what they have on each member, as that member tells the page (its /api/me) once it asks
        there = [{**part, "role": "user"} for name, part in (user.get("servers") or {}).items() if name in member_names() and isinstance(part, dict)]
        menu = {"web": access.has_web(user) or any(access.has_web(part) for part in there),
                "sql": access.has_sql(user) or any(access.has_sql(part) for part in there)}
    return {"sites": bool(menu["web"]), "sql": bool(menu["sql"]),
            # DNS: where a Cloudflare account is set up, for a user given domains, and for an administrator unless it
            # is taken out of the menu (Settings, Top menu)
            # (or Simply.com alone)
            "dns": (bool(_cloudflare.load()) or bool(_simply.load())) and access.has_dns(user) and not (admin and cfg.get("dns_menu") == "hide"),
            # Mail: where a mailcow server is set up, for a user given domains, and for an administrator unless it is
            # taken out of the menu (Settings, Top menu), as DNS
            "mail": bool(_mailcow.load()) and access.has_mail(user) and not (admin and cfg.get("mail_menu") == "hide"),
            "server": admin}


@app.route("/api/menu-shown")
def api_menu_shown():
    """Web Server and SQL Server in this server's top menu: asked by a master's page working on it, whose own menu is
    the master's (SQL Server hidden there may be on here)"""
    require_admin()
    return jsonify(menu_shown())


def menu_part_shown(key, in_use):
    setting = cfg.get(key, "auto")
    return setting == "show" if setting in ("show", "hide") else in_use()


def sql_in_use():
    """SQL Server or the SQL tools installed here (with the tools, SQL Servers elsewhere are reached), or a SQL connection"""
    if os.path.exists("/opt/mssql/bin/sqlservr") or _sql_module.sqlcmd_path():
        return True
    try:
        return bool(_sql_module.connections(SQL_CONNECTIONS))
    except (OSError, ValueError):
        return True


@app.route("/api/preferences", methods=["PUT"])
def api_preferences():
    data = request.get_json(silent=True) or {}
    if "dns_menu" in data:
        # DNS in the top menu for administrators: while a Cloudflare account is set up (auto), or not (hide)
        require_admin()
        if data["dns_menu"] not in ("auto", "hide"):
            return error("DNS in the menu is auto or hide.")
        with CONFIG_LOCK:
            cfg["dns_menu"] = data["dns_menu"]
            save_config()
        return jsonify(dns=data["dns_menu"])
    if "mail_menu" in data:
        # Mail in the top menu for administrators: while a mailcow server is set up (auto), or not (hide)
        require_admin()
        if data["mail_menu"] not in ("auto", "hide"):
            return error("Mail in the menu is auto or hide.")
        with CONFIG_LOCK:
            cfg["mail_menu"] = data["mail_menu"]
            save_config()
        return jsonify(mail=data["mail_menu"])
    if "sql_menu" in data or "web_menu" in data:
        # Whether Web Server and SQL Server are in the top menu: the server's, for its administrators
        require_admin()
        changes = {key: data[key] for key in ("web_menu", "sql_menu") if key in data}
        if any(value not in MENU_SETTINGS for value in changes.values()):
            return error("In the menu is auto, show or hide.")
        with CONFIG_LOCK:
            cfg.update(changes)
            save_config()
        return jsonify(menu={"web": cfg.get("web_menu", "auto"), "sql": cfg.get("sql_menu", "auto"), "dns": cfg.get("dns_menu", "auto"),
                             "mail": cfg.get("mail_menu", "auto")}, shown=menu_shown())
    if "header" in data:
        # What the header shows beside the menu: each administrator's own (root's is the server's)
        require_admin()
        given = data.get("header")
        if not isinstance(given, dict) or any(key not in HEADER_PARTS or not isinstance(value, bool) for key, value in given.items()):
            return error("The header shows search, addresses, files and terminal, each on or off.")
        with CONFIG_LOCK:
            target = cfg if me().get("id") == access.ROOT else me()
            target["header"] = {**header_shown(me()), **given}
            save_config()
        return jsonify(header=header_shown(me()))
    if "public_address" in data:
        # The server's address as the internet sees it, for a server behind NAT: what DNS records point to
        require_admin()
        address = str(data.get("public_address") or "").strip()
        if address and not (valid_ip(address) or re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", address)):
            return error("Enter an IP address or a host name, or leave it empty.")
        with CONFIG_LOCK:
            cfg["public_address"] = address
            save_config()
        if "start_view" not in data:
            return jsonify(public_address=address)
    start_view = data.get("start_view")
    if start_view not in ("sites", "sql"):
        return error("The start page must be sites or sql")
    with CONFIG_LOCK:
        # Root's start page is the server's; every other user has their own
        if me().get("id") == access.ROOT:
            cfg["start_view"] = start_view
        else:
            me()["start_view"] = start_view
        save_config()
    return jsonify(start_view=start_view)


# ------------------------------------------------------------------ DNS

def valid_ip(value):
    import ipaddress
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def server_addresses():
    """This server's own addresses: every global one its network has, the internal ones of a server behind NAT too"""
    found = []
    try:
        result = subprocess.run(["ip", "-o", "addr", "show", "scope", "global"], capture_output=True, text=True, timeout=5)
        for line in result.stdout.splitlines():
            match = re.search(r"\binet6?\s+([0-9a-fA-F:.]+)/", line)
            if match and match.group(1) not in found:
                found.append(match.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    return found


def is_private(address):
    import ipaddress
    try:
        ip = ipaddress.ip_address(address)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


PUBLIC_ADDRESS = {}
PUBLIC_ADDRESS_LOCK = threading.Lock()


def detected_public_address():
    """The server's public IPv4 address as the internet sees it, asked of an outside service.
    A server behind NAT knows only its internal address. Kept for an hour, or five minutes after a failure."""
    with PUBLIC_ADDRESS_LOCK:
        cached = PUBLIC_ADDRESS.get("value")
        if cached and time.monotonic() < cached[1]:
            return cached[0]
        address = ""
        for url in ("https://1.1.1.1/cdn-cgi/trace", "https://api.ipify.org"):
            try:
                with urllib.request.urlopen(url, timeout=4) as response:
                    text = response.read(4096).decode("ascii", "replace")
            except (OSError, ValueError) as exc:
                app.logger.warning("Could not detect the public address from %s: %s", url, exc)
                continue
            match = re.search(r"(?m)^ip=(\S+)$", text) or re.fullmatch(r"\s*(\S+)\s*", text)
            candidate = match.group(1) if match else ""
            if valid_ip(candidate) and ":" not in candidate and not is_private(candidate):
                address = candidate
                break
        PUBLIC_ADDRESS["value"] = (address, time.monotonic() + (3600 if address else 300))
        return address


@app.route("/api/server-address")
def api_server_address():
    """Where a site's DNS should point: the public address set under Preferences,
    else the public address found automatically, else the server's own"""
    addresses = server_addresses()
    public = cfg.get("public_address", "")
    detected = "" if public else detected_public_address()
    ipv4 = [item for item in addresses if ":" not in item]
    best = public or detected or next((item for item in ipv4 if not is_private(item)), "") or (ipv4[0] if ipv4 else "")
    return jsonify(name=socket.getfqdn(), addresses=addresses, public=public, detected=detected, address=best,
                   behind_nat=not public and not detected and bool(ipv4) and all(is_private(item) for item in ipv4))


@app.route("/api/dns")
def api_dns():
    """What a name points to now, and whether that is this server (or the address the page names)"""
    name = (request.args.get("name") or "").strip().rstrip(".").lower()
    if not re.fullmatch(r"(?=.{1,253}$)[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?(?:\.[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?)*", name):
        return error("Not a domain name")
    try:
        found = sorted({info[4][0] for info in socket.getaddrinfo(name, None, proto=socket.IPPROTO_TCP)})
    except (socket.gaierror, UnicodeError, OSError):
        found = []
    expected = (request.args.get("expect") or "").strip()
    ours = own_addresses(expected)
    # A CNAME is suggested only for this server, not for an address given for another
    host = "" if expected else host_name_for(name, ours, request.host)
    proxy = "Cloudflare" if via_cloudflare(found) else ""
    return jsonify(name=name, addresses=found, here=bool(proxy) or bool(found) and any(item in ours for item in found), host=host, proxy=proxy)


# Cloudflare's published ranges (cloudflare.com/ips). A proxied name resolves to these, never to the server
# behind them, so a name that resolves only to Cloudflare is taken as pointing here.
CLOUDFLARE = tuple(ipaddress.ip_network(item) for item in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
    "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32"))


def via_cloudflare(found):
    """Whether every address a name resolves to is Cloudflare's"""
    def ours(address):
        try:
            return any(ipaddress.ip_address(address.split("%")[0]) in network for network in CLOUDFLARE)
        except ValueError:
            return False
    return bool(found) and all(ours(address) for address in found)


# Domains whose every name points here (a wildcard DNS record, *.domain), for a new site's temporary address until its
# own domain is ready (1.0.77)
def temp_domains():
    return [name for name in cfg.get("temp_domains", []) if isinstance(name, str)]


def temp_domains_shown():
    """The domains as the page shows them: the name, and in its own letters"""
    return [{"name": name, "display": display_dns_name(name)} for name in temp_domains()]


def wildcard_points_here(domain):
    """Whether *.domain points here: a name under it no one made resolves to this server"""
    return points_here(f"harbor-check-{secrets.token_hex(4)}.{domain}")


@app.route("/api/temp-domains", methods=["GET", "POST", "DELETE"])
def api_temp_domains():
    """The domains for temporary addresses: read by those who may create sites, added (when *.domain points here) and
    removed by an administrator"""
    user = me()
    if request.method == "GET":
        if not access.creates_sites(user):
            abort(403, "You do not have access to do this.")
        return jsonify(domains=temp_domains_shown())
    require_admin()
    data = request.get_json(silent=True) or {}
    name = dns_name(str(data.get("name") or request.args.get("name") or "").strip().rstrip(".").removeprefix("*."), "domain", fully_qualified=True).lower()
    with CONFIG_LOCK:
        domains = temp_domains()
        if request.method == "DELETE":
            cfg["temp_domains"] = [item for item in domains if item != name]
        else:
            if name in domains:
                return error(display_dns_name(name) + " is in the list already.")
            if not wildcard_points_here(name):
                address = cfg.get("public_address") or detected_public_address() or "this server's address"
                return error(f"*.{display_dns_name(name)} does not point to this server. Add a wildcard record for it "
                             f"(* A {address}), then add it again.")
            cfg["temp_domains"] = sorted(domains + [name])
        save_config()
    audit(("Removed" if request.method == "DELETE" else "Added") + " the temporary address domain " + name)
    return jsonify(domains=temp_domains_shown())


def points_here(name):
    """Whether a DNS name resolves to this server now. Let's Encrypt issues a certificate only then."""
    return not not_pointing([name])


def not_pointing(names, expect=""):
    """The names that do not resolve to this server, or to the server expect names (a remote environment's)"""
    ours = own_addresses(expect)
    missing = []
    for name in names:
        try:
            found = {info[4][0] for info in socket.getaddrinfo(name, None, proto=socket.IPPROTO_TCP)}
        except (socket.gaierror, UnicodeError, OSError):
            found = set()
        if not found & ours and not via_cloudflare(found):
            missing.append(name)
    return missing


def certificate_names_point(site, data):
    """Issue certificate needs every name of the certificate to point to the server that issues it"""
    if data.get("scope") == "test":
        binding = conf_binding(site)
        names = [binding, *server_aliases(read_text(os.path.join(APACHE_SITES, site + ".conf")), binding)]
        expect = ""
    else:
        prod = parse_prod(os.path.join(WEB_ROOT, site), target_arg(site, data)) or {}
        names = [prod.get("PROD_BINDING", "")]
        # A remote environment issues its certificate on its own server
        expect = "" if prod.get("PROD_LOCAL_PATH") else prod.get("PROD_IP", "")
    names = [name.lower() for name in names if name and "." in name and name != "*"]
    missing = not_pointing(names, expect)
    if missing:
        abort(400, ", ".join(display_dns_name(name) for name in missing)
              + (" does" if len(missing) == 1 else " do") + " not point to " + (expect or "this server")
              + " yet, so no certificate can be issued. Change the DNS records first.")


def own_addresses(expected=""):
    """The addresses that count as this server (or as the address the page names)"""
    ours = {expected} if expected else set(server_addresses()) | {cfg.get("public_address", "") or detected_public_address()} - {""}
    # A public address set as a host name counts by what it resolves to
    for item in list(ours):
        if item and not valid_ip(item):
            try:
                ours |= {info[4][0] for info in socket.getaddrinfo(item, None, proto=socket.IPPROTO_TCP)}
            except (socket.gaierror, UnicodeError, OSError):
                pass
    return ours


def host_name_for(name, ours, visited=""):
    """This server's own DNS name, for a subdomain's CNAME to it. A domain itself (narhat.dk) can only
    have an A record, so it gets none. First the name the admin is visited on, without its first label
    while the rest is still a subdomain (admin.test-01.vns.dk gives test-01.vns.dk, admin.vns.dk stays).
    Then the server's full host name, and its short host name under one of the name's parent domains.
    Only a name that resolves to this server is offered, so another machine is never suggested."""
    labels = name.split(".")
    if len(labels) < 3:
        return ""
    candidates = []
    visited = re.sub(r":\d+$", "", (visited or "").strip().lower()).rstrip(".")
    if "." in visited and not valid_ip(visited.strip("[]")):
        parts = visited.split(".")
        if len(parts) >= 4:
            candidates.append(".".join(parts[1:]))
        candidates.append(visited)
    short = socket.gethostname().split(".")[0].lower()
    fqdn = socket.getfqdn().lower().rstrip(".")
    if "." in fqdn and not fqdn.endswith(".arpa") and not fqdn.startswith("localhost"):
        candidates.append(fqdn)
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", short):
        candidates += [short + "." + ".".join(labels[index:]) for index in range(1, len(labels) - 1)]
    for candidate in dict.fromkeys(candidates):
        if candidate == name:
            continue
        try:
            resolved = {info[4][0] for info in socket.getaddrinfo(candidate, None, proto=socket.IPPROTO_TCP)}
        except (socket.gaierror, UnicodeError, OSError):
            continue
        if resolved & ours:
            return candidate
    return ""


# ------------------------------------------------------------------ helpers

@app.errorhandler(HTTPException)
def http_error(exc):
    if request.path.startswith("/api/"):
        return jsonify(error=exc.description), exc.code
    return exc


def error(message, status=400, field=None):
    """What went wrong, said to the page; field: the one it was typed in, for the page to say it there"""
    return jsonify(error=message, **({"field": field} if field else {})), status


def site_dirs():
    names = []
    for name in sorted(os.listdir(WEB_ROOT)):
        if name.startswith(".") or not NAME_RE.fullmatch(name):
            continue
        if os.path.isdir(os.path.join(WEB_ROOT, name)) and not os.path.islink(os.path.join(WEB_ROOT, name)):
            names.append(name)
    return names


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


PROD_KEYS = ("PROD_LOCAL_PATH", "PROD_IP", "PROD_USER", "PROD_SSH_PORT", "PROD_FOLDER", "PROD_BINDING", "PROD_PORT_HTTP",
             "PROD_TARGET", "PROD_WINDOWS_SHARE", "PROD_SMB_USER", "PROD_HTTPS", "PROD_ENVIRONMENT")


TARGET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
TARGET_SCRIPTS = ("publish_prod.sh", "sync_prod.sh", "clear_logs_prod.sh")


def target_folder(root, target="prod"):
    """Scripts of an environment: scripts/targets/<id>, or scripts for the older single environment (id "prod")."""
    return os.path.join(root, "scripts") if target == "prod" else os.path.join(root, "scripts", "targets", target)


def keep_harbor_state():
    """After a task: Harbor's copy of the sites' state equal to the site folders again (harbor/state). A task can have
    made, changed, moved or deleted an environment; the scripts it ran do not keep the copy themselves."""
    harbor = os.path.join(HARBOR_DIR, "bin", "harbor")
    # Only the admin itself, which runs as root: never a test run as a user
    if not os.path.isfile(harbor) or os.geteuid() != 0:
        return
    try:
        result = subprocess.run(["/usr/bin/python3", harbor, "state", "sync"], capture_output=True, text=True, timeout=120)
        if result.returncode or result.stderr.strip() or result.stdout.strip():
            app.logger.warning("harbor state sync: %s", (result.stdout + result.stderr).strip() or result.returncode)
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.warning("harbor state sync could not run: %s", exc)


# What each script in /vns/apache did, as the harbor command it ran (they were wrappers; they go with the cutover)
HARBOR_WRAPPERS = {
    "adopt_site.sh": ["site", "adopt"],
    "adopt_site.sh --release": ["site", "release"],
    "change_binding.sh": ["site", "binding"],
    "change_binding_prod.sh": ["env", "binding"],
    "copy_site.sh": ["site", "copy"],
    "create_site.sh": ["site", "create"],
    "data_sync.sh": ["env", "data-sync"],
    "delete_site.sh": ["site", "delete"],
    "fix_permissions.sh": ["site", "fix-permissions"],
    "move_env.sh": ["env", "move"],
    "move_site.sh": ["site", "move"],
    "prod_action.sh": ["env", "action"],
    "register_env.sh": ["env", "register"],
    "remote_site.sh": ["env", "remote"],
    "setup_site.sh": ["site", "setup"],
    "sync_env.sh": ["env", "sync"],
    "test_action.sh": ["site", "action"],
    "windows_files.sh": ["env", "windows-files"],
}


def harbor_argv(script):
    """The harbor command a wrapper in /vns/apache ran, to be run with that wrapper's arguments"""
    return ["/usr/bin/python3", HARBOR_COMMAND, *HARBOR_WRAPPERS[script]]


HARBOR_SITES = "/var/lib/harbor/sites"
# What each system script did, as the harbor command its wrapper calls (a migrated site has no scripts, phase 6)
HARBOR_SCRIPTS = {
    "publish.sh": ["site", "publish"], "publish_local.sh": ["site", "publish"], "clear_logs.sh": ["site", "clear-logs"],
    "clear_logs_local.sh": ["site", "clear-logs"], "check_service.sh": ["site", "check-service"], "edit_conf.sh": ["site", "edit-conf"],
    "edit_service.sh": ["site", "edit-service"], "restart_service.sh": ["site", "restart-service"],
    "issue_certificat.sh": ["site", "reissue-certificate"], "outdated.sh": ["site", "outdated"],
    "update_packages.sh": ["site", "update-packages"], "fix_permissions.sh": ["site", "fix-app-permissions"],
    "change_env.sh": ["site", "action", "@", "change_env"], "restart_apache.sh": ["server", "restart-apache"],
}
HARBOR_TARGET_SCRIPTS = {"publish_prod.sh": ["env", "publish"], "clear_logs_prod.sh": ["env", "clear-logs"], "sync_prod.sh": ["env", "sync"]}


# ---- a site locked (1.0.189): an administrator changes nothing of it, by hand or by a multi action, until it is
# unlocked; those it is given to work on it as before. A site a user made, or one given to a user as they are made or
# changed, is locked so from the start: it is theirs now. It
# is not opened from it either: no logs, files, shell or service status (1.0.189)
SITE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}")
LOCK_FILE = "locked.json"
# An environment locked alone: locked.<main or its id>.json beside the site's
ENV_LOCK_RE = re.compile(r"main|[a-z0-9][a-z0-9-]{0,62}")
# What a locked site may still have done: only looking at it
LOCKED_PATHS = re.compile(r"/api/(?:sites/([^/]+)/(?:blocking|service|backoffice-user|custom-scripts|data-sync|config/[a-z]+)|publish/([^/]+))$")


def site_lock(name):
    """Who locked the site and when ({"by", "at"}), or None when it is not locked. A lock file that cannot be read
    still locks it: unlocking it writes it anew"""
    if not isinstance(name, str) or not SITE_NAME_RE.fullmatch(name) or name in (".", ".."):
        return None
    return read_lock(os.path.join(HARBOR_SITES, name, LOCK_FILE))


def env_lock(name, env):
    """Who locked one environment of the site alone (the main site, or one of its environments) and when, or None"""
    if not isinstance(env, str) or not ENV_LOCK_RE.fullmatch(env) or not isinstance(name, str) or not SITE_NAME_RE.fullmatch(name) or name in (".", ".."):
        return None
    return read_lock(os.path.join(HARBOR_SITES, name, f"locked.{env}.json"))


def env_locks(name):
    """The site's environments locked alone: {env: {"by", "at"}}"""
    folder = os.path.join(HARBOR_SITES, name) if isinstance(name, str) and SITE_NAME_RE.fullmatch(name) and name not in (".", "..") else None
    try:
        files = os.listdir(folder) if folder else []
    except OSError:
        return {}
    found = {}
    for file in files:
        env = file[len("locked."):-len(".json")] if file.startswith("locked.") and file.endswith(".json") else ""
        if ENV_LOCK_RE.fullmatch(env):
            found[env] = env_lock(name, env)
    return {env: lock for env, lock in found.items() if lock}


def read_lock(path):
    try:
        with open(path) as handle:
            found = json.load(handle)
        return found if isinstance(found, dict) else {"by": "", "at": 0}
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"by": "", "at": 0} if os.path.lexists(path) else None


def task_envs(data):
    """The environments of its site a task changes, as authorize_task asks for them: "main" or an environment's id.
    Publish all, Sync settings to all and a multi action leave a locked environment out instead, so they are not here"""
    kind, target = data.get("kind"), data.get("target") or "prod"
    scoped = target if data.get("scope") == "prod" else "main"
    split = lambda value: [item.strip() for item in str(value or "").split(",") if item.strip()]
    if kind == "script":
        script = data.get("script", "")
        return [target if script.endswith("_prod.sh") or data.get("target") else "main"]
    if kind in ("env_script", "remote_tool"):
        return [target]
    if kind == "unit_tool":
        site, unit = data.get("site"), data.get("unit")
        return [unit_env(site, unit) if isinstance(site, str) and isinstance(unit, str) and SITE_NAME_RE.fullmatch(site) else "main"]
    if kind in ("dotnet_package", "update_package", "create_prod", "copy_site", "convert_kind", "setup_site", "rename_site", "to_environment"):
        return ["main"]
    if kind == "rename_env":
        return [target]
    if kind == "publish_both":
        return [] if data.get("environments_only") else ["main"]
    if kind == "data_sync_settings":
        return [data.get("id") or "main"]
    if kind == "usync_import":
        return [data.get("environment") or "main"]
    if kind == "data_sync":
        return [data.get("source") or "main", *split(data.get("destination"))] + (["main"] if data.get("settings_first") is True else [])
    if kind == "sync_env":
        return [data.get("source") or "main", *([] if data.get("destination") == "all" else split(data.get("destination")))]
    if kind in ("fix_permissions", "change_binding"):
        return [scoped]
    if kind == "prod_action":
        return ["main" if data.get("scope") == "test" else target]
    if kind == "delete_site":
        scope = data.get("scope") or "all"
        if scope == "all":
            site = data.get("site")
            return ["main", *(target_ids(os.path.join(WEB_ROOT, site)) if isinstance(site, str) and SITE_NAME_RE.fullmatch(site) else [])]
        return ["main" if scope == "test" else target]
    return []


def refuse_locked(data):
    """Stop an administrator's task that would change a locked site, or a locked environment of one. A multi action,
    Publish all and Sync settings to all leave them out instead. A user's is not stopped: a lock is the administrators'"""
    if not isinstance(data, dict) or data.get("kind") == "bulk" or not is_admin():
        return
    # An export only reads the site, so a customer moving away can be given theirs while it is locked; deleting it with
    # the export changes it, and waits until it is unlocked
    if data.get("kind") == "site_export" and not data.get("delete"):
        return
    names = [data.get("site")] + (data.get("sites") if isinstance(data.get("sites"), list) else [])
    for name in names:
        if site_lock(name):
            abort(423, f"{name} is locked: Harbor changes nothing of it until it is unlocked on its page.")
    site = data.get("site")
    if not isinstance(site, str) or not SITE_NAME_RE.fullmatch(site):
        return
    locked = env_locks(site)
    if not locked:
        return
    for env in task_envs(data):
        if env in locked:
            abort(423, f"{env_name(env)} of {site} is locked: Harbor changes nothing of it until it is unlocked on its card.")
    if data.get("kind") == "sync_env" and data.get("destination") == "all":
        # To all: those not locked
        data["destination"] = ",".join(env for env in target_ids(os.path.join(WEB_ROOT, site))
                                       if env != data.get("source") and env not in locked) or abort(423, "Every environment it would sync to is locked.")
    if data.get("kind") == "publish_both" and data.get("environments_only") \
            and all(env in locked for env in publishable_targets(site, os.path.join(WEB_ROOT, site))):
        abort(423, "Every environment of it is locked.")


def env_name(env):
    return "The main site" if env == "main" else f"The environment {env}"


@app.before_request
def refuse_changing_locked_site():
    """A change to a locked site through its own routes (Blocking, its service, a publish from a machine, its Umbraco
    login, custom scripts, data sync, its configs): refused. Reading them is not"""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    found = LOCKED_PATHS.fullmatch(request.path)
    if found and not is_admin():
        return None
    name = found and (found.group(1) or found.group(2))
    if name and site_lock(name):
        return error(f"{name} is locked: Harbor changes nothing of it until it is unlocked on its page.", 423)
    env = name and route_env(name, request.path)
    if env and env_lock(name, env):
        return error(f"{env_name(env)} of {name} is locked: Harbor changes nothing of it until it is unlocked on its card.", 423)
    return None


def route_env(site, path):
    """The environment a change through a site's own route is about, as the route itself finds it"""
    data = request.get_json(silent=True) if request.is_json else None
    data = data if isinstance(data, dict) else {}
    target = request.args.get("target") or ""
    if path.endswith("/service"):
        if data.get("scope") == "prod":
            return data.get("target") or "prod"
        unit = data.get("unit") or site
        return unit_env(site, unit) if isinstance(unit, str) else "main"
    if path.endswith("/data-sync"):
        return data.get("id") or "main"
    if "/config/" in path:
        if request.args.get("scope") == "remote":
            return target or "prod"
        unit = request.args.get("unit") or site
        return unit_env(site, unit)
    if path.startswith("/api/publish/"):
        return "main"
    return target or "main"


def site_migrated(site):
    """Migrated (harbor migrate, phase 6): Harbor holds its settings and runs what its scripts did; its folder has none"""
    return os.path.isfile(os.path.join(HARBOR_SITES, site, "migrated.json"))


def migrated_site_json(site):
    try:
        with open(os.path.join(HARBOR_SITES, site, "site.json")) as handle:
            found = json.load(handle)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def custom_scripts_dir(site, script=""):
    """A migrated site's own scripts: they stay in its scripts folder (Harbor's own scripts are gone from there). A site
    published from a machine has the ones its publishes send in Harbor's state, where only root can write
    (harbor/sites/receive_build.py); those written on the server stay in its scripts folder. With a script: the folder
    that has it, Harbor's state first"""
    owned = own_scripts_dir(site)
    if script and os.path.isfile(os.path.join(owned, script)):
        return owned
    return os.path.join(WEB_ROOT, site, "scripts")


def own_scripts_dir(site):
    return os.path.join(HARBOR_SITES, site, "scripts")


# A custom script's name: a file in a scripts folder, never a path or a hidden file
CUSTOM_SCRIPT_RE = re.compile(r"[\w-][\w.-]{0,99}\.sh")


def env_scripts_dir(site, target):
    """Where an environment's own custom scripts are: the scripts folder in its site folder here, or None for one on
    another Linux server (they are there, in its site folder). An environment on Windows has none."""
    prod = parse_prod(os.path.join(WEB_ROOT, site), target) or {}
    if prod.get("PROD_TARGET") == "windows":
        abort(400, "An environment on Windows has no custom scripts")
    if not prod.get("PROD_LOCAL_PATH"):
        return None
    full = os.path.realpath(prod["PROD_LOCAL_PATH"])
    if not full.startswith(WEB_ROOT + os.sep):
        abort(400, "The environment's folder is not under " + WEB_ROOT)
    return os.path.join(full, "scripts")


def listed_scripts(folder):
    try:
        return sorted(name for name in os.listdir(folder) if CUSTOM_SCRIPT_RE.fullmatch(name) and os.path.isfile(os.path.join(folder, name)))
    except OSError:
        return []


def owned_by_root(path):
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return info.st_uid == 0 and not info.st_mode & 0o022


def scripts_safe(folder):
    """Whether a scripts folder and every script in it are root's, and no one else may write them: else they are not
    run (runnable), and the menu offers to make them root's"""
    if not os.path.isdir(folder):
        return True
    return owned_by_root(folder) and all(owned_by_root(os.path.join(folder, name)) for name in os.listdir(folder) if name.endswith(".sh"))


def make_root_only(folder):
    """A scripts folder and all in it root's, and no one else may write them; links are left as they are"""
    for here, folders, files in os.walk(folder):
        for path in [here, *(os.path.join(here, name) for name in folders + files)]:
            if os.path.islink(path):
                continue
            os.chown(path, 0, 0)
            os.chmod(path, os.stat(path).st_mode & 0o7755)


def root_only(path):
    """A script the admin runs as root, and its folder: root's, and no one else may write them. A site's app user
    (www-data) owns the site's folder and could swap in a scripts folder of its own; such a script is not run"""
    for item in (path, os.path.dirname(path)):
        try:
            info = os.stat(item)
        except OSError:
            return False
        if info.st_uid != 0 or info.st_mode & 0o022:
            return False
    return True


def runnable(path):
    if not root_only(path):
        abort(400, f"{os.path.basename(path)} is not run: it or its folder can be changed by someone other than root, and it "
                   "runs as root. Check what it does, then an administrator makes the scripts root's with Make them root's… "
                   f"in Run custom script (or: chown -R root:root {os.path.dirname(path)} && chmod -R go-w {os.path.dirname(path)})")
    return path


def migrated_scripts(site):
    """The scripts a migrated site shows: the system scripts it had, and its own (in its scripts folder, and the ones its
    publishes from a machine sent, in Harbor's state)"""
    names = set(name for name in migrated_site_json(site).get("scripts", []) if isinstance(name, str) and SCRIPT_RE.match(name))
    for own in (custom_scripts_dir(site), own_scripts_dir(site)):
        if os.path.isdir(own):
            names |= {name for name in os.listdir(own) if SCRIPT_RE.match(name) and os.path.isfile(os.path.join(own, name))}
    return sorted(names)


def target_scripts(site, target, kind=""):
    """The scripts an environment has: in its folder, or for a migrated site what it had (or, for a newer one, what an
    environment of its kind gets)"""
    root = os.path.join(WEB_ROOT, site)
    if not site_migrated(site):
        return [script for script in TARGET_SCRIPTS if os.path.isfile(os.path.join(target_folder(root, target), script))]
    saved = (migrated_site_json(site).get("targets") or {}).get(target)
    if isinstance(saved, list):
        return [script for script in TARGET_SCRIPTS if script in saved]
    return [script for script in TARGET_SCRIPTS if script == "publish_prod.sh" or kind == "umbraco"]


def harbor_script_command(site, script, target="prod"):
    """The command a script of a migrated site runs: the harbor command its wrapper called, or the site's own script"""
    harbor = ["/usr/bin/python3", HARBOR_COMMAND]
    if script in HARBOR_TARGET_SCRIPTS and target:
        words = HARBOR_TARGET_SCRIPTS[script] + [site] + (["main", target] if script == "sync_prod.sh" else [])
        return ["/usr/bin/env", "VNS_TARGET=" + target, *harbor, *words]
    if script in HARBOR_SCRIPTS:
        words = HARBOR_SCRIPTS[script]
        return harbor + ([site if word == "@" else word for word in words] if "@" in words
                         else words + ([site] if words[0] == "site" else []))
    folder = custom_scripts_dir(site, script)
    path = os.path.realpath(os.path.join(folder, script))
    if os.path.dirname(path) != os.path.realpath(folder) or not os.path.isfile(path):
        abort(400, "Unknown script")
    return ["/bin/bash", runnable(path)]


def publish_entry(site, target=None):
    """What publish_status.py both runs for the site itself (target None) or an environment: its script, or harbor"""
    root = os.path.join(WEB_ROOT, site)
    scope = "test" if target is None else target_scope(target)
    if site_migrated(site):
        return "harbor:" + scope
    if target is None:
        folder = os.path.join(root, "scripts")
        local = next((name for name in ("publish_local.sh", "publish.sh") if os.path.isfile(os.path.join(folder, name))), None)
        return os.path.realpath(os.path.join(folder, local)) if local else None
    return os.path.realpath(os.path.join(target_folder(root, target), "publish_prod.sh"))


def target_ids(root):
    """The site's environments: from its folder while their scripts are there, else from Harbor's copy (harbor/state)"""
    from harbor.core.system import System
    from harbor.environments import settings
    return [name for name in settings.target_ids(System(), root) if TARGET_RE.match(name)]


ENVIRONMENT_ORDER = ("development", "test", "staging", "production")


def environment_order(root, targets):
    """Environments in the order the work goes, by the environment they are: Development, Test, Staging, Production
    (others last), then by name"""
    def key(target):
        name = ((parse_prod(root, target) or {}).get("PROD_ENVIRONMENT") or "").lower()
        return (ENVIRONMENT_ORDER.index(name) if name in ENVIRONMENT_ORDER else len(ENVIRONMENT_ORDER), target)
    return sorted(targets, key=key)


def target_scope(target):
    return "prod" if target == "prod" else "target-" + target


def target_arg(site, data):
    """The environment selected in a request. Without one, the older single environment."""
    target = data.get("target") or "prod"
    if not isinstance(target, str) or not TARGET_RE.match(target) or target not in target_ids(os.path.join(WEB_ROOT, site)):
        abort(400, "Unknown environment")
    return target


def with_target(argv, target):
    return argv if target == "prod" else ["/usr/bin/env", "VNS_TARGET=" + target, *argv]


def adopted_sites(names):
    """Sites in their own folder that are environments of another site. They are listed under that site only."""
    adopted = set()
    for name in names:
        root = os.path.join(WEB_ROOT, name)
        for target in target_ids(root):
            prod = parse_prod(root, target) or {}
            local = os.path.realpath(prod.get("PROD_LOCAL_PATH") or "")
            if prod.get("PROD_LOCAL_PATH") and local.startswith(WEB_ROOT + os.sep):
                folder = os.path.relpath(local, WEB_ROOT).split(os.sep)[0]
                if folder != name:
                    adopted.add(folder)
    return adopted


MANAGED_DIR = "/var/lib/vns-managed"


def managed_by(name):
    """The main site and server this site is an environment of, when that is another server."""
    try:
        with open(os.path.join(MANAGED_DIR, name), encoding="utf-8") as note:
            lines = note.read().splitlines()
    except OSError:
        return None
    return {"site": lines[0] if lines else "", "host": lines[1] if len(lines) > 1 else ""}


def service_dll(name):
    """Name of the dll a site's service runs, without .dll."""
    match = re.search(r"^ExecStart=(.+)$", read_text(os.path.join(SERVICE_DIR, service_name(name) + ".service")), re.M)
    for argument in shlex.split(match.group(1)) if match else []:
        if argument.endswith(".dll"):
            return os.path.basename(argument)[:-4]
    return ""


def project_assembly(project):
    match = re.search(r"<AssemblyName>\s*([^<\s]+)\s*</AssemblyName>", read_text(project))
    return match.group(1) if match else os.path.splitext(os.path.basename(project))[0]


def adoption_candidates(sites):
    """For sites without a project: the main sites that build the dll they run. Only those can publish to them."""
    builders = {}
    for site in sites:
        projects = glob.glob(os.path.join(glob.escape(os.path.join(WEB_ROOT, site["name"])), "*.csproj"))
        if len(projects) == 1 and not site.get("admin"):
            builders.setdefault(project_assembly(projects[0]), []).append(site["name"])
    for site in sites:
        if (not site["has_project"] and not site.get("admin") and not site.get("managed_by")
                and site["kind"] in ("csharp", "umbraco") and len(site["environments"]) == 1):
            site["adopt_into"] = builders.get(service_dll(site["name"]), [])


def parse_prod(root, target="prod"):
    """An environment's settings, as harbor reads them (its script, else Harbor's copy). The password is never given."""
    from harbor.core.system import System
    from harbor.environments import settings
    try:
        found = settings.values(System(), root, target)
    except (OSError, settings.SettingsError):
        return None
    if found is None:
        return None
    values = {}
    for key in PROD_KEYS:
        value = found.get(key[len("PROD_"):], "")
        values[key] = "" if value.startswith("@") else value
    return values


def conf_binding(unit):
    match = re.search(r"^\s*ServerName\s+(\S+)", read_text(os.path.join(APACHE_SITES, unit + ".conf")), re.M)
    return match.group(1) if match else ""


def service_port(unit):
    match = re.search(r"(?:localhost|127\.0\.0\.1):(\d+)", read_text(os.path.join(SERVICE_DIR, service_name(unit) + ".service")))
    return match.group(1) if match else ""


def unit_of(name):
    return os.path.isfile(os.path.join(SERVICE_DIR, service_name(name) + ".service"))


def https_status(unit):
    text = read_text(os.path.join(APACHE_SITES, unit + ".conf"))
    secure = bool(re.search(r"<VirtualHost\s+[^>]*:443>", text))
    certificate = re.search(r'^\s*SSLCertificateFile\s+"?([^"\s]+)', text, re.M)
    return {"scheme": "https" if secure else "http",
            "https": secure and bool(certificate and os.path.isfile(certificate.group(1)))}


REMOTE_STATUS = {}
# An environment's status asked of its server in the background (remote_status): one restarting held this server's own
# list of sites (and Harbor Master's page with it) for 20 seconds a reading. What it said last is given meanwhile
REMOTE_ASKING = {}
REMOTE_POOL = ThreadPoolExecutor(max_workers=8)
# How long a status never read is waited for before it is given as not known yet
REMOTE_FIRST_WAIT = 3


def publishable_targets(site, root):
    """The environments to publish to together. A site deleted on its server is not created again by accident.
    A server that does not answer has no exists value, so it is tried and reports its own error."""
    targets = []
    for target in target_ids(root):
        prod = parse_prod(root, target) or {}
        remote = prod and not prod.get("PROD_LOCAL_PATH") and prod.get("PROD_TARGET") != "windows"
        if not remote or remote_status(site, target).get("exists") is not False:
            targets.append(target)
    return targets


def remote_key(site, target="prod"):
    return site if target == "prod" else site + "@" + target


def remote_command(site, action, timeout=60, target="prod", **kwargs):
    if target != "prod":
        kwargs["env"] = {**kwargs.get("env", os.environ), "VNS_TARGET": target}
    try:
        result = subprocess.run(
            [*harbor_argv("remote_site.sh"), site, action],
            capture_output=True, timeout=timeout, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        app.logger.error("Remote %s failed for %s: %s", action, site, exc)
        abort(502, "Could not connect to the remote server")
    if result.returncode:
        message = result.stderr or result.stdout
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="replace")
        if action == "config" and result.stdout:
            try:
                details = json.loads(result.stdout)
                if isinstance(details, dict) and isinstance(details.get("error"), str):
                    message = details["error"]
            except ValueError:
                pass
        app.logger.error("Remote %s failed for %s: %s", action, site, message)
        abort(502, message.strip() or "Remote action failed")
    return result


def sync_prod_binding(site, target, binding):
    """A binding changed on the server is saved here too, also in scripts made before publish read it from the server."""
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", binding):
        return
    if site_migrated(site):
        save_migrated_setting(site, target, "BINDING", binding)
        return
    path = os.path.join(target_folder(os.path.join(WEB_ROOT, site), target), "publish_prod.sh")
    try:
        with open(path, encoding="utf-8") as stream:
            text = stream.read()
        saved = re.search(r"^PROD_BINDING=(\S*)", text, re.M)
        if not saved or saved.group(1).strip("'\"") == binding:
            return
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(text[:saved.start(1)] + "'" + binding + "'" + text[saved.end(1):])
    except OSError as exc:
        app.logger.warning("Could not save the binding of %s: %s", site, exc)


WINDOWS_HTTPS = {}


def keep_alive_states():
    """How environments on other servers answered keep-alive, while the answer is recent: three runs, at least 30 minutes"""
    try:
        interval = _keep_alive_module.load()["interval_minutes"]
    except (OSError, ValueError):
        interval = 5
    return _keep_alive_module.environment_states(max_age=max(1800, interval * 180))


def probe_url(url):
    """Request a site's address the way a visitor does. Returns how it went: answered (also a redirect or a
    login), http-error, refused, certificate or unreachable, and the error."""
    request = urllib.request.Request(url, headers={"User-Agent": "VNS-Admin", "Cache-Control": "no-cache"})
    opener = urllib.request.build_opener(_keep_alive_module.NoRedirect())
    try:
        with opener.open(request, timeout=5) as response:
            response.read(1)
        return "answered", ""
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (301, 302, 303, 307, 308, 401, 403):
            return "answered", ""
        return "http-error", f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, ssl.SSLError):
            return "certificate", str(reason)
        if isinstance(reason, ConnectionRefusedError):
            return "refused", "Connection refused"
        return "unreachable", str(reason)
    except (OSError, ValueError) as exc:
        return ("certificate" if isinstance(exc, ssl.SSLError) else "unreachable"), str(exc)


def save_migrated_setting(site, target, key, value):
    """A setting of a migrated site's environment, in Harbor's copy (its truth), when it differs"""
    from harbor.core.system import System
    from harbor.environments import settings
    root = os.path.join(WEB_ROOT, site)
    try:
        if (settings.values(System(), root, target) or {}).get(key) != value:
            settings.update(System(), root, target, {key: value})
    except (OSError, settings.SettingsError) as exc:
        app.logger.warning("Could not save %s of %s %s: %s", key, site, target, exc)


def windows_probe(site, target, binding, saved):
    """Whether a Windows environment runs, and on HTTPS. IIS has no SSH, so its address is requested like a
    visitor would, at most once a minute: HTTPS with a valid certificate first, then HTTP. A clear answer
    about HTTPS is saved in its publish_prod.sh, so the next publish sets the redirect and the URL to match.
    No answer keeps what is saved, and leaves the state to keep-alive."""
    key = (site, target)
    cached = WINDOWS_HTTPS.get(key)
    if cached and time.time() - cached[0] < 60:
        return cached[1]
    result = {"https": saved, "state": "", "error": ""}
    if re.fullmatch(r"[A-Za-z0-9.-]{1,253}", binding or ""):
        outcome, error = probe_url(f"https://{binding}/")
        if outcome in ("answered", "http-error"):
            result = {"https": True, "state": "active" if outcome == "answered" else "failed", "error": error}
        elif outcome in ("refused", "certificate"):
            plain, plain_error = probe_url(f"http://{binding}/")
            result = {"https": False, "state": {"answered": "active", "unreachable": ""}.get(plain, "failed"),
                      "error": plain_error}
    result["checked"] = int(time.time())
    WINDOWS_HTTPS[key] = (time.time(), result)
    if result["https"] != saved and site_migrated(site):
        save_migrated_setting(site, target, "HTTPS", "y" if result["https"] else "n")
    elif result["https"] != saved:
        path = os.path.join(target_folder(os.path.join(WEB_ROOT, site), target), "publish_prod.sh")
        try:
            with open(path, encoding="utf-8") as stream:
                text = stream.read()
            updated = re.sub(r"^PROD_HTTPS=\S*", "PROD_HTTPS=" + ("y" if result["https"] else "n"), text, count=1, flags=re.M)
            if updated != text:
                with open(path, "w", encoding="utf-8") as stream:
                    stream.write(updated)
                app.logger.info("%s %s now answers on %s", site, target, "HTTPS" if result["https"] else "HTTP")
        except OSError as exc:
            app.logger.warning("Could not save HTTPS of %s %s: %s", site, target, exc)
    return result


WINDOWS_DETAILS = {}
WINDOWS_DETAILS_LOCK = threading.Lock()


def windows_details(site, target, environment):
    """The .NET and database of a Windows environment, from its runtimeconfig.json and appsettings files.
    They are read over SMB in the background, at most every 10 minutes, so the page shows what was read last
    and never waits for the share."""
    key = (site, target)
    with WINDOWS_DETAILS_LOCK:
        checked, value, running = WINDOWS_DETAILS.get(key, (0, {}, False))
        if running or time.time() - checked < 600:
            return value
        WINDOWS_DETAILS[key] = (checked, value, True)

    def read():
        found = value
        try:
            with app.app_context():
                answer = windows_files(site, target, {"action": "details", "environment": environment})
            found = {key: answer[key] for key in answer if key != "ok"}
        except Exception as exc:  # noqa: BLE001 - a share that does not answer only leaves the details unknown
            app.logger.warning("Could not read the details of %s %s: %s", site, target, exc)
        with WINDOWS_DETAILS_LOCK:
            WINDOWS_DETAILS[key] = (time.time(), found, False)

    threading.Thread(target=read, daemon=True).start()
    return value


def remote_status(site, target="prod"):
    """An environment's status on its server: what it said in the last 15 seconds; else asked again in the background, what
    it said before given at once meanwhile (never read: waited for a few seconds, then said not to have answered yet)"""
    from concurrent.futures import TimeoutError as Late
    key = remote_key(site, target)
    cached = REMOTE_STATUS.get(key)
    if cached and time.time() - cached[0] < 15:
        return cached[1]
    asking = REMOTE_ASKING.get(key)
    if asking is None or asking.done():
        asking = REMOTE_ASKING[key] = REMOTE_POOL.submit(read_remote_status, site, target)
    try:
        return asking.result(timeout=0 if cached else REMOTE_FIRST_WAIT)
    except Late:
        return cached[1] if cached else {"https": None, "state": "unknown", "remote_error": "Its server has not answered yet: it may be restarting."}


def read_remote_status(site, target="prod"):
    """An environment's status read on its server (harbor remote status there), kept for remote_status"""
    key = remote_key(site, target)
    try:
        result = remote_command(site, "status", timeout=20, target=target, text=True)
        status = json.loads(result.stdout)
        if not isinstance(status, dict) or not {"unit", "state", "scheme", "https", "exists"} <= status.keys():
            raise ValueError("Invalid remote status response")
        if not status.get("binding"):
            status.pop("binding", None)
        else:
            sync_prod_binding(site, target, status["binding"])
    except HTTPException as exc:
        status = {"https": None, "state": "unknown", "remote_error": exc.description}
    except (ValueError, TypeError) as exc:
        app.logger.error("Invalid remote status for %s: %s", site, exc)
        status = {"https": None, "state": "unknown", "remote_error": "Invalid remote status response"}
    REMOTE_STATUS[key] = (time.time(), status)
    return status


def service_environment(unit):
    try:
        result = subprocess.run(
            ["systemctl", "show", service_name(unit) + ".service", "--property=Environment", "--value"],
            capture_output=True, text=True, timeout=10, check=True)
        variables = dict(item.split("=", 1) for item in shlex.split(result.stdout) if "=" in item)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("Could not read environment for %s: %s", unit, exc)
        return "Unknown"
    return variables.get("DOTNET_ENVIRONMENT") or variables.get("ASPNETCORE_ENVIRONMENT", "")


def server_aliases(config_text, binding=""):
    aliases = []
    seen = {binding.lower()} if binding else set()
    for line in config_text.splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) < 2 or fields[0].lower() != "serveralias":
            continue
        for alias in fields[1:]:
            normalized = alias.lower()
            if normalized not in seen:
                seen.add(normalized)
                aliases.append(alias)
    return aliases


def environment_info(key, label, unit, binding, port, path, states, **extra):
    service = bool(unit) and unit_of(unit)
    info = {"key": key, "label": label, "unit": unit if service else "", "binding": binding, "port": port, "path": path,
            "state": states.get(unit, "") if service else ""}
    if unit and not service and states.get(APACHE_STATE):
        # Static: up while Apache is, which serves it
        info["apache"] = states[APACHE_STATE]
    info.update(extra)
    if unit:
        config_text = read_text(os.path.join(APACHE_SITES, unit + ".conf"))
        info["aliases"] = server_aliases(config_text, binding)
    info["environment"] = service_environment(unit) if service else ""
    info.update(https_status(unit=unit))
    if service:
        service_text = read_text(os.path.join(SERVICE_DIR, service_name(unit) + ".service"))
        match = re.search(r'^WorkingDirectory=(.+)$', service_text, re.M)
        if match:
            working = os.path.realpath(match.group(1).strip().strip('"'))
            if working.startswith(WEB_ROOT + os.sep) and os.path.isdir(working):
                info["publish_path"] = rel(working)
                started = re.search(r"([^\s/]+)\.dll\b", service_text)
                info["dotnet"] = _database_module.dotnet_runtime(working, started.group(1) if started else "")
                info["editable_configs"] = [filename for filename in ("appsettings.json",)
                                            if os.path.isfile(os.path.join(working, filename))]
                try:
                    if info["environment"] == "Unknown":
                        raise ValueError("Service environment unavailable")
                    settings = subprocess.run(
                        ["systemctl", "show", service_name(unit) + ".service", "--property=Environment", "--value"],
                        capture_output=True, text=True, timeout=10, check=True)
                    variables = dict(item.split("=", 1) for item in shlex.split(settings.stdout) if "=" in item)
                    info.update(_database_module.database_details(working, info["environment"], variables))
                except (OSError, subprocess.SubprocessError, ValueError):
                    app.logger.warning("Could not read database configuration for %s", unit)
                    info["database"] = "Unknown"
    return info


def site_units(name):
    """Unit names the admin may control for a site: its own service and a local production service."""
    units = [name]
    root = os.path.join(WEB_ROOT, name)
    for target in target_ids(root):
        prod = parse_prod(root, target)
        if prod and prod["PROD_LOCAL_PATH"] and NAME_RE.match(prod["PROD_FOLDER"] or ""):
            units.append(prod["PROD_FOLDER"])
    return units


def umbraco_version(root, projects):
    """Version of the Umbraco.Cms package from the csproj (or Directory.Packages.props)."""
    files = projects + [os.path.join(root, "Directory.Packages.props"), os.path.join(root, "Directory.Build.props")]
    for path in files:
        text = read_text(path)
        for tag in re.findall(r"<PackageReference\b[^>]*>|<PackageVersion\b[^>]*>", text):
            if not re.search(r'(?:Include|Update)\s*=\s*"Umbraco\.Cms"', tag):
                continue
            match = re.search(r'Version\s*=\s*"([^"]+)"', tag)
            if match:
                return match.group(1)
        match = re.search(r'Include\s*=\s*"Umbraco\.Cms"[^>]*>\s*<Version>([^<]+)</Version>', text)
        if match:
            return match.group(1).strip()
    return ""


def package_references(projects):
    packages = {}
    errors = []
    for path in projects:
        try:
            project = ET.parse(path).getroot()
        except ET.ParseError as exc:
            errors.append("%s: %s" % (os.path.basename(path), exc))
            continue
        for element in project.iter():
            if element.tag.rsplit("}", 1)[-1] != "PackageReference":
                continue
            name = element.attrib.get("Include") or element.attrib.get("Update")
            if not name:
                continue
            version = element.attrib.get("Version", "")
            if not version:
                version_node = next((child for child in element if child.tag.rsplit("}", 1)[-1] == "Version"), None)
                version = (version_node.text or "").strip() if version_node is not None else ""
            if name not in packages or version:
                packages[name] = version
    return [{"name": name, "version": version} for name, version in sorted(packages.items(), key=lambda item: item[0].lower())], errors


def published_project_info(root, service_text):
    candidates = []
    match = re.search(r"^ExecStart=(.+)$", service_text, re.M)
    if match:
        for argument in shlex.split(match.group(1)):
            if argument.endswith(".dll") and os.path.isabs(argument):
                candidates.append(argument[:-4] + ".deps.json")
    if not candidates:
        candidates = sorted(glob.glob(os.path.join(root, "*.deps.json")))
    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            with open(path) as stream:
                data = json.load(stream)
            libraries = data.get("libraries", {})
            version = next((name.split("/", 1)[1] for name in libraries
                            if name.startswith("Umbraco.Cms/")), "")
            return {"kind": "umbraco" if version else "csharp", "umbraco_version": version}
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            app.logger.warning("Could not read published project metadata %s: %s", path, exc)
    return None


def setup_kind(root):
    """What a folder that was put in /var/www by hand holds, as setup_site.sh sees it"""
    projects = glob.glob(os.path.join(root, "*.csproj"))
    if projects:
        return "umbraco project" if any("Umbraco.Cms" in read_text(path) for path in projects) else "C# project"
    for folder in (root, os.path.join(root, "_publish")):
        for runtime in glob.glob(os.path.join(folder, "*.runtimeconfig.json")):
            name = os.path.basename(runtime)[:-len(".runtimeconfig.json")]
            if os.path.isfile(os.path.join(folder, name + ".dll")):
                return "umbraco build" if '"Umbraco.Cms/' in read_text(os.path.join(folder, name + ".deps.json")) else "C# build"
    if os.path.isfile(os.path.join(root, "app", "app.py")):
        return "python"
    return "html"


# A C# project's own scripts: building, its packages, environments made from it, its environment
PROJECT_SCRIPTS = {"publish.sh", "publish_local.sh", "outdated.sh", "create_prod.sh", "change_env.sh"}
# What a C# site made on a migrated server is given (harbor/state/migrate.py SITE_SCRIPTS "csharp"), all run by Harbor
MIGRATED_PROJECT_SCRIPTS = {"publish.sh", "outdated.sh", "create_prod.sh", "change_env.sh"}


def harbor_clears_logs(site, script):
    """Clear logs of a site that has no script for it in its folder: Harbor does it (harbor site clear-logs), migrated or not"""
    return script == "clear_logs.sh" and not any(os.path.isfile(os.path.join(folder, script))
                                                 for folder in (os.path.join(WEB_ROOT, site, "scripts"), own_scripts_dir(site)))


def project_scripts(scripts, has_project, migrated, kind):
    """A site's scripts as its project decides them. A build with no project here (published from a machine, or put
    here by hand) is run as it is: a project's tools do nothing for it, also where they were recorded for it before. An
    Umbraco one has logs to clear all the same (444 on linux-01 had no Clear logs). A
    migrated site with a project but none of a project's tools recorded (a copy of a site that was a build from a
    machine, which has its project now) gets what a C# site made here gets, so it can be published as any other
    (cp-444 on linux-01 had no Publish)"""
    if not has_project:
        kept = [script for script in scripts if script not in PROJECT_SCRIPTS]
        # Also one never recorded as migrated, as a build put here is not: Harbor clears them itself (harbor_clears_logs)
        logs = kind == "umbraco" and not {"clear_logs.sh", "clear_logs_local.sh"} & set(kept)
        return sorted([*kept, "clear_logs.sh"]) if logs else kept
    if migrated and not {"publish.sh", "publish_local.sh"} & set(scripts):
        return sorted(set(scripts) | MIGRATED_PROJECT_SCRIPTS | ({"clear_logs.sh"} if kind == "umbraco" else set()))
    return scripts


def read_local_publish(name):
    try:
        with open(os.path.join(HARBOR_SITES, name, "local-publish.json"), encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return None
    return {"binding": str(found.get("binding", ""))} if isinstance(found, dict) else None


def harbor_package(root, projects):
    if projects:
        return any(re.search(r'<PackageReference\s+Include="VNS\.Harbor"', read_text(path), re.I) for path in projects)
    return any(os.path.isfile(os.path.join(root, folder, "VNS.Harbor.dll")) for folder in ("", "_publish"))


def site_info(name, states):
    root = os.path.join(WEB_ROOT, name)
    conf = os.path.join(APACHE_SITES, name + ".conf")
    service_text = read_text(os.path.join(SERVICE_DIR, service_name(name) + ".service"))
    conf_text = read_text(conf)

    binding = ""
    match = re.search(r"^\s*ServerName\s+(\S+)", conf_text, re.M)
    if match:
        binding = match.group(1)
    port = ""
    match = re.search(r"(?:localhost|127\.0\.0\.1):(\d+)", service_text)
    if match:
        port = match.group(1)
    aspnet = re.search(r"ASPNETCORE_ENVIRONMENT=(\S+)", service_text)

    # An HTML site whose folder now holds a Python app or a C# project or build: its card offers to convert it, its
    # bindings and certificate kept (rather than Set up site, which would ask them again). Until it is converted it is
    # the HTML site it was: not a Python or C# site because of what lies in its folder
    convertible = site_convertible(name) if name != ADMIN_SITE and not service_text and os.path.exists(conf) else ""
    projects = [] if convertible else [path for path in glob.glob(os.path.join(root, "*.csproj")) if os.path.isfile(path)]
    umbraco = ""
    packages = []
    package_errors = []
    if projects:
        kind = "umbraco" if any("Umbraco.Cms" in read_text(p) for p in projects) else "csharp"
        packages, package_errors = package_references(projects)
        if kind == "umbraco":
            umbraco = umbraco_version(root, projects)
    elif not convertible and (os.path.isfile(os.path.join(root, "app", "app.py")) or "/venv/bin/gunicorn " in service_text):
        kind = "python"
    else:
        published = None if convertible else published_project_info(root, service_text)
        kind = published["kind"] if published else "html"
        umbraco = published["umbraco_version"] if published else ""

    scripts = []
    scripts_dir = os.path.join(root, "scripts")
    if site_migrated(name):
        scripts = migrated_scripts(name)
    elif os.path.isdir(scripts_dir):
        scripts = sorted(f for f in os.listdir(scripts_dir) if SCRIPT_RE.match(f) and os.path.isfile(os.path.join(scripts_dir, f)))
    # Its own scripts where only root can write them, as a publish from a machine puts them
    owned = os.path.join(HARBOR_SITES, name, "scripts")
    if os.path.isdir(owned):
        scripts = sorted(set(scripts) | {f for f in os.listdir(owned) if SCRIPT_RE.match(f) and os.path.isfile(os.path.join(owned, f))})
    scripts = project_scripts(scripts, bool(projects), site_migrated(name), kind)

    first_label = "Test" if not aspnet or aspnet.group(1) != "Production" else "Production"
    if name == ADMIN_SITE:
        first_label = "Admin"
    environments = [environment_info("main", first_label if kind in ("csharp", "umbraco") else "Live", name, binding, port, name, states,
                                     environment=aspnet.group(1) if aspnet else "", apache=os.path.exists(os.path.join(APACHE_ENABLED, name + ".conf")))]

    for target in target_ids(root):
        prod = parse_prod(root, target)
        if not prod:
            continue
        key = "prod" if target == "prod" else "target:" + target
        target_files = target_scripts(name, target, kind)
        scripts = sorted(set(scripts) | set(target_files))
        details = {"target": target, "scripts": target_files}
        local = prod["PROD_LOCAL_PATH"]
        if prod.get("PROD_TARGET") == "windows":
            share = prod["PROD_WINDOWS_SHARE"]
            probe = windows_probe(name, target, prod["PROD_BINDING"], prod["PROD_HTTPS"] != "n")
            secure = probe["https"]
            # The admin's own request, or else what keep-alive saw last
            answer = ({"state": probe["state"], "error": probe["error"], "checked": probe["checked"]} if probe["state"]
                      else keep_alive_states().get(f"{name}/{target}", {}))
            environments.append({**details, "key": key, "label": "Production", "mode": "windows", "unit": "", "state": answer.get("state", ""),
                                 "state_error": answer.get("error", ""), "state_checked": answer.get("checked"), "binding": prod["PROD_BINDING"],
                                 "port": "", "path": "", "host": share[2:].split("/", 1)[0], "user": prod["PROD_SMB_USER"], "folder": share,
                                 "environment": prod["PROD_ENVIRONMENT"] or "Unknown", "scheme": "https" if secure else "http", "https": secure,
                                 "database": "Unknown",
                                 **windows_details(name, target, prod["PROD_ENVIRONMENT"] or "Production")})
        elif local:
            full = os.path.realpath(local)
            inside = full == WEB_ROOT or full.startswith(WEB_ROOT + os.sep)
            unit = prod["PROD_FOLDER"]
            # An environment with its own folder under the web root is a separate site that was moved here
            separate = inside and os.path.relpath(full, WEB_ROOT).split(os.sep)[0] != name
            environments.append(environment_info(key, "Production", unit, prod["PROD_BINDING"] or conf_binding(unit), prod["PROD_PORT_HTTP"] or service_port(unit),
                                                 rel(full) if inside else "", states, mode="local", exists=os.path.isdir(full), separate=separate,
                                                 custom_scripts=listed_scripts(os.path.join(full, "scripts")) if inside else [],
                                                 custom_scripts_safe=scripts_safe(os.path.join(full, "scripts")) if inside else True,
                                                 blocking=blocking_summary(unit) if NAME_RE.fullmatch(unit or "") else None, **details))
        else:
            environments.append({**details, "key": key, "label": "Production", "mode": "remote", "unit": "", "state": "", "binding": prod["PROD_BINDING"],
                                 "port": prod["PROD_PORT_HTTP"], "path": "", "host": prod["PROD_IP"], "user": prod["PROD_USER"],
                                 "ssh_port": prod["PROD_SSH_PORT"], "folder": prod["PROD_FOLDER"], "environment": "Unknown",
                                 **remote_status(name, target)})

    updates = ""
    package_updates = []
    if projects:
        try:
            current = _publish_module.fingerprint(root)
        except (OSError, ValueError) as exc:
            app.logger.warning("Could not read publish status for %s: %s", name, exc)
            current = None
        if current is not None:
            try:
                details = _publish_module.updates_details(root, current)
                updates = details["status"]
                package_updates = details["packages"]
            except (OSError, ValueError):
                app.logger.warning("Could not read package update status for %s", name)
                updates = "error"
        for environment in environments:
            scope = target_scope(environment["target"]) if "target" in environment else "test"
            environment["publish_status"] = "unknown"
            if current is not None:
                try:
                    environment["publish_status"] = _publish_module.status(root, scope, current)
                except (OSError, ValueError) as exc:
                    app.logger.warning("Could not read %s publish status for %s: %s", scope, name, exc)

    data_sync = {}
    if kind == "umbraco":
        try:
            data_sync = _data_sync_module.load(root)
        except ValueError as exc:
            app.logger.warning("Could not read data sync settings for %s: %s", name, exc)
    for environment in environments:
        site_id = environment.get("target", "main")
        environment["data_sync"] = _data_sync_module.clean(data_sync.get(site_id), site_id)
    # An environment moved from Windows and not taken over yet: Refresh from Windows and Take over on its card
    try:
        with open(os.path.join(HARBOR_SITES, name, "windows-move.json"), encoding="utf-8") as stream:
            moves = json.load(stream)
    except (OSError, ValueError):
        moves = {}
    for environment in environments:
        moved = moves.get(environment.get("target", "")) if isinstance(moves, dict) else None
        if isinstance(moved, dict):
            environment["windows_move"] = {"from": moved.get("windows", ""), "server": moved.get("server", "")}
    for environment in environments:
        environment["display_binding"] = display_dns_name(environment.get("binding", ""))
        environment["display_aliases"] = [display_dns_name(alias) for alias in environment.get("aliases", [])]
    # A folder put in /var/www by hand: no Apache config and no service. Apache's own default site is not one.
    # A C# site with an Apache config but no service was only half set up (its build may have failed): Set up site finishes it.
    not_set_up = name != ADMIN_SITE and not service_text and not convertible and (
        (not os.path.exists(conf) and not (name == "html" and os.path.exists(os.path.join(APACHE_SITES, "000-default.conf"))))
        or kind in ("csharp", "umbraco"))
    return {
        "name": name,
        "display_name": display_dns_name(name),
        "kind": kind,
        "convertible": convertible,
        # Changes turned off for it, or for some of its environments (Settings, Changes): no Changes there on its card
        "changes_off": not site_history.tracked(name),
        "changes_off_envs": [key for key in history_folders(name) if not site_history.tracked(name, key)],
        # Back to HTML: a Python or C# site whose folder's root holds HTML pages, and what its app left there
        "html_leftovers": site_html_convertible(name, [env for env in environments if env.get("key") != "main"]) if name != ADMIN_SITE and service_text and kind in ("python", "csharp") else None,
        # The static files in its folder's root, asked about as it is converted
        "root_files": site_root_files(name) if convertible else [],
        "has_project": bool(projects),
        # Convert to environment… (a main site laid out as an environment) and Convert to main site… (back)
        **site_layout_changes(name, kind, bool(service_text)),
        # Kept to its own Blocking rules: how many countries, regions and addresses, for its card
        "blocking": blocking_summary(name),
        # Imported from a live Windows server, and not taken over yet: Refresh from Windows and Take over
        "windows_source": os.path.isfile(os.path.join(HARBOR_SITES, name, "windows-source.json")),
        "project": os.path.splitext(os.path.basename(projects[0]))[0] if len(projects) == 1 else "",
        "managed_by": managed_by(name),
        # Published from a developer's machine (harbor site receive-build): its binding, for the script shown again
        "local_publish": read_local_publish(name),
        # The VNS.Harbor package, which the Backend button logs in with: in the project, or in the build of a site
        # without one here (an environment managed from another server)
        "harbor_package": harbor_package(root, projects),
        "updates": updates,
        "package_updates": package_updates,
        "umbraco_version": umbraco,
        # The .NET the main site runs, or else the one its project targets
        "dotnet": (environments[0].get("dotnet") if environments else "") or (
            _database_module.project_dotnet(root) if kind in ("csharp", "umbraco") else ""),
        "packages": packages,
        "package_errors": package_errors,
        "scripts": scripts,
        # Its scripts folder root's alone, or its scripts are not run (an administrator can make it so)
        "custom_scripts_safe": scripts_safe(os.path.join(root, "scripts")) and scripts_safe(own_scripts_dir(name)),
        "admin": name == ADMIN_SITE,
        # Locked: Harbor changes nothing of it until it is unlocked
        "locked": site_lock(name), "env_locks": env_locks(name),
        "answers_any_name": default_site_name() == name,
        "not_set_up": not_set_up,
        "setup_kind": setup_kind(root) if not_set_up else "",
        "environments": environments,
    }


APACHE_STATE = "apache2"


def apache_state():
    """Apache's state (active, inactive, failed), which serves the static sites: "" where it cannot be asked"""
    try:
        return subprocess.run(["systemctl", "is-active", "apache2.service"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def service_states(names):
    site_names = [n for n in names if unit_of(n)]
    units = [service_name(n) + ".service" for n in site_names]
    if not units:
        return {}
    try:
        out = subprocess.run(["systemctl", "is-active", *units], capture_output=True, text=True, timeout=10).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(zip(site_names, out))


def safe_path(relative):
    full = os.path.realpath(os.path.join(WEB_ROOT, (relative or "").lstrip("/")))
    if full != WEB_ROOT and not full.startswith(WEB_ROOT + os.sep):
        abort(400, "Path outside the web root")
    return full


def rel(full):
    return os.path.relpath(full, WEB_ROOT).replace(os.sep, "/") if full != WEB_ROOT else ""


def server_files():
    return request.path.startswith("/api/server-fs/")


def fs_root():
    root = (request.view_args or {}).get("root")
    if root is None:
        return WEB_ROOT
    full = safe_path(root)
    if full == WEB_ROOT or not os.path.isdir(full):
        abort(400, "Invalid site file root")
    return full


def fs_path(relative):
    full = fs_full_path(relative)
    if server_files():
        require_admin()
    elif not is_admin():
        site, env = file_env(full)
        action = (request.endpoint or "").replace("fs_", "")
        if site is None:
            abort(403, "You do not have access to this folder.")
        file_access(site, env, action, os.path.relpath(full, file_env_root(site, env)))
    return full


def fs_full_path(relative):
    if server_files():
        path = os.path.join("/", (relative or "").lstrip("/"))
        if request.endpoint in ("fs_rename", "fs_delete") and os.path.basename(path) not in ("", ".", ".."):
            return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        return os.path.realpath(path)
    if not (request.view_args or {}).get("root"):
        return safe_path(relative)
    root = fs_root()
    full = os.path.realpath(os.path.join(root, (relative or "").lstrip("/")))
    if full != root and not full.startswith(root + os.sep):
        abort(400, "Path outside the site file root")
    return full


def unit_env(site, unit):
    """The environment a local service belongs to: the main site, or the local environment run by it"""
    if unit == site:
        return "main"
    root = os.path.join(WEB_ROOT, site)
    for target in target_ids(root):
        if (parse_prod(root, target) or {}).get("PROD_FOLDER") == unit:
            return target
    return "main"


def file_env_root(site, env):
    if env == "main":
        return os.path.join(WEB_ROOT, site)
    return os.path.realpath((parse_prod(os.path.join(WEB_ROOT, site), env) or {}).get("PROD_LOCAL_PATH") or os.path.join(WEB_ROOT, site))


def file_env(full):
    """The site and environment a local path is in: the deepest folder that is a site's or a local environment's"""
    best, found = "", (None, None)
    for site in site_dirs():
        root = os.path.join(WEB_ROOT, site)
        candidates = [("main", root)] + [(target, os.path.realpath(path)) for target in target_ids(root)
                                         if (path := (parse_prod(root, target) or {}).get("PROD_LOCAL_PATH"))]
        for env, folder in candidates:
            if (full == folder or full.startswith(folder + os.sep)) and len(folder) > len(best):
                best, found = folder, (site, env)
    return found


# Folders a user never reaches, so they are not shown either: what is in scripts/ runs as root
USER_HIDDEN_FOLDERS = ("scripts", ".vns-publish")
# Harbor's own files where a site runs, wherever they are in its folder: vns-harbor.json holds the site's token and login
# key for Harbor (the VNS.Harbor package), .harbor-published what the last publish put there
USER_HIDDEN_FILES = ("vns-harbor.json", ".harbor-published")


def hidden_from_user(path):
    """Whether a path, relative to an environment's folder, is in a folder or is a file only administrators see"""
    parts = (path or "").replace("\\", "/").strip("/").split("/")
    return not is_admin() and (parts[0] in USER_HIDDEN_FOLDERS or parts[-1].lower() in USER_HIDDEN_FILES)


def names_hidden_file():
    """A new name in the request (New file, New folder, Rename, Upload) that is one of Harbor's own files"""
    names = [upload.filename or "" for upload in request.files.getlist("files")] if request.files else []
    body = request.get_json(silent=True) if request.is_json else None
    if isinstance(body, dict) and isinstance(body.get("name"), str):
        names.append(body["name"])
    return any(os.path.basename(name.replace("\\", "/")).strip().lower() in USER_HIDDEN_FILES for name in names)


def file_access(site, env, action, path):
    """A user's file action on an environment: Files there, or appsettings*.json alone with Edit appsettings.
    scripts/ is never theirs: what is there runs as root."""
    if action in ("save", "upload", "delete", "rename", "mkdir", "newfile", "create"):
        audit("Files %s on %s · %s: %s" % (action, site, env, path or "/"))
    if is_admin():
        return
    path = (path or "").replace("\\", "/").strip("/")
    if hidden_from_user(path) or ".." in path.split("/") or names_hidden_file():
        abort(403, "You do not have access to this folder.")
    if access.can(me(), site, env, "files"):
        return
    name = path.rsplit("/", 1)[-1].lower()
    if action in ("read", "save") and re.fullmatch(r"appsettings(\.[a-z0-9_-]+)?\.json", name) and access.can(me(), site, env, "appsettings"):
        return
    abort(403, "You do not have access to these files.")


def fs_relative(full):
    if server_files():
        return full.lstrip("/")
    if not (request.view_args or {}).get("root"):
        return rel(full)
    root = fs_root()
    return os.path.relpath(full, root).replace(os.sep, "/") if full != root else ""


def is_site_root(full):
    return full == "/" or full == WEB_ROOT or os.path.dirname(full) == WEB_ROOT or (not server_files() and full == fs_root())


def own_like_parent(path):
    parent = os.stat(os.path.dirname(path))
    os.chown(path, parent.st_uid, parent.st_gid)


# ----------------------------------------------------------------- sites API

def local_sa_password(data, adding=False):
    """sa on SQL Server here (or postgres on PostgreSQL here), without a password typed: the password Harbor keeps (it
    set the server up). An administrator's alone: it may do anything on the server, so a user types the password of
    the login they use (1.0.82: anyone who could add connections was given it)"""
    if not is_admin():
        return
    local = str(data.get("host", "")).strip().strip("[]").lower() in ("localhost", "127.0.0.1", "::1", ".", socket.gethostname().lower())
    if data.get("engine") == "postgres":
        if (adding or data.get("harbor_password")) and not data.get("password") and str(data.get("username", "")).strip().lower() == "postgres" and local:
            try:
                with open("/etc/harbor/secrets/postgres.json", encoding="utf-8") as stream:
                    data["password"] = json.load(stream).get("postgres_password", "")
            except (OSError, ValueError):
                abort(400, "Harbor has no postgres password for PostgreSQL here: type it.")
        return
    if (adding or data.get("harbor_password")) and not data.get("password") and str(data.get("username", "")).strip().lower() == "sa" and local:
        try:
            with open("/etc/harbor/secrets/sql.json", encoding="utf-8") as stream:
                data["password"] = json.load(stream).get("sa_password", "")
        except (OSError, ValueError):
            abort(400, "Harbor has no sa password for SQL Server here: type it.")


@app.route("/api/sql/connections/test", methods=["POST"])
def api_sql_connection_test():
    """A connection as typed, tried without saving it: whether it logs in, and what SQL Server says when it does not"""
    user = me()
    if not (access.is_admin(user) or user.get("manage_connections")):
        abort(403, "The SQL connections are locked for you.")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Expected a connection object")
    # Editing one: its engine is the saved one's
    if data.get("id"):
        try:
            data["engine"] = _sql_module.engine(_sql_module.connection(SQL_CONNECTIONS, data["id"]))
        except ValueError:
            pass
    kind = "postgres" if data.get("engine") == "postgres" else "mssql"
    if not data.get("id") and kind not in access.connection_engines(user):
        abort(403, f"You may not add connections to {'PostgreSQL' if kind == 'postgres' else 'Microsoft SQL Server'}.")
    if not _sql_module.tools_path(kind):
        return error(f"Install the {'PostgreSQL' if kind == 'postgres' else 'Microsoft SQL Server'} tools on the admin server first.", 409)
    source = "Harbor's own " + ("postgres" if kind == "postgres" else "sa") if data.get("harbor_password") else "typed" if data.get("password") else "saved"
    local_sa_password(data, True)
    # Editing one with the password left blank: the saved one
    if data.get("id") and not data.get("password"):
        try:
            data["password"] = _sql_module.connection(SQL_CONNECTIONS, data["id"])["password"]
        except ValueError:
            pass
    settings = {key: data.get(key) for key in ("name", "host", "username", "password")} | {
        "name": data.get("name") or "Test", "port": int(data.get("port") or _sql_module.DEFAULT_PORTS[kind]),
        "trust_certificate": data.get("trust_certificate") is True, "engine": kind}
    try:
        rows = _sql_module.databases(settings)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        return jsonify(ok=False, error=str(_sql_module.connect_error(settings, exc, source)))
    user_databases = [row["name"] for row in rows if row.get("id", 0) > 4]
    return jsonify(ok=True, databases=len(user_databases))


@app.route("/api/sql/connections", methods=["GET", "POST", "PUT", "DELETE"])
def api_sql_connections():
    try:
        # Which engines' tools the admin server has: a connection needs its own
        tools = {kind: bool(_sql_module.tools_path(kind)) for kind in _sql_module.ENGINES}
        tools_available = any(tools.values())
        if request.method in ("POST", "PUT"):
            sent = request.get_json(silent=True) or {}
            kind = sent.get("engine") if request.method == "POST" else None
            if request.method == "PUT" and isinstance(sent.get("id"), str):
                try:
                    kind = _sql_module.engine(_sql_module.connection(SQL_CONNECTIONS, sent["id"]))
                except ValueError:
                    kind = None
            kind = "postgres" if kind == "postgres" else "mssql"
            # A user adds connections only to the SQL Servers they were given (May add SQL connections)
            if request.method == "POST" and kind not in access.connection_engines(me()):
                abort(403, f"You may not add connections to {'PostgreSQL' if kind == 'postgres' else 'Microsoft SQL Server'}.")
            if not tools[kind]:
                return error(f"Install the {'PostgreSQL' if kind == 'postgres' else 'Microsoft SQL Server'} tools on the admin server first.", 409)
        user = me()
        if not access.has_sql(user):
            abort(403, "You do not have access to SQL Server.")
        if request.method != "GET" and not (access.is_admin(user) or user.get("manage_connections")):
            abort(403, "The SQL connections are locked for you.")
        # A user sees the connections they were given, and marks which they may change
        def listed():
            items = _sql_module.public_connections(SQL_CONNECTIONS)
            if not access.is_admin(user):
                items = [item for item in items if item["id"] in (user.get("connections") or {})]
            # An administrator sees who added each one
            # An administrator sees who added each one, and those users added apart from the others
            def who(item):
                found = maker("connections", item["id"]) or {}
                return {"added_by": found.get("name", ""), "added_by_user": bool(found.get("user"))}
            # The login, backup folder and SSH only to an administrator and to the user who added the connection; the
            # address and port go to all who have it, for its connection string (Connect…)
            hidden = ("username", "backup_directory", "ssh_enabled", "ssh_host", "ssh_username", "ssh_port")
            return [dict({key: value for key, value in item.items() if access.is_admin(user) or owns_connection(item["id"]) or key not in hidden},
                         locked=not owns_connection(item["id"]), **(who(item) if access.is_admin(user) else {}))
                    for item in items]
        with SQL_LOCK:
            if request.method in ("POST", "PUT"):
                data = request.get_json(silent=True)
                if not isinstance(data, dict):
                    abort(400, "Expected a connection object")
                source = "Harbor's own sa" if data.get("harbor_password") else "typed" if data.get("password") else "saved"
                local_sa_password(data, request.method == "POST")
                # It is tried before it is saved: a connection that cannot log in is not kept
                check = (lambda fields: _sql_module.check_login(fields, source)) if data.get("test", True) is not False else None
                if request.method == "PUT":
                    if not isinstance(data.get("id"), str) or not data["id"]:
                        abort(400, "Select a SQL connection")
                    if not owns_connection(data["id"]):
                        abort(403, "This connection is locked for you.")
                    identifier = _sql_module.edit_connection(SQL_CONNECTIONS, data, data["id"], check=check)
                    audit("Changed SQL connection " + str(data.get("name") or identifier))
                else:
                    if not access.is_admin(user):
                        # One to a server there is a connection to already (an administrator's, not given to them)
                        host = str(data.get("host", "")).strip().strip("[]").rstrip(".").casefold()
                        port = data.get("port") or _sql_module.DEFAULT_PORTS["postgres" if data.get("engine") == "postgres" else "mssql"]
                        if any(_sql_module.engine(item) == ("postgres" if data.get("engine") == "postgres" else "mssql")
                               and item["host"].strip("[]").rstrip(".").casefold() == host and item["port"] == port
                               for item in _sql_module.connections(SQL_CONNECTIONS)):
                            return error("There is a connection to this server already. An administrator can give it to you, with the databases you may use.")
                    identifier = _sql_module.add_connection(SQL_CONNECTIONS, data, check=check)
                    audit("Added SQL connection " + str(data.get("name") or identifier))
                    note_made("connections", identifier)
                    # What a user makes is theirs: every database on it, and every action
                    if not access.is_admin(user):
                        with CONFIG_LOCK:
                            user.setdefault("connections", {})[identifier] = {
                                "databases": ["*"], "actions": sorted(access.SQL_ACTION_NAMES), "owned": True}
                            save_config()
                return jsonify(connections=listed(), id=identifier, tools_available=tools_available, tools=tools)
            elif request.method == "DELETE":
                data = request.get_json(silent=True)
                if not isinstance(data, dict):
                    abort(400, "Expected a connection object")
                if not owns_connection(data.get("id")):
                    abort(403, "This connection is locked for you.")
                _sql_module.remove_connection(SQL_CONNECTIONS, data.get("id"))
                audit("Removed SQL connection " + str(data.get("id")))
                forget_made_by("connections", data.get("id"))
            return jsonify(connections=listed(), tools_available=tools_available, tools=tools)
    except (OSError, ValueError) as exc:
        app.logger.error("SQL connection operation failed: %s", exc)
        return error(str(exc))


@app.route("/api/sql/<connection_id>/query", methods=["POST"])
def api_sql_query(connection_id):
    data = request.get_json(silent=True) or {}
    require_sql(connection_id, data.get("database") or None, "query")
    try:
        with SQL_LOCK:
            settings = _sql_module.connection(SQL_CONNECTIONS, connection_id)
        started = time.time()
        # Not an administrator: the script is kept to the database it was given for
        output = _sql_module.run_query(settings, data.get("database"), data.get("query"), sandbox=not access.is_admin(me()))
        results, messages = _sql_module.parse_results(output)
        return jsonify(results=results, messages=messages, seconds=round(time.time() - started, 2),
                       output=output.replace(_sql_module.COLUMN_SEPARATOR, " | "))
    except ValueError as exc:
        return error(str(exc))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        # SQL errors are shown in the dialog, as they are what the person needs to fix the script
        return jsonify(error=unplaced(str(exc), locals().get("settings"))[-20000:]), 422


@app.route("/api/sql/<connection_id>/tables")
def api_sql_tables(connection_id):
    require_sql(connection_id, request.args.get("database", ""), "view")
    try:
        with SQL_LOCK:
            settings = _sql_module.connection(SQL_CONNECTIONS, connection_id)
        return jsonify(tables=_sql_module.tables(settings, request.args.get("database", "")))
    except ValueError as exc:
        return error(str(exc))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        app.logger.error("SQL tables failed: %s", exc)
        return error(str(exc), 502)


def sql_settings(connection_id):
    with SQL_LOCK:
        return _sql_module.connection(SQL_CONNECTIONS, connection_id)


SQL_SYSTEM_DATABASES = {"master", "model", "msdb", "tempdb"}
PG_SYSTEM_DATABASES = {"postgres", "template0", "template1"}


def unplaced(text, settings=None):
    """What a server said, for a user who is not told where the server is: its address as "the server" (an
    administrator, and the user who added the connection, are told)"""
    if not settings or is_admin() or owns_connection(settings.get("id")):
        return text
    host, port = str(settings.get("host", "")), str(settings.get("port", ""))
    for place in (f"{host}:{port}", f"{host},{port}", host):
        if place and place not in (":", ","):
            text = text.replace(place, "the server")
    return text


def sql_failure(exc, settings=None):
    """What SQL Server said, for the dialog that sent it: it is what the person needs to put right"""
    if isinstance(exc, ValueError):
        return error(unplaced(str(exc), settings))
    return jsonify(error=unplaced(_sql_design.readable(exc), settings)[-20000:]), 422


@app.route("/api/sql/<connection_id>/table", methods=["GET", "POST"])
def api_sql_table(connection_id):
    """A table's columns for the designer (GET), or a change to a table (POST: create, alter, rename, drop), as its SQL
    first (run false) and then run"""
    data = request.get_json(silent=True) or {} if request.method == "POST" else request.args
    database = data.get("database", "")
    require_sql(connection_id, database, "view" if request.method == "GET" else "tables")
    try:
        settings = sql_settings(connection_id)
        # Microsoft SQL Server's designer, or PostgreSQL's
        design = _sql_design.for_connection(settings) or _sql_design
        engine = "PostgreSQL" if _sql_module.postgres(settings) else "SQL Server"
        if request.method == "GET":
            table = design.read_table(settings, database, data.get("schema") or design.DEFAULT_SCHEMA, data.get("table", "")) if data.get("table") else None
            # A new table is made in one of the database's schemas
            schemas = [] if table else design.schemas(settings, database)
            return jsonify(table=table, schemas=schemas, types=design.OFFERED, functions=design.FUNCTIONS,
                           length_types=design.LENGTH_TYPES, max_types=sorted(design.MAX_TYPES),
                           decimal_types=sorted(design.DECIMAL_TYPES), scale_types=sorted(design.SCALE_TYPES),
                           engine=_sql_module.engine(settings))
        action, schema, table = data.get("action"), data.get("schema") or design.DEFAULT_SCHEMA, data.get("table", "")
        # The server's own databases are not designed here: a table changed in them can break the server
        if str(database).strip().lower() in (PG_SYSTEM_DATABASES if _sql_module.postgres(settings) else SQL_SYSTEM_DATABASES):
            return error(f"{database} is one of {engine}'s own databases: its tables are not changed here.", 403)
        if action == "create":
            sql = design.plan_create(schema, table, data.get("columns"))
        elif action == "alter":
            sql = design.plan_alter(design.read_table(settings, database, schema, table), data.get("columns"))
        elif action == "rename":
            sql = design.plan_rename(schema, table, data.get("new_name", ""))
        elif action == "drop":
            if data.get("confirmation") != table:
                return error("Type the table's name to drop it.")
            sql = design.plan_drop(schema, table)
        else:
            return error("Unknown table action")
        if data.get("run") is True:
            design.apply(settings, sql, database)
            audit(f"SQL table {action}: {database}.{schema}.{table}")
        return jsonify(sql=sql, ran=data.get("run") is True)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return sql_failure(exc, locals().get("settings"))


@app.route("/api/sql/<connection_id>/logins", methods=["GET", "POST"])
def api_sql_logins(connection_id):
    """The SQL logins of the server and the databases they reach (GET), or a change to one (POST), its SQL first (with
    the password masked) and then run. An administrator's, and a user's who may change logins on the connection: they
    see the databases they may, and change only the logins that reach no other database, never a sysadmin"""
    require_sql(connection_id, None, "logins")
    try:
        settings = sql_settings(connection_id)
        # Microsoft SQL Server's logins, or PostgreSQL's roles
        design = _sql_design.for_connection(settings) or _sql_design
        every = design.logins(settings)
        found = scoped_logins(me(), connection_id, every)
        if request.method == "GET":
            # An administrator sees who made each login
            if access.is_admin(me()):
                for login in found["logins"]:
                    login["made_by"] = made_by("logins", login["name"], connection_id)
            return jsonify(**found)
        data = request.get_json(silent=True) or {}
        current = next((item for item in found["logins"] if item["name"] == data.get("name")), None)
        if current is not None and current.get("protected") and not access.is_admin(me()):
            return error("This login reaches databases that are not yours, or is a sysadmin: an administrator changes it.", 403)
        if data.get("action") in ("unsysadmin",) and not access.is_admin(me()):
            return error("Only an administrator takes sysadmin away.", 403)
        if not access.is_admin(me()) and any(not isinstance(item, dict) or item.get("database") not in found["databases"]
                                             for item in data.get("databases") or []):
            return error("You may give a login only the databases you have.", 403)
        if data.get("action") != "create" and current is None:
            return error("No such login")
        if data.get("action") == "create" and current is not None:
            return error("There is a login of that name")
        # One there already that is not theirs: the same words as any name that cannot be used, so a user learns
        # nothing of the logins they do not see (the server's own refusal named it)
        if data.get("action") == "create" and not access.is_admin(me()) and any(
                str(item.get("name", "")).lower() == str(data.get("name", "")).strip().lower() for item in every["logins"]):
            return error("That name cannot be used. Choose another.")
        if data.get("action") == "delete" and data.get("confirmation") != data.get("name"):
            return error("Type the login's name to delete it.")
        sql = design.plan_login(data.get("action"), data, settings, current)
        if data.get("run") is True:
            design.apply(settings, sql)
            audit(f"SQL login {data.get('action')}: {data.get('name')}")
            if data.get("action") == "create":
                note_made("logins", data.get("name"), connection_id)
            elif data.get("action") == "delete":
                forget_made_by("logins", data.get("name"), connection_id)
            # A login a user makes is theirs to see and change, also before it has a database
            if data.get("action") in ("create", "delete") and not access.is_admin(me()):
                change = access.record_made if data["action"] == "create" else access.forget_made
                grant(me()["id"], lambda target: change(target, "logins", data.get("name"), connection_id))
        return jsonify(sql=design.masked(sql, data.get("password")), ran=data.get("run") is True)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return sql_failure(exc, locals().get("settings"))


@app.route("/api/sql/<connection_id>")
def api_sql_status(connection_id):
    try:
        with SQL_LOCK:
            settings = _sql_module.connection(SQL_CONNECTIONS, connection_id)
        require_sql(connection_id, None, "view")
        databases = _sql_module.databases(settings)
        backups = _sql_module.backups(settings)
        # A user sees the databases they were given, and the backups of those
        if not is_admin():
            databases = [item for item in databases if access.can_sql(me(), connection_id, item.get("name"), "view")]
            backups = [item for item in backups if access.can_sql(me(), connection_id, item.get("database_name") or item.get("database"), "view")]
            # Where a backup lies on the server is the administrator's: a user cannot reach the file whatever else they
            # may, and acts on it by its id
            backups = [{key: value for key, value in item.items() if key != "path"} for item in backups]
        # An administrator sees who made each database
        made = {item["name"]: maker("databases", item["name"], connection_id) for item in databases if item.get("id", 5) > 4} if is_admin() else {}
        # Who owns each, and those users made, to be kept apart
        # The users each is given to by name (an administrator's): its owner chip shows them. One given every database on
        # the connection (*) is not each one's
        def named(person, name):
            grant = (person.get("connections") or {}).get(connection_id)
            return bool(person.get("sql")) and isinstance(grant, dict) and name in (grant.get("databases") or [])
        given = {item["name"]: given_to(lambda person, name=item["name"]: named(person, name))
                 for item in databases if item.get("id", 5) > 4} if is_admin() else {}
        return jsonify(databases=databases, backups=backups, made_by={name: who["name"] for name, who in made.items() if who},
                       given_to={name: users for name, users in given.items() if users},
                       user_made=sorted(name for name, who in made.items() if who and who["user"]),
                       local_backup_access=_sql_module.local_backup_access(settings),
                       backup_file_access=_sql_module.backup_file_access(settings), keep=backup_keep_rules(settings),
                       # Its databases converted to SQLite (Convert…), an administrator's: listed under each, to download or delete
                       converted=sql_converted_items(connection_id) if is_admin() else [])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        app.logger.error("SQL overview failed: %s", exc)
        return error(str(exc), 502)


def backup_keep_rules(settings):
    """The backup history's keep rules, for an administrator, where Harbor keeps a history: None where it does not"""
    if not is_admin():
        return None
    try:
        return _sql_module.backup_keep(settings)["keep"]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None


@app.route("/api/sql/<connection_id>/keep", methods=["POST"])
def api_sql_keep(connection_id):
    """The backup history's keep rules saved on the connection's server (an administrator's): each backup leaves a copy
    there, thinned by them as Proxmox thins its backups, and the copies they no longer keep are deleted at once"""
    require_admin()
    data = request.get_json(silent=True) or {}
    try:
        with SQL_LOCK:
            settings = _sql_module.connection(SQL_CONNECTIONS, connection_id)
        saved = _sql_module.backup_keep(settings, data.get("keep"))
        keep, removed = saved["keep"], saved.get("removed") or []
        audit(f"SQL backup history of {settings.get('name') or connection_id} keeps " + ", ".join(f"{key} {value}" for key, value in keep.items())
              + (f"; {len(removed)} cop{'y' if len(removed) == 1 else 'ies'} deleted" if removed else ""))
        return jsonify(keep=keep, removed=len(removed))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        return sql_failure(exc, locals().get("settings"))


SYSTEM_UPDATE_LOCK = threading.Lock()
SYSTEM_UPDATE_CACHE = {}


@app.route("/api/system-update/run", methods=["GET", "POST"])
def api_run_system_update():
    require_admin()
    path = Path(DATA) / "system-update.json"
    log = Path(DATA) / "system-update.log"
    with SYSTEM_UPDATE_LOCK:
        state = json.loads(path.read_text()) if path.exists() else {"status": "idle"}
        if request.method == "GET":
            if state["status"] == "error":
                state["output"] = log.read_text(errors="replace")[-12000:] if log.exists() else ""
            elif state["status"] == "running" and log.exists():
                # The step it is on: the last line the update wrote, without terminal colours
                lines = [re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line).strip()
                         for line in log.read_text(errors="replace")[-4000:].splitlines()]
                state["step"] = next((line for line in reversed(lines) if line), "")[:160]
            return jsonify(state)
        if state["status"] == "running":
            abort(409, "A system update is already running")
        # A rollback runs as an update does: the admin starts again on the release it goes back to
        sent = request.get_json(silent=True) or {}
        rollback = sent.get("action") == "rollback"
        if rollback:
            # The release chosen among those kept here, or the one before this one
            kept = rollback_releases()
            if not kept:
                abort(400, "There is no earlier release of Harbor to go back to.")
            name = sent.get("release") or kept[0]["name"]
            earlier = next((item for item in kept if item["name"] == name), None)
            if not earlier:
                abort(400, "That release is not kept here: choose one of the earlier releases.")
            command = ["/usr/bin/python3", HARBOR_COMMAND, "self", "rollback", earlier["name"]]
        else:
            _, command, _ = build_command({"kind": "update_system"})
        helper = Path(LIB_DIR) / "system_update.py"
        if not helper.is_file():
            abort(400, "System update helper is missing")
        job = uuid.uuid4().hex
        descriptor = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(descriptor, "w") as stream:
                # The versions are kept with the job, so a page reloaded during the update still shows them
                state = {"id": job, "status": "running", "started": time.time(), "from": installed_version(),
                         "to": "v" + earlier["version"] if rollback else update_target(), "rollback": rollback}
                temporary = path.with_suffix(".tmp")
                with open(temporary, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as status_stream:
                    json.dump(state, status_stream)
                os.replace(temporary, path)
                subprocess.Popen([sys.executable, str(helper), str(path), job, *command],
                                 cwd="/", stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        except OSError as exc:
            state.update(status="error", error=str(exc))
            path.write_text(json.dumps(state))
            app.logger.error("Could not start system update: %s", exc)
            abort(500, "Could not start system update")
        return jsonify(state)


def _update_source():
    """Where updates come from, and where the installed code came from (harbor/install/update.py): an installation
    from another repository (VNS 1.x) takes any release there as newer, as VNS Harbor starts its own versions"""
    try:
        from harbor.install import update as harbor_update
        return harbor_update.REPOSITORY, harbor_update.installed_repository(HARBOR_DIR)
    except (ImportError, OSError):
        return "schlagerdk/VNS.Harbor", ""


GITHUB_REPO, INSTALLED_FROM = _update_source()
UPDATE_DETAILS = {}


def installed_version():
    """The version in VERSION of the installed VNS, or empty for an installation from before versions"""
    text = read_text(os.path.join(HARBOR_DIR, "VERSION")).strip()
    return text if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", text) else ""


def installed_revision():
    """The commit the installed code is: the release's (release.json), or .vns-version beside the admin (VNS 1.x)"""
    try:
        release = json.loads(read_text(os.path.join(HARBOR_DIR, "release.json")) or "{}")
    except ValueError:
        release = {}
    if release.get("revision"):
        return release["revision"]
    path = Path(DATA) / ".vns-version"
    return path.read_text().strip() if path.exists() else ""


def version_key(value):
    return tuple(int(part) for part in value.split("."))


def github_get(url, raw=False):
    request = urllib.request.Request(url, headers={"User-Agent": "VNS-Admin", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        body = response.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
    return body if raw else json.loads(body)


GITHUB_RELEASES = {"etag": None, "releases": None, "blocked_until": 0.0}


def github_releases():
    """The published releases, newest first, or None when there are none or GitHub cannot be read. GitHub is
    asked with the ETag of the last answer: an unchanged answer (304) does not count against its rate limit."""
    now = time.time()
    if now < GITHUB_RELEASES["blocked_until"]:
        return GITHUB_RELEASES["releases"]
    headers = {"User-Agent": "VNS-Admin", "Accept": "application/vnd.github+json"}
    if GITHUB_RELEASES["etag"] and GITHUB_RELEASES["releases"] is not None:
        headers["If-None-Match"] = GITHUB_RELEASES["etag"]
    request = urllib.request.Request(f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=30", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))
            etag = response.headers.get("ETag")
        releases = []
        for release in data if isinstance(data, list) else []:
            tag = str(release.get("tag_name", "")).lstrip("vV")
            if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", tag):
                continue
            releases.append({"version": tag, "name": str(release.get("name") or "v" + tag)[:200],
                             "notes": str(release.get("body") or "")[:20000], "url": str(release.get("html_url", "")),
                             "date": str(release.get("published_at") or "")})
        releases.sort(key=lambda item: version_key(item["version"]), reverse=True)
        GITHUB_RELEASES.update(etag=etag, releases=releases)
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429) and exc.headers.get("X-RateLimit-Remaining") == "0":
            reset = float(exc.headers.get("X-RateLimit-Reset") or 0)
            GITHUB_RELEASES["blocked_until"] = max(now + 60, min(reset, now + 3600))
            app.logger.warning("GitHub rate limit reached; the release check waits")
        elif exc.code != 304:
            app.logger.warning("Could not read the releases: %s", exc)
    except (OSError, ValueError) as exc:
        app.logger.warning("Could not read the releases: %s", exc)
    return GITHUB_RELEASES["releases"]


def commit_details(installed, latest):
    """Before the first release: the latest commit on main, and a link to every change since the installed one.
    Read from GitHub once per new commit."""
    if UPDATE_DETAILS.get("latest") == latest and UPDATE_DETAILS.get("installed") == installed:
        return UPDATE_DETAILS["details"]
    details = {"compare_url": f"https://github.com/{GITHUB_REPO}/compare/{installed}...{latest}" if installed
               else f"https://github.com/{GITHUB_REPO}/commits/main"}
    try:
        commit = github_get(f"https://api.github.com/repos/{GITHUB_REPO}/commits/{latest}")
        message = str(commit.get("commit", {}).get("message", ""))
        details["latest_commit"] = {"subject": message.split("\n", 1)[0][:300], "body": message.partition("\n")[2].strip()[:3000],
                                    "url": str(commit.get("html_url", "")), "date": str(commit.get("commit", {}).get("committer", {}).get("date", ""))}
    except (OSError, ValueError, AttributeError) as exc:
        app.logger.warning("Could not read the latest commit: %s", exc)
    UPDATE_DETAILS.update(latest=latest, installed=installed, details=details)
    return details


RELEASE_TAGS = {"checked_at": 0.0, "versions": None}


def release_versions():
    """The released versions, newest first, from the repository's tags. git does not count against GitHub's
    limit on API calls, so the version is known also when the release notes cannot be read. Kept a minute."""
    if RELEASE_TAGS["versions"] is not None and time.time() - RELEASE_TAGS["checked_at"] < 60:
        return RELEASE_TAGS["versions"]
    result = subprocess.run(["git", "ls-remote", "--tags", "--refs", f"https://github.com/{GITHUB_REPO}.git"],
                            capture_output=True, text=True, timeout=15, check=True)
    versions = [line.split("refs/tags/v", 1)[1] for line in result.stdout.splitlines() if "refs/tags/v" in line]
    versions = sorted((version for version in versions if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)),
                      key=version_key, reverse=True)
    RELEASE_TAGS.update(checked_at=time.time(), versions=versions)
    return versions


def update_target():
    """What an update installs: the newest release, or main before there is one"""
    try:
        versions = release_versions()
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.error("Could not read the releases: %s", exc)
        abort(502, "Could not read the releases on GitHub. Try again in a minute.")
    return "v" + versions[0] if versions else ""


@app.route("/api/system-update")
def api_system_update():
    require_admin()
    return jsonify(**system_update_status(request.args.get("refresh") == "1"))


def system_update_status(refresh=False):
    """Whether a newer Harbor is out: read again from GitHub at most once a minute, unless refresh"""
    with SYSTEM_UPDATE_LOCK:
        if not refresh and SYSTEM_UPDATE_CACHE and time.monotonic() - SYSTEM_UPDATE_CACHE["checked_at"] < 60:
            return SYSTEM_UPDATE_CACHE["result"]
        try:
            installed = installed_revision()
            if installed and not re.fullmatch(r"[0-9a-f]{40}", installed):
                raise ValueError("Invalid installed version marker")
            version = installed_version()
            versions = release_versions()
            if versions:
                # The tags decide which release an update installs. The notes come from GitHub's API, which may be
                # out of reach (it allows few calls without a login): then the versions are shown without them.
                newest = versions[0]
                newer_versions = [item for item in versions if not version or INSTALLED_FROM != GITHUB_REPO
                                  or version_key(item) > version_key(version)]
                notes = {release["version"]: release for release in (github_releases() or [])}
                releases = [notes.get(item) or {"version": item, "name": "v" + item, "notes": "", "url": f"https://github.com/{GITHUB_REPO}/releases/tag/v{item}", "date": ""}
                            for item in newer_versions[:10]]
                response = {"status": "available" if newer_versions else "current", "mode": "release", "installed": installed,
                            "installed_version": version, "latest_version": newest, "releases": releases,
                            "notes_unavailable": bool(newer_versions) and not any(item in notes for item in newer_versions),
                            "compare_url": f"https://github.com/{GITHUB_REPO}/compare/v{version}...v{newest}" if version and newer_versions
                            else f"https://github.com/{GITHUB_REPO}/releases/tag/v{newest}"}
            elif INSTALLED_FROM != GITHUB_REPO:
                # The new repository has no release yet: there is nothing to update to (never its branch)
                response = {"status": "current", "mode": "release", "installed": installed, "installed_version": version,
                            "latest_version": version, "releases": []}
            else:
                # Before the first release: the newest commit on main (only in the repository it was installed from)
                result = subprocess.run(
                    ["git", "ls-remote", f"https://github.com/{GITHUB_REPO}.git", "HEAD"],
                    capture_output=True, text=True, timeout=15, check=True)
                fields = result.stdout.strip().split()
                if len(fields) != 2 or fields[1] != "HEAD" or not re.fullmatch(r"[0-9a-f]{40}", fields[0]):
                    raise ValueError("GitHub returned an invalid version")
                latest = fields[0]
                response = {"status": "unknown" if not installed else "available" if installed != latest else "current",
                            "mode": "commit", "installed": installed, "latest": latest, "installed_version": version}
                if response["status"] != "current":
                    response.update(commit_details(installed, latest))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            app.logger.error("System update check failed: %s", exc)
            response = {"status": "error", "error": "Could not check GitHub for updates. Try again in one minute."}
        response["rollback"] = rollback_release()
        response["rollbacks"] = rollback_releases()
        SYSTEM_UPDATE_CACHE.update(checked_at=time.monotonic(), result=response)
        return response


@app.route("/api/fix-permissions/auto")
def api_fix_permissions_auto():
    """Harbor's nightly Fix permissions: whether its job is in place, when it runs, and how its last run ended"""
    require_admin()
    try:
        from harbor.core.system import System
        from harbor.sites import permissions_auto
        return jsonify(permissions_auto.status(System()))
    except (ImportError, OSError) as exc:
        app.logger.error("Could not read the nightly Fix permissions: %s", exc)
        return jsonify(on=False, at="", last=None, unavailable=True)


@app.route("/api/system-update/auto")
def api_system_update_auto():
    """Whether Harbor updates itself, when, and how its last run ended (harbor/install/autoupdate.py)"""
    require_admin()
    try:
        from harbor.core.system import System
        from harbor.install import autoupdate
        return jsonify(autoupdate.status(System()))
    except (ImportError, OSError) as exc:
        app.logger.error("Could not read the automatic updates: %s", exc)
        return jsonify(on=False, time="04:00", last=None, unavailable=True)


def rollback_releases():
    """The releases a rollback can go back to ({version, name, installed}), newest first: those installed before the one
    in use and kept here, from VNS Harbor (harbor self rollback <name>)"""
    try:
        from harbor.core.system import System
        from harbor.install import release
        earlier, _ = release.rollback_targets(System())
    except (ImportError, OSError, ValueError):
        return []
    # A test build (dev/deploy.sh, its folder ends in -dev) has the version of the release it was made from: said with -dev,
    # so it is not taken for that release
    return [{"version": item["version"] + ("-dev" if item["name"].endswith("-dev") else ""), "name": item["name"], "installed": item["installed"]}
            for item in earlier]


def rollback_release():
    """The release a rollback goes back to by itself ({version, name, installed}): the one before the one in use, or None"""
    kept = rollback_releases()
    return kept[0] if kept else None


UPDATE_CHECK_LOCK = threading.Lock()
UPDATE_CHECK = {"running": False, "completed": 0, "total": 0, "errors": [], "pending": [], "results": {}}


def check_site_updates(name):
    try:
        result = _publish_module.check_updates(os.path.join(WEB_ROOT, name))
        with UPDATE_CHECK_LOCK:
            UPDATE_CHECK["results"][name] = result
    except (OSError, ValueError, RuntimeError) as exc:
        app.logger.error("Package update check failed for %s: %s", name, exc, exc_info=True)
        with UPDATE_CHECK_LOCK:
            UPDATE_CHECK["errors"].append(name)
    finally:
        with UPDATE_CHECK_LOCK:
            if name in UPDATE_CHECK["pending"]:
                UPDATE_CHECK["pending"].remove(name)
            UPDATE_CHECK["completed"] += 1


def check_all_updates(names):
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(check_site_updates, names))
    finally:
        with UPDATE_CHECK_LOCK:
            UPDATE_CHECK["running"] = False


@app.route("/api/package-updates", methods=["GET", "POST"])
def api_package_updates():
    if request.method == "POST":
        require_admin()
    with UPDATE_CHECK_LOCK:
        if request.method == "POST" and not UPDATE_CHECK["running"]:
            names = [name for name in site_dirs() if name != ADMIN_SITE
                     and any(os.path.isfile(path) for path in glob.glob(os.path.join(WEB_ROOT, name, "*.csproj")))]
            # The overview sends the sites it shows, so a search or filter limits the check to them
            wanted = (request.get_json(silent=True) or {}).get("sites")
            if wanted is not None:
                if not isinstance(wanted, list) or any(not isinstance(name, str) for name in wanted):
                    return error("Invalid site selection", 400)
                names = [name for name in names if name in set(wanted)]
                if not names:
                    return error("None of the selected sites has a C# project to check", 400)
            UPDATE_CHECK.update(running=True, completed=0, total=len(names), errors=[], pending=list(names), results={})
            try:
                threading.Thread(target=check_all_updates, args=(names,), daemon=True).start()
            except RuntimeError:
                UPDATE_CHECK["running"] = False
                app.logger.exception("Could not start package update checks")
                return error("Could not start package update checks", 500)
        return jsonify(**UPDATE_CHECK)

# The newest Umbraco on nuget.org, asked in the background and kept an hour (a failed ask is tried again in 5 minutes)
NEWEST_UMBRACO = {"versions": [], "checked": 0.0, "asking": False}
NEWEST_UMBRACO_LOCK = threading.Lock()


def umbraco_version_key(version):
    return [int(part) if part.isdigit() else 0 for part in version.split("+")[0].split(".")]


def newest_umbraco_of(versions, major):
    """The newest stable Umbraco of the given major version, or none"""
    fitting = [item for item in versions if isinstance(item, str) and VERSION_RE.fullmatch(item) and "-" not in item
               and item.split(".")[0] == major]
    return max(fitting, key=umbraco_version_key) if fitting else ""


def ask_newest_umbraco():
    versions = None
    try:
        request = urllib.request.Request("https://api.nuget.org/v3-flatcontainer/umbraco.cms/index.json", headers={"User-Agent": "VNS-Harbor"})
        with urllib.request.urlopen(request, timeout=10) as response:
            versions = json.loads(response.read(4 * 1024 * 1024).decode("utf-8")).get("versions")
    except (OSError, ValueError) as exc:
        app.logger.warning("Could not read Umbraco's versions on nuget.org: %s", exc)
    with NEWEST_UMBRACO_LOCK:
        NEWEST_UMBRACO["asking"] = False
        if isinstance(versions, list):
            NEWEST_UMBRACO.update(versions=versions, checked=time.time())
        else:
            NEWEST_UMBRACO["checked"] = time.time() - 3600 + 300


def default_umbraco_version():
    """The Umbraco version a new site gets when none is given: the newest on nuget.org of the major version harbor site
    create is made for (DEFAULT_UMBRACO_VERSION: its templates and the VNS.Harbor package follow that major), else that
    version itself. Never waits for nuget.org: the first ask gives the known version and asks in the background."""
    text = read_text(os.path.join(HARBOR_DIR, "harbor/sites/create.py")) or ""
    match = re.search(r'^DEFAULT_UMBRACO_VERSION = "([0-9][0-9A-Za-z.\-]*)"', text, re.M)
    known = match.group(1) if match else ""
    if not known:
        return ""
    with NEWEST_UMBRACO_LOCK:
        if not NEWEST_UMBRACO["asking"] and time.time() - NEWEST_UMBRACO["checked"] > 3600:
            NEWEST_UMBRACO["asking"] = True
            try:
                threading.Thread(target=ask_newest_umbraco, daemon=True).start()
            except RuntimeError:
                NEWEST_UMBRACO["asking"] = False
        versions = NEWEST_UMBRACO["versions"]
    newest = newest_umbraco_of(versions, known.split(".")[0])
    return newest if newest and umbraco_version_key(newest) > umbraco_version_key(known) else known


def parse_dotnet_templates(output):
    lines = output.splitlines()
    for index, line in enumerate(lines):
        columns = list(re.finditer(r"-{2,}", line))
        if len(columns) >= 4 and not line.replace("-", "").strip():
            break
    else:
        raise ValueError("Could not parse the dotnet new list table.")
    templates = []
    seen = set()
    for line in lines[index + 1:]:
        if not line.strip():
            continue
        values = [line[column.start():columns[position + 1].start() if position + 1 < len(columns) else None].strip()
                  for position, column in enumerate(columns)]
        name, short_names, language, tags = values[:4]
        if not name or not short_names:
            raise ValueError("Incomplete template entry in dotnet new list.")
        for short_name in short_names.split(","):
            short_name = short_name.strip()
            if not re.fullmatch(r"[A-Za-z0-9.][A-Za-z0-9._-]*", short_name):
                raise ValueError("Invalid template short name in dotnet new list.")
            if short_name not in seen:
                seen.add(short_name)
                templates.append({"name": name, "short_name": short_name, "language": language, "tags": tags})
    if not templates:
        raise ValueError("dotnet new list returned no installed templates.")
    return sorted(templates, key=lambda template: (template["short_name"].casefold(), template["short_name"]))


@app.route("/api/dotnet/templates")
def api_dotnet_templates():
    if not access.creates_sites(me()):
        abort(403, "You cannot create sites.")
    try:
        templates = installed_dotnet_templates()
        packages = installed_template_packages()
        return jsonify(templates=[template | packages.get(template["short_name"], {}) for template in templates])
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("Could not list .NET templates: %s", exc)
        return error("Could not load installed .NET templates. Check the .NET SDK and server logs.", 502)


def dotnet_template_output(arguments):
    env = dict(os.environ, HOME="/root", DOTNET_CLI_UI_LANGUAGE="en-US",
               LANG="C.UTF-8", DOTNET_NOLOGO="1", TERM="dumb")
    root = dotnet_root_dir()
    if root:
        env["DOTNET_ROOT"] = root
    # From a folder that is always there: dotnet asks for its working folder as it starts, and the admin's own can be a
    # release folder an update has just replaced ("Could not load installed .NET templates")
    result = subprocess.run(["dotnet", "new", *arguments], capture_output=True, text=True, timeout=60, env=env, cwd="/")
    if result.returncode:
        raise ValueError((result.stderr or result.stdout).strip() or "dotnet template command failed")
    return result.stdout


def installed_dotnet_templates():
    templates = parse_dotnet_templates(dotnet_template_output(
        ["list", "--type", "project", "--language", "C#", "--tag", "Web"]))
    return [template for template in templates
            if "web" in template["tags"].casefold().split("/")
            and "C#" in template["language"]
            and not re.search(r"\b(?:library|worker|test|desktop|extension|plugin)\b",
                              template["tags"], re.I)
            and template["short_name"] not in ("blazorwasm", "blazorwasm-empty")]


def parse_template_packages(output):
    packages = {}
    package = ""
    version = ""
    in_templates = False
    for line in output.splitlines():
        if not line.strip():
            continue
        if re.fullmatch(r"   \S.*", line):
            package = line.strip()
            version = ""
            in_templates = False
        elif line.strip().startswith("Version:"):
            version = line.strip().removeprefix("Version:").strip()
        elif line.strip() == "Templates:":
            in_templates = True
        elif line.strip().endswith(":"):
            in_templates = False
        elif in_templates:
            match = re.search(r"\(([^()]+)\)(?:\s+.*)?$", line.strip())
            if not match:
                raise ValueError("Could not parse installed template package entries.")
            for short_name in match.group(1).split(","):
                short_name = short_name.strip()
                details = {"package": package, "installed_version": version}
                if short_name in packages and packages[short_name] != details:
                    raise ValueError("Multiple installed packages provide template: " + short_name)
                packages[short_name] = details
    return packages


def installed_template_packages():
    return parse_template_packages(dotnet_template_output(["uninstall"]))


@app.route("/api/sites")
def api_sites():
    names = site_dirs()
    adopted = adopted_sites(names)
    names = [name for name in names if name not in adopted]
    units = []
    for n in names:
        units.extend(site_units(n))
    states = service_states(units)
    # A static site has no service of its own: Apache serves it, so it is up while Apache is
    states[APACHE_STATE] = apache_state()
    with ThreadPoolExecutor(max_workers=8) as executor:
        sites = list(executor.map(lambda name: site_info(name, states), names))
    adoption_candidates(sites)
    # AI working on a site now (a chat busy, whoever's): its main folder ("main") or an environment's ("env")
    working = ai_busy_sites()
    for site in sites:
        if site["name"] in working:
            site["ai_busy"] = sorted(working[site["name"]])
    with UPDATE_CHECK_LOCK:
        update_check = dict(UPDATE_CHECK, pending=list(UPDATE_CHECK["pending"]),
                            results=dict(UPDATE_CHECK["results"]), errors=list(UPDATE_CHECK["errors"]))
    user = me()
    if not access.is_admin(user):
        # A user sees the sites and environments they were given, and nothing of the rest
        visible = []
        for site in sites:
            if site["name"] == ADMIN_SITE:
                continue
            environments = [env for env in site["environments"]
                            if access.sees_env(user, site["name"], "main" if env.get("key") == "main" else env.get("target") or "prod")]
            if environments:
                # Whether they have all of it (Delete everything): every environment, the main site too
                shown = {**site, "environments": environments, "adopt_into": [], "managed_by": site.get("managed_by"),
                         "has_all": len(environments) == len(site["environments"]),
                         # A lock is the administrators': those the site is given to work on it as before
                         "locked": None, "env_locks": {}}
                # The NuGet packages only to those who may see them
                if not access.can(user, site["name"], "main", "packages_view"):
                    shown.update(packages=[], package_updates=[], package_errors=[], updates="", packages_hidden=True)
                visible.append(shown)
        sites = visible
        names = {site["name"] for site in sites}
        update_check = dict(update_check, pending=[name for name in update_check["pending"] if name in names],
                            results={name: value for name, value in update_check["results"].items() if name in names})
    else:
        # An administrator sees who each site is given to, and who made it
        claim_unknown_sites()
        for site in sites:
            site["given_to"] = given_to(lambda person, name=site["name"]: access.site_access(person, name) is not None)
            maker = made_by("sites", site["name"])
            if maker:
                site["made_by"] = maker
    site_usage(sites)
    if not access.is_admin(user):
        sites = [{**site, "environments": [user_usage_of(env) for env in site.get("environments") or []]} for site in sites]
    # The user's own chats at work (the header's AI shows Solution AI's; the page tells when each is done)
    ai_mine = ai_busy_of(ai_uid())
    return jsonify(sites=sites, defaults={"umbraco_version": default_umbraco_version()}, update_check=update_check,
                   ai_top_busy=any(chat["top"] for chat in ai_mine), ai_mine=ai_mine)


def user_usage_of(env):
    """An environment as a user is shown it: what it uses is the administrators' (the server's memory and CPU), but its
    folder on disk against a limit set on it, so they know they have one and how near they are to it"""
    shown = {key: value for key, value in env.items() if key not in ("usage", "disk_limit")}
    limit = (env.get("disk_limit") or {}).get("mb")
    used = (env.get("usage") or {}).get("disk_mb")
    if limit and used is not None:
        shown.update(usage={"disk_mb": used}, disk_limit={key: value for key, value in env["disk_limit"].items() if key in ("mb", "kind", "shared")})
    return shown


def site_usage(sites):
    """Each environment running here, what it uses: its memory and cache now, and its CPU over the last 5 minutes
    (lib/server_health.py samples it); none where it is not read"""
    # The limit its folder is held to, beside its disk: the one given to the environment, else, where the site is that
    # folder alone, the site's own (the server's, else its user's), as Usage has them
    try:
        limits = _usage.load_limits(DATA)
        owners = _usage.site_owners(_usage.plain_users(DATA))
    except (OSError, ValueError):
        limits, owners = {}, {}
    for site in sites:
        envs = site.get("environments") or []
        name = site.get("name")
        # The site's own limit (the server's, else its user's): for all its environments together
        site_limit = {"mb": limits.get(f"site|{name}"), "kind": "site"}
        if site_limit["mb"] is None and name in owners:
            site_limit = {"mb": _usage.site_limit(owners[name], name), "kind": "user"}
        # The whole solution's, for the site's head (its environments' folders together, as their cards read them)
        if site_limit["mb"]:
            site["disk_limit"] = site_limit
        for env in envs:
            # Which it is, for an administrator to change it there: the environment's, the site's, or its user's. One of
            # several with none of its own is held to the site's with the others (shared: its card shows all of them)
            limit = {"mb": limits.get(f"environment|{name}|{env.get('key')}"), "kind": "environment"}
            if limit["mb"] is None and site_limit["mb"]:
                limit = {**site_limit, **({} if len(envs) == 1 else {"shared": True})}
            if not limit["mb"]:
                limit = {"mb": None, "kind": "site" if len(envs) == 1 else "environment"}
            env["disk_limit"] = limit
    try:
        found = {unit.lower(): usage for unit, usage in _health.sites_latest().items()}
        folders = _health.sites_disk()
    except (OSError, ValueError):
        return
    for site in sites:
        # One on another server says what it uses there itself (remote_status): not this server's of the same name
        for env in [env for env in site.get("environments") or [] if env.get("mode") not in ("remote", "windows")]:
            usage = found.get(str(env.get("unit") or "").lower())
            if usage:
                env["usage"] = usage
            # A static one (no service: Apache serves it) has its folder on disk alone
            elif not env.get("unit") and folders.get(str(env.get("path") or site.get("name") or "").lower()):
                env["usage"] = folders[str(env.get("path") or site.get("name")).lower()]


def write_lock(site, file, record):
    folder = os.path.join(HARBOR_SITES, site)
    os.makedirs(folder, mode=0o755, exist_ok=True)
    handle, made = tempfile.mkstemp(dir=folder, prefix=".locked-")
    with os.fdopen(handle, "w") as stream:
        json.dump(record, stream)
    os.chmod(made, 0o644)
    os.replace(made, os.path.join(folder, file))


def lock_handed_over(sites, why):
    """Sites a user made or was given, locked for the administrators: they are the user's now. An administrator
    unlocks one to work on it"""
    for site in sites:
        if isinstance(site, str) and SITE_NAME_RE.fullmatch(site) and site not in (".", "..", ADMIN_SITE) \
                and os.path.isdir(os.path.join(WEB_ROOT, site)) and not site_lock(site):
            try:
                write_lock(site, LOCK_FILE, {"by": "", "at": int(time.time()), "why": why})
                audit(f"Locked {site}: {why}")
            except OSError:
                app.logger.exception("Could not lock %s", site)


@app.route("/api/sites/name-check")
def api_site_name_check():
    """Why a new site cannot have the folder name typed in New site, or "" when it can: its Create site is off until it
    can (a name a site or an environment here has, by its folder, service or config). Nothing is changed."""
    if not access.creates_sites(me()):
        abort(403, "You cannot create sites.")
    name = request.args.get("name", "").strip()
    if not name:
        return jsonify(problem="")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "site", "name-check", name],
                                capture_output=True, text=True, timeout=30, cwd=HARBOR_DIR)
        return jsonify(problem=json.loads(result.stdout.strip().splitlines()[-1])["problem"])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError):
        app.logger.exception("name check")
        # Not known: creating it says it, as before
        return jsonify(problem="")


@app.route("/api/sites/<name>/rename-check")
def api_site_rename_check(name):
    """Why a site cannot be given the name typed in its Rename… dialog, or "" when it can: its button is off until a
    name it can have is typed (a name taken here, by a site or what one leaves). Nothing is changed."""
    if not is_admin():
        abort(403, "Only an administrator renames a site")
    site = site_arg({"site": name})
    new = request.args.get("to", "").strip().lower()
    # An environment of it (env: its target), or the site
    env = request.args.get("env")
    target = target_arg(site, {"target": env}) if env else ""
    if not NAME_RE.fullmatch(new) or new in (".", ".."):
        return jsonify(problem="Letters, numbers, dots and hyphens.")
    project = request.args.get("project", "").strip()
    if project and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", project):
        return jsonify(problem="A project name has letters, numbers, dots, hyphens and underscores.")
    if new == site and not target and not project:
        return jsonify(problem="")
    argv = (with_target(["/usr/bin/python3", HARBOR_COMMAND, "env", "rename", site, new, "--check"], target) if target
            else ["/usr/bin/python3", HARBOR_COMMAND, "site", "rename", site, new, *(["--project", project] if project else []), "--check"])
    try:
        result = subprocess.run(argv,
                                capture_output=True, text=True, timeout=30, cwd=HARBOR_DIR)
        return jsonify(problem=json.loads(result.stdout.strip().splitlines()[-1])["problem"])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError):
        app.logger.exception("rename check")
        # Not known: the rename itself says it, as before
        return jsonify(problem="")


@app.route("/api/sites/<name>/lock", methods=["POST"])
def api_site_lock(name):
    """Lock a site, or unlock it (an administrator's): its name typed to confirm either. Locked, Harbor changes nothing
    of it, by hand or by a multi action, until it is unlocked. With env, one of its environments alone, its binding
    typed. The main site is never locked alone (the whole site is): one locked so before can still be unlocked"""
    require_admin()
    site = site_arg({"site": name})
    data = request.get_json(silent=True) or {}
    locked = data.get("locked")
    if not isinstance(locked, bool):
        abort(400, "Lock or unlock")
    # The admin site is Harbor itself: updates change it, so it is never locked (one locked before can be unlocked)
    if locked and site == ADMIN_SITE:
        abort(400, "The admin site is Harbor itself and is not locked.")
    env = data.get("env")
    if env is None:
        if data.get("confirmation") != site:
            abort(400, f"Type {site} to confirm.")
        file, what = LOCK_FILE, site
    else:
        if not isinstance(env, str) or not ENV_LOCK_RE.fullmatch(env):
            abort(400, "Unknown environment")
        if locked and env == "main":
            abort(400, "The main site is not locked alone: lock the whole site with Lock site.")
        found = next((item for item in site_info(site, {}).get("environments", [])
                      if (item.get("key") == "main" and env == "main") or (item.get("key") != "main" and (item.get("target") or "prod") == env)), None)
        if found is None:
            abort(400, "Unknown environment")
        names = [value for value in (found.get("binding"), found.get("display_binding")) if value] or [env]
        if data.get("confirmation") not in names:
            abort(400, f"Type {names[-1]} to confirm.")
        file, what = f"locked.{env}.json", f"{site} · {env}"
    path = os.path.join(HARBOR_SITES, site, file)
    if locked:
        write_lock(site, file, {"by": (me() or {}).get("username") or "", "at": int(time.time())})
    else:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
    audit(f"{'Locked' if locked else 'Unlocked'} {what}")
    return jsonify(locked=site_lock(site) if env is None else env_lock(site, env))


# A site's history (phase 19, lib/site_history.py): Changes on each environment here, for those with Files on it
def history_folders(site):
    """{environment: folder} whose history is kept: the main site's folder and each environment's here"""
    root = os.path.join(WEB_ROOT, site)
    found = {"main": root} if os.path.isdir(root) else {}
    try:
        found.update(local_environment_folders(root))
    except Exception:  # noqa: BLE001 - an environment that cannot be read has no history yet
        pass
    return found


def history_skip(site, folder):
    """The folders in one that have a history of their own: an environment's in the main site's folder"""
    real = os.path.realpath(folder)
    return [os.path.relpath(os.path.realpath(other), real) for other in history_folders(site).values()
            if os.path.realpath(other).startswith(real + os.sep)]


def history_ready(site, folder):
    """Its history, started when it has none. True when it was started now"""
    return site_history.ensure(folder, history_skip(site, folder), site_history.site_excludes(site))


def history_folder(name, env, action="changes"):
    """A site's environment folder whose history is read (Changes) or changed (Roll back: Files)"""
    site = site_arg({"site": name})
    # The admin site's files are Harbor's own state: no history is kept of them (history_tracked)
    if site == ADMIN_SITE:
        abort(404, "The admin site has no Changes.")
    key = env or "main"
    folder = history_folders(site).get(key)
    if not folder:
        abort(404, "That environment has no folder here.")
    require_site(site, key, action)
    return site, key, folder


def history_snapshot(site, folder, reason):
    """A snapshot taken by Harbor itself (before AI, after a publish): never in the way of what it is taken for. None of a
    site whose Changes are turned off"""
    # The admin site's files are Harbor's own state: never a history of them (after its AI or an update, say)
    if site == ADMIN_SITE:
        return
    real = os.path.realpath(folder)
    env = next((key for key, found in history_folders(site).items() if os.path.realpath(found) == real), None)
    if not site_history.tracked(site, env):
        return
    try:
        if history_ready(site, folder):
            return
        # A start (Changes turned on, Accept) is taken also when the files are as they were: the changes are listed from it
        site_history.snapshot(folder, reason, force=reason in site_history.STARTS)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        app.logger.warning("History of %s: %s", folder, exc)


def history_after_task(payload):
    """The sites a task publishes (or updates the packages of), whose folders get a snapshot when it is done"""
    kind, action = payload.get("kind"), payload.get("action")
    if kind == "bulk" and action in ("local", "prod", "both", "outdated"):
        return [site for site in payload.get("sites") or [] if isinstance(site, str)]
    if kind == "publish_both" or (kind == "script" and payload.get("script") in ("publish.sh", "publish_local.sh", "publish_prod.sh", "outdated.sh")):
        return [payload["site"]] if isinstance(payload.get("site"), str) else []
    return []


def history_publishing(site, folder, on):
    """A publish starts (on) or is done with a folder whose history is kept here: what it changes is the publish's, and
    Changes lists only what is changed on the site (site_history.publishing)"""
    if site == ADMIN_SITE or not site_history.tracked(site, next((key for key, found in history_folders(site).items()
                                                                   if os.path.realpath(found) == os.path.realpath(folder)), None)):
        return
    try:
        site_history.publishing(folder, on)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        app.logger.warning("History of %s: %s", folder, exc)


def history_take_before(sites):
    for site in sites:
        if NAME_RE.fullmatch(site or ""):
            for folder in history_folders(site).values():
                history_publishing(site, folder, True)


def history_take_after(sites):
    for site in sites:
        if NAME_RE.fullmatch(site or ""):
            for folder in history_folders(site).values():
                history_publishing(site, folder, False)


@app.route("/api/sites/<name>/changes/publishing", methods=["POST"])
def api_site_changes_publishing(name):
    """A publish from the Harbor that manages this environment starts or is done with its folder here (Publish there,
    as root over SSH): what it changes is the publish's, not a change made on the site"""
    if not g.get("from_master"):
        abort(403, "Only the Harbor that publishes it says so.")
    data = request.get_json(silent=True) or {}
    site, key, folder = history_folder(name, data.get("env", ""))
    history_publishing(site, folder, data.get("on") is True)
    return jsonify(ok=True)


@app.route("/api/sites/<name>/changes")
def api_site_changes(name):
    """What changed in an environment's folder since a snapshot (its start: the history's start, the last publish or
    Accept, or since=), and its snapshots; its history started here the first time"""
    site, key, folder = history_folder(name, request.args.get("env", ""))
    if not site_history.tracked(site, key):
        return error("Changes is turned off here (Settings, Changes).", 409)
    history_ready(site, folder)
    start = site_history.start(folder)
    since = site_history.known(folder, request.args.get("since", ""))
    # Where it runs in that folder (a project's build, _publish/): its files are shown by their paths there, as Umbraco
    # shows them
    running = "_publish/" if os.path.isdir(os.path.join(folder, "_publish")) else ""
    # Every file with earlier versions, accepted or not: what was changed and accepted at once (in Umbraco) is still seen
    kept = site_history.kept_files(folder) if since == start else []
    return jsonify(env=key, since=since, start=start, base=site_history.about(folder, since), folder=folder, running=running,
                   snapshots=site_history.snapshots(folder), files=site_history.changes(folder, since), kept=kept)


@app.route("/api/sites/<name>/changes/count")
def api_site_changes_count(name):
    """How many files changed since the newest snapshot, for its card: 0 while it has no history (started then)"""
    site, key, folder = history_folder(name, request.args.get("env", ""))
    if not site_history.tracked(site, key):
        return jsonify(count=0, off=True)
    if not site_history.started(folder):
        threading.Thread(target=history_snapshot, args=(site, folder, "start"), daemon=True).start()
        return jsonify(count=0)
    # What it leaves out kept as this Harbor has it (a new start when an update changed it), so the count is as Changes
    history_ready(site, folder)
    count = len(site_history.changes(folder))
    # Nothing changed but earlier versions kept: its button is History, to see them and go back
    return jsonify(count=count, history=bool(count or site_history.kept_files(folder)))


@app.route("/api/sites/<name>/changes/file")
def api_site_changes_file(name):
    site, key, folder = history_folder(name, request.args.get("env", ""))
    try:
        return jsonify(site_history.compare(folder, request.args.get("path", ""), request.args.get("since", ""), request.args.get("until", "")))
    except ValueError as exc:
        return error(str(exc), 404)


@app.route("/api/sites/<name>/changes/versions")
def api_site_changes_versions(name):
    """A file's versions, the newest first: each snapshot it changed in, and now when it differs"""
    site, key, folder = history_folder(name, request.args.get("env", ""))
    try:
        return jsonify(versions=site_history.versions(folder, request.args.get("path", "")))
    except ValueError as exc:
        return error(str(exc), 404)


def changes_who(data):
    """Who an Accept or Roll back was for in Umbraco, as the Harbor that manages the environment sends it on
    (harbor_api_changes there, as root over SSH): never from a call a user here makes"""
    if not g.get("from_master"):
        return ""
    who = data.get("who") if isinstance(data.get("who"), str) else ""
    return site_history.by("", who).lstrip(":")


@app.route("/api/sites/<name>/changes/rollback", methods=["POST"])
def api_site_changes_rollback(name):
    """A file back as it was at a snapshot, one of its versions (what it is now is kept as a snapshot first)"""
    data = request.get_json(silent=True) or {}
    site, key, folder = history_folder(name, data.get("env", ""), "files")
    path = str(data.get("path") or "")
    try:
        done = site_history.rollback(folder, path, str(data.get("since") or ""), changes_who(data))
    except (ValueError, subprocess.CalledProcessError) as exc:
        return error(str(exc) or "The file could not be rolled back.", 400)
    audit(f"Rolled back {path} on {site}" + (f" · {key}" if key != "main" else "") + (f" (in Umbraco by {changes_who(data)})" if changes_who(data) else ""))
    return jsonify(ok=True, done=done)


@app.route("/api/sites/<name>/changes/saved", methods=["POST"])
def api_site_changes_saved(name):
    """A file saved in Umbraco's backoffice, told by the Harbor that manages this environment (harbor_api_saved there):
    a snapshot now, by whom, so each save is a version of its own"""
    data = request.get_json(silent=True) or {}
    site, key, folder = history_folder(name, data.get("env", ""))
    history_snapshot(site, folder, site_history.umbraco_reason(data.get("who")))
    return jsonify(ok=True)


@app.route("/api/sites/<name>/changes/accept", methods=["POST"])
def api_site_changes_accept(name):
    """What is there now becomes the new start: the changes listed go (they stay in the history). With path, that one
    file alone: it leaves the list while it holds what it holds now"""
    data = request.get_json(silent=True) or {}
    site, key, folder = history_folder(name, data.get("env", ""))
    path = str(data.get("path") or "").strip().lstrip("/")
    history_ready(site, folder)
    try:
        site_history.accept(folder, path, changes_who(data) if path else "")
    except ValueError as exc:
        return error(str(exc), 400)
    audit(f"Accepted {'/' + path if path else 'the changes'} on {site}" + (f" · {key}" if key != "main" else "")
          + (f" (in Umbraco by {changes_who(data)})" if path and changes_who(data) else ""))
    return jsonify(ok=True)


def history_tracked():
    """(site, folder) of each folder whose history is kept: every site here but the admin site, without the sites and
    environments turned off (Settings, Changes)"""
    return [(site, folder) for site in site_dirs() if site != ADMIN_SITE
            for key, folder in history_folders(site).items() if site_history.tracked(site, key)]


@app.route("/api/history-sites", methods=["GET", "PUT"])
def api_history_sites():
    """Settings, Changes: each site here, whether its history is kept, and each of its folders' (the main site's and each
    environment's here), and what each history takes. PUT {site, on} turns the site on or off, {site, env, on} one of its
    folders (what a history holds is kept either way)"""
    require_admin()
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        site = site_arg(data)
        on = bool(data.get("on"))
        env = data.get("env") or None
        folders = history_folders(site)
        if env is not None and env not in folders:
            abort(400, "That environment has no folder here.")
        # One folder turned on while the whole site is off: the site on with it alone, its others staying off
        if on and env is not None and not site_history.tracked(site):
            site_history.track(site, True)
            for key in folders:
                if key != env:
                    site_history.track(site, False, key)
        site_history.track(site, on, env)
        # Turned off with its start alone and nothing changed since: nothing to keep, so it takes no room (a start is
        # taken again when it is turned on)
        if not on:
            for key, folder in folders.items():
                if (env is None or key == env) and site_history.count(folder) <= 1 and not site_history.changes(folder):
                    site_history.remove(folder)
        if on:
            for key, folder in folders.items():
                if env is None or key == env:
                    threading.Thread(target=history_snapshot, args=(site, folder, "start"), daemon=True).start()
        audit(f"Changes turned {'on' if on else 'off'} for {site}" + (f" · {env}" if env else ""))
    off = set(site_history.settings()["off_sites"])
    # ?site=: that site alone (an environment's own site here, asked by the server its main site is on)
    only = request.args.get("site") or ""
    listed = []
    names = site_dirs()
    # An environment in a folder of its own here is listed under its site, as Convert DB and Export Site list it: not
    # again as a site of its own (asked for by name, as its main site's server does, it is)
    adopted = adopted_sites(names)
    for site in names:
        if site == ADMIN_SITE or (only and site != only) or (site in adopted and not only):
            continue
        folders = history_folders(site)
        # Brought up to date first, as its Changes is when opened (one Harbor's update left out more of it: started again):
        # it said 3 changed, and its Changes nothing. One not started is not started by being listed
        for key, folder in folders.items():
            if site not in off and f"{site}|{key}" not in off and site_history.started(folder):
                history_ready(site, folder)
        # An environment of a main site on another server: that server's short name, as Convert DB and Export Site say it, so
        # Harbor Master lists it under its main site there and not as a site here as well
        managed = managed_by(site)
        listed.append({"site": site, "on": site not in off, "managed": (managed.get("host") or "").split(".")[0].lower() if managed else "", "folders": [
            {"env": key, "folder": folder, "on": f"{site}|{key}" not in off, "started": site_history.started(folder),
             "snapshots": site_history.count(folder), "size": site_history.folder_size(folder),
             # What changed since its start, taken as a snapshot yet or not (every ten minutes). Off, nothing is taken: what
             # changes in its files then is no history (it said 39 KB and Clear history… for a start alone)
             "changed": len(site_history.changes(folder)) if site_history.started(folder) and site not in off
             and f"{site}|{key}" not in off else 0,
             # Files with earlier versions, as its History lists them: its button is History only when there are any (more
             # snapshots than its start may hold only what a publish changed, which History does not list)
             "kept": len(site_history.kept_files(folder)) if site_history.count(folder) > 1 else 0}
            for key, folder in folders.items()]})
    return jsonify(sites=listed)


@app.route("/api/history-sites/clear", methods=["POST"])
def api_history_clear():
    """Settings, Changes: a folder's history cleared, {site, env} (env "main" for the main site's), or every folder of a
    site, {site}: its snapshots go, and while it is kept it starts again from its files as they are now"""
    require_admin()
    data = request.get_json(silent=True) or {}
    site = site_arg(data)
    env = data.get("env") or None
    folders = history_folders(site)
    if env is not None and env not in folders:
        abort(400, "That environment has no folder here.")
    for key, folder in folders.items():
        if env is None or key == env:
            site_history.remove(folder)
            history_snapshot(site, folder, "start")
    audit(f"Cleared the Changes history of {site}" + (f" · {env}" if env else ""))
    return jsonify(ok=True)


def history_folder_arg(data):
    """The folder of a site's history asked for, {site, env} (env "main", or none, for the main site's)"""
    site = site_arg(data)
    env = str(data.get("env") or "main")
    folder = history_folders(site).get(env)
    if not folder:
        abort(400, "That environment has no folder here.")
    if not site_history.started(folder):
        abort(400, "It has no history.")
    return site, env, folder


@app.route("/api/history-sites/excludes", methods=["GET", "PUT"])
def api_history_excludes():
    """What a site's histories leave out besides Harbor's own list (its uploads, say), ?site=: folders and patterns, each at
    any depth of each of its folders here. PUT {site, excludes: [...]}: followed at once, its history not started again;
    what it held of them is taken out from now on, and neither Changes nor Clear history… lists them"""
    require_admin()
    if request.method == "GET":
        site = site_arg(request.args)
        return jsonify(excludes=site_history.site_excludes(site), system=site_history.system_excludes(os.path.join(WEB_ROOT, site)))
    data = request.get_json(silent=True) or {}
    site = site_arg(data)
    lines = data.get("excludes")
    if not isinstance(lines, list) or len(lines) > 200:
        abort(400, "Give the folders and patterns to leave out, one each.")
    try:
        kept = site_history.set_site_excludes(site, lines)
    except ValueError as exc:
        abort(400, str(exc))
    for folder in history_folders(site).values():
        if site_history.started(folder):
            history_ready(site, folder)
    audit(f"Changes of {site} leave out: {', '.join(kept) if kept else 'nothing of its own'}")
    return jsonify(excludes=kept)


@app.route("/api/history-sites/files", methods=["GET"])
def api_history_files():
    """Clear history…: the files a folder's history holds versions of, ?site=&env=, to clear one or more of them alone"""
    require_admin()
    _, _, folder = history_folder_arg(request.args)
    return jsonify(files=site_history.kept_files(folder))


@app.route("/api/history-sites/clear-files", methods=["POST"])
def api_history_clear_files():
    """Clear history… on chosen files, {site, env, paths}: their versions go from the folder's history, the rest stay. A
    path of its own (not clear's with paths): an older Harbor answers it not found, and never clears all instead"""
    require_admin()
    data = request.get_json(silent=True) or {}
    site, env, folder = history_folder_arg(data)
    paths = data.get("paths")
    if not isinstance(paths, list) or not 0 < len(paths) <= 1000 or any(not isinstance(path, str) or not path or len(path) > 1024 for path in paths):
        abort(400, "Choose the files to clear.")
    try:
        gone = site_history.clear_files(folder, paths)
    except ValueError:
        abort(400, "A file chosen is not in its folder.")
    except subprocess.CalledProcessError:
        abort(409, "Its history changed meanwhile: try again.")
    audit(f"Cleared the Changes history of {len(paths)} file{'s' if len(paths) != 1 else ''} of {site}" + (f" · {env}" if env != "main" else "")
          + ": " + ", ".join(paths[:5]) + (" …" if len(paths) > 5 else ""))
    return jsonify(ok=True, gone=gone)


# How often each site's folders are looked at for a change, each change found a version of its own. A look costs a
# git status (some milliseconds a folder); a snapshot is taken only where something changed. A file saved in Umbraco's
# backoffice is taken at once besides (harbor_api_saved)
HISTORY_WATCH_SECONDS = 30


def history_nightly():
    """Every half minute, a snapshot of each site's folders where something changed (each change a version of its
    own); each night, the histories of folders that are gone go and those not started yet start"""
    # One of the admin site's own, started before its Changes were refused (its card's count did it), goes at once
    if ADMIN_SITE:
        for folder in history_folders(ADMIN_SITE).values():
            if site_history.started(folder):
                site_history.remove(folder)
    while True:
        time.sleep(HISTORY_WATCH_SECONDS)
        try:
            site_history.watch([folder for site, folder in history_tracked()])
        except Exception:  # noqa: BLE001 - tried again at the next look
            app.logger.exception("History snapshots")
        now = time.localtime()
        stamp = time.strftime("%Y-%m-%d", now)
        if now.tm_hour != 3 or getattr(history_nightly, "done", "") == stamp:
            continue
        history_nightly.done = stamp
        try:
            tracked = history_tracked()
            folders = {folder: history_skip(site, folder) for site, folder in tracked}
            site_history.nightly(folders, {folder: site_history.site_excludes(site) for site, folder in tracked})
            site_history.forget_missing()
            # Snapshots older than Settings keeps go (General: Changes history)
            site_history.cleanup()
        except Exception:  # noqa: BLE001 - tried again the next night
            app.logger.exception("Nightly history")


# Harbor's tasks as Solution AI finds them (GET /api/tasks): what each button starts, the form /api/term takes it in.
# "scope" is "test" for the main site and "prod" for an environment, named by "target" (its id: "prod" when left out).
# An administrator's alone (ADMIN_TASKS) are left out for a user; each task still checks what the one who asks may
TASK_FORMS = [
    {"kind": "publish_both", "does": "Publish all: the main site, then every environment (environments_only: the environments alone)",
     "form": {"kind": "publish_both", "site": "a.example.com", "environments_only": False}},
    {"kind": "bulk", "does": "Publish, packages or logs on one site or more (action: local = main site, prod = environments, both, "
     "check = list package updates, outdated = update packages, clear_logs_all)", "form": {"kind": "bulk", "action": "local", "sites": ["a.example.com"]}},
    {"kind": "prod_action", "does": "Issue certificate (Let's Encrypt for the binding and aliases) of the main site or an environment",
     "form": {"kind": "prod_action", "site": "a.example.com", "action": "issue_certificate", "scope": "test"}},
    {"kind": "prod_action", "does": "Change environment (ASPNETCORE_ENVIRONMENT: Development, Test, Staging or Production)",
     "form": {"kind": "prod_action", "site": "a.example.com", "action": "change_env", "scope": "prod", "target": "prod", "environment": "Production"}},
    {"kind": "change_binding", "does": "Change bindings: the main name, and the aliases (space or comma between them; all of them, as they are to be)",
     "form": {"kind": "change_binding", "site": "a.example.com", "binding": "www.a.example.com", "aliases": "a.example.com", "scope": "test"}},
    {"kind": "sync_env", "does": "Sync settings (uSync, Umbraco) from one environment to another, or to all (destination all)",
     "form": {"kind": "sync_env", "site": "a.example.com", "source": "main", "destination": "prod"}},
    {"kind": "usync_import", "does": "Import settings: uSync imports the settings in a site's own uSync folder while it runs (after its files were changed)",
     "form": {"kind": "usync_import", "site": "a.example.com", "environment": "main"}},
    {"kind": "usync_import", "does": "Content: uSync exports a site's content (pages, media, dictionary) to files as it is now, or imports those changed since, while it runs",
     "form": {"kind": "usync_import", "site": "a.example.com", "environment": "main", "content": "export|import"}},
    {"kind": "data_sync", "does": "Sync data: content and media (Umbraco) from one to others; settings_first syncs the settings before",
     "form": {"kind": "data_sync", "site": "a.example.com", "source": "main", "destination": "prod", "settings_first": False}},
    {"kind": "fix_permissions", "does": "Fix permissions: www-data's ownership and access in the main site's or an environment's folder",
     "form": {"kind": "fix_permissions", "site": "a.example.com", "scope": "test"}},
    {"kind": "update_package", "does": "Update one NuGet package of a C# or Umbraco site (left out: all of them); the bulk check task first",
     "form": {"kind": "update_package", "site": "a.example.com", "package": "Umbraco.Cms"}},
    {"kind": "copy_site", "does": "Copy site: a new site with its files (and database, when it has one) under a new name and binding",
     "form": {"kind": "copy_site", "site": "a.example.com", "target": "b.example.com", "binding": "b.example.com"}},
    {"kind": "create_site", "does": "New site (use the harbor_create_site tool, which knows its form)", "form": None},
    {"kind": "rename_site", "does": "Rename a site: its folder, service, config and binding",
     "form": {"kind": "rename_site", "site": "a.example.com", "new_name": "b.example.com", "binding": "b.example.com"}},
    {"kind": "delete_site", "does": "Delete site: scope all = the site and every environment; prod with target = an environment alone; "
     "certificates: its Let's Encrypt certificates too. Cannot be undone: ask first",
     "form": {"kind": "delete_site", "site": "a.example.com", "scope": "all", "certificates": False}},
]
NOT_TASKS = ("Start, stop and restart are POST /api/sites/<name>/service {\"action\": \"restart\"} (an environment: \"scope\": \"prod\", "
             "\"target\": its id), or the harbor_service tool. Blocking, locks, limits and the rest are routes: harbor_api_routes.")


@app.route("/api/tasks")
def api_tasks():
    """Harbor's tasks and their forms, for Solution AI (harbor_run_task): what each button starts. A user's leaves out
    an administrator's alone"""
    if not (is_admin() or access.ai_solution(me())):
        abort(403, "Solution AI is not given to you.")
    return jsonify(tasks=[item for item in TASK_FORMS if is_admin() or item["kind"] not in ADMIN_TASKS], also=NOT_TASKS)


@app.route("/api/routes")
def api_routes():
    """Harbor's API as Solution AI's tools find it: each route's path, methods and what it does (its own description),
    ?q= for those whose path or words hold it. /api/ai is left out: its chats and keys are not its to change. To whom
    Solution AI is given (a user too: the list says what Harbor has, each route itself what they may)"""
    if not (is_admin() or access.ai_solution(me())):
        abort(403, "Solution AI is not given to you.")
    wanted = (request.args.get("q") or "").lower()
    found = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/") or rule.rule.startswith(("/api/ai/", "/api/via/")) or rule.rule == "/api/ai":
            continue
        doc = " ".join((app.view_functions[rule.endpoint].__doc__ or "").split())
        if wanted and wanted not in rule.rule.lower() and wanted not in doc.lower():
            continue
        found.append({"path": rule.rule, "methods": sorted(rule.methods - {"HEAD", "OPTIONS"}), "does": doc[:400]})
    found.sort(key=lambda item: item["path"])
    return jsonify(routes=found, via="A member's: /api/via/<server>/<the rest of the path>")


@app.route("/api/history-settings", methods=["GET", "PUT"])
def api_history_settings():
    """How long the sites' Changes history keeps its snapshots (months, 0 for all), what it takes, and the last cleanup"""
    require_admin()
    if request.method == "PUT" and "excludes" in (request.get_json(silent=True) or {}):
        # What every site's history here leaves out besides Harbor's own: followed by each at once, in the background
        lines = (request.get_json(silent=True) or {}).get("excludes")
        if not isinstance(lines, list) or len(lines) > 200:
            abort(400, "Give the folders and patterns to leave out, one each.")
        try:
            kept = site_history.set_all_excludes(lines)
        except ValueError as exc:
            abort(400, str(exc))
        threading.Thread(target=history_follow_excludes, daemon=True).start()
        audit(f"Every site's Changes leave out: {', '.join(kept) if kept else 'nothing besides Harbor’s own'}")
    elif request.method == "PUT":
        data = request.get_json(silent=True) or {}
        try:
            months = int(data.get("keep_months"))
            site_history.save_settings(keep_months=months)
        except (TypeError, ValueError) as exc:
            return error(str(exc) if isinstance(exc, ValueError) and "Keep" in str(exc) else "Choose how long to keep the history.")
        audit("Changes history kept " + (f"{months} month{'s' if months != 1 else ''}" if months else "in full"))
    used, count = site_history.size()
    return jsonify(**site_history.settings(), choices=list(site_history.KEEP_CHOICES), size=used, histories=count,
                   system=site_history.system_excludes())


def history_follow_excludes():
    """Every history here following what is left out now (Settings, Changes history), one after another"""
    for site, folder in history_tracked():
        try:
            if site_history.started(folder):
                history_ready(site, folder)
        except Exception:  # noqa: BLE001 - followed at its next look then
            app.logger.exception("History excludes for %s", folder)


@app.route("/api/history-settings/cleanup", methods=["POST"])
def api_history_cleanup():
    """The cleanup now, as the night's: snapshots older than the months kept go on every site"""
    require_admin()
    if not site_history.settings()["keep_months"]:
        return error("The history is kept in full: choose how many months to keep first.", 409)
    done = site_history.cleanup()
    audit(f"Cleaned up the Changes history: {done['snapshots']} snapshots")
    used, count = site_history.size()
    return jsonify(ok=True, **done, size=used)


def wake_site(unit):
    """A site or environment here asked until it answers, so its slow first request is not a visitor's. Beside this, which
    does not wait for it nor fail with it (lib/keep_alive.py; nothing when keep-alive is turned off). Harbor itself is not"""
    if unit == ADMIN_SITE:
        return
    try:
        subprocess.run(["systemd-run", "--quiet", "--collect", "/usr/bin/python3", os.path.join(LIB_DIR, "keep_alive.py"), "--wake", unit],
                       capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.warning("Could not wake %s: %s", unit, exc)


@app.route("/api/sites/<name>/service", methods=["POST"])
def api_service(name):
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    unit = data.get("unit") or name
    require_site(name, (data.get("target") or "prod") if data.get("scope") == "prod" else unit_env(name, unit), "service")
    audit("%s %s" % (str(action).capitalize(), unit if data.get("scope") != "prod" else name + " · " + (data.get("target") or "prod")))
    if data.get("scope") == "prod":
        target = data.get("target") or "prod"
        remote_site(name, target)
        if action not in ("start", "stop", "restart"):
            return error("Unknown service action")
        remote_command(name, action, target=target, text=True)
        REMOTE_STATUS.pop(remote_key(name, target), None)
        return jsonify(ok=True)
    if name not in site_dirs() or action not in ("start", "stop", "restart") or unit not in site_units(name):
        return error("Unknown site, service or action")
    if not unit_of(unit):
        return error("The site has no service")
    if unit == ADMIN_SITE and action != "restart":
        return error("The admin site cannot stop itself")
    result = subprocess.run(["systemctl", action, service_name(unit)], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return error((result.stderr or result.stdout).strip() or "systemctl failed", 500)
    # Started: it starts at boot too. One left disabled (by a move undone, by hand) ran until the next reboot and was then
    # down until started again here, each time (test.koegefestuge.dk on test-01)
    if action in ("start", "restart"):
        subprocess.run(["systemctl", "enable", service_name(unit)], capture_output=True, text=True, timeout=60)
        wake_site(unit)
    return jsonify(ok=True)


def apache_error_logs():
    """The Apache error logs the admin shows: the server's, and the admin site's own."""
    paths = ["/var/log/apache2/error.log"]
    if ADMIN_SITE:
        paths += ["/var/log/apache2/" + ADMIN_SITE + suffix for suffix in ("-rewrite-error.log", "-443-error.log")]
    return [path for path in paths if os.path.isfile(path)]


@app.route("/api/server-logs/clear", methods=["POST"])
def api_server_logs_clear():
    require_admin()
    # Only a log the viewer shows can be cleared. It is emptied, not removed, so Apache keeps writing to it.
    path = (request.get_json(silent=True) or {}).get("path")
    if path not in apache_error_logs():
        return error("Unknown log file")
    try:
        os.truncate(path, 0)
    except OSError as exc:
        app.logger.error("Could not clear %s: %s", path, exc)
        return error("Could not clear the log file.", 502)
    return jsonify(ok=True)


HARBOR_COMMAND = os.path.join(HARBOR_DIR, "bin", "harbor")
SQL_EDITIONS = ("Developer", "Express", "Evaluation", "Standard", "Enterprise")


# The servers as last read (Servers, or behind the badge on Settings every half hour): what each runs, so the badge can
# tell which have an older Harbor without asking each of them over SSH
SERVERS_STATUS = {"at": 0.0, "servers": None, "reading": False}
SERVERS_STATUS_LOCK = threading.Lock()
SERVERS_STATUS_EVERY = 1800


def servers_status():
    """[server] as harbor servers status says them: ValueError where it cannot be read. Kept for the badge"""
    if not os.path.isfile(HARBOR_COMMAND):
        raise ValueError("Harbor is missing. Update VNS first.")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "status"], capture_output=True, text=True, timeout=90)
        found = json.loads(result.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("harbor servers status: %s", exc)
        raise ValueError("The servers could not be read.") from None
    with SERVERS_STATUS_LOCK:
        SERVERS_STATUS.update(at=time.time(), servers=found)
    return found


def this_release():
    current = os.path.realpath("/opt/harbor/current")
    return os.path.basename(current) if os.path.islink("/opt/harbor/current") else ""


def release_numbers(name):
    """A release's version as numbers (1.0.123-307ad15d5b53: [1, 0, 123]), as the page compares them"""
    return [int(part) if part.isdigit() else 0 for part in str(name or "").split("-")[0].split(".")]


def servers_behind(servers, release):
    """The other Linux servers whose Harbor is older than this one's, as Servers' Update all takes them"""
    mine = release_numbers(release)
    return [item for item in servers or [] if isinstance(item, dict) and not item.get("this") and item.get("kind") != "windows"
            and item.get("reachable") and item.get("compatible") and (item.get("harbor") or {}).get("name") and release
            and mine > release_numbers(item["harbor"]["name"])]


def servers_status_kept():
    """The servers as last read, and read again behind the page where that is half an hour ago (never waited for)"""
    with SERVERS_STATUS_LOCK:
        stale = time.time() - SERVERS_STATUS["at"] >= SERVERS_STATUS_EVERY and not SERVERS_STATUS["reading"]
        if stale:
            SERVERS_STATUS["reading"] = True
        kept = SERVERS_STATUS["servers"]
    if stale:
        def read():
            try:
                servers_status()
            except ValueError:
                with SERVERS_STATUS_LOCK:
                    SERVERS_STATUS["at"] = time.time()
            finally:
                with SERVERS_STATUS_LOCK:
                    SERVERS_STATUS["reading"] = False
        threading.Thread(target=read, daemon=True).start()
    return kept


def server_status_one(args):
    """harbor servers status with args (a server's name, or --here): its list, ValueError where it cannot be read"""
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "status", *args], capture_output=True, text=True, timeout=60)
        return json.loads(result.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("harbor servers status %s: %s", " ".join(args), exc)
        raise ValueError("The server could not be read.") from None


@app.route("/api/servers")
def api_servers():
    """The other servers and what each runs (harbor servers status), and the release this server would install.
    listed: this server and the others at once, each as last read (pending, to be asked on its own with name), so one that
    does not answer (restarting) holds none of the others back. name: that one server, asked now"""
    require_admin()
    if not os.path.isfile(HARBOR_COMMAND):
        return error("Harbor is missing. Update VNS first.", 500)
    name = request.args.get("name", "")
    if name:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", name):
            return error("Give a server's name.")
        try:
            found = server_status_one([name])
        except ValueError as exc:
            return error(str(exc), 502)
        if not found:
            return error(f"{name} is not in Servers.", 404)
        # Kept for the badge, in place of what it said last
        with SERVERS_STATUS_LOCK:
            if SERVERS_STATUS["servers"] is not None:
                SERVERS_STATUS["servers"] = [found[0] if item.get("name") == name and not item.get("this") else item for item in SERVERS_STATUS["servers"]]
        return jsonify(server=found[0], release=this_release())
    if request.args.get("listed"):
        from harbor.core.system import System
        from harbor.server import servers
        try:
            here = server_status_one(["--here"])
        except ValueError as exc:
            return error(str(exc), 502)
        with SERVERS_STATUS_LOCK:
            last = {item.get("name"): item for item in SERVERS_STATUS["servers"] or [] if isinstance(item, dict) and not item.get("this")}
        found = list(here)
        for other, entry in sorted(servers.servers(System()).items()):
            # As it was last read; one never read yet by its entry alone, which its card shows while it is asked
            known = last.get(other) or {"name": other, "kind": entry.get("kind", "linux"), "host": entry.get("host", ""), "user": entry.get("user", ""),
                                        "port": entry.get("port", 22), "share": entry.get("share", ""), "member": bool(entry.get("member")),
                                        "no_web": bool(entry.get("no_web")), "mail": bool(entry.get("mail")),
                                        "mail_server": bool(entry.get("mailcow") or entry.get("mail")), "mailcow": bool(entry.get("mailcow")), "unread": True}
            found.append({**known, "pending": True})
        return jsonify(servers=found, release=this_release())
    try:
        found = servers_status()
    except ValueError as exc:
        return error(str(exc), 500 if "missing" in str(exc) else 502)
    return jsonify(servers=found, release=this_release())


@app.route("/api/proxmox/settings", methods=["GET", "PUT", "DELETE"])
def api_proxmox_settings():
    """The Proxmox cluster Harbor's servers run on (harbor/server/proxmox.py): its host and token (never its secret), tried
    before it is kept. Its certificate's fingerprint is kept as it is seen when it is saved, and every call checks it"""
    require_admin()
    from harbor.server import proxmox
    current = proxmox.load()
    if request.method == "DELETE":
        # A token Harbor made for this server goes from Proxmox too; one made by hand there is left to whoever made it
        token, why, done = "", "", []
        data = request.get_json(silent=True) or {}
        # A token Harbor made for this server goes from Proxmox with root's login, given once (a token may not take itself
        # out); with clean_up, the user, role and pool too. Refused, nothing is removed here either, so it is tried again.
        # Without the login (leave), the token is left in Proxmox and said so
        if current and proxmox.made_by_harbor(current) and not data.get("leave"):
            try:
                done = proxmox.clean_up(current, data) if data.get("clean_up") is True else proxmox.remove_token(current, data)
            except ValueError as exc:
                return error(str(exc))
            except proxmox.TokensLeft as exc:
                # The other tokens named, so the window can offer to remove them too
                return jsonify(error=f"Proxmox did not take it: {exc}", others=[f"{proxmox.USER}!{name}" for name in exc.others]), 409
            except proxmox.ProxmoxError as exc:
                return error(f"Proxmox did not take it: {exc}", 409)
            token = current["token_id"]
        elif current and proxmox.made_by_harbor(current):
            why = "left there, as chosen"
        proxmox.remove()
        audit("Removed the Proxmox cluster" + (f" and its token {token}" if token else "") + (f": {'; '.join(done)}" if done else ""))
        return jsonify(**proxmox.shown({}), token_removed=token, token_error=why, done=done,
                       token_left=current.get("token_id", "") if current and not token else "")
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        done = []
        try:
            if data.get("auth") == "root":
                # Logged in once as root: Harbor's own role, user and token made there; root's password is not kept
                settings, done = proxmox.set_up(data)
            else:
                settings = proxmox.validate(data, current)
                settings["fingerprint"] = proxmox.fingerprint(settings["host"], settings["port"])
            version = proxmox.verify(settings)
        except ValueError as exc:
            return error(str(exc))
        except proxmox.ProxmoxError as exc:
            return error(f"Proxmox did not take it: {exc}")
        proxmox.save(settings)
        audit(f"Set the Proxmox cluster {settings['host']} ({settings['token_id']})" + (f": {'; '.join(done)}" if done else ""))
        return jsonify(**proxmox.shown(settings), version=version, done=done)
    if not current:
        return jsonify(proxmox.shown({}))
    try:
        version = proxmox.verify(current)
    except proxmox.ProxmoxError as exc:
        return jsonify(**proxmox.shown(current), error=str(exc))
    return jsonify(**proxmox.shown(current), version=version)


@app.route("/api/proxmox/guest")
def api_proxmox_guest():
    """A server's VM or container in Proxmox, found by its address: its health now and over the last hour, its node's,
    and the other nodes online it can be moved to"""
    require_admin()
    from harbor.server import proxmox
    settings = proxmox.load()
    if not settings:
        return error("No Proxmox cluster is connected.", 404)
    host = request.args.get("host", "")
    # A server added by its name (sql-02): its address as this server's resolver has it, which Proxmox knows it by
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host) and not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        try:
            host = socket.gethostbyname(host)
        except (OSError, UnicodeError):
            return error(f"{host} is not found by its name here: give it its address in Edit…")
    if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        return error("Give the server's address.")
    try:
        guest = proxmox.find_guest(settings, host)
        if not guest:
            return error(f"Proxmox gives no VM or container the address {host}.", 404)
        found = proxmox.health(settings, guest)
        found["nodes"] = [node for node in proxmox.nodes(settings) if node != guest["node"]]
        # How busy each is now, to choose where it goes
        found["loads"] = proxmox.node_loads(settings)
    except proxmox.ProxmoxError as exc:
        return error(f"Proxmox: {exc}", 502)
    return jsonify(found)


def proxmox_guest_of(server):
    """The VM or container in Proxmox of this server ("") or of one in Servers, by its address; or an error's answer"""
    from harbor.server import proxmox
    settings = proxmox.load()
    if not settings:
        return None, None, error("No Proxmox cluster is connected.", 404)
    if server:
        entry = learnt_servers().get(server) if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", server) else None
        if not entry or entry.get("kind") == "windows" or not entry.get("host"):
            return None, None, error("Not a Linux server in Servers.", 404)
        host = entry["host"]
    else:
        try:
            host = (subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=10).stdout.split() or [""])[0]
        except (OSError, subprocess.SubprocessError):
            host = ""
    if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        try:
            host = socket.gethostbyname(host)
        except (OSError, UnicodeError):
            return None, None, error(f"{host or 'This server'} is not found by its name here.")
    try:
        guest = proxmox.find_guest(settings, host)
    except proxmox.ProxmoxError as exc:
        return None, None, error(f"Proxmox: {exc}", 502)
    if not guest:
        return None, None, error(f"Proxmox gives no VM or container the address {host}.", 404)
    return settings, guest, None


@app.route("/api/proxmox/hardware")
def api_proxmox_hardware():
    """A server's VM in Proxmox: its CPUs, memory and disks, and what waits for its restart"""
    require_admin()
    from harbor.server import proxmox
    settings, guest, failed = proxmox_guest_of(request.args.get("server", ""))
    if failed:
        return failed
    try:
        return jsonify(proxmox.hardware(settings, guest))
    except proxmox.ProxmoxError as exc:
        return error(f"Proxmox: {exc}", 502)


def take_disks_in_use(server):
    """A VM's disk just made bigger in Proxmox taken in use on it (harbor server hardware --apply), here or on the server
    in Servers: "" when it is, else why not"""
    from harbor.core.system import Stop, System
    from harbor.server import servers

    def hardware(*more):
        if server:
            system = System()
            result = servers.remote(system, servers.server(system, server), " ".join(["/usr/local/bin/harbor", "server", "hardware", *more]), check=False)
        else:
            result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "hardware", *more], capture_output=True, text=True, timeout=300)
        if result.returncode:
            raise ValueError(((result.stderr or result.stdout or "").strip().splitlines() or ["no answer"])[-1])
        return result.stdout
    try:
        # The VM sees its disk's new size a moment after Proxmox gave it
        for _ in range(6):
            if json.loads(hardware().strip().splitlines()[-1])["disks"]:
                hardware("--apply")
                return ""
            time.sleep(1)
        return "the server sees no new space on a disk it uses"
    except (Stop, OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc:
        app.logger.warning("disk taken in use on %s: %s", server or "this server", exc)
        return str(exc)


@app.route("/api/proxmox/resize", methods=["POST"])
def api_proxmox_resize():
    """A server's VM or container given other CPUs, memory or disks in Proxmox from Harbor: a VM's CPUs and memory at its
    reboot, its disks at once, taken in use on it too (disk_waits: why, where that failed)"""
    require_admin()
    from harbor.server import proxmox
    data = request.get_json(silent=True) or {}
    server = str(data.get("server") or "")
    number = lambda value: isinstance(value, int) and not isinstance(value, bool)
    cpus, memory_gb, disks = data.get("cpus") or 0, data.get("memory_gb") or 0, data.get("disks") or {}
    if not number(cpus) or not 0 <= cpus <= 1024:
        abort(400, "Give its CPUs")
    if not number(memory_gb) or not 0 <= memory_gb <= 16384:
        abort(400, "Give its memory in GB")
    # A container's swap (none given: as it is)
    swap_gb = data.get("swap_gb")
    if swap_gb is not None and (not number(swap_gb) or not 0 <= swap_gb <= 16384):
        abort(400, "Give its swap in GB")
    if not isinstance(disks, dict) or not all(re.fullmatch(r"[a-z]{2,6}\d{0,2}", str(key)) and number(size) and 0 < size <= 1048576 for key, size in disks.items()):
        abort(400, "Give its disks in GB")
    settings, guest, failed = proxmox_guest_of(server)
    if failed:
        return failed
    try:
        found = proxmox.resize(settings, guest, cpus=cpus, memory_mb=memory_gb * 1024, disks=disks,
                               swap_mb=None if swap_gb is None else swap_gb * 1024)
    except proxmox.ProxmoxError as exc:
        return error(f"Proxmox: {exc}", 502)
    audit(f"Changed VM {guest['vmid']} ({server or 'this server'}) in Proxmox: {cpus or '-'} CPUs, {memory_gb or '-'} GB memory, {'-' if swap_gb is None else swap_gb} GB swap, disks {disks or '-'}")
    # Changed from here, the disk is in use when this answers: Take in use is for what was changed in Proxmox
    if disks and guest["kind"] == "qemu":
        found["disk_waits"] = take_disks_in_use(server)
    return jsonify(found)


@app.route("/api/proxmox/choices")
def api_proxmox_choices():
    """What New VM chooses among: the templates, the nodes online, the bridges and the next free ID (nothing is chosen for
    the one who makes the VM, and nothing of this server's own network is shown)"""
    require_admin()
    from harbor.server import proxmox
    settings = proxmox.load()
    if not settings:
        return error("No Proxmox cluster is connected.", 404)
    try:
        nodes = proxmox.nodes(settings)
        found = {"templates": proxmox.template_disks(settings, proxmox.templates(settings)), "nodes": nodes, "next_id": proxmox.next_id(settings),
                 # Each node's storage, for a template made where there is none
                 "storages": {node: proxmox.storages(settings, node) for node in nodes},
                 "bridges": proxmox.bridges(settings),
                 # The network each bridge is on, for the address and gateway New VM suggests
                 "networks": bridge_free(proxmox.bridge_networks(settings)),
                 # The IDs and names taken, for the dialog to say so as they are typed
                 "guests": [{key: guest[key] for key in ("vmid", "name", "node")} for guest in proxmox.guests(settings)]}
    except proxmox.ProxmoxError as exc:
        return error(f"Proxmox: {exc}", 502)
    return jsonify(found)


def bridge_free(networks):
    """Each bridge's network with its first free address and VLAN as Network keeps them (next_free, vlan), where it does"""
    try:
        kept = _network.overview(_network.load(NETWORK), network_known())["networks"]
    except (OSError, ValueError):
        return networks
    found = {}
    for bridge, item in networks.items():
        try:
            cidr = str(ipaddress.ip_network(item["cidr"], strict=False))
        except ValueError:
            found[bridge] = item
            continue
        same = next((network for network in kept if network["cidr"] == cidr), None)
        found[bridge] = {**item, **({"next_free": same["next_free"], "vlan": str(same.get("vlan") or "")} if same else {})}
    return found


def new_vm_address(settings, address):
    """An address New VM is to give, as it is typed: its network (Settings, Network: name, VLAN, gateway), what uses it
    (there, in Servers, a guest in Proxmox, or anything that answers at it), and the VLAN and gateway the other guests in
    its network have where Network does not keep it. {network, vlan, gateway, taken, answers}"""
    from harbor.server import proxmox
    ip, _, prefix = address.partition("/")
    try:
        used = _network.address_use(_network.load(NETWORK), ip, network_known())
    except ValueError as exc:
        return {"error": str(exc)}
    network = used["network"]
    prefix = int(prefix) if prefix.isdigit() else int(network["cidr"].split("/")[1]) if network else 24
    neighbours = proxmox.address_neighbours(settings, ip, prefix)
    holder = neighbours["holder"]
    taken = (f"{ip} is {used['used_by']}'s." if used["used_by"] and not used["used_by"].startswith(("the gateway", "set aside"))
             else f"{ip} is {used['used_by']}." if used["used_by"]
             else f"{ip} is {holder['name'] or 'unnamed'}'s in Proxmox: {'a container' if holder['kind'] == 'lxc' else 'a VM'} {holder['vmid']} on {holder['node']}." if holder
             else "")
    answered = not taken and _network.answers(ip)
    if answered:
        taken = f"Something answers at {ip}: a machine Harbor does not know uses it."
    return {"network": network, "vlan": str(network.get("vlan") or "") if network and network.get("vlan") else neighbours["vlan"],
            "gateway": (network or {}).get("gateway") or neighbours["gateway"], "taken": taken, "answers": answered}


@app.route("/api/proxmox/address")
def api_proxmox_address():
    """New VM's address as it is typed: free or taken (and by what), its network's VLAN and gateway"""
    require_admin()
    from harbor.server import proxmox
    settings = proxmox.load()
    if not settings:
        return error("No Proxmox cluster is connected.", 404)
    address = request.args.get("address", "").strip()
    if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?", address):
        return error("Type an IPv4 address, such as 192.0.2.15")
    try:
        found = new_vm_address(settings, address)
    except proxmox.ProxmoxError as exc:
        return error(f"Proxmox: {exc}", 502)
    if "error" in found:
        return error(found["error"])
    return jsonify(found)


@app.route("/api/proxmox/check", methods=["POST"])
def api_proxmox_check():
    """New VM's ID, name and address checked before it is made: {problems: {vmid|vm_name|address: why}}"""
    require_admin()
    from harbor.server import proxmox
    settings = proxmox.load()
    if not settings:
        return error("No Proxmox cluster is connected.", 404)
    data = request.get_json(silent=True) or {}
    try:
        vmid = int(data.get("vmid") or 0)
    except (TypeError, ValueError):
        vmid = 0
    values = {"vmid": vmid, "name": str(data.get("name") or "").strip(), "address": str(data.get("address") or "").strip()}
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            listed = json.load(stream)
    except (OSError, ValueError):
        listed = {}
    try:
        problems = proxmox.conflicts(settings, values, listed if isinstance(listed, dict) else {})
        # Also what Network keeps, and anything that answers at it: a machine Harbor does not know
        if values["address"] and "address" not in problems and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?", values["address"]):
            taken = new_vm_address(settings, values["address"]).get("taken")
            if taken:
                problems["address"] = taken
    except proxmox.ProxmoxError as exc:
        return error(f"Proxmox: {exc}", 502)
    return jsonify({"problems": problems})


def member_entry(name):
    """A member of this master, from Servers: its entry, or 404"""
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        found = {}
    entry = found.get(name) if isinstance(found, dict) else None
    if not isinstance(entry, dict) or not entry.get("member"):
        abort(404, "Not a member of this Harbor")
    return entry


@app.route("/api/via/<server>/<path:rest>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def api_via(server, rest):
    """A member's admin, from the master's page: the call sent on over SSH (harbor master call there) as it came, an
    upload with its files too, and its answer given back as it is, a download with its name. So the master's page works
    on a member as that member's own page does. An administrator is root there; a user is themselves there, as the
    master sent them, so what they may there decides. An environment on another server (site@target): env_via"""
    if "@" in server:
        return env_via(server, rest)
    user = me()
    if not access.is_admin(user) and not (user.get("servers") or {}).get(server):
        abort(403, "You have nothing on that server.")
    from harbor.core.system import Stop, System
    from harbor.server import master
    entry = member_entry(server)
    # The path as it was sent, its %-escapes kept (a site's name in it), from what the server read
    sent = request.environ.get("RAW_URI") or request.environ.get("REQUEST_URI") or request.full_path
    prefix = f"/api/via/{server}/"
    path = "/api/" + sent[len(prefix):] if sent.startswith(prefix) else "/api/" + rest + ("?" + request.query_string.decode() if request.query_string else "")
    raw = None if request.method == "GET" else {"type": request.content_type or "", "data": base64.b64encode(request.get_data()).decode()}
    try:
        answer = master.ask(System(), server, entry, request.method, path.rstrip("?"), raw=raw, as_user=None if access.is_admin(user) else user["id"],
                            client=client_ip())
    except Stop as exc:
        return error(str(exc), 502)
    return via_response(answer)


# What of Harbor's admin where a remote environment is the admin here opens on it (env_via): its site's Changes, AI on
# it (its chats and images), and the files of its folder the AI window's Add a file… reads
ENV_VIA_CHANGES = re.compile(r"/api/sites/([^/?]+)/changes(?:/(?:count|file|versions|rollback|accept|saved))?(?:\?.*)?")
ENV_VIA_AI = re.compile(r"/api/ai/(chat|chats|image)(?:\?.*)?")
ENV_VIA_FS = re.compile(r"/api/fs/(?:list|read)\?.*")
ENV_VIA_HISTORY = re.compile(r"/api/history-sites\?site=([^&]+)")
ENV_VIA_HISTORY_CLEAR = re.compile(r"/api/history-sites/clear\?site=([^&]+)")
ENV_VIA_HISTORY_EXCLUDES = re.compile(r"/api/history-sites/excludes\?site=([^&]+)")
ENV_VIA_HISTORY_FILES = re.compile(r"/api/history-sites/files\?site=([^&]+)(?:&env=main)?")
ENV_VIA_HISTORY_CLEAR_FILES = re.compile(r"/api/history-sites/clear-files\?site=([^&]+)")


def env_via_allows(folder, method, path, sent):
    """Whether env_via sends this call on: the environment's own site's Changes, AI and files alone, never Solution AI
    or another site there. sent: the query (GET) or the JSON body"""
    from urllib.parse import unquote
    changes = ENV_VIA_CHANGES.fullmatch(path)
    if changes:
        return unquote(changes.group(1)) == folder
    ai = ENV_VIA_AI.fullmatch(path)
    if ai:
        # An image is the administrator's own there, by its content's hash: no site in it
        if ai.group(1) == "image":
            return True
        return str(sent.get("site") or "") == folder and str(sent.get("top") or "") in ("", "0", "false", "False")
    # Its Changes on or off there (Settings, Changes here): its own site alone, asked and set by its name
    cleared = ENV_VIA_HISTORY_CLEAR.fullmatch(path)
    if cleared:
        return unquote(cleared.group(1)) == folder and method == "POST" and str(sent.get("site") or "") == folder and sent.get("env") in (None, "", "main")
    # What its own site leaves out there: read, and set for it alone
    excludes = ENV_VIA_HISTORY_EXCLUDES.fullmatch(path)
    if excludes:
        return unquote(excludes.group(1)) == folder and (method == "GET" or (method == "PUT" and str(sent.get("site") or "") == folder))
    # Clear history… on chosen files there: which it holds, and those cleared, of its own site's folder alone
    files = ENV_VIA_HISTORY_FILES.fullmatch(path)
    if files:
        return unquote(files.group(1)) == folder and method == "GET"
    cleared = ENV_VIA_HISTORY_CLEAR_FILES.fullmatch(path)
    if cleared:
        return unquote(cleared.group(1)) == folder and method == "POST" and str(sent.get("site") or "") == folder and sent.get("env") in (None, "", "main")
    history = ENV_VIA_HISTORY.fullmatch(path)
    if history:
        return unquote(history.group(1)) == folder and (method == "GET" or (method == "PUT" and str(sent.get("site") or "") == folder
                                                                           and sent.get("env") in (None, "", "main")))
    if ENV_VIA_FS.fullmatch(path) and method == "GET":
        given = str(sent.get("path") or "")
        return (given == folder or given.startswith(folder + "/")) and ".." not in given.split("/")
    return False


def env_via(ref, rest):
    """An environment on another Linux server where Harbor runs too (its status says so): the call sent to that Harbor
    as root there (harbor master call), over the environment's own SSH, as its Shell is, so an administrator's alone.
    The page opens Changes and AI on it as on a member (/api/via/<site>@<target>/...)"""
    require_admin()
    from harbor.core.system import Stop, System
    from harbor.environments import remote
    name, _, target = ref.partition("@")
    prod = remote_site(name, target or "prod")
    folder = prod["PROD_FOLDER"]
    path = "/api/" + rest + ("?" + request.query_string.decode() if request.query_string else "")
    sent = request.args if request.method == "GET" else request.get_json(silent=True)
    if not env_via_allows(folder, request.method, path, sent if hasattr(sent, "get") else {}):
        abort(403, "Only the environment's Changes and AI are opened on its server.")
    raw = None if request.method == "GET" else {"type": request.content_type or "", "data": base64.b64encode(request.get_data()).decode()}
    try:
        answer = remote.ask(System(), name, target or "prod", request.method, path, raw=raw, client=client_ip())
    except Stop as exc:
        return error(str(exc) or "Its server did not answer.", 502)
    # Accept, Roll back, Clear history or turning it on or off there: its status (with the count on its Changes) read
    # anew, not the one kept a while
    if request.method != "GET" and (ENV_VIA_CHANGES.fullmatch(path) or ENV_VIA_HISTORY_CLEAR.fullmatch(path) or ENV_VIA_HISTORY_CLEAR_FILES.fullmatch(path)
                                     or ENV_VIA_HISTORY_EXCLUDES.fullmatch(path)
                                     or ENV_VIA_HISTORY.fullmatch(path)):
        REMOTE_STATUS.pop(remote_key(name, target or "prod"), None)
    return via_response(answer)


def via_response(answer):
    """What a member (or an environment's server) answered, given back as it is"""
    # A member on an older Harbor (1.0.101) answers with its JSON only, not the bytes as they were
    content = base64.b64decode(answer["data"]) if "data" in answer else json.dumps(answer.get("body")).encode()
    response = Response(content, status=answer.get("status") or 502, content_type=answer.get("type") or "application/json")
    if answer.get("disposition"):
        response.headers["Content-Disposition"] = answer["disposition"]
    return response


@sock.route("/ws/via/<server>/term/<sid>")
def ws_via(ws, server, sid):
    """A member's terminal or task, from the master's page: its lines bridged over SSH (harbor master ws there)"""
    origin = request.headers.get("Origin", "")
    user = session_user()
    if user is None or urlparse(origin).netloc != request.headers.get("Host", "") or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid):
        return
    if not access.is_admin(user) and not (user.get("servers") or {}).get(server):
        return
    from harbor.core.system import System
    from harbor.server import master
    try:
        entry = member_entry(server)
    except Exception:  # noqa: BLE001  (abort's 404: nothing to bridge to)
        return
    acting = "" if access.is_admin(user) else f" --as {user['id']}"
    argv = [*master.ssh(System(), entry), *master.on(entry, f"{master.REMOTE_HARBOR} master ws /ws/term/{sid}{acting}")]
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def pump():
        try:
            for line in process.stdout:
                ws.send(line.rstrip("\n"))
        except Exception:  # noqa: BLE001  (the page went: nothing to send to)
            pass
        try:
            ws.close()
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=pump, daemon=True).start()
    try:
        while process.poll() is None:
            message = ws.receive()
            if message is None:
                break
            process.stdin.write(str(message).replace("\n", " ") + "\n")
            process.stdin.flush()
    except Exception:  # noqa: BLE001  (the page or the member went)
        pass
    finally:
        process.kill()


@app.route("/api/master/sql")
def api_master_sql():
    """The master's members and their SQL connections, each as its own admin lists them (harbor master sql)"""
    require_admin()
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "master", "sql"], capture_output=True, text=True, timeout=180)
        found = json.loads(result.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("harbor master sql: %s", exc)
        return error("The members could not be asked.", 502)
    return jsonify(members=in_server_order(found))


@app.route("/api/master/sites")
def api_master_sites():
    """The master's members and their sites, each as its own admin lists them (harbor master sites)"""
    require_admin()
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "master", "sites"], capture_output=True, text=True, timeout=180)
        found = json.loads(result.stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("harbor master sites: %s", exc)
        return error("The members could not be asked.", 502)
    return jsonify(members=in_server_order(found))


def mail_networks(given):
    """The relay networks as sent: [{network, label}], each checked (never everyone), at most 200"""
    from harbor.server.mail_server import clean_network
    if not isinstance(given, list) or len(given) > 200:
        abort(400, "Give the networks as a list")
    found = []
    for item in given:
        item = item if isinstance(item, dict) else {"network": item}
        try:
            network = clean_network(item.get("network"))
        except ValueError as exc:
            abort(400, str(exc))
        label = " ".join(str(item.get("label") or "").split())[:60]
        if network not in [other["network"] for other in found]:
            found.append({"network": network, "label": label})
    return found


def servers_command(data):
    """A Servers action as a harbor command, and its variables (the password never on the command line)"""
    action, name = data.get("action"), data.get("name", "")
    harbor = ["/usr/bin/python3", HARBOR_COMMAND, "servers"]
    # Update all: Harbor's release here on each of the servers named, one after another
    if action == "install_all":
        names = data.get("names")
        if not isinstance(names, list) or not names or len(names) > 50 or any(not isinstance(item, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", item) for item in names):
            abort(400, "Name the servers to update")
        return f"Update Harbor on {len(names)} servers", harbor + ["install", *dict.fromkeys(names)], {}
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
        abort(400, "Give the server a name of lower case letters, digits and -")
    if action == "add":
        host, user, port, password = data.get("host", ""), data.get("user") or "root", str(data.get("port") or "22"), data.get("password", "")
        if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", host):
            abort(400, "Give the server's address")
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", str(user)) or not port.isdigit():
            abort(400, "Give the login and SSH port")
        if not isinstance(password, str) or len(password) > 256:
            abort(400, "Invalid password")
        # On a master, a server added is its member at once (Harbor installed there and joined)
        return f"Add server {name}", harbor + ["add", name, host, "--user", user, "--port", port, *(["--member"] if has_members() else [])], {"HARBOR_SSH_PASSWORD": password}
    if action == "install":
        return f"Install Harbor on {name}", harbor + ["install", name], {}
    if action == "setup":
        # An empty server made a Harbor of its own: its admin's address, HTTPS and first user; the password in the task's
        # environment, never on a command line. On a master it is made a member too
        binding, user, password = data.get("binding", ""), data.get("user") or "admin", data.get("password", "")
        if not isinstance(binding, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", binding):
            abort(400, "Give the admin's address")
        if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", user):
            abort(400, "Give the first user's name: letters, digits and . _ @ -")
        if not isinstance(password, str) or not 8 <= len(password) <= 256:
            abort(400, "Give the first user a password of at least 8 characters")
        if data.get("https") not in ("y", "n"):
            abort(400, "Choose HTTPS or HTTP")
        return f"Set up {name}", harbor + ["setup", name, "--binding", binding, "--user", user, "--https", data["https"],
                                           *(["--member"] if has_members() and not member_of() else [])], {"VNS_ADMIN_PASSWORD": password}
    if action == "proxmox_migrate":
        # Its VM moved to another node while it runs, a container with a short restart
        node = data.get("node", "")
        if not isinstance(node, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}", node):
            abort(400, "Choose the node it goes to")
        return f"Move {name} to {node}", harbor + ["proxmox-migrate", name, "--node", node], {}
    if action == "member_hosts":
        # The members' names in their /etc/hosts: on (written now and kept up to date), off, or written again now
        state = data.get("state")
        if state not in ("on", "off", "sync"):
            abort(400, "Choose whether the names are kept")
        # The other names kept in the block (a mail server's at its internal address), each a line as /etc/hosts has it;
        # harbor checks them: here only that they are lines
        names = data.get("names")
        if names is not None and (not isinstance(names, list) or len(names) > 100
                                  or any(not isinstance(line, str) or len(line) > 1000 or not line.isprintable() for line in names)):
            abort(400, "Give the other names as lines: an address and its names")
        titles = {"on": "Keep the members' names in their /etc/hosts", "off": "No longer keep the members' names", "sync": "Write the members' names again"}
        lines = [] if names is None else [part for line in (names or [""]) for part in ("--name", line)]
        return titles[state], ["/usr/bin/python3", HARBOR_COMMAND, "master", "hosts", state, *lines], {}
    if action == "mail_setup":
        # mailcow on an empty server: its name, time zone, admin's password (in the task's environment) and the networks
        # that may send without a login, each with its name
        hostname, tz, password = str(data.get("hostname") or "").strip().lower(), str(data.get("tz") or "Europe/Copenhagen"), data.get("password", "")
        if not re.fullmatch(r"[a-z0-9.-]{5,253}", hostname) or hostname.count(".") < 2:
            abort(400, "Give the mail server's own name, such as mail.example.com")
        if not re.fullmatch(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2}", tz):
            abort(400, "Give the time zone, such as Europe/Copenhagen")
        if not isinstance(password, str) or not 10 <= len(password) <= 128:
            abort(400, "Give mailcow's admin a password of 10 to 128 characters")
        networks = mail_networks(data.get("networks"))
        return f"Set up {name} as a mail server", harbor + ["mail-setup", name, "--hostname", hostname, "--tz", tz,
                                                           *[part for item in networks for part in ("--network", f"{item['network']}={item['label']}")]], \
            {"HARBOR_MAILCOW_PASSWORD": password}
    if action == "mail_link":
        return f"Use {name} for Mail", harbor + ["mail-link", name], {}
    if action == "mail_connect":
        return f"Set up Harbor's mail through {name}", harbor + ["mail-connect", name], {}
    if action == "mail_update":
        return f"Update mailcow on {name}", harbor + ["mail-update", name], {}
    if action == "mail_os_update":
        # The OS on the mail server: its security updates, or all of them
        scope = data.get("scope")
        if scope not in ("security", "all"):
            abort(400, "Install the security updates or all of them")
        return (f"Install the security updates on {name}" if scope == "security" else f"Install the OS updates on {name}"), harbor + ["mail-os-update", name, scope], {}
    if action == "reboot":
        # Restarted from Servers, its name typed first in the page; waited for until it answers
        return f"Reboot {name}", harbor + ["reboot", name], {}
    if action == "mail_reboot":
        return f"Reboot {name}", harbor + ["mail-reboot", name], {}
    if action == "mail_relay":
        # Who may send without a login: the networks (their names kept here, with Mail's settings), or the two files
        # as typed (Advanced)
        settings = _mailcow.load()
        if not settings or settings.get("server") != name:
            abort(400, "Mail does not use this server")
        given = {}
        if "networks" in data:
            networks = mail_networks(data.get("networks"))
            given["networks"] = [item["network"] for item in networks]
            _mailcow.save({**settings, "labels": {item["network"]: item["label"] for item in networks if item["label"]}})
        for part in ("extra", "options"):
            if isinstance(data.get(part), str):
                if len(data[part]) > 200_000:
                    abort(400, "That file is too long")
                given[part] = data[part]
        if not given:
            abort(400, "Nothing to save")
        return f"Save the relay of {name}", harbor + ["mail-relay", name, "--set"], {"HARBOR_MAIL_RELAY": json.dumps(given)}
    if action == "mail_split":
        # Split delivery's loop protection on or off on the server Mail's mailcow runs on: extra.cf names
        # custom_loop.pcre or not (its rules kept), postfix restarted; the setting kept with Mail's once it has worked
        settings = _mailcow.load()
        if not settings or settings.get("server") != name:
            abort(400, "Mail does not use this server")
        on = bool(data.get("on"))
        return f"Turn {'on' if on else 'off'} loop protection on {name}", harbor + ["mail-loop", name, "--split", "on" if on else "off"], {}
    if action == "mail_loop":
        # A relay domain's loop rule added or taken out on the server Mail's mailcow runs on
        settings = _mailcow.load()
        if not settings or settings.get("server") != name:
            abort(400, "Mail does not use this server")
        try:
            domain = _mailcow.domain_name(data.get("domain"))
        except ValueError:
            abort(400, "Give the domain the rule is for")
        if data.get("mode") not in ("add", "remove"):
            abort(400, "Add or remove the rule")
        add = data["mode"] == "add"
        # A rule is added only where split delivery is on; one already there may always be removed
        if add and not settings.get("split_delivery"):
            abort(400, "Turn on split delivery under Mail server, Relay, first")
        if not add:
            return f"Remove the loop rule of {domain}", harbor + ["mail-loop", name, "--remove", domain], {}
        # What the rule names, the domain's own: the mail server it shares the domain with (as its Received headers
        # name it), and the code and words the sender is told
        by = str(data.get("by") or "mx.google.com").strip().lower().rstrip(".")
        code = str(data.get("code") or "5.1.1").strip()
        text = " ".join(str(data.get("text") or "Recipient address does not exist").split())
        if not re.fullmatch(r"(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}", by):
            abort(400, "Give the other mail server's name, such as mx.google.com, or *. and a name for every name under it")
        if not re.fullmatch(r"5\.\d{1,3}\.\d{1,3}", code):
            abort(400, "Give the code of a refusal, such as 5.1.1")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .,:;'()!?-]{0,199}", text):
            abort(400, "Give what the sender is told in plain words, up to 200 characters")
        return f"Add the loop rule of {domain}", harbor + ["mail-loop", name, "--add", domain, "--by", by, "--code", code, "--text", text], {}
    if action == "trust_key":
        # Its SSH host key changed: the one it shows now trusted
        return f"Trust {name}'s new key", harbor + ["trust-key", name], {}
    if action == "proxmox_template":
        # Ubuntu's newest cloud image made a template, root's login in the task's environment only
        from harbor.server import proxmox
        for key in ("node", "storage", "disk_storage", "bridge"):
            if not isinstance(data.get(key), str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,62}", data[key]):
                abort(400, "Choose the node, its storage and the bridge")
        login, password = str(data.get("login") or "root@pam"), data.get("password")
        if not re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9._-]+", login) or not isinstance(password, str) or not password or len(password) > 512:
            abort(400, "Give root's login and its password")
        try:
            vmid, disk = int(data.get("vmid")), int(data.get("disk") or proxmox.TEMPLATE_DISK)
        except (TypeError, ValueError):
            abort(400, "Give the VM ID")
        if not 100 <= vmid <= 999999999 or not 4 <= disk <= 2048:
            abort(400, "Give the VM ID (100 or more) and the disk's size")
        address, gateway = str(data.get("address") or "").strip(), str(data.get("gateway") or "").strip()
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?", address) or not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", gateway):
            abort(400, "Give an address it may have while it is made ready, and its gateway")
        called = str(data.get("template_name") or "").strip()
        if called and not proxmox.NAME.fullmatch(called):
            abort(400, "Give it a name of lower case letters, digits and -, such as ubuntu-2604-web")
        return (f"Make a template ({name})", harbor + ["proxmox-template", name, "--node", data["node"], "--storage", data["storage"],
                "--disk-storage", data["disk_storage"], "--vmid", str(vmid), "--bridge", data["bridge"], "--disk", str(disk),
                "--address", address, "--gateway", gateway, *(["--called", called] if called else [])],
                {"HARBOR_PROXMOX_LOGIN": login, "HARBOR_PROXMOX_PASSWORD": password,
                 # Root's password on the template's console (and its clones'), where one is given
                 **({"HARBOR_TEMPLATE_PASSWORD": data["console_password"]} if isinstance(data.get("console_password"), str)
                    and 0 < len(data["console_password"]) <= 256 else {})})
    if action == "new_vm":
        # A VM cloned from a Proxmox template, added as an empty server (harbor servers new-vm), its values checked first
        from harbor.server import proxmox
        try:
            values = proxmox.checked({**data, "name": name})
        except (ValueError, TypeError) as exc:
            abort(400, str(exc))
        return f"New VM {name}", harbor + ["new-vm", name, *[part for key in ("template", "vmid", "node", "sockets", "cores", "memory", "disk", "address", "gateway", "bridge", "vlan")
                                                          for part in (f"--{key}", str(values[key]))]], {}
    if action in ("move_start", "move_sync", "move_finish", "move_switch", "move_cancel"):
        # Another server moved to an empty one: copied in standby, copied again, the last copy and the take-over, or undone
        step = action.removeprefix("move_")
        if step == "start":
            source = data.get("from", "")
            if not isinstance(source, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", source):
                abort(400, "Choose the server moved there")
            return f"Move {source} to {name}", harbor + ["move", name, "start", "--from", source], {}
        titles = {"sync": f"Copy what changed to {name}", "finish": f"Finish the move to {name}", "switch": f"Switch over to {name}",
                  "cancel": f"Cancel the move to {name}"}
        return titles[step], harbor + ["move", name, step], {}
    if action == "add_windows":
        # A Windows server's share and login, kept for Import from Windows; the password in the task's environment
        share, user, domain = windows_login(data)
        return f"Add Windows server {name}", harbor + ["add-windows", name, share, "--user", user, *(["--domain", domain] if domain else [])], {"VNS_SMB_PASSWORD": data["password"]}
    if action == "sql":
        # Its SQL Server takes new databases from Convert, Move and Copy, or keeps its own
        state = data.get("state")
        if state not in ("on", "closed", "off"):
            abort(400, "Choose whether its SQL Server takes new databases")
        title = {"on": f"{name}'s SQL Server takes new databases", "closed": f"{name}'s SQL Server keeps its databases",
                 "off": f"{name} hosts no databases"}[state]
        if name == socket.gethostname().split(".")[0]:
            return title, ["/usr/bin/python3", HARBOR_COMMAND, "server", "sql", state], {}
        return title, harbor + ["sql", name, state], {}
    if action == "windows_sites":
        # Its sites listed on Web Server, where they are (the folders in its share), with the folders left out
        exclude = data.get("exclude") or []
        if not isinstance(exclude, list) or len(exclude) > 500 or any(not windows_folder_ok(folder) for folder in exclude):
            abort(400, "Choose the folders to leave out")
        on = data.get("on") is True
        WINDOWS_SITES_SEEN.pop(name, None)
        return (f"List the sites of {name}" if on else f"No longer list the sites of {name}"), \
            harbor + ["windows-sites", name, "on" if on else "off", *[part for folder in exclude for part in ("--exclude", folder)]], {}
    if action == "rollback":
        # An earlier release kept there, chosen by its folder's name (Roll back… on its card); none: the one before
        release = data.get("release") or ""
        if not isinstance(release, str) or (release and not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,80}", release)):
            abort(400, "Choose the release to go back to")
        return f"Roll back Harbor on {name}", harbor + ["rollback", name, *(["--release", release] if release else [])], {}
    if action == "join":
        # A member makes no members: only a server that is no one's member is a master
        if member_of():
            abort(400, "This server is a member of a master: only the master makes members.")
        # Its own users, where it has some: imported here (and deleted there), locked or deleted there
        own = data.get("own_users")
        if own not in (None, "", "import", "lock", "delete"):
            abort(400, "Choose import, lock or delete for its own users")
        # One of them otherwise (one with the name of a user here, or locked there): its own choice
        each = data.get("own_user_choices") or {}
        if not isinstance(each, dict) or len(each) > 500 or any(not re.fullmatch(r"u_[0-9a-f]{6,32}", str(key)) or value not in OWN_USER_EACH for key, value in each.items()):
            abort(400, "Choose what becomes of each of its users")
        return f"Make {name} a member", harbor + ["join", name, *(["--own-users", own] if own else []),
                                                  *[part for key, value in sorted(each.items()) for part in ("--own-user", f"{key}={value}")]], {}
    if action == "leave":
        return f"{name} no longer a member", harbor + ["leave", name], {}
    if action == "web":
        state = data.get("state")
        if state not in ("on", "closed", "off"):
            abort(400, "Choose whether it hosts sites")
        titles = {"on": f"{name} hosts sites", "closed": f"{name} keeps its sites", "off": f"{name} hosts no sites"}
        # The master itself: set here, as a member sets its own (off, no user has a Web Server here)
        if name == socket.gethostname().split(".")[0]:
            return titles[state], ["/usr/bin/python3", HARBOR_COMMAND, "server", "web", state], {}
        return titles[state], harbor + ["web", name, state], {}
    if action == "edit":
        # Its name, and for a Linux server its address (harbor servers edit): what is left empty stays
        new_name, host = data.get("new_name", "") or "", data.get("host", "") or ""
        if not isinstance(new_name, str) or (new_name and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", new_name)):
            abort(400, "Give the server a name of lower case letters, digits and -")
        if not isinstance(host, str) or (host and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", host)):
            abort(400, "Give the server's new address")
        if not new_name and not host:
            abort(400, "Nothing to change")
        return f"Edit server {name}", harbor + ["edit", name, *(["--name", new_name] if new_name else []), *(["--host", host] if host else [])], {}
    if action == "remove":
        options = ((["--uninstall"] if data.get("uninstall") is True else []) + (["--forget-mail"] if data.get("forget_mail") is True else [])
                   + (["--keep-key"] if data.get("keep_key") is True else []))
        return f"Remove server {name}", harbor + ["remove", name, *options], {}
    abort(400, "Unknown action")


@app.route("/api/server/crontab", methods=["GET", "POST"])
def api_server_crontab():
    """Root's crontab, line by line (harbor server crontab): read, or saved from the editor"""
    require_admin()
    if not os.path.isfile(HARBOR_COMMAND):
        return error("Harbor is missing.", 500)
    if request.method == "GET":
        try:
            result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "crontab", "list"], capture_output=True, text=True, timeout=30)
            entries = json.loads(result.stdout)
            # Microsoft SQL Server's backups are suggested while it and its tools are here
            sql_ready = os.path.exists("/opt/mssql/bin/sqlservr") and any(os.access(path, os.X_OK) for path in ("/opt/mssql-tools18/bin/sqlcmd", "/opt/mssql-tools/bin/sqlcmd"))
            harbor_jobs = {entry.get("harbor") for entry in entries if isinstance(entry, dict)}
            # PostgreSQL's backup while PostgreSQL is here and Harbor has its password
            postgres_ready = os.path.isdir("/etc/postgresql") and os.path.isfile("/etc/harbor/secrets/postgres.json")
            # Each of Harbor's jobs that is not in cron: removed, it is suggested again
            logrotate = {"on": os.path.isfile("/etc/logrotate.d/vns-harbor-jobs")}
            return jsonify(entries=entries, logrotate=logrotate, suggest=[job for job in ("backup_everything", "shrink_logs") if sql_ready and job not in harbor_jobs]
                           + (["postgres_backup"] if postgres_ready and "postgres_backup" not in harbor_jobs else []))
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            app.logger.error("harbor server crontab list: %s", exc)
            return error("Root's crontab could not be read.", 502)
    entries = (request.get_json(silent=True) or {}).get("entries")
    if not isinstance(entries, list) or len(entries) > 500:
        return error("No crontab to save.")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "crontab", "save"], input=json.dumps(entries),
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.error("harbor server crontab save: %s", exc)
        return error("Root's crontab could not be saved.", 502)
    if result.returncode:
        return error((result.stderr or result.stdout).strip().splitlines()[-1] if (result.stderr or result.stdout).strip() else "Root's crontab could not be saved.")
    audit("Saved root's crontab")
    return jsonify(ok=True)


@app.route("/api/health")
def api_health():
    """How the server is: now, its samples of the last 7 days, its OS updates, what is past its limit (lib/server_health.py)"""
    require_admin()
    try:
        return jsonify(_health.overview())
    except OSError:
        app.logger.exception("health")
        return error("The server's health could not be read.", 502)


@app.route("/api/health/hardware")
def api_health_hardware():
    """A bigger disk, more CPUs or memory given while it runs and not in use yet (harbor server hardware)"""
    require_admin()
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "hardware"], capture_output=True, text=True, timeout=60)
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("health hardware")
        return error("The server's hardware could not be read.", 502)


@app.route("/api/health/updates", methods=["GET", "POST"])
def api_health_updates():
    """The OS updates as last read (GET), or read again now from apt's lists (POST)"""
    require_admin()
    if request.method == "GET":
        return jsonify(_health.read_json(_health.STATE / "updates.json", None))
    try:
        result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "server_health.py"), "--updates"], capture_output=True, text=True, timeout=180)
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("health updates")
        return error("The updates could not be read. Inspect the admin app log.", 502)


BOOT_ID = "/proc/sys/kernel/random/boot_id"


def boot_id():
    try:
        with open(BOOT_ID, encoding="utf-8") as stream:
            return stream.read().strip()
    except OSError:
        return ""


@app.route("/api/health/reboot", methods=["GET", "POST"])
def api_health_reboot():
    """This server restarted, as an update asks (POST): a few seconds later, so the answer reaches the page first. GET
    tells which boot it is in, for the page that waits for it to be back"""
    require_admin()
    if request.method == "GET":
        return jsonify(boot=boot_id())
    booted = boot_id()
    # Through Proxmox where it is connected and has this server, as its Reboot: what waits in its config for a restart
    # (CPUs, sockets, hotplug) is taken in, which a restart inside it does not do
    from harbor.server import proxmox
    settings, guest, failed = proxmox_guest_of("") if proxmox.load() else (None, None, True)
    if not failed:
        try:
            proxmox.restart(settings, guest)
            audit(f"Rebooted the server through Proxmox ({guest['kind']} {guest['vmid']})")
            return jsonify(boot=booted)
        except proxmox.Busy as exc:
            # Locked by a backup or the like: not rebooted at all, never by a restart inside it in its place
            return error(str(exc), 409)
        except proxmox.ProxmoxError:
            app.logger.exception("reboot through Proxmox")
    try:
        subprocess.run(["systemd-run", "--on-active=5", "systemctl", "reboot"], capture_output=True, text=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        app.logger.exception("reboot")
        return error("The restart could not be started. Inspect the admin app log.", 502)
    audit("Rebooted the server")
    return jsonify(boot=booted)


@app.route("/api/health/alerts", methods=["GET", "PUT"])
def api_health_alerts():
    """The health alerts: who is mailed, and the limits of each check"""
    require_admin()
    settings = _health.load_settings()
    if request.method == "PUT":
        try:
            settings = save_health_alerts(request.get_json(silent=True))
        except ValueError as exc:
            return error(str(exc))
        except OSError:
            app.logger.exception("Could not save the health alerts")
            return error("The health alerts could not be saved. Inspect the admin app log.", 500)
        audit("Changed the health alerts")
    saved = _health.read_json(_health.STATE / "alerts.json", {})
    return jsonify(**settings, installed=_health.CRON.is_file(), mail=bool(_keep_alive_module.report.load_mail().get("host")),
                   open=saved.get("open") or {}, mail_error=mail_error_shown(saved.get("mail_error")), **(pushed_notification("health") if request.method == "PUT" else {}))


def save_health_alerts(data):
    """The health alerts saved, their job installed when it is not: what is saved now"""
    settings = _health.validate_settings(data)
    _health.write_json(_health.SETTINGS, settings)
    os.chmod(_health.SETTINGS, 0o600)
    if not _health.CRON.is_file():
        _health.install()
    return settings


@app.route("/api/health/alerts/test", methods=["POST"])
def api_health_alerts_test():
    """A test of the health alerts: how the server is now, by the limits saved, mailed to the addresses typed"""
    require_admin()
    emails = (request.get_json(silent=True) or {}).get("emails")
    if not isinstance(emails, list) or not emails or not all(isinstance(item, str) for item in emails):
        return error("Enter the address to send the test to.")
    try:
        result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "server_health.py"), "--test", *emails], capture_output=True, text=True, timeout=60)
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("health alerts test")
        return error("The test could not be made. Inspect the admin app log.", 502)
    if "subject" not in found:
        return error(found.get("error") or "The test could not be made.")
    return jsonify(found)


@app.route("/api/server/cron-alerts", methods=["GET", "PUT"])
def api_cron_alerts():
    """Email alerts for the scheduled jobs (lib/cron_watch.py): who is mailed, and on or off. On, root's crontab runs
    each job through harbor-cron-shell, which notes how it ended; what of each job is watched is in root's crontab."""
    require_admin()
    settings = _cron_watch.load_settings()
    if request.method == "PUT":
        try:
            settings = save_job_alerts(request.get_json(silent=True))
        except ValueError as exc:
            return error(str(exc))
        except (OSError, subprocess.SubprocessError):
            app.logger.exception("Could not save the job alerts")
            return error("The job alerts could not be saved. Inspect the admin app log.", 500)
        audit("Turned the job alerts " + ("on" if settings["enabled"] else "off"))
    saved = _cron_watch.read_json(_cron_watch.STATE / "alerts.json", {})
    return jsonify(**settings, installed=_cron_watch.CHECK.is_file(), mail=bool(_keep_alive_module.report.load_mail().get("host")),
                   failing=len(saved.get("open") or {}), mail_error=mail_error_shown(saved.get("mail_error")), **(pushed_notification("jobs") if request.method == "PUT" else {}))


@app.route("/api/attention")
def api_attention():
    """What in Settings waits on an administrator, by its tab: {tab: {count, tone, title}}. Read from what Harbor keeps
    (the health and job alerts, the usage check, apt's updates as last read), never checked anew, so it is quick."""
    require_admin()
    found = {}
    dismissed = attention_dismissed()

    # focus: what on the tab it is about, shown with a blue ring when the tab is opened from its badge (the card's
    # data-attention in app.js; health and usage are found there by what they show). key: what it is, the same while it
    # lasts; seen: what it says now, so one cleared (Clear on its tab) comes back when it says something new
    def note(tab, tone, title, count=None, focus=(), key=None, seen=None):
        key = f"{tab}:{key or title}"
        seen = str(title if seen is None else seen)
        if dismissed.get(key) == seen:
            return
        item = found.setdefault(tab, {"count": 0, "tone": "amber", "titles": [], "focus": [], "os": 0, "items": []})
        item["items"].append({"key": key, "seen": seen, "title": title, "tone": tone, "count": count or 1})
        item["count"] += count or 1
        # The OS's updates and restart, counted apart: the master's Settings badge counts a member's too
        if "os-updates" in focus:
            item["os"] += count or 1
        item["titles"].append(title)
        item["focus"] += [key for key in focus if key not in item["focus"]]
        if tone == "red":
            item["tone"] = "red"

    def saved(read, path):
        try:
            data = read(path, {})
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    plural = lambda count, word: f"{count} {word}{'' if count == 1 else 's'}"
    try:
        update = system_update_status()
        if update.get("status") in ("available", "unknown"):
            note("updates", "amber", "Harbor's version is not known" if update["status"] == "unknown"
                 else f"Harbor v{update.get('latest_version')} is out" if update.get("mode") == "release" else "A newer Harbor is out", focus=["harbor"],
                 key="harbor", seen=update.get("latest_version") or update["status"])
    except Exception:  # noqa: BLE001  (the badge is a hint: GitHub out of reach leaves it out)
        app.logger.exception("attention: system update")
    try:
        from harbor.core.system import System
        from harbor.install import autoupdate
        last = autoupdate.status(System()).get("last") or {}
        if last.get("result") == "failed":
            note("updates", "red", "The last automatic update failed", focus=["harbor"], key="autoupdate", seen=last.get("at"))
    except (ImportError, OSError, ValueError, AttributeError):
        pass
    # The other servers with an older Harbor, as Servers last read them (read again behind it every half hour)
    behind = servers_behind(servers_status_kept(), this_release())
    if behind:
        note("servers", "amber", (f"{len(behind)} servers have" if len(behind) != 1 else "1 server has") + " an older Harbor: "
             + ", ".join(str(item.get("name", "")) for item in behind), len(behind), ["server:" + str(item.get("name", "")) for item in behind],
             key="behind", seen=" ".join(sorted(f"{item.get('name')}={item.get('version')}" for item in behind)))
    health = saved(_health.read_json, _health.STATE / "alerts.json")
    opened = health.get("open") if isinstance(health.get("open"), dict) else {}
    said = lambda item: str(item.get("why", "")) if isinstance(item, dict) else str(item)
    # On Health: what is past its limit there (a disk, memory, swap)
    past = {key: item for key, item in opened.items() if key not in ("updates", "reboot")}
    if past:
        note("health", "red", "; ".join(said(item) for item in past.values()), len(past), ["health"],
             key="past", seen=" ".join(sorted(f"{key}@{item.get('since') if isinstance(item, dict) else ''}" for key, item in past.items())))
    # The OS's updates and a restart on Updates, where its OS updates card installs them (Health is not shown for a
    # member chosen in Settings). An open alert counts once, as itself. Security updates unattended-upgrades installs
    # by itself wait as long as Server health's mail does (two days) before they are something to do
    os_updates = saved(_health.read_json, _health.STATE / "updates.json")
    since = health.get("updates_since")
    waited = not os_updates.get("unattended") or (isinstance(since, (int, float)) and time.time() - since >= _health.UNATTENDED_GRACE)
    if "updates" in opened:
        note("updates", "red", said(opened["updates"]), focus=["os-updates"], key="os-updates", seen=os_updates.get("security"))
    elif os_updates.get("security") and waited:
        note("updates", "amber", plural(os_updates["security"], "security update") + " for the OS", focus=["os-updates"], key="os-updates", seen=os_updates.get("security"))
    if "reboot" in opened:
        note("updates", "red", said(opened["reboot"]), focus=["os-updates"], key="reboot", seen=" ".join(os_updates.get("reboot_packages") or []) or "reboot")
    elif os_updates.get("reboot"):
        note("updates", "amber", "The server needs a reboot", focus=["os-updates"], key="reboot", seen=" ".join(os_updates.get("reboot_packages") or []) or "reboot")
    jobs = saved(_cron_watch.read_json, _cron_watch.STATE / "alerts.json")
    failing = jobs.get("open") if isinstance(jobs.get("open"), dict) else {}
    if failing:
        note("jobs", "red", plural(len(failing), "job") + " failing: " + ", ".join(str(item.get("name", "")) for item in failing.values()), len(failing),
             ["job:" + str(item.get("command", "")) for item in failing.values()],
             key="failing", seen=" ".join(sorted(f"{key}@{item.get('since', '')}" for key, item in failing.items())))
    usage = saved(_keep_alive_module.report.read_json, Path(DATA) / "usage-state.json")
    over = usage.get("open") if isinstance(usage.get("open"), dict) else {}
    if over:
        note("usage", "amber", plural(len(over), "site or database") + " over its limit", len(over), ["usage"], key="over", seen=" ".join(sorted(over)))
    report = saved(_keep_alive_module.report.read_json, _keep_alive_module.STATE / "report.json")
    unsent = [(name, key) for name, key, state in (("Site problems", "site", report), ("Usage alerts", "usage", usage), ("Health alerts", "health", health),
                                                   ("Job alerts", "jobs", jobs)) if mail_error_shown(state.get("mail_error"), state.get("mail_error_at"))]
    if unsent:
        note("notifications", "red", "Could not be mailed: " + ", ".join(name for name, _ in unsent), len(unsent), ["notify:" + key for _, key in unsent],
             key="unsent", seen=" ".join(f"{key}@{(state.get('mail_error') or {}).get('at', '') if isinstance(state.get('mail_error'), dict) else state.get('mail_error_at', '')}"
                                         for key, state in (("site", report), ("usage", usage), ("health", health), ("jobs", jobs))
                                         if key in {each for _, each in unsent}))
    return jsonify({tab: {"count": item["count"], "tone": item["tone"], "title": "\n".join(item["titles"]), "focus": item["focus"], "items": item["items"],
                          **({"os": item["os"]} if item["os"] else {})}
                    for tab, item in found.items()})


# What an administrator cleared of the badges: {key: what it said then}. It stays cleared while it says the same, and
# comes back when it says something new (another version, a job that fails again later)
ATTENTION_DISMISSED = os.path.join(DATA, "attention-dismissed.json")
ATTENTION_LOCK = threading.Lock()


def attention_dismissed():
    try:
        with open(ATTENTION_DISMISSED, encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return {}
    return {str(key): str(value) for key, value in found.items()} if isinstance(found, dict) else {}


@app.route("/api/attention/dismiss", methods=["GET", "POST"])
def api_attention_dismiss():
    """What is cleared of the badges (GET), or more cleared: {items: [{key, seen}]}, each as it says now"""
    require_admin()
    if request.method == "GET":
        return jsonify(dismissed=attention_dismissed())
    items = (request.get_json(silent=True) or {}).get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 500 or any(
            not isinstance(item, dict) or not isinstance(item.get("key"), str) or not isinstance(item.get("seen"), str)
            or not 0 < len(item["key"]) <= 500 or len(item["seen"]) > 4000 for item in items):
        return error("Expected what is cleared: its key and what it says")
    with ATTENTION_LOCK:
        found = attention_dismissed()
        for item in items:
            found.pop(item["key"], None)
            found[item["key"]] = item["seen"]
        # The newest kept: an old one is no longer said anyway
        found = dict(list(found.items())[-1000:])
        _usage.write_json(ATTENTION_DISMISSED, found)
    audit("Cleared " + ("a badge" if len(items) == 1 else f"{len(items)} badges") + ": " + ", ".join(item["key"] for item in items)[:300])
    return jsonify(dismissed=found)


def save_job_alerts(data):
    """The job alerts saved, root's crontab's jobs watched or not as they say: what is saved now"""
    settings = _cron_watch.validate_settings(data)
    result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "cron_watch.py"), "--enable" if settings["enabled"] else "--disable"],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise OSError((result.stderr.strip().splitlines() or ["cron_watch.py failed"])[-1])
    _cron_watch.write_json(_cron_watch.SETTINGS, settings)
    os.chmod(_cron_watch.SETTINGS, 0o600)
    return settings


# ---------------------------------------------------------------- notifications from the master
# A master's notifications (its mail server, the site report, the usage, health and job alerts) are its members' too:
# sent to each when changed and when it joins. A member may keep any of them its own instead (overridden there)
NOTIFICATION_KINDS = ("mail", "report", "usage", "health", "jobs")
NOTIFICATIONS_OWN = os.path.join(DATA, "notifications-own.json")


def notifications_own():
    """The notifications this member keeps its own, not the master's"""
    try:
        with open(NOTIFICATIONS_OWN, encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return []
    return [kind for kind in found if kind in NOTIFICATION_KINDS] if isinstance(found, list) else []


def notification_settings():
    """This master's notifications as a member takes them: {kind: settings} (the mail server with its password: it goes
    over SSH to a member's root only)"""
    found = {}
    mail = _keep_alive_module.report.load_mail()
    if mail.get("host"):
        found["mail"] = {key: mail.get(key) for key in ("host", "port", "security", "user", "password", "sender")}
        found["mail"]["to"] = mail.get("to") or []
    try:
        report = _keep_alive_module.load().get("report")
        if report:
            found["report"] = report
    except (OSError, ValueError):
        pass
    found["usage"] = _usage.load_settings(DATA)
    found["health"] = _health.load_settings()
    found["jobs"] = _cron_watch.load_settings()
    return found


def push_notifications(kinds=None, only=None):
    """This master's notifications sent to its members (or one): {member: error} of those that did not take them"""
    if not has_members():
        return {}
    from harbor.core.system import System
    from harbor.server import master
    system = System()
    settings = {kind: value for kind, value in notification_settings().items() if kinds is None or kind in kinds}
    if not settings:
        return {}
    failed = {}
    for name, entry in master.members(system).items():
        if only and name != only:
            continue
        try:
            answer = master.ask(system, name, entry, "PUT", "/api/notifications/inherit", body=settings)
            if answer.get("status") != 200:
                failed[name] = (answer.get("body") or {}).get("error") or f"answered {answer.get('status')}"
        except Exception as exc:  # noqa: BLE001  (a member that fails is said; the master's own are saved)
            failed[name] = str(exc)
    return failed


def pushed_notification(kind):
    """After the master's own were changed (not a member's, through the master): sent to its members, and what failed
    said in the answer"""
    if getattr(g, "from_master", False) or not has_members():
        return {}
    failed = push_notifications([kind])
    return {"members_error": "; ".join(f"{name}: {why}" for name, why in failed.items())} if failed else {}


@app.route("/api/notifications/inherit", methods=["PUT"])
def api_notifications_inherit():
    """On a member: the master's notifications taken, but for those it keeps its own"""
    if not getattr(g, "from_master", False):
        return error("Only the master sends its notifications.", 403)
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict):
        return error("Expected the master's notifications")
    own = notifications_own()
    save = {"mail": save_mail_server, "usage": save_usage_alerts, "health": save_health_alerts, "jobs": save_job_alerts}
    taken = []
    try:
        for kind, value in sent.items():
            if kind not in NOTIFICATION_KINDS or kind in own:
                continue
            if kind == "report":
                try:
                    settings = _keep_alive_module.load()
                except FileNotFoundError:
                    continue
                _keep_alive_module.save(_keep_alive_module.validate({**settings, "report": value}))
            else:
                save[kind](value)
            taken.append(kind)
    except ValueError as exc:
        return error(str(exc))
    except (OSError, subprocess.SubprocessError):
        app.logger.exception("Could not take the master's notifications")
        return error("The master's notifications could not be saved. Inspect the admin app log.", 500)
    if taken:
        audit("Took the master's notifications: " + ", ".join(taken))
    return jsonify(taken=taken, own=own)


@app.route("/api/notifications/own", methods=["GET", "PUT"])
def api_notifications_own():
    """On a member: the notifications it keeps its own ({own: [kind]}); the rest are the master's"""
    require_admin()
    if request.method == "PUT":
        own = (request.get_json(silent=True) or {}).get("own")
        if not isinstance(own, list) or any(kind not in NOTIFICATION_KINDS for kind in own):
            return error("Expected the notifications kept here")
        _usage.write_json(NOTIFICATIONS_OWN, sorted(set(own)))
        audit("Notifications kept here: " + (", ".join(sorted(set(own))) or "none (all the master's)"))
    return jsonify(own=notifications_own(), member=bool(member_of()))


@app.route("/api/master/notifications/push", methods=["POST"])
def api_master_notifications_push():
    """On a master: its notifications sent to its members again (or one: member), say when one joins or takes the
    master's again"""
    require_admin()
    only = (request.get_json(silent=True) or {}).get("member") or None
    if only is not None and only not in member_names():
        return error("Not a member.")
    failed = push_notifications(only=only)
    if failed:
        return error("; ".join(f"{name}: {why}" for name, why in failed.items()), 502)
    return jsonify(ok=True)


@app.route("/api/server/cron-alerts/test", methods=["POST"])
def api_cron_alerts_test():
    """A test of the job alerts: how each watched job is now, mailed to the addresses typed, not saved"""
    require_admin()
    emails = (request.get_json(silent=True) or {}).get("emails")
    if not isinstance(emails, list) or not emails or not all(isinstance(item, str) for item in emails):
        return error("Enter the address to send the test to.")
    try:
        result = subprocess.run(["/usr/bin/python3", os.path.join(LIB_DIR, "cron_watch.py"), "--test", *emails],
                                capture_output=True, text=True, timeout=60)
        found = json.loads(result.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("job alerts test")
        return error("The test could not be made. Inspect the admin app log.", 502)
    if "subject" not in found:
        return error(found.get("error") or "The test could not be made.")
    return jsonify(found)


@app.route("/api/server/crontab/log", methods=["POST"])
def api_server_crontab_log():
    """A job of root's crontab: when cron started it, and the end of its output (harbor server crontab log)"""
    require_admin()
    command = str((request.get_json(silent=True) or {}).get("command", "")).strip()
    if not command or "\n" in command or len(command) > 4000:
        return error("No job to show.")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "crontab", "log"], input=json.dumps({"command": command}),
                                capture_output=True, text=True, timeout=60)
        return jsonify(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("harbor server crontab log: %s", exc)
        return error("The job's log could not be read.", 502)


@app.route("/api/server/crontab/log/clear", methods=["POST"])
def api_server_crontab_log_clear():
    """Empties the file a job of root's crontab writes its output to (harbor server crontab clear-log)"""
    require_admin()
    command = str((request.get_json(silent=True) or {}).get("command", "")).strip()
    if not command or "\n" in command or len(command) > 4000:
        return error("No job to clear the log of.")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "crontab", "clear-log"], input=json.dumps({"command": command}),
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.error("harbor server crontab clear-log: %s", exc)
        return error("The job's log could not be cleared.", 502)
    said = (result.stderr or result.stdout).strip()
    if result.returncode:
        return error(said.splitlines()[-1] if said else "The job's log could not be cleared.")
    audit(f"Cleared the log of a scheduled job: {command}")
    return jsonify(ok=True)


@app.route("/api/server/crontab/errors/clear", methods=["POST"])
def api_server_crontab_errors_clear():
    """A job's errors cleared by hand (harbor server crontab clear-errors): its alert let go until a run fails again,
    and the lines of its output that look like errors now not shown as errors again"""
    require_admin()
    command = str((request.get_json(silent=True) or {}).get("command", "")).strip()
    if not command or "\n" in command or len(command) > 4000:
        return error("No job to clear the errors of.")
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "crontab", "clear-errors"], input=json.dumps({"command": command}),
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.error("harbor server crontab clear-errors: %s", exc)
        return error("The job's errors could not be cleared.", 502)
    said = (result.stderr or result.stdout).strip()
    if result.returncode:
        return error(said.splitlines()[-1] if said else "The job's errors could not be cleared.")
    audit(f"Cleared the errors of a scheduled job: {command}")
    return jsonify(ok=True)


@app.route("/api/your-address")
def api_your_address():
    """The address this request comes from, as Apache sees it: for Allowed IPs, so one's own is added with a click."""
    return jsonify(address=client_ip())


@app.route("/api/server/tools")
def api_server_tools():
    """What the server has for the sites: SQL Server, sqlcmd, the sa password, cron jobs, .NET, Node.js (harbor server status)"""
    require_admin()
    if not os.path.isfile(HARBOR_COMMAND):
        return error("Harbor is missing. Update VNS first.", 500)
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "server", "status"], capture_output=True, text=True, timeout=60)
        return jsonify(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.error("harbor server status: %s", exc)
        return error("The server's tools could not be read.", 502)


# What installs something to host on: a master that hosts no sites itself (its members do) gets none of it
HOSTING_INSTALLS = ("sql_install", "pg_install", "pg_tools_install", "tools_install", "dotnet_install", "node_install")


def server_tool_command(data):
    """A Server tools action as a harbor command, and the variables it gets (the sa password never on the command line)"""
    tool = data.get("tool")
    if tool in HOSTING_INSTALLS and master_hosts_nothing():
        abort(400, "This server is a master: it hosts nothing itself. Install it on the member that is to host it.")
    harbor = ["/usr/bin/python3", HARBOR_COMMAND]
    tools_flag = "--with-tools" if data.get("with_tools") is True else "--without-tools"
    env = {"DEBIAN_FRONTEND": "noninteractive"}
    if tool in ("sql_install", "sa_password"):
        password = data.get("sa_password")
        if not isinstance(password, str) or len(password) < 8 or len(password) > 128 or "\n" in password:
            abort(400, "The sa password needs at least 8 characters")
        env["HARBOR_SA_PASSWORD"] = password
    if tool == "sql_install":
        if data.get("edition") not in SQL_EDITIONS:
            abort(400, "Choose an edition")
        # Where Microsoft has no SQL Server for this Ubuntu, the dialog says so and the one for an older Ubuntu is installed
        older = ["--older-ubuntu"] if data.get("older_ubuntu") is True else []
        return "Install Microsoft SQL Server", harbor + ["sql", "install-server", "--edition", data["edition"], tools_flag, *older], env
    if tool == "sa_password":
        return "Set the sa password", harbor + ["sql", "set-sa-password"], env
    if tool == "sql_update":
        return "Update Microsoft SQL Server", harbor + ["sql", "update-server", "--yes"], env
    if tool == "hardware":
        return "Take new hardware in use", harbor + ["server", "hardware", "--apply"], env
    if tool == "sql_uninstall":
        delete = data.get("delete_data") is True
        if delete and data.get("confirmation") != "DELETE":
            abort(400, "Type DELETE to delete the databases")
        return "Remove Microsoft SQL Server", harbor + ["sql", "uninstall-server", "--yes", "--delete-data" if delete else "--keep-data", tools_flag], env
    # PostgreSQL (phase 10): its password never on the command line either
    if tool in ("pg_install", "pg_password"):
        password = data.get("postgres_password")
        if not isinstance(password, str) or len(password) < 8 or len(password) > 128 or "\n" in password:
            abort(400, "The postgres password needs at least 8 characters")
        env["HARBOR_POSTGRES_PASSWORD"] = password
        return ("Install PostgreSQL", harbor + ["postgres", "install"], env) if tool == "pg_install" else ("Set the postgres password", harbor + ["postgres", "set-password"], env)
    if tool == "pg_update":
        return "Update PostgreSQL", harbor + ["postgres", "update"], env
    if tool == "pg_uninstall":
        delete = data.get("delete_data") is True
        if delete and data.get("confirmation") != "DELETE":
            abort(400, "Type DELETE to delete the databases")
        return "Remove PostgreSQL", harbor + ["postgres", "uninstall", *(["--delete-data"] if delete else []), *(["--with-tools"] if data.get("with_tools") is True else [])], env
    if tool == "pg_tools_install":
        return "Install the PostgreSQL tools", harbor + ["postgres", "install-tools"], env
    if tool == "pg_tools_uninstall":
        return "Remove the PostgreSQL tools", harbor + ["postgres", "uninstall-tools"], env
    if tool == "tools_install":
        return "Install the Microsoft SQL Server tools", harbor + ["sql", "install-sql-tools"], env
    if tool == "tools_uninstall":
        return "Remove the Microsoft SQL Server tools", harbor + ["sql", "uninstall-sql-tools", "--yes"], env
    if tool in ("cron_on", "cron_off"):
        # One of Harbor's jobs (as Scheduled jobs suggests it), or both
        job = data.get("job")
        if job is not None and job not in ("backup_everything", "shrink_logs", "postgres_backup"):
            abort(400, "Not one of Harbor's jobs")
        return ("Turn on" if tool == "cron_on" else "Turn off") + " SQL backups", harbor + ["server", "cron", tool[5:], *(["--job", job] if job else [])], env
    if tool in ("dotnet_install", "dotnet_update", "dotnet_remove"):
        channel = data.get("channel")
        if not isinstance(channel, str) or not re.fullmatch(r"[0-9]{1,2}\.0", channel) or int(channel.split(".")[0]) < 8:
            abort(400, "Choose a .NET version")
        action = tool.split("_")[1]
        # A master that hosts nothing: its last .NET can go too
        return f"{action.capitalize()} .NET {channel}", harbor + ["server", "dotnet", action, channel, *(["--last"] if action == "remove" and master_hosts_nothing() else [])], env
    if tool == "node_install":
        major = str(data.get("major", ""))
        if not re.fullmatch(r"[0-9]{2}", major) or int(major) < 18:
            abort(400, "Choose a Node.js version")
        return f"Install Node.js {major}", harbor + ["server", "node", "install", major], env
    if tool == "node_remove":
        return "Remove Node.js", harbor + ["server", "node", "remove"], env
    if tool == "os_update":
        scope = data.get("scope")
        if scope not in ("security", "all"):
            abort(400, "Install the security updates or all of them")
        return ("Install the security updates" if scope == "security" else "Install the OS updates"), harbor + ["server", "os-update", scope], env
    if tool in ("unattended_on", "unattended_off"):
        on = tool == "unattended_on"
        return ("Turn on" if on else "Turn off") + " automatic security updates", harbor + ["server", "unattended-upgrades", "on" if on else "off"], env
    if tool in ("harbor_autoupdate_on", "harbor_autoupdate_off"):
        # Harbor updated by itself each day at the time chosen (harbor/install/autoupdate.py)
        if tool == "harbor_autoupdate_off":
            return "Stop updating Harbor by itself", harbor + ["self", "auto-update", "off"], env
        at = str(data.get("at", ""))
        if at != "soon" and not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", at):
            abort(400, "Choose the time of day")
        return ("Update Harbor as soon as a release is out" if at == "soon" else f"Update Harbor by itself at {at}"), \
            harbor + ["self", "auto-update", "on", "--at", at], env
    if tool in ("logrotate_on", "logrotate_off"):
        return ("Rotate the jobs' logs" if tool == "logrotate_on" else "Stop rotating the jobs' logs"), harbor + ["server", "crontab", tool.replace("_", "-")], env
    if tool == "cron_run":
        # Harbor runs it only when it is a job in root's crontab
        command = str(data.get("command", "")).strip()
        if not command or "\n" in command or "\r" in command or len(command) > 4000:
            abort(400, "No job to run")
        return "Run a scheduled job", harbor + ["server", "crontab", "run", "--command=" + command], env
    if tool in ("samba_on", "samba_password"):
        # Root's Samba password never on the command line. Sharing a server whose root has one already needs none.
        password = data.get("samba_password")
        if password or tool == "samba_password":
            if not isinstance(password, str) or len(password) < 6 or len(password) > 128 or "\n" in password:
                abort(400, "The Samba password needs at least 6 characters")
            env["HARBOR_SAMBA_PASSWORD"] = password
        if tool == "samba_on":
            return "Share the server over Samba", harbor + ["server", "samba", "on"], env
        return "Give root a new Samba password", harbor + ["server", "samba", "password"], env
    if tool == "ssh_root":
        mode = data.get("mode")
        if mode not in ("yes", "prohibit-password", "no"):
            abort(400, "Choose how root may log in")
        return "Set root's SSH login", harbor + ["server", "ssh-root", mode], env
    if tool == "samba_save":
        share = data.get("share") if isinstance(data.get("share"), dict) else {}
        from harbor.server.samba import SHARE_NAME
        name, path = str(share.get("name", "")).strip(), str(share.get("path", "")).strip()
        if not SHARE_NAME.fullmatch(name) or not path.startswith("/"):
            abort(400, "Give the share a name and a full folder path")
        texts = {key: str(share.get(key, "")).strip() for key in ("force_user", "valid_users", "comment")}
        if any("\n" in value or len(value) > 200 for value in texts.values()):
            abort(400, "A setting goes on one line")
        old = str(data.get("old_name", "")).strip()
        argv = ["server", "samba", "save-share", name, "--path", path, *(["--old-name", old] if old else []),
                *(["--read-only"] if share.get("read_only") is True else []), *(["--hidden"] if share.get("browseable") is False else []),
                *(["--guest-ok"] if share.get("guest_ok") is True else []),
                *[part for key, flag in (("force_user", "--force-user"), ("valid_users", "--valid-users"), ("comment", "--comment")) if texts[key] for part in (flag, texts[key])]]
        return f"{'Change' if old else 'Add'} the Samba share {name}", harbor + argv, env
    if tool in ("samba_add_user", "samba_user_password", "samba_delete_user"):
        name = str(data.get("name", "")).strip()
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", name):
            abort(400, "A user name is lower case letters, digits, - and _")
        if tool != "samba_delete_user":
            password = data.get("samba_password")
            if not isinstance(password, str) or len(password) < 6 or len(password) > 128 or "\n" in password:
                abort(400, "The Samba password needs at least 6 characters")
            env["HARBOR_SAMBA_PASSWORD"] = password
        action = {"samba_add_user": "add-user", "samba_user_password": "user-password", "samba_delete_user": "delete-user"}[tool]
        title = {"add-user": f"Add the Samba user {name}", "user-password": f"Give {name} a new Samba password", "delete-user": f"Delete the Samba user {name}"}[action]
        return title, harbor + ["server", "samba", action, name], env
    if tool == "samba_delete":
        name = str(data.get("name", "")).strip()
        if not name:
            abort(400, "Choose a share")
        return f"Delete the Samba share {name}", harbor + ["server", "samba", "delete-share", name], env
    if tool in ("samba_start", "samba_stop"):
        return f"Turn Samba {'on' if tool == 'samba_start' else 'off'}", harbor + ["server", "samba", tool[6:]], env
    if tool == "samba_off":
        return "Stop sharing the server over Samba", harbor + ["server", "samba", "off"], env
    abort(400, "Unknown tool")


@app.route("/api/server-logs")
def api_server_logs():
    require_admin()
    source = request.args.get("source", "admin")
    if source not in ("admin", "apache"):
        return error("Unknown log source")
    try:
        if source == "admin":
            if not ADMIN_SITE:
                return error("The admin service is not configured.", 409)
            argv = ["journalctl", "-u", service_name(ADMIN_SITE), "-n", "300", "--no-pager", "-o", "short-iso"]
            sources = [f"journalctl -u {service_name(ADMIN_SITE)}.service"]
        else:
            paths = apache_error_logs()
            if not paths:
                return error("No Apache error logs were found.", 404)
            argv = ["tail", "-v", "-n", "300", "--", *paths]
            sources = paths
        result = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        if result.returncode:
            app.logger.error("Could not read %s logs: %s", source, result.stderr)
            return error("Could not read server logs. Check server permissions.", 502)
        return jsonify(text=result.stdout, sources=sources)
    except (OSError, subprocess.SubprocessError) as exc:
        app.logger.error("Could not read %s logs: %s", source, exc)
        return error("Could not read server logs.", 502)


def harbor_modules():
    """The harbor package, installed beside the apache folder the admin runs the scripts of"""
    install = os.path.realpath(HARBOR_DIR)
    if install not in sys.path:
        sys.path.insert(0, install)
    from harbor.core.system import System
    from harbor.environments import settings as harbor_settings
    from harbor.sites import service as harbor_service
    return System, harbor_settings, harbor_service


def backoffice_environment(site):
    """main, or the id of an environment of the site; the backoffice login is for a site on this server"""
    target = request.values.get("target") or "main"
    return "main" if target == "main" else target_arg(site, {"target": target})


def main_environment(site):
    """The environment the main site runs as (ASPNETCORE_ENVIRONMENT or DOTNET_ENVIRONMENT in its service)"""
    service_text = read_text(os.path.join(SERVICE_DIR, service_name(site) + ".service"))
    match = re.search(r"(?:ASPNETCORE|DOTNET)_ENVIRONMENT=([^\s\"']+)", service_text)
    return match.group(1) if match else "Unknown"


# ---- The VNS.Harbor package's API (phase 9b): a site asks with its own token, and only about itself
def harbor_api_destinations(site, source):
    """Where the site may sync to: its other environments, with what Sync setup lets it send each"""
    root = os.path.join(WEB_ROOT, site)
    config = _data_sync_module.load(root)
    found = []
    for destination in ["main", *target_ids(root)]:
        if destination == source:
            continue
        try:
            kinds = _data_sync_module.kinds(config, source, destination)
        except ValueError:
            kinds = []
        try:
            _data_sync_module.settings_allowed(config, source, destination)
            settings_allowed = destination != "main"
        except ValueError:
            settings_allowed = False
        if kinds or settings_allowed:
            prod = parse_prod(root, destination) or {} if destination != "main" else {}
            binding = prod.get("PROD_BINDING") or (conf_binding(site) if destination == "main" else "")
            if destination == "main":
                secure = https_status(site)["scheme"] == "https"
            else:
                secure = prod.get("PROD_HTTPS") != "n"
            # The main site by the environment it runs as, as the admin shows it, never "main"
            environment = prod.get("PROD_ENVIRONMENT") or (main_environment(site) if destination == "main" else destination)
            found.append({"id": destination, "environment": environment,
                          "binding": binding, "url": f"{'https' if secure else 'http'}://{binding}/" if binding else "",
                          "settings": settings_allowed, "data": kinds})
    # Always in the order the environments follow: the main site, Development, Test, Staging, Production
    order = ["main", "development", "test", "staging", "production"]
    found.sort(key=lambda item: (order.index(item["environment"].lower()) if item["environment"].lower() in order else len(order), item["id"]))
    return found


@app.route(HARBOR_API + "site")
def harbor_api_site():
    site, source = g.harbor_site
    if not os.path.isdir(os.path.join(WEB_ROOT, site)):
        return error("The site is not on this server", 404)
    # The environment it syncs from by name, as its destinations are named: "Development → Production" in the dashboard
    if source == "main":
        name = main_environment(site)
    else:
        name = (parse_prod(os.path.join(WEB_ROOT, site), source) or {}).get("PROD_ENVIRONMENT") or source
    destinations = harbor_api_destinations(site, source)
    sources = harbor_api_sources(site, source)
    try:
        add_sync_history(site, source, destinations, sources)
        recent = recent_syncs(site, source, count=50)
    except (ImportError, OSError, ValueError) as exc:
        app.logger.error("Sync history of %s could not be read: %s", site, exc)
        recent = []
    return jsonify(site=site, environment=source, environment_name=name, setup=harbor_api_setup(site, source),
                   destinations=destinations, sources=sources, recent=recent)


def environment_name(site, site_id):
    """An environment of a site by name, as the dashboard shows it: the main site by the environment it runs as"""
    if site_id == "main":
        return main_environment(site)
    return (parse_prod(os.path.join(WEB_ROOT, site), site_id) or {}).get("PROD_ENVIRONMENT") or site_id


def harbor_api_sources(site, destination):
    """The sites that may sync to this one, and what: the dashboard shows when they last did, and whether they have
    changed since (harbor_api_destinations seen from the other side)"""
    root = os.path.join(WEB_ROOT, site)
    config = _data_sync_module.load(root)
    found = []
    for source in ["main", *target_ids(root)]:
        if source == destination:
            continue
        try:
            kinds = _data_sync_module.kinds(config, source, destination)
        except ValueError:
            kinds = []
        try:
            _data_sync_module.settings_allowed(config, source, destination)
            settings_allowed = True
        except ValueError:
            settings_allowed = False
        if kinds or settings_allowed:
            found.append({"id": source, "environment": environment_name(site, source), "settings": settings_allowed, "data": kinds})
    order = ["development", "test", "staging", "production"]
    found.sort(key=lambda item: (order.index(item["environment"].lower()) if item["environment"].lower() in order else len(order), item["id"]))
    return found


SYNC_PRINTS = {}
SYNC_PRINTS_KEPT = 3
SYNC_PRINTS_LOCK = threading.Lock()


def current_prints(site, site_id):
    """What a site has now, by kind ({} when its files are not on this server). Kept a few seconds (SYNC_PRINTS_KEPT):
    the dashboard and the condition that shows its tab ask at once. Not longer: reading them takes a hundredth of a
    second, and content saved in Umbraco is to show as waiting for a sync at once (it took up to a minute)."""
    from harbor.core.system import System
    from harbor.environments import history
    from harbor.sites.actions import site_named
    key = (site, site_id)
    with SYNC_PRINTS_LOCK:
        cached = SYNC_PRINTS.get(key)
        if cached and time.monotonic() - cached[0] < SYNC_PRINTS_KEPT:
            return cached[1]
    system = System()
    folder = history.local_folder(system, site_named(system, site), site_id)
    prints = history.fingerprints(system.path(folder)) if folder and system.path(folder).is_dir() else {}
    with SYNC_PRINTS_LOCK:
        SYNC_PRINTS[key] = (time.monotonic(), prints)
    return prints


SYNC_SAME = {}
SYNC_SAME_LOCK = threading.Lock()


def sync_differs(site, source, destination, kind, prints):
    """How many files a sync of this kind (settings, content or media) from source would change on destination, its
    files compared with the destination's (harbor/environments/compare.py): 0 for none, or None when that is not known,
    and their print, the same for destinations that differ in the same
    (a source on another server, Windows, a server that did not answer). Kept 5 minutes for what the source has now
    (prints): the dashboard and the condition that shows its tab ask at once."""
    from harbor.core.system import System
    from harbor.environments import compare
    from harbor.sites.actions import site_named
    # What the destination has now too, where its files are here: a file changed there (a sync, a publish, an edit) gives
    # a count of its own, as What differs counts it (the card said 9 while What differs listed 8)
    key = (site, source, destination, kind, (prints or {}).get(kind), current_prints(site, destination).get(kind))
    with SYNC_SAME_LOCK:
        cached = SYNC_SAME.get(key)
        if cached and time.monotonic() - cached[0] < 300:
            return cached[1]
    system = System()
    try:
        found = compare.differs(system, site_named(system, site), source, destination, kind)
    except Exception:  # noqa: BLE001  (a status: never a failed page)
        found = (None, "")
    with SYNC_SAME_LOCK:
        SYNC_SAME[key] = (time.monotonic(), found)
    return found


def sync_same_forget(site, source, destination):
    """The counts kept for a source and destination forgotten: What differs has just compared them anew, so the status
    asked next counts as it did (a destination on another server has no fingerprint here to tell it changed)"""
    with SYNC_SAME_LOCK:
        for key in [key for key in SYNC_SAME if key[:3] == (site, source, destination)]:
            SYNC_SAME.pop(key, None)


def confirm_history(site, source, destination, history, prints):
    """Each kind not known to be up to date, with how many files a sync would change (differs, the count What differs
    lists; None when not known) and their print (differs_print: the same on destinations that differ in the same). Said to have changed since it was last sent (the source's fingerprint differs): not
    so when the destination already has what a sync would send, reached another way (a publish, an Umbraco upgrade on
    both, the same content made on both)."""
    for kind, found in (history or {}).items():
        if not found or found.get("changed") is False:
            continue
        found["differs"], found["differs_print"] = sync_differs(site, source, destination, kind, prints)
        if found.get("changed") is True and found["differs"] == 0:
            found["changed"] = False
    return history


def add_sync_history(site, here, destinations, sources):
    """Each destination and source with its last syncs and whether the sending site has changed since"""
    from harbor.core.system import System
    from harbor.environments import history
    system = System()
    kinds = lambda item: (["settings"] if item["settings"] else []) + list(item["data"])  # noqa: E731
    mine = current_prints(site, here) if destinations else {}
    config = _data_sync_module.load(os.path.join(WEB_ROOT, site))
    for item in destinations:
        item["history"] = name_history(confirm_history(site, here, item["id"], history.between(system, site, here, item["id"], kinds(item), mine), mine))
        item["settings_behind"] = settings_behind(system, site, item["id"], config, here, item["data"]) if item["data"] else ""
    # Compared as the sending site's own card is: else the two said different things of the same sync
    for item in sources:
        prints = current_prints(site, item["id"])
        item["history"] = name_history(confirm_history(site, item["id"], here, history.between(system, site, item["id"], here, kinds(item), prints), prints))


def settings_behind(system, site, destination, config, source="main", kinds=("content", "media")):
    """Why data may not go to destination yet (its settings are behind the main site's), or "": as harbor env
    data-sync decides it. A destination that may not receive settings keeps its own."""
    from harbor.environments import history
    from harbor.sites.actions import site_named
    if destination == "main":
        return ""
    try:
        _data_sync_module.settings_allowed(config, "main", destination)
    except ValueError:
        return ""
    return history.settings_behind(system, site_named(system, site), destination, current_prints(site, "main"), source=source, kinds=tuple(kinds))


def sync_who(entry):
    """Who started a sync, as they are named now: a Harbor user by their name (or username), with VNS Harbor; one in
    Umbraco as Harbor was told"""
    user_id = entry.get("who_id") if isinstance(entry, dict) else ""
    if user_id:
        label = access.label(cfg, user_id)
        if label:
            return f"{label} (Harbor)"
    return (entry or {}).get("who", "")


def name_history(history):
    """The last syncs of a destination or source, with who started them as they are named now"""
    for found in (history or {}).values():
        if found.get("last"):
            found["last"]["who"] = sync_who(found["last"])
            found["last"].pop("who_id", None)
    return history


def recent_syncs(site, here, count=10, kinds=None):
    """The newest syncs from or to this site, with the environments by name"""
    from harbor.core.system import System
    from harbor.environments import history
    names, bindings = {}, {}
    found = []
    for entry in history.entries(System(), site):
        if entry.get("cleared") or here not in (entry.get("from"), entry.get("to")):
            continue
        # The Sync dialog of one kind lists only syncs of that kind
        if kinds and not set(entry.get("kinds", [])) & set(kinds):
            continue
        for key in ("from", "to"):
            if entry.get(key) not in names:
                names[entry.get(key)] = environment_name(site, entry.get(key))
        # Where it went by its address too: a site can have two environments of one name
        to = entry.get("to")
        if to not in bindings:
            bindings[to] = conf_binding(site) if to == "main" else (parse_prod(os.path.join(WEB_ROOT, site), to) or {}).get("PROD_BINDING", "")
        found.append({"time": entry.get("time"), "from": names[entry.get("from")], "to": names[to], "binding": bindings[to] or "",
                      "kinds": entry.get("kinds", []), "ok": entry.get("ok"), "who": sync_who(entry),
                      # The files it changed: how many, and the id to ask for them by; none of a sync from before they were kept
                      "count": entry.get("count"), "files": entry.get("files", "")})
        if len(found) == count:
            break
    return found


def harbor_api_setup(site, source):
    """What Sync setup lets the site itself send and receive, so the dashboard can show it (a Development that
    receives data by mistake is seen there)"""
    try:
        own = _data_sync_module.clean(_data_sync_module.load(os.path.join(WEB_ROOT, site)).get(source), source)
    except ValueError:
        return None
    data = [kind for kind in _data_sync_module.KINDS if own[kind]] if own["enabled"] else []
    return {"sends": {"settings": own["settings_send"], "data": data if own["send"] else []},
            # The main site never receives settings
            "receives": {"settings": own["settings_receive"] and source != "main", "data": data if own["receive"] else []}}


@app.route(HARBOR_API + "sync", methods=["POST"])
def harbor_api_sync():
    """Settings or data from this site to one of its environments: the same task as the admin's Sync"""
    site, source = g.harbor_site
    data = request.get_json(silent=True) or {}
    destination, what = data.get("destination"), data.get("what")
    allowed = {item["id"]: item for item in harbor_api_destinations(site, source)}
    if what not in ("settings", "data"):
        return error("Choose settings or data.", 400)
    # all: every environment that may receive it from this site
    names = [item for item, found in allowed.items() if found["settings" if what == "settings" else "data"]] if destination == "all" else [destination]
    if destination == "all" and what == "data":
        # Data to all goes where the settings are in sync; harbor refuses the others
        from harbor.core.system import System
        config = _data_sync_module.load(os.path.join(WEB_ROOT, site))
        names = [name for name in names if not settings_behind(System(), site, name, config, source, allowed[name]["data"])]
    if not names or any(name not in allowed or not allowed[name]["settings" if what == "settings" else "data"] for name in names):
        return error("This site may not sync that there. Sync setup in Harbor decides.", 403)
    payload = ({"kind": "sync_env", "site": site, "source": source, "destination": ",".join(names)} if what == "settings"
               else {"kind": "data_sync", "site": site, "source": source, "destination": ",".join(names)})
    title, argv, cwd = build_command(payload)
    # Who started it, for the history: the Umbraco user the package names
    who = data.get("who") if isinstance(data.get("who"), str) else ""
    who = re.sub(r"[\x00-\x1f]", "", who).strip()[:80]
    with SESSIONS_LOCK:
        if sum(1 for s in SESSIONS.values() if s.running) >= MAX_SESSIONS:
            return error("Harbor is busy. Try again in a moment.", 503)
        session_obj = TermSession(title + " (from Umbraco)", argv, cwd, {"HARBOR_SYNC_WHO": f"{who} (Umbraco)" if who else "Umbraco"},
                                  auto_close=True, sites=terminal_activity_sites(payload),
                                  scope=terminal_scope(payload), targets=terminal_targets(payload), owner=access.ROOT, locked=True)
        session_obj.process = True
        session_obj.harbor_site = (site, source)
        SESSIONS[session_obj.id] = session_obj
    audit(f"Started from Umbraco ({site}, {source}): {title}")
    return jsonify(task=session_obj.id)


def harbor_api_diff_args():
    """The destination and what (settings or data) of the dashboard's What differs, from this site: one Sync setup
    lets it send that to, as Sync checks it. Gives the System, the Site, its source and destination, and the data ("" for
    settings)"""
    site, source = g.harbor_site
    destination, what = request.args.get("destination") or "", request.args.get("what") or ""
    if what not in ("settings", "data"):
        abort(400, "Choose settings or data.")
    allowed = {item["id"]: item for item in harbor_api_destinations(site, source)}
    if destination not in allowed or not allowed[destination]["settings" if what == "settings" else "data"]:
        abort(403, "This site may not sync that there. Sync setup in Harbor decides.")
    from harbor.core.system import System
    from harbor.sites.actions import site_named
    system = System()
    return system, site_named(system, site), source, destination, "" if what == "settings" else ",".join(allowed[destination]["data"])


def sync_diff_files(system, named, source, destination, data):
    """What differs' files, each with who last changed it at the source and when (by), where that is known: in Umbraco as
    the package tells it, the code's files as the site's history has them (only of a source here, with Changes on)"""
    from harbor.environments import compare, saved
    return saved.by(system, named, source, compare.differences(system, named, source, destination, data))


@app.route(HARBOR_API + "sync-diff")
def harbor_api_sync_diff():
    """What a sync from this site would change on one of its environments, file by file, as the Sync dialog's What
    differs lists it (harbor/environments/compare.py)"""
    from harbor.environments import compare
    system, named, source, destination, data = harbor_api_diff_args()
    sync_same_forget(named.name, source, destination)
    try:
        return jsonify(files=sync_diff_files(system, named, source, destination, data), unknown="")
    except compare.Unknown as exc:
        return jsonify(files=[], unknown=str(exc))


@app.route(HARBOR_API + "sync-files")
def harbor_api_sync_files():
    """The files a sync from or to this site changed (History in the dashboard): their names and states as it was sent,
    not what they held"""
    from harbor.core.system import System
    from harbor.environments import history
    site, source = g.harbor_site
    found = history.files_of(System(), site, source, request.args.get("id") or "")
    return error("Unknown sync", 404) if found is None else jsonify(files=found)


@app.route(HARBOR_API + "sync-diff/file")
def harbor_api_sync_diff_file():
    """One of those files, as the destination has it (before) and as this site has it (after)"""
    from harbor.environments import compare
    system, named, source, destination, _data = harbor_api_diff_args()
    try:
        return jsonify(compare.pair(system, named, source, destination, request.args.get("path") or ""))
    except compare.Unknown as exc:
        return error(str(exc), 400)


@app.route(HARBOR_API + "saved-items", methods=["POST"])
def harbor_api_saved_items():
    """Pages, media and settings (document types, data types …) changed in the site's Umbraco backoffice, told by the
    package: who did it, kept for What differs (harbor/environments/saved.py). Here, wherever the environment runs: this
    Harbor syncs it"""
    from harbor.core.system import System
    from harbor.environments import saved
    site, source = g.harbor_site
    if not os.path.isdir(os.path.join(WEB_ROOT, site)) or site == ADMIN_SITE:
        return error("The site is not on this server", 404)
    data = request.get_json(silent=True)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) > 1000:
        return error("Send the items changed.", 400)
    return jsonify(ok=True, taken=saved.record(System(), site, source, items))


@app.route(HARBOR_API + "saved", methods=["POST"])
def harbor_api_saved():
    """A file saved in the site's Umbraco backoffice (a template, partial view, script or stylesheet), told by the
    package: a snapshot of its folder at once, by whom, so each save is a version of its own in Changes (the watch's
    look every half minute would take saves close together as one, and not say who). Here, or on the server where the
    environment runs, through its Harbor. Answered at once: Umbraco's save never waits for it"""
    site, source = g.harbor_site
    data = request.get_json(silent=True) or {}
    reason = site_history.umbraco_reason(data.get("who") if isinstance(data.get("who"), str) else "")
    if not os.path.isdir(os.path.join(WEB_ROOT, site)) or site == ADMIN_SITE:
        return error("The site is not on this server", 404)
    folder = history_folders(site).get(source)
    if folder:
        threading.Thread(target=history_snapshot, args=(site, folder, reason), daemon=True).start()
        return jsonify(ok=True), 202
    prod = parse_prod(os.path.join(WEB_ROOT, site), source)
    if not prod or prod.get("PROD_LOCAL_PATH") or prod.get("PROD_TARGET") == "windows" or not prod.get("PROD_FOLDER"):
        return jsonify(ok=True, kept=False), 202

    def there():
        from harbor.core.system import Stop, System
        from harbor.environments import remote
        body = json.dumps({"env": "main", "who": reason.partition(":")[2]}).encode()
        try:
            remote.ask(System(), site, source, "POST", f"/api/sites/{urllib.parse.quote(prod['PROD_FOLDER'], safe='')}/changes/saved",
                       raw={"type": "application/json", "data": base64.b64encode(body).decode()})
        except Stop as exc:
            app.logger.info("Saved in Umbraco on %s · %s: its server did not take a snapshot (%s)", site, source, exc)
        REMOTE_STATUS.pop(remote_key(site, source), None)

    threading.Thread(target=there, daemon=True).start()
    return jsonify(ok=True), 202


# The files Umbraco's Settings edits, by their paths in the site as it runs: templates, partial views, scripts and
# stylesheets. Harbor Changes in Umbraco shows and changes these alone (the rest is no file a user there may change)
UMBRACO_EDITS = re.compile(r"Views/[^/]+\.cshtml|Views/Partials/.+|wwwroot/(?:scripts|css)/.+", re.IGNORECASE)
# Changes in the site's own Umbraco (Settings, Harbor Changes): what each call is, by its method. Turning Changes off and
# Clear stay in Harbor, as does Accept of everything at once
HARBOR_CHANGES = {"": "GET", "versions": "GET", "file": "GET", "accept": "POST", "rollback": "POST"}


@app.route(HARBOR_API + "changes", defaults={"action": ""})
@app.route(HARBOR_API + "changes/<action>", methods=["GET", "POST"])
def harbor_api_changes(action):
    """Changes as Harbor shows them, asked by the site's Umbraco for its users with access to Settings there: what
    changed in its folder, a file's versions and one of them, and Accept or Roll back of one file, by whom. Here, or
    on the server where the environment runs, through its Harbor"""
    site, source = g.harbor_site
    if action not in HARBOR_CHANGES:
        return error("Unknown call", 404)
    if HARBOR_CHANGES[action] != request.method:
        return error("Not allowed", 405)
    if site == ADMIN_SITE or not os.path.isdir(os.path.join(WEB_ROOT, site)):
        return error("The site is not on this server", 404)
    sent = request.args if request.method == "GET" else request.get_json(silent=True)
    sent = sent if hasattr(sent, "get") else {}
    given = {key: str(sent.get(key) or "")[:4096] for key in ("path", "since", "until")}
    given["path"] = given["path"].strip().lstrip("/")
    if action and not given["path"]:
        return error("Choose a file.", 400)
    if action and not UMBRACO_EDITS.fullmatch(given["path"]):
        return error("Only templates, partial views, scripts and stylesheets are shown in Umbraco.", 403)
    who = sent.get("who") if request.method == "POST" and isinstance(sent.get("who"), str) else ""
    who = site_history.by("", who).lstrip(":")
    who = f"{who} (Umbraco)" if who else "Umbraco"
    folder = history_folders(site).get(source)
    if folder:
        return harbor_changes_here(site, source, folder, action, given, who)
    prod = parse_prod(os.path.join(WEB_ROOT, site), source)
    if not prod or prod.get("PROD_LOCAL_PATH") or prod.get("PROD_TARGET") == "windows" or not prod.get("PROD_FOLDER"):
        return error("Harbor keeps no Changes of this site.", 404)
    from harbor.core.system import Stop, System
    from harbor.environments import remote
    path = f"/api/sites/{urllib.parse.quote(prod['PROD_FOLDER'], safe='')}/changes" + (f"/{action}" if action else "")
    raw = None
    if request.method == "GET":
        path += "?" + urllib.parse.urlencode({"env": "main", **{key: value for key, value in given.items() if value}})
    else:
        body = json.dumps({"env": "main", "path": given["path"], "since": given["since"], "who": who}).encode()
        raw = {"type": "application/json", "data": base64.b64encode(body).decode()}
    try:
        answer = remote.ask(System(), site, source, request.method, path, raw=raw)
    except Stop as exc:
        return error(str(exc) or "The environment's server did not answer.", 502)
    if request.method != "GET":
        REMOTE_STATUS.pop(remote_key(site, source), None)
    response = via_response(answer)
    # Its folder there is not the site's to know
    if not action and response.status_code == 200:
        try:
            found = json.loads(response.get_data())
        except ValueError:
            return response
        if isinstance(found, dict):
            found.pop("folder", None)
            found.pop("snapshots", None)
            found["files"] = [item for item in found.get("files") or [] if isinstance(item, dict) and UMBRACO_EDITS.fullmatch(str(item.get("path") or ""))]
            # Nothing changed: no "listed from" either (the package shows it only with a base)
            if not found["files"]:
                found.pop("base", None)
            return jsonify(found)
    return response


def harbor_changes_running(folder):
    """Where in a folder whose history is kept the site runs, as its Umbraco sees its files: "_publish/" in a main
    site's project folder (built there, its connection to Harbor in it), else "" (the folder itself)"""
    if not os.path.isfile(os.path.join(folder, "vns-harbor.json")) and os.path.isfile(os.path.join(folder, "_publish", "vns-harbor.json")):
        return "_publish/"
    return ""


def harbor_changes_here(site, key, folder, action, given, who):
    """harbor_api_changes on a folder of this server: the files of the site as it runs, by their paths there (Umbraco
    knows nothing of the project's folder it was built from)"""
    if not site_history.tracked(site, key):
        return error("Changes is turned off for this site in Harbor.", 409)
    running = harbor_changes_running(folder)
    path = running + given["path"]
    where = site + (f" · {key}" if key != "main" else "")
    try:
        if action == "":
            history_ready(site, folder)
            start = site_history.start(folder)
            files = [{**item, "path": item["path"][len(running):]} for item in site_history.changes(folder)
                     if item["path"].startswith(running) and UMBRACO_EDITS.fullmatch(item["path"][len(running):])]
            # Nothing changed: no base, so Umbraco does not say since when it is listed (it shows that only with one)
            return jsonify(env=key, since=start, files=files, **({"base": site_history.about(folder, start)} if files else {}))
        if action == "versions":
            return jsonify(versions=site_history.versions(folder, path))
        if action == "file":
            return jsonify(site_history.compare(folder, path, given["since"], given["until"]))
        if action == "accept":
            history_ready(site, folder)
            site_history.accept(folder, path, who)
            audit(f"Accepted /{path} on {where} (in Umbraco by {who})")
            return jsonify(ok=True)
        done = site_history.rollback(folder, path, given["since"], who)
        audit(f"Rolled back {path} on {where} (in Umbraco by {who})")
        return jsonify(ok=True, done=done)
    except ValueError as exc:
        return error(str(exc), 404 if action in ("versions", "file") else 400)
    except (OSError, subprocess.CalledProcessError) as exc:
        return error(str(exc) or "Harbor could not do it.", 500)


HARBOR_EVENT = re.compile(rb"\x1b\]7777;harbor;(\{.*?\})\x07")


# Harbor AI in the site's own Umbraco (harbor/umbraco/ai.py): what each call is, by its methods
HARBOR_AI = {"": ("GET",), "open": ("POST",), "close": ("POST",), "chat": ("GET", "POST", "DELETE"), "chats": ("GET", "POST", "DELETE"),
             "image": ("GET", "POST"), "files": ("GET",), "file": ("GET",)}
# How long the site waits for Claude's next words: less than its own time limit for an answer
HARBOR_AI_WAIT = 10


def umbraco_ai_folder(site, env):
    """The folder here Harbor AI works in from an environment's Umbraco, or "" where it has none here: only a site that is
    this Harbor's own, and not locked. Production too: whether to have it there is the administrator's to choose"""
    return "" if umbraco_ai_closed(site, env) else history_folders(site).get(env) or ""


def umbraco_ai_there(site, env):
    """The folder (a site of its own there) of an environment on another Linux server, whose Harbor has the AI; "" for one
    here, on Windows, or where Harbor AI is closed"""
    if env == "main" or umbraco_ai_closed(site, env) or history_folders(site).get(env):
        return ""
    prod = parse_prod(os.path.join(WEB_ROOT, site), env)
    if not prod or prod.get("PROD_LOCAL_PATH") or prod.get("PROD_TARGET") == "windows":
        return ""
    return prod.get("PROD_FOLDER") or ""


def umbraco_ai_closed(site, env):
    """Why Harbor AI is closed in an environment's Umbraco wherever it runs, or "" """
    if site == ADMIN_SITE or managed_by(site):
        return "This site is managed from another server: Harbor AI is turned on there."
    if site_lock(site) or env_lock(site, env):
        return "It is locked: unlock it to turn on Harbor AI in Umbraco."
    return ""


def umbraco_ai_why(site, env):
    """Why Harbor AI cannot be turned on in an environment's Umbraco, as Backoffice login… says it; nothing where it can.
    On another server it is that server's Harbor that has the AI, so it is asked whether it runs one"""
    closed = umbraco_ai_closed(site, env)
    if closed or umbraco_ai_folder(site, env):
        return closed
    if not umbraco_ai_there(site, env):
        return "It runs on Windows, where there is no Harbor to run the AI."
    status = remote_status(site, env)
    if status.get("harbor"):
        return ""
    return "Its server did not answer. Try again in a moment." if status.get("remote_error") else "Its server does not run Harbor, which runs the AI."


def umbraco_ai_user(site, env):
    """(the Harbor user, how) of the Umbraco user a site's call is for, or (None, ""). Asked of every call: the choice for
    the environment, their session or link, and that the Harbor user still has AI there. The site's token alone gives
    nobody AI"""
    from harbor.core.system import System
    from harbor.umbraco import ai
    there = umbraco_ai_there(site, env)
    if not there and not umbraco_ai_folder(site, env):
        return None, ""
    found = ai.who(System(), site, env, request.headers.get("X-Harbor-Umbraco-User", ""), request.headers.get("X-Harbor-Umbraco-Session", "")[:200])
    user = access.find(cfg, found["user"]) if found else None
    # Their password changed (or they were signed out everywhere) since they came from Harbor: that session is over
    if user is None or (found["how"] == "session" and found["version"] != user.get("version", 1)) or not access.can(user, site, env, "ai"):
        return None, ""
    # On another server it is asked as root there (env_via), so an administrator's alone, as AI on it is in Harbor
    if there and not access.is_admin(user):
        return None, ""
    return user, found["how"]


def umbraco_ai_remote(site, env, folder, action, sent):
    """harbor_api_ai for an environment on another server: its Harbor asked over the environment's own SSH, as AI on it is
    from Harbor's own page (env_via), about its own folder there alone, whatever the site sent"""
    from harbor.core.system import Stop, System
    from harbor.environments import remote

    def inside(relative):
        """A path in its folder there, never what only Harbor is to see (umbraco_ai_path; its server keeps links inside)"""
        parts = [part for part in str(relative or "").split("/") if part not in ("", ".")]
        if ".." in parts or "\0" in str(relative or "") or parts and (parts[0] in USER_HIDDEN_FOLDERS or parts[-1].lower() in USER_HIDDEN_FILES):
            abort(400, "That is not a file of the site.")
        return "/".join(parts)

    def ask(path, query=None, body=None):
        if query is not None:
            path += "?" + urllib.parse.urlencode(query)
        raw = None if request.method == "GET" else {"type": "application/json", "data": base64.b64encode(json.dumps(body).encode()).decode()}
        return remote.ask(System(), site, env, request.method, path, raw=raw)
    given = {key: sent.get(key) for key in ("text", "after", "stop", "forget", "id") if sent.get(key) is not None}
    try:
        if action == "files":
            path = inside(sent.get("path"))
            answer = ask("/api/fs/list", {"path": f"{folder}/{path}".rstrip("/")})
            if answer.get("status") != 200:
                return via_response(answer)
            items = [{"name": item["name"], "dir": bool(item["dir"]), "size": item.get("size") or 0} for item in (answer.get("body") or {}).get("items") or []
                     if (item.get("has_editable_files") and item["name"].lower() not in UMBRACO_AI_SKIP if item["dir"]
                         else item.get("editable") and not UMBRACO_AI_SKIP_FILES.search(item["name"]))]
            items.sort(key=lambda item: (not item["dir"], item["name"].lower()))
            return jsonify(path=path, items=items)
        if action == "file":
            return via_response(ask("/api/fs/read", {"path": f"{folder}/{inside(sent.get('path'))}"}))
        if action == "image":
            if request.method == "POST":
                return via_response(ask("/api/ai/image", body={"site": folder, "data": sent.get("data")}))
            answer = ask("/api/ai/image", {"image": str(sent.get("image") or "")[:200]})
            if answer.get("status") != 200:
                return error("The image is gone.", 404)
            return jsonify(type=answer.get("type") or "", data=answer.get("data") or "")
        if request.method == "GET":
            # wait: less than the site's own time limit, with the way there and back
            return via_response(ask(f"/api/ai/{action}", {**given, "site": folder, **({"wait": HARBOR_AI_WAIT} if action == "chat" else {})}))
        if action == "chat" and request.method == "POST":
            given["refs"] = [{**ref, "path": f"{folder}/{inside(ref.get('path'))}"} if not ref.get("image") else ref
                             for ref in (sent.get("refs") if isinstance(sent.get("refs"), list) else []) if isinstance(ref, dict)]
        return via_response(ask(f"/api/ai/{action}", body={**given, "site": folder}))
    except Stop as exc:
        # Why is for Harbor's log: an address of the server's is not the site's to know
        app.logger.warning("Harbor AI in Umbraco on %s · %s: %s", site, env, exc)
        return error("The environment's server did not answer.", 502)


def umbraco_ai_path(site, folder, relative):
    """A path in the folder Harbor AI works in from Umbraco, in full: never outside it, in another environment's folder in
    it, or what only Harbor is to see (scripts, its key)"""
    root = os.path.realpath(folder)
    full = os.path.realpath(os.path.join(root, str(relative or "").lstrip("/")))
    inside = os.path.relpath(full, root)
    parts = inside.split(os.sep)
    if (full != root and not full.startswith(root + os.sep) or parts[0] in USER_HIDDEN_FOLDERS or parts[-1].lower() in USER_HIDDEN_FILES
            or any(inside == other or inside.startswith(other + os.sep) for other in history_skip(site, folder))):
        abort(400, "That is not a file of the site.")
    return full


# What is not the site's own work, so it is not listed to point at: as the chat in Harbor leaves it out (aiWorkable)
UMBRACO_AI_SKIP = {"bin", "obj", "refs", "node_modules", ".git", ".vs", ".idea", ".vns-publish", "scripts", "logs", "temp", "cache", "mediacache"}
UMBRACO_AI_SKIP_FILES = re.compile(r"\.deps\.json$|\.runtimeconfig(\.[a-z]+)?\.json$|\.staticwebassets.*\.json$|\.min\.(js|css)$|\.map$|\.lock$|^\.harbor|^vns-harbor\.json$"
                                   r"|^package-lock\.json$|\.(dll|pdb|exe|so|nupkg|zip)$", re.I)


def umbraco_ai_files(site, folder, relative):
    """A folder of the site's, to point at a file in it: its folders with something to read, and its text files. With no
    path, where the site runs (its views, styles and scripts are there)"""
    full = umbraco_ai_path(site, folder, harbor_changes_running(folder) if relative is None else relative)
    if not os.path.isdir(full):
        return error("Not a folder", 404)
    root = os.path.realpath(folder)
    apart = history_skip(site, folder)
    items = []
    for entry in os.scandir(full):
        try:
            if entry.is_symlink() or os.path.relpath(entry.path, root) in apart:
                continue
            if entry.is_dir():
                if entry.name.lower() not in UMBRACO_AI_SKIP and contains_editable_files(Path(entry.path)):
                    items.append({"name": entry.name, "dir": True, "size": 0})
            elif not UMBRACO_AI_SKIP_FILES.search(entry.name) and editable_file(Path(entry.path), entry.stat().st_size):
                items.append({"name": entry.name, "dir": False, "size": entry.stat().st_size})
        except OSError:
            continue
    items.sort(key=lambda item: (not item["dir"], item["name"].lower()))
    return jsonify(path="" if full == root else os.path.relpath(full, root), items=items)


def umbraco_ai_file(site, folder, relative):
    """A text file of the site's, to mark the lines a message points at"""
    full = umbraco_ai_path(site, folder, relative)
    if not os.path.isfile(full):
        return error("Not a file", 404)
    if os.path.getsize(full) > MAX_EDIT_BYTES:
        return error("The file is too large to show here.")
    with open(full, "rb") as stream:
        data = stream.read()
    if b"\0" in data:
        return error("That is not a text file.")
    return jsonify(content=data.decode("utf-8", errors="replace"))


@app.route(HARBOR_API + "ai", defaults={"action": ""})
@app.route(HARBOR_API + "ai/<action>", methods=["GET", "POST", "DELETE"])
def harbor_api_ai(action):
    """Harbor AI asked by the site's Umbraco, for the Umbraco user who is a Harbor user there (umbraco_ai_user): whether it
    is theirs, the chat, the earlier chats, and the images and files a message points at, as Harbor's own window has them. It is the same chat, in the same sandbox"""
    from harbor.core.system import System
    from harbor.umbraco import ai
    site, env = g.harbor_site
    if action not in HARBOR_AI:
        return error("Unknown call", 404)
    if request.method not in HARBOR_AI[action]:
        return error("Not allowed", 405)
    sent = request.args if request.method == "GET" else request.get_json(silent=True)
    sent = sent if hasattr(sent, "get") else {}
    if action == "open":
        # A login from Harbor: its ticket for a session, for the Umbraco user it logged in
        opened = ai.open_session(System(), site, env, str(sent.get("ticket") or "")[:200], str(sent.get("key") or ""), str(sent.get("name") or "")) if umbraco_ai_folder(site, env) or umbraco_ai_there(site, env) else None
        if not opened:
            return error("Not a login Harbor made, or Harbor AI is off here.", 403)
        g.user = access.find(cfg, opened[1])
        audit(f"Opened Harbor AI in Umbraco on {site}" + (f" · {env}" if env != "main" else ""))
        return jsonify(session=opened[0])
    if action == "close":
        ai.close_session(System(), site, env, request.headers.get("X-Harbor-Umbraco-Session", "")[:200])
        return jsonify(ok=True)
    user, _how = umbraco_ai_user(site, env)
    if user is None:
        # No more than that: it is nothing to the site's other users why
        return jsonify(available=False) if not action else error("Harbor AI is not yours here.", 403)
    g.user = user
    if not action:
        # images, files: what can be added to a message (an older Harbor says neither)
        return jsonify(available=True, environment=environment_name(site, env), images=True, files=access.can(user, site, env, "files"))
    there = umbraco_ai_there(site, env)
    if there:
        return umbraco_ai_remote(site, env, there, action, sent)
    folder = umbraco_ai_folder(site, env)
    if action in ("files", "file"):
        if not access.can(user, site, env, "files"):
            return error("You do not have access to the site's files.", 403)
        return umbraco_ai_files(site, folder, sent.get("path")) if action == "files" else umbraco_ai_file(site, folder, sent.get("path"))
    if action == "image" and request.method == "GET":
        path = ai_image_path(ai_uid(), sent.get("image"))
        if not path:
            return error("The image is gone.", 404)
        with open(path, "rb") as stream:
            return jsonify(type=AI_IMAGE_TYPES[path.rsplit(".", 1)[1]], data=base64.b64encode(stream.read()).decode())
    # Only what the chat is asked: the site and its folder are the token's own, never what was sent
    g.ai_given = {**{key: sent.get(key) for key in ("text", "after", "stop", "forget", "id", "data") if sent.get(key) is not None},
                  "site": site, **({"path": os.path.relpath(folder, WEB_ROOT)} if env != "main" else {})}
    g.ai_wait = HARBOR_AI_WAIT
    if action == "image":
        return api_ai_image()
    if action == "chat" and request.method == "POST":
        # A file by its path in the folder it works in, never another: as Files has it
        g.ai_given["refs"] = [{**ref, "path": rel(umbraco_ai_path(site, folder, ref.get("path")))} if not ref.get("image") else ref
                              for ref in (sent.get("refs") if isinstance(sent.get("refs"), list) else []) if isinstance(ref, dict)]
    return api_ai_chat() if action == "chat" else api_ai_chats()


@app.route(HARBOR_API + "task/<sid>")
def harbor_api_task(sid):
    """A sync the site started: its steps so far, and how it ended"""
    with SESSIONS_LOCK:
        task = SESSIONS.get(sid)
    if task is None or getattr(task, "harbor_site", None) != g.harbor_site:
        return error("Unknown task", 404)
    with task.lock:
        output = bytes(task.buffer)
    steps = []
    for match in HARBOR_EVENT.finditer(output):
        try:
            event = json.loads(match.group(1))
        except ValueError:
            continue
        # A step not taken (skip) is no step of the dashboard's list
        if isinstance(event, dict) and isinstance(event.get("text"), str) and event.get("type", "step") in ("step", "warning", "warn"):
            steps.append({"type": event.get("type", "step"), "text": event["text"]})
    return jsonify(running=task.running, exit=task.exit, steps=steps[-200:])


# A build sent to POST /api/publish/<site>, until harbor site receive-build has read it (root only)
PUBLISH_UPLOADS = "/var/lib/harbor/incoming"


@app.route("/api/publish-token", methods=["GET", "POST", "DELETE"])
def api_publish_token():
    """The logged-in user's publish token: whether they have one, a new one (shown this once), or none"""
    user = me()
    if request.method == "POST":
        return jsonify(token=_publish_tokens.make(user["id"]), **_publish_tokens.info(user["id"]))
    if request.method == "DELETE":
        _publish_tokens.remove(user["id"])
    return jsonify(**_publish_tokens.info(user["id"]))


def publish_target(name):
    """A site published from a machine that the token's user may publish: here, a build with no project, not an
    environment of a site elsewhere, not the admin. A new site is made in Harbor, not by a publish"""
    if not isinstance(name, str) or not NAME_RE.match(name) or not os.path.isdir(os.path.join(WEB_ROOT, name)):
        abort(404, f"No site {name} here. Make it in Harbor first (New site, Published from an external source).")
    site = site_arg({"site": name})
    if not access.can(g.user, site, "main", "publish"):
        abort(403, f"You may not publish {site}.")
    if glob.glob(os.path.join(WEB_ROOT, site, "*.csproj")) or managed_by(site) or site == ADMIN_SITE:
        abort(400, f"{site} is not published from a machine: it is built here, or managed from another server.")
    return site


@app.route("/api/publish/<name>/info")
def publish_api_info(name):
    """What the publish script asks before it builds: the server's architecture"""
    publish_target(name)
    return jsonify(architecture=os.uname().machine)


@app.route("/api/publish/<name>/architecture")
def publish_api_architecture(name):
    """The same as plain text, for a script that cannot read JSON (Windows' cmd)"""
    publish_target(name)
    return Response(os.uname().machine + "\n", mimetype="text/plain")


@app.route("/api/publish/<name>", methods=["POST"])
def publish_api(name):
    """A build from a machine, as a tar (build/ and scripts/): harbor site receive-build --stdin, its output streamed
    back as it comes, and a last line Harbor: OK, or Harbor: FAILED (exit n) that the script checks"""
    site = publish_target(name)
    commit = request.args.get("commit", "")
    dirty = request.args.get("dirty", "")
    appsettings = request.args.get("appsettings", "")
    keep = request.args.getlist("keep")
    if not re.fullmatch(r"[0-9a-f]{0,40}", commit) or dirty not in ("", "y", "n") or appsettings not in ("", "build", "server") or len(keep) > 20:
        abort(400, "Invalid publish options")
    if not request.content_length:
        abort(411, "Send the build with its length (curl -T).")
    os.makedirs(PUBLISH_UPLOADS, exist_ok=True)
    descriptor, upload = tempfile.mkstemp(dir=PUBLISH_UPLOADS, prefix=f".{site}-upload-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            while True:
                chunk = request.stream.read(1024 * 1024)
                if not chunk:
                    break
                stream.write(chunk)
    except Exception:
        os.unlink(upload)
        raise
    who = (g.user.get("name") or g.user.get("username") or g.user.get("id") or "") + " (publish token)"
    argv = ["/usr/bin/python3", HARBOR_COMMAND, "site", "receive-build", site, "--stdin", "--by", who[:120],
            *(["--commit", commit] if commit else []), *(["--dirty", dirty] if dirty else []),
            *(["--appsettings", appsettings] if appsettings else []), *(f"--keep={path}" for path in keep),
            # Its scripts run as root: made root's only when an administrator publishes
            *([] if access.is_admin(g.user) else ["--scripts-pending"])]
    app.logger.info("Publish of %s from a machine by %s", site, who)

    def output():
        try:
            with open(upload, "rb") as build:
                process = subprocess.Popen(argv, stdin=build, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                           errors="replace", bufsize=1, cwd="/",
                                           env={key: value for key, value in os.environ.items() if key != "HARBOR_PROGRESS"})
                for line in process.stdout:
                    yield line
                code = process.wait()
            yield "Harbor: OK\n" if code == 0 else f"Harbor: FAILED (exit {code})\n"
        finally:
            os.unlink(upload)
    # Line by line as it runs: nothing between it and the machine may hold the output back
    return Response(stream_with_context(output()), mimetype="text/plain",
                    headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


# A Python site's outdated packages, as pip last told them: {site: (when, [{name, version, latest}])}
PIP_OUTDATED = {}
PIP_OUTDATED_FOR = 3600


def requirement_names(path):
    """The packages a requirements.txt names, as pip compares them (lower case, - for _ and .)"""
    names = set()
    for line in read_text(path).splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
        if match:
            names.add(re.sub(r"[-_.]+", "-", match.group(0)).lower())
    return names


def python_outdated(site, refresh=False):
    """The packages in a Python site's requirements.txt that have newer versions (pip list --outdated in its venv),
    kept an hour: Update Python packages is shown only when there are some"""
    root = os.path.join(WEB_ROOT, site)
    pip = os.path.join(root, "venv/bin/pip")
    if not os.path.isfile(pip):
        return []
    known = PIP_OUTDATED.get(site)
    if known and not refresh and time.time() - known[0] < PIP_OUTDATED_FOR:
        return known[1]
    try:
        # As the site's user, never as root: the site (www-data) can change its venv, pip too
        result = subprocess.run(["sudo", "-u", "www-data", "-H", "--", pip, "list", "--outdated", "--format=json", "--disable-pip-version-check"],
                                capture_output=True, text=True, timeout=90, cwd=root, env=dict(os.environ, PIP_NO_INPUT="1"))
        listed = json.loads(result.stdout or "[]") if result.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        app.logger.warning("Could not list outdated packages of %s: %s", site, exc)
        return []
    # Its requirements.txt in app/, or in its folder when it was converted with its app there
    wanted = requirement_names(next((path for path in (os.path.join(root, "app/requirements.txt"), os.path.join(root, "requirements.txt"))
                                     if os.path.isfile(path)), ""))
    found = [{"name": item.get("name", ""), "version": item.get("version", ""), "latest": item.get("latest_version", "")}
             for item in listed if isinstance(item, dict)
             and (not wanted or re.sub(r"[-_.]+", "-", str(item.get("name", ""))).lower() in wanted)]
    PIP_OUTDATED[site] = (time.time(), found)
    return found


@app.route("/api/sites/<name>/python-outdated")
def api_python_outdated(name):
    site = site_arg({"site": name})
    # Only of a site the user has (its packages say what it runs, and a refresh runs pip)
    if access.site_access(me(), site) is None:
        abort(404, "Unknown site")
    return jsonify(outdated=python_outdated(site, request.args.get("refresh") == "1"))


@app.route("/api/sites/<name>/permissions")
def api_site_permissions(name):
    """Whether Fix permissions has anything to fix on the main site (scope test) or an environment (scope prod), so its
    button is shown only then: a file not owned by www-data, or one it cannot read. Nothing is changed."""
    site = site_arg({"site": name})
    scope = request.args.get("scope", "test")
    if scope not in ("test", "prod") or site == ADMIN_SITE:
        abort(400, "Invalid permissions target")
    target = target_arg(site, {"target": request.args.get("target")}) if scope == "prod" else "prod"
    if not access.can(me(), site, target if scope == "prod" else "main", "files"):
        abort(403, "No access to its files")
    argv = with_target(["/usr/bin/python3", HARBOR_COMMAND, "site", "fix-permissions", site, scope, "--check"], target)
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=60, cwd=HARBOR_DIR)
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        app.logger.exception("permissions check")
        return jsonify(needed=None, error="The check could not be made")


@app.route("/api/sites/<name>/backoffice-login")
def api_backoffice_login(name):
    """A one-time link that logs in to the site's backoffice as its chosen Umbraco user (the VNS.Harbor package), or
    no link when the site has none chosen: the Backend button then opens the backoffice's own login"""
    require_admin()
    site = site_arg({"site": name})
    environment = backoffice_environment(site)
    System, _, _ = harbor_modules()
    from harbor.core.system import Stop
    from harbor.umbraco import backoffice
    system = System()
    # A site managed from another server is that Harbor's: a link from here connected it to this one (its token), and
    # its sync could no longer reach its own. The Backend button opens the backoffice's own login there
    if managed_by(site):
        return jsonify(url=None)
    if not backoffice.backoffice_user(system, site, environment) or not backoffice.uses_package(system, _harbor_site(site)):
        return jsonify(url=None)
    try:
        # Where Harbor AI is on in its Umbraco: the link says which Harbor user made it, for a session of their own there
        from harbor.umbraco import ai
        ticket = ai.ticket(system, site, environment, me()["id"], me().get("version", 1)) if (umbraco_ai_folder(site, environment) or umbraco_ai_there(site, environment)) and access.can(me(), site, environment, "ai") else ""
        return jsonify(url=backoffice.login_link(system, site, environment, who=me().get("name") or me().get("id") or "", ticket=ticket))
    except Stop as stop:
        return error(str(stop) or "No login link could be made", 400)


def _harbor_site(name):
    harbor_modules()
    from harbor.core.templates import Site
    return Site(name)


@app.route("/api/sites/<name>/backoffice-user", methods=["GET", "POST"])
def api_backoffice_user(name):
    """The Umbraco user the Backend button logs in as, and whether Harbor AI is in that Umbraco (ai: "", harbor or any).
    Saving it also connects the site to Harbor (vns-harbor.json)."""
    require_admin()
    site = site_arg({"site": name})
    environment = backoffice_environment(site)
    System, _, _ = harbor_modules()
    from harbor.core.system import Stop
    from harbor.umbraco import ai, backoffice
    system = System()
    if request.method == "GET":
        why = umbraco_ai_why(site, environment)
        return jsonify(user=backoffice.backoffice_user(system, site, environment), package=backoffice.uses_package(system, _harbor_site(site)),
                       ai={"offered": not why, "why": why, "mode": ai.mode(system, site, environment),
                           "links": [{**item, "user": access.label(cfg, item["user"]) or "a removed user"} for item in ai.links(system, site, environment)]})
    data = request.get_json(silent=True) or {}
    user = data.get("user", "")
    if not isinstance(user, str):
        abort(400, "Invalid user")
    wanted = data.get("ai")
    if wanted is not None and wanted not in ("", *ai.MODES):
        abort(400, "Invalid choice")
    if wanted and wanted != ai.mode(system, site, environment) and (why := umbraco_ai_why(site, environment)):
        return error(why, 400)
    if wanted and not user.strip():
        return error("Harbor AI in Umbraco needs the Umbraco user the Backend button logs in as.", 400)
    # Saving connects the site to this Harbor: never one managed from another server, which knows it and its token
    managing = managed_by(site)
    if managing:
        return error(f"{site} is managed from {managing.get('host') or 'another server'}: set its Backoffice login there.", 400)
    try:
        backoffice.set_backoffice_user(system, site, user.strip(), environment)
        if user.strip() and backoffice.uses_package(system, _harbor_site(site)):
            backoffice.connect(system, site, environment, request.host_url.rstrip("/"))
        # Without a user to log in as, nobody can come to it from Harbor: off
        wanted = wanted if user.strip() else ""
        if wanted is not None and wanted != ai.mode(system, site, environment):
            ai.set_mode(system, site, environment, wanted)
            audit({"": "Turned off Harbor AI in Umbraco", "harbor": "Harbor AI in Umbraco only through Harbor",
                   "any": "Harbor AI in Umbraco also with an ordinary login"}[wanted] + f" on {site}" + (f" · {environment}" if environment != "main" else ""))
    except Stop as stop:
        return error(str(stop) or "Could not save", 400)
    return jsonify(ok=True)


@app.route("/api/sites/<name>/umbraco-ai-link", methods=["DELETE"])
def api_umbraco_ai_link(name):
    """An Umbraco user no longer linked to a Harbor user (Harbor AI in Umbraco): closed to them at once"""
    require_admin()
    site = site_arg({"site": name})
    environment = backoffice_environment(site)
    from harbor.core.system import System
    from harbor.umbraco import ai
    if not ai.unlink(System(), site, environment, str((request.get_json(silent=True) or {}).get("key") or "")):
        return error("That user is not linked any longer.", 404)
    audit(f"Unlinked an Umbraco user from Harbor AI on {site}" + (f" · {environment}" if environment != "main" else ""))
    return jsonify(ok=True)


@app.route("/api/sites/<name>/service")
def api_service_status(name):
    """A service's state and latest log lines, for the status window (Check service). Here or where an environment runs."""
    require_admin()
    site = site_arg({"site": name})
    System, harbor_settings, harbor_service = harbor_modules()
    try:
        if request.args.get("target"):
            target = target_arg(site, {"target": request.args.get("target")})
            environment = harbor_settings.load(System(), os.path.join(WEB_ROOT, site), target)
            if environment.windows:
                abort(400, "A Windows environment's service is IIS: check it there")
            unit = service_name(environment.FOLDER)
            state = harbor_service.status(System(), unit, environment if not environment.local else None)
        else:
            unit = request.args.get("unit") or site
            if unit not in site_units(site):
                abort(400, "Unknown service")
            unit = service_name(unit)
            state = harbor_service.status(System(), unit)
    except harbor_settings.SettingsError as error:
        return error(str(error), 502)
    return jsonify(unit=unit, **state)


@app.route("/api/sites/<name>/logs")
def api_logs(name):
    require_site(name, (request.args.get("target") or "prod") if request.args.get("scope") == "prod" else unit_env(name, request.args.get("unit") or name), "logs")
    if request.args.get("scope") == "prod":
        target = request.args.get("target") or "prod"
        prod = remote_site(name, target)
        return jsonify(text=remote_command(name, "logs", target=target, text=True).stdout,
                       sources=[f"journalctl -u {service_name(prod.get('PROD_FOLDER') or name)}.service on {prod.get('PROD_IP') or target}"])
    unit = request.args.get("unit") or name
    if name not in site_dirs() or unit not in site_units(name):
        return error("Unknown site or service")
    result = subprocess.run(["journalctl", "-u", service_name(unit), "-n", "300", "--no-pager", "-o", "short-iso"], capture_output=True, text=True, timeout=20)
    # The service's log is in systemd's journal, not a file: the command that reads it is shown instead
    return jsonify(text=result.stdout or result.stderr, sources=[f"journalctl -u {service_name(unit)}.service"])


def remote_site(name, target="prod"):
    if name not in site_dirs():
        abort(400, "Unknown site")
    if not isinstance(target, str) or not TARGET_RE.match(target):
        abort(400, "Unknown environment")
    prod = parse_prod(os.path.join(WEB_ROOT, name), target)
    if not prod or prod["PROD_LOCAL_PATH"] or prod.get("PROD_TARGET") == "windows":
        abort(400, "This site has no remote production target")
    return prod


# ------------------------------------------------------------------- profile

CONFIG_LOCK = threading.Lock()


def save_config():
    fd = os.open(CONFIG_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chmod(CONFIG_PATH, 0o600)


# Bindings and certificates became three actions, and NuGet packages two (1.0.82): those who had them keep what they gave
if any([access.split_bindings(cfg), access.split_packages(cfg)]):
    save_config()


@app.route("/api/profile", methods=["GET", "POST"])
def api_profile():
    user = me()
    root = user.get("id") == access.ROOT
    if request.method == "GET":
        return jsonify(user=user["username"], name=user.get("name", ""))
    data = request.get_json(silent=True) or {}
    try:
        display_name = access.clean_name(data.get("name", user.get("name", "")))
    except ValueError as exc:
        return error(str(exc))
    ip = client_ip()
    if login_locked(ip):
        return error("Too many failed attempts. Try again later.", 429)
    if not check_password_hash(cfg["password_hash"] if root else user.get("password_hash", ""), data.get("current_password", "")):
        record_failure(ip, user["username"])
        time.sleep(1)
        return error("The current password is wrong.", 403)
    name = (data.get("username") or "").strip() or user["username"]
    new_password = data.get("new_password") or ""
    if not access.USERNAME_RE.match(name):
        return error("Invalid username. Use letters, numbers and . _ @ - (max 64).")
    if new_password and len(new_password) < 12:
        return error("The new password must be at least 12 characters.")
    if name == user["username"] and not new_password and display_name == user.get("name", ""):
        return error("Nothing to change.")
    with CONFIG_LOCK:
        if name != user["username"] and access.taken(cfg, name, None if root else user["id"]):
            return error("That username is taken.")
        if root:
            cfg["user"] = name
            cfg["name"] = display_name
            if new_password:
                cfg["password_hash"] = generate_password_hash(new_password)
                # A new secret key signs out every other session; this one is re-signed below
                cfg["secret_key"] = secrets.token_hex(32)
                app.secret_key = cfg["secret_key"]
        else:
            user["username"] = name
            user["name"] = display_name
            if new_password:
                user["password_hash"] = generate_password_hash(new_password)
                # The user's other sessions end; this one goes on with the new version
                user["version"] = user.get("version", 1) + 1
                session["version"] = user["version"]
        save_config()
    if not root:
        linux_users_changed()
    session["user"] = name
    return jsonify(ok=True, user=name, name=display_name)


# ---- the user's own two-step sign-in (Profile, Sign-in): each change asks for the current password first

PROFILE_MAILED = {}


def password_refused(user, data):
    """None when the current password given is the user's own; else the answer that says why not"""
    ip = client_ip()
    if login_locked(ip):
        return error("Too many failed attempts. Try again later.", 429)
    root = user.get("id") == access.ROOT
    if not check_password_hash(cfg["password_hash"] if root else user.get("password_hash", ""), str(data.get("current_password") or "")):
        record_failure(ip, user["username"])
        time.sleep(1)
        return error("The current password is wrong.", 403)
    return None


def two_factor_required(user):
    """Whether two-step sign-in is required of a user: always of an administrator, of a user as chosen on them
    (Settings, Users, Edit…). Root's is its own"""
    return bool(user) and user.get("id") != access.ROOT and (user.get("role") == "admin" or bool(user.get("require_two_factor")))


def two_factor_state(user, codes=None):
    """The user's methods as Profile shows them, and the recovery codes just made (shown once)"""
    rp_id = passkey_site()[0]
    to = access.mail_of(user)
    factors = factors_of(user["id"])
    found = _two_factor.summary(factors)
    for item, kept in zip(found["passkeys"], factors.get("passkeys") or []):
        item["address"] = kept.get("rp_id", "")
        item["here"] = kept.get("rp_id") == rp_id
    return {**found, "passkeys_ready": passkeys_ready(), "can_email": bool(to) and can_mail(), "email_address": to,
            "required": two_factor_required(user), "address": rp_id, **({"codes": codes} if codes else {})}


def remove_method(user, kind, passkey_id=None):
    """A method taken away; the last one only when two-step sign-in is not required. With none left the recovery
    codes go too: two-step sign-in is off"""
    with CONFIG_LOCK:
        factors = factors_of(user["id"])
        before = {key: value for key, value in factors.items()}
        if kind == "passkey":
            factors["passkeys"] = [item for item in factors.get("passkeys") or [] if item.get("id") != passkey_id]
        else:
            factors.pop(kind, None)
        if not _two_factor.methods(factors):
            if two_factor_required(user):
                factors.clear()
                factors.update(before)
                raise ValueError("Two-step sign-in is required for you: keep at least one way.")
            factors.pop("recovery", None)
            factors.pop("passkeys", None)
        factors_changed(user["id"])


@app.route("/api/profile/two-factor")
def api_two_factor():
    return jsonify(two_factor_state(me()))


@app.route("/api/profile/two-factor/totp/start", methods=["POST"])
def api_two_factor_totp_start():
    """A new secret for an authenticator app, as a QR code: kept here until the app's first code is typed"""
    user = me()
    refused = password_refused(user, request.get_json(silent=True) or {})
    if refused:
        return refused
    secret = _two_factor.new_secret()
    TWO_FACTOR_PENDING.new_challenge("profile-totp:" + user["id"], secret)
    uri = _two_factor.otpauth_uri(secret, user["username"], f"Harbor {ADMIN_SITE or request.host}")
    try:
        qr = _two_factor.qr_svg(uri)
    except ImportError:
        qr = ""
    return jsonify(secret=secret, uri=uri, qr=qr)


@app.route("/api/profile/two-factor/totp", methods=["POST", "DELETE"])
def api_two_factor_totp():
    """The app turned on with its first code, or off with the password"""
    user = me()
    data = request.get_json(silent=True) or {}
    if request.method == "DELETE":
        refused = password_refused(user, data)
        if refused:
            return refused
        try:
            remove_method(user, "totp")
        except ValueError as exc:
            return error(str(exc))
        audit(f"{user['username']} turned off their authenticator app")
        return jsonify(two_factor_state(user))
    _, secret = TWO_FACTOR_PENDING.take_challenge("profile-totp:" + user["id"])
    if not secret:
        return error("Setting up the app ran out. Start again.")
    step = _two_factor.check_totp({"secret": secret}, data.get("code"))
    if not step:
        TWO_FACTOR_PENDING.new_challenge("profile-totp:" + user["id"], secret)
        record_failure(client_ip(), user["username"])
        return error("That code is not right. Type the one the app shows now.")
    # Its step not kept as used: signed out and in within the same 30 seconds, the app shows that code still
    codes = add_method(user["id"], "totp", {"secret": secret, "added": int(time.time())})
    audit(f"{user['username']} set up an authenticator app")
    return jsonify(two_factor_state(user, codes))


@app.route("/api/profile/two-factor/email/start", methods=["POST"])
def api_two_factor_email_start():
    """A code mailed to the user's email, to show that it reaches them before email codes are turned on"""
    user = me()
    refused = password_refused(user, request.get_json(silent=True) or {})
    if refused:
        return refused
    if time.time() - PROFILE_MAILED.get(user["id"], 0) < MAIL_EVERY:
        return error(f"A code was mailed a moment ago. Wait {MAIL_EVERY} seconds before asking for another.")
    try:
        mail_code(user, TWO_FACTOR_PENDING.new_code("profile-email:" + user["id"]), "to turn on email codes")
    except Exception as exc:  # noqa: BLE001  (smtplib, ssl and socket each have their own)
        return error(f"The code could not be mailed: {exc}", 502)
    PROFILE_MAILED[user["id"]] = time.time()
    return jsonify(ok=True, email=access.mail_of(user))


@app.route("/api/profile/two-factor/email", methods=["POST", "DELETE"])
def api_two_factor_email():
    """Email codes turned on with the code mailed, or off with the password"""
    user = me()
    data = request.get_json(silent=True) or {}
    if request.method == "DELETE":
        refused = password_refused(user, data)
        if refused:
            return refused
        try:
            remove_method(user, "email")
        except ValueError as exc:
            return error(str(exc))
        audit(f"{user['username']} turned off email codes")
        return jsonify(two_factor_state(user))
    if not TWO_FACTOR_PENDING.check_code("profile-email:" + user["id"], data.get("code")):
        record_failure(client_ip(), user["username"])
        return error("That code is not right, or it ran out. Ask for a new one.")
    codes = add_method(user["id"], "email", {"on": True, "added": int(time.time())})
    audit(f"{user['username']} turned on email codes")
    return jsonify(two_factor_state(user, codes))


@app.route("/api/profile/two-factor/passkey/options", methods=["POST"])
def api_two_factor_passkey_options():
    """What the browser needs to make a new passkey, after the password"""
    user = me()
    refused = password_refused(user, request.get_json(silent=True) or {})
    if refused:
        return refused
    return passkey_registration_options(user)


@app.route("/api/profile/two-factor/passkey", methods=["POST"])
def api_two_factor_passkey():
    user = me()
    try:
        codes = save_new_passkey(user)
    except ValueError as exc:
        return error(str(exc))
    audit(f"{user['username']} added a passkey")
    return jsonify(two_factor_state(user, codes))


@app.route("/api/profile/two-factor/passkey/<passkey_id>", methods=["DELETE"])
def api_two_factor_passkey_remove(passkey_id):
    user = me()
    refused = password_refused(user, request.get_json(silent=True) or {})
    if refused:
        return refused
    if not any(item.get("id") == passkey_id for item in factors_of(user["id"]).get("passkeys") or []):
        return error("There is no such passkey.", 404)
    try:
        remove_method(user, "passkey", passkey_id)
    except ValueError as exc:
        return error(str(exc))
    audit(f"{user['username']} removed a passkey")
    return jsonify(two_factor_state(user))


@app.route("/api/profile/two-factor/recovery", methods=["POST"])
def api_two_factor_recovery():
    """New recovery codes, shown once: the old ones stop working"""
    user = me()
    refused = password_refused(user, request.get_json(silent=True) or {})
    if refused:
        return refused
    codes, hashes = _two_factor.new_recovery_codes()
    with CONFIG_LOCK:
        factors = factors_of(user["id"])
        if not _two_factor.methods(factors):
            return error("Turn on a way of two-step sign-in first.")
        factors["recovery"] = {"hashes": hashes, "added": int(time.time())}
        factors_changed(user["id"])
    audit(f"{user['username']} made new recovery codes")
    return jsonify(two_factor_state(user, codes))


@app.route("/api/users/<user_id>/two-factor", methods=["DELETE"])
def api_user_two_factor_reset(user_id):
    """(An administrator) a user's two-step sign-in taken away, for one who lost their phone and codes: they sign in
    with their password, and set it up again (at once, when it is required). Not one's own: that is changed under
    Profile, with the password"""
    require_admin()
    users_from_master()
    if user_id == me()["id"]:
        return error("Change your own two-step sign-in under Profile.")
    with CONFIG_LOCK:
        user = next((item for item in cfg.get("users", []) if item.get("id") == user_id), None)
        if user is None:
            return error("There is no such user.", 404)
        user["two_factor"] = {}
        factors_changed(user_id)
    audit(f"Took away the two-step sign-in of {user['username']}")
    return jsonify(ok=True)


# ------------------------------------------------------------------- users

def site_environments():
    """Every site and its environment keys ("main" and the environments' ids), for the users window"""
    found = {}
    for name in site_dirs():
        # The admin site runs as root and manages everything: it is never given to a user
        if name == ADMIN_SITE:
            continue
        root = os.path.join(WEB_ROOT, name)
        found[name] = ["main", *target_ids(root)]
    return found


def sql_connections_public():
    try:
        with SQL_LOCK:
            return _sql_module.public_connections(SQL_CONNECTIONS)
    except (OSError, ValueError):
        return []


def sql_connection_ids():
    return [item["id"] for item in sql_connections_public()]


def owns_connection(identifier):
    """Admins, and a user who made the connection, may change or remove it; for others it is locked"""
    user = me()
    return access.is_admin(user) or bool(((user.get("connections") or {}).get(identifier) or {}).get("owned"))


def scoped_logins(user, connection_id, found):
    """The logins as a user who is not an administrator sees them: only the databases they may view, and a login that
    reaches any other, or is a sysadmin, kept from them"""
    if access.is_admin(user):
        return found
    mine = [database for database in found["databases"] if access.can_sql(user, connection_id, database, "view")]
    made = set(((user.get("made") or {}).get("logins") or {}).get(connection_id, []))
    logins = []
    for login in found["logins"]:
        reached = [item["database"] for item in login["databases"] + login.get("unlinked", [])]
        # Theirs: it reaches only their databases, and one at least, or they made it. Others' are not shown at all:
        # sa, a sysadmin, a login of another database, or one of no database someone else made
        if login.get("sysadmin") or login["protected"] or not all(database in mine for database in reached):
            continue
        if not reached and login["name"] not in made:
            continue
        logins.append(dict(login, protected=False))
    return dict(found, logins=logins, databases=mine)


def require_sql(identifier, database, action):
    if not access.can_sql(me(), identifier, database, action):
        abort(403, "You do not have access to this database." if database else "You do not have access to this connection.")


# ------------------------------------------------------------------- audit log

AUDIT_LOG = os.path.join(DATA, "audit.log")
AUDIT_LOCK = threading.Lock()


def audit(message):
    """Who did what, and from where: a line per change, for administrators to read"""
    user = me() or {}
    entry = {"time": int(time.time()), "user": user.get("username", "?"), "ip": client_ip() if has_request_context() else "", "message": message}
    try:
        with AUDIT_LOCK:
            fd = os.open(AUDIT_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a") as stream:
                stream.write(json.dumps(entry) + "\n")
    except OSError as exc:
        app.logger.warning("Could not write the audit log: %s", exc)


@app.route("/api/audit", methods=["GET", "DELETE"])
def api_audit():
    require_admin()
    if request.method == "DELETE":
        # Root alone: an administrator cannot remove the lines about what they did
        if me()["id"] != access.ROOT:
            abort(403, "Only the server's own administrator can clear the activity log.")
        with AUDIT_LOCK:
            fd = os.open(AUDIT_LOG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.close(fd)
        audit("Cleared the activity log")
    try:
        with open(AUDIT_LOG) as stream:
            lines = stream.readlines()[-1000:]
    except FileNotFoundError:
        lines = []
    entries = []
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        # Root's own lines are shown to root only: other administrators do not know it exists
        if me()["id"] != access.ROOT and entry.get("user") == cfg.get("user"):
            continue
        entries.append(entry)
    return jsonify(entries=entries)


def has_members():
    """Whether this Harbor is a master: a server in Servers has joined it as a member"""
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return False
    return isinstance(found, dict) and any(isinstance(entry, dict) and entry.get("member") for entry in found.values())


def member_names():
    """This master's members, by name"""
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return []
    names = sorted(name for name, entry in found.items() if isinstance(entry, dict) and entry.get("member")) if isinstance(found, dict) else []
    # In the order the administrator chose (Servers, Order), those not in it after them by name
    chosen = [name for name in cfg.get("server_order") or [] if name in names]
    return chosen + [name for name in names if name not in chosen]


def server_tone_names():
    """Every server's name the page may show, this one's first, then those in Servers by name: the order their colours
    are given in, the same on every page"""
    try:
        with open(HARBOR_SERVERS, encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        found = {}
    me = socket.gethostname().split(".")[0]
    return [me] + sorted(name for name, entry in (found.items() if isinstance(found, dict) else []) if isinstance(entry, dict) and name != me)


SERVER_TONE_COUNT = 8  # SERVER_TONES in app.js


def server_tones(names=None):
    """Each server's colour (its place in SERVER_TONES in app.js), kept once given: a server added or removed never
    changes another's colour, as the place in a list by name did. A new one gets the colour fewest of the servers there
    now have (the first of them); the first time, each keeps the colour its place by name gave it. A name once given keeps
    its colour, also while Servers cannot be read. On a member the master's, as it sends them with its users (the same
    colours on every server's page: test-01's own page gave it this server's, blue); a master sends them again when one
    is added"""
    every = server_tone_names()
    send = False
    with CONFIG_LOCK:
        sent = cfg.get("master_server_tones")
        master = isinstance(sent, dict) and bool(sent)
        kept = sent if master else cfg.get("server_tones")
        given = {name: slot for name, slot in kept.items() if isinstance(slot, int)} if isinstance(kept, dict) else \
            {name: index % SERVER_TONE_COUNT for index, name in enumerate(every)}
        for name in every:
            if name not in given:
                used = [sum(1 for other, slot in given.items() if slot == each and other in every) for each in range(SERVER_TONE_COUNT)]
                given[name] = used.index(min(used))
        if not master:
            if given != cfg.get("server_tones"):
                cfg["server_tones"] = given
                save_config()
            # Its members told of them whenever they change, the first time too
            if has_members() and cfg.get("server_tones_sent") != given:
                cfg["server_tones_sent"] = given
                save_config()
                send = True
    if send:
        threading.Thread(target=push_master_users, daemon=True).start()
    return {name: slot for name, slot in given.items() if names is None or name in names}


def in_server_order(items):
    """A list of the members' (each {server, …}) in the order of the members"""
    order = {name: index for index, name in enumerate(member_names())}
    return sorted(items, key=lambda item: order.get(item.get("server"), len(order))) if isinstance(items, list) else items


@app.route("/api/master/push-users", methods=["POST"])
def api_master_push_users():
    """(On a master) its users sent to its members again: after a member is updated, so it keeps them by its own new
    rules (one before 1.0.107 gave Delete with Files, and kept it)"""
    require_admin()
    said = pushed_said(push_master_users())
    return jsonify(ok=not said, said=said)


@app.route("/api/master/hosts")
def api_master_hosts():
    """The members' names as they are written in each member's /etc/hosts (harbor master hosts show), and whether that is on"""
    require_admin()
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "master", "hosts", "show"], capture_output=True, text=True, timeout=30)
        return jsonify(json.loads(result.stdout.strip().splitlines()[-1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return error("The members' names could not be read.", 502)


@app.route("/api/master/server-order", methods=["PUT"])
def api_master_server_order():
    """(On a master) the order its members are shown in everywhere: the server picker, Web Server, SQL Server, Health,
    Usage, Servers"""
    require_admin()
    order = (request.get_json(silent=True) or {}).get("order")
    members = member_names()
    if not isinstance(order, list) or any(name not in members for name in order):
        return error("Name the members in the order to show them.")
    with CONFIG_LOCK:
        cfg["server_order"] = list(dict.fromkeys(order))
        save_config()
    audit("Changed the order of the servers: " + ", ".join(cfg["server_order"]))
    return jsonify(members=member_names())


NO_WEB = "/var/lib/harbor/no-web"
# This server keeps the sites it has and takes no new one (harbor server web closed)
CLOSED = "/var/lib/harbor/no-new-sites"


def web_state():
    """Whether this server hosts sites: on, closed (keeps its sites, takes no new one) or off"""
    return "off" if os.path.exists(NO_WEB) else "closed" if os.path.exists(CLOSED) else "on"


def master_hosts_nothing():
    """A master with its Web Server off: its members host the sites, it installs and imports nothing itself. A master
    that hosts sites of its own is a server as any other here"""
    return has_members() and web_state() == "off"


def takes_no_sites(why):
    """Refused where a site, an environment, a copy or an import would land on this server and it takes none"""
    state = web_state()
    if state == "off":
        abort(400, f"This server hosts no sites: {why} on another (Settings, Servers on the master).")
    if state == "closed":
        abort(400, f"This server keeps its sites and takes no new one: {why} on another (Settings, Servers on the master).")


def members_marked(flag):
    """This master's members whose entry in Servers has the flag: no_web (they host no sites), closed (they keep theirs)"""
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return []
    return [name for name in member_names() if isinstance(found.get(name), dict) and found[name].get(flag)]


def members_no_web():
    """This master's members that host no sites"""
    return members_marked("no_web")


_SERVER_NAMES = {"at": 0.0, "names": {}}


def server_names():
    """The servers in Servers by the addresses a connection string can name them by (their address, and the address their
    name resolves to here): {address: name}, so a database on 172.23.3.22,1433 is said to be on sql-02. Kept a minute"""
    if time.time() - _SERVER_NAMES["at"] < 60:
        return _SERVER_NAMES["names"]
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        found = {}
    names = {}
    for name, entry in (found.items() if isinstance(found, dict) else []):
        host = str(entry.get("host") or "").strip().lower() if isinstance(entry, dict) and (entry.get("kind") or "linux") == "linux" else ""
        if not host:
            continue
        names[host] = name
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
            try:
                names.setdefault(socket.gethostbyname(host), name)
            except OSError:
                pass
    _SERVER_NAMES.update(at=time.time(), names=names)
    return names


def member_hosts():
    """Each member's own admin host (admin.<its name>, as Servers learnt it), for the page working on it"""
    try:
        with open("/var/lib/harbor/servers.json", encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return {}
    hosts = {}
    for name, entry in (found.items() if isinstance(found, dict) else []):
        if isinstance(entry, dict) and entry.get("member"):
            names = entry.get("names") or []
            own = names[0] if names else entry.get("fqdn") or ""
            if own:
                hosts[name] = f"admin.{own}"
    return hosts


@app.route("/api/me")
def api_me():
    """Who is logged in and what they may do: the page shows only what can be used"""
    user = me()
    admin = access.is_admin(user)
    return jsonify(id=user["id"], username=user["username"], name=user.get("name", ""), admin=admin, root=user["id"] == access.ROOT,
                   # Two-step sign-in: whether they have it, and whether it is required of them (Users)
                   two_factor=bool(_two_factor.methods(user.get("two_factor") if user["id"] != access.ROOT else cfg.get("two_factor"))),
                   two_factor_required=two_factor_required(user),
                   # Each server's colour (the same everywhere, kept once given): an administrator all of them, a user this
                   # server and the members they have
                   server_tones=server_tones() if admin else server_tones([socket.gethostname().split(".")[0]] + [name for name in member_names() if (user.get("servers") or {}).get(name)]),
                   server_me=socket.gethostname().split(".")[0],
                   # A master (phase 13): its members' sites on Web Server, for an administrator
                   master=admin and has_members(),
                   # The servers the page can work on: an administrator every member, a user those they were given
                   members=member_names() if admin else [name for name in member_names() if (user.get("servers") or {}).get(name)],
                   # Where each member's own admin is (admin.<its name>): the page names things on it by it, not the master's
                   member_hosts=member_hosts(),
                   # The servers by their addresses: a database on one is said to be on it by its name
                   server_names=server_names() if admin else {},
                   # The members that host no sites (a SQL Server's): no New site there, no Web Server there for a user
                   members_no_web=members_no_web(),
                   # The members that keep their sites and take no new one: no New site or environment there
                   members_closed=members_marked("closed"),
                   # This server itself: whether it hosts sites (harbor server web), and takes new ones
                   hosts_sites=web_state() != "off", takes_sites=web_state() == "on",
                   # And whether it hosts databases (harbor server sql): off, a master shows no SQL Server under Software
                   hosts_sql=not os.path.exists(NO_SQL),
                   # A master's user on a member: whether their environments may be made here, and on which others
                   create_envs=bool(user.get("create_envs")), envs_on=user.get("envs_on") or [],
                   # A member: its users are made on its master
                   member_of=member_of() if admin else None,
                   # On with nothing in it (no site, no connection, nothing they may make) is no access: not shown
                   web=access.has_web(user), sql=access.has_sql(user),
                   # Made as many as they may: the buttons that make one more are not shown (the server refuses it too)
                   # None on a server that takes no new site; on a master, none when neither it nor any member takes one
                   create_sites=(admin or access.creates_sites(user) and not access.may_make(user, "sites", lambda made: os.path.isdir(os.path.join(WEB_ROOT, made))))
                   and (web_state() == "on" or (bool(set(member_names()) - set(members_no_web()) - set(members_marked("closed"))) if admin and has_members() else False)),
                   manage_connections=admin or bool(user.get("manage_connections")),
                   # AI (phase 18): an administrator's always; a user's on the sites given AI; Solution AI an administrator's it is given to
                   ai_site=admin or any("ai" in (access.site_access(user, name) or {}).get("actions", []) for name in (user.get("sites") or {})),
                   ai_solution=access.ai_solution(user),
                   # Their AI on Harbor's Claude: no login of their own to sign in or out of, no terminal for it
                   ai_harbor=access.ai_harbor(user),
                   connection_engines=access.connection_engines(user),
                   # Where a new site can have a temporary address, for those who may create sites
                   temp_domains=temp_domains_shown() if access.creates_sites(user) else [],
                   usage=_usage.shows_usage(user), usage_over=usage_over(user),
                   # A user's header: the site search, never the server's addresses, files or terminal
                   header=header_shown(user) if admin else {part: part == "search" for part in HEADER_PARTS},
                   sites={} if admin else {site: {"envs": grant.get("envs", []), "new_envs": grant.get("new_envs", False),
                                                  "known": grant.get("known", []), "actions": access.site_actions(grant.get("actions", [])),
                                                  # Made by them: Convert to Python, C# or HTML is theirs too
                                                  "made": access.made_site(user, site)}
                                           for site, grant in (user.get("sites") or {}).items()},
                   # A connection where they have made as many databases as they may: full, so Create and Copy are not shown
                   connections={} if admin else {connection: dict(grant, full=bool(access.may_make(user, "databases", connection=connection)))
                                                  for connection, grant in (user.get("connections") or {}).items()},
                   menu=menu_shown() if admin else {"web": access.has_web(user), "sql": access.has_sql(user)},
                   menu_setting={"web": cfg.get("web_menu", "auto"), "sql": cfg.get("sql_menu", "auto"), "dns": cfg.get("dns_menu", "auto"), "mail": cfg.get("mail_menu", "auto")},
                   # DNS and Mail in the menu, as the page has them from the start (top_menu)
                   dns=top_menu(user)["dns"], mail=top_menu(user)["mail"], mail_server=admin and bool(_mailcow.load()),
                   # Harbor's own mail server (Settings, Notifications): a mailbox's setup can be mailed with it
                   can_mail=can_mail(),
                   dns_account=admin and bool(_cloudflare.load()),
                   # Simply.com (Settings, DNS): a pending domain whose DNS is there is moved by Harbor
                   simply=bool(_simply.load()) and access.has_dns(user),
                   # Cloudflare set up (DNS may be Simply.com's alone): its domains read, and moves to it offered
                   cloudflare=bool(_cloudflare.load()) and access.has_dns(user),
                   simply_parts=list(access.SIMPLY_PARTS) if admin else user.get("simply_parts", ["records"]),
                   dns_domains=[] if admin else user.get("dns_domains", []),
                   cloudflare_parts=list(_cloudflare.PARTS) if admin else user.get("cloudflare_parts", ["dns"]))


LINUX_USERS_LOCK = threading.Lock()
LINUX_USERS = "/var/lib/harbor/users.json"


def sync_linux_users():
    """A Linux user for each user of the admin, as it is now (harbor users sync, phase 8a). Only the admin itself, which
    runs as root: never a test run as a user. One at a time, the last change wins."""
    if not os.path.isfile(HARBOR_COMMAND) or os.geteuid() != 0:
        return
    with LINUX_USERS_LOCK:
        try:
            result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "users", "sync", "--config", CONFIG_PATH],
                                    capture_output=True, text=True, timeout=120)
            if result.returncode:
                app.logger.warning("harbor users sync: %s", (result.stdout + result.stderr).strip() or result.returncode)
        except (OSError, subprocess.SubprocessError) as exc:
            app.logger.warning("harbor users sync could not run: %s", exc)


def linux_users_changed():
    threading.Thread(target=sync_linux_users, daemon=True).start()


# What a user's shell sees of /etc: only what a shell, editors, git and dotnet need. Never Apache, SSH, systemd,
# certificates' keys, Harbor or anything else of the server's.
SHELL_ETC = ("passwd", "group", "nsswitch.conf", "profile", "profile.d", "bash.bashrc", "bash_completion", "bash_completion.d",
             "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "localtime", "timezone", "hosts", "host.conf", "resolv.conf", "inputrc",
             "terminfo", "environment", "ssl/certs", "ca-certificates", "alternatives", "vim", "nanorc", "mime.types", "magic",
             "locale.alias", "default/locale", "lsb-release", "os-release", "debian_version", "gitconfig")
# /run/lock and /run/screen are the server's own and open to all (1777): a user could make Harbor's lock file there
# first (harbor-apache.lock) and hold it, and Harbor would wait for it
SHELL_HIDDEN = ("/srv", "/opt", "/vns", "/root", "/mnt", "/media", "/boot", "/snap", "/run/lock", "/run/screen")


def local_environment_folders(root):
    """{environment: its folder} of a site's environments on this server, in /var/www"""
    found = {}
    for target in target_ids(root):
        values = parse_prod(root, target) or {}
        folder = (values.get("PROD_LOCAL_PATH") or "").rstrip("/")
        if folder and values.get("PROD_TARGET") != "windows":
            folder = os.path.realpath(folder)
            if folder.startswith(WEB_ROOT + os.sep) and folder != os.path.realpath(root) and os.path.isdir(folder):
                found[target] = folder
    return found


def shell_folders(user, action="terminal", only=""):
    """The folders a user's shell holds, and those it hides: the main site's folder of each site they have Terminal on
    there, and each environment's folder here they have it on. In a main site's folder an environment they do not have
    is hidden, so they see neither its files nor (with only an environment) the main site's: the folders above an
    environment's are empty in the shell, but for the way to it. Their AI's by its own action (ai), of one site (only)
    or all of theirs"""
    folders, hidden = [], []
    for site in sorted(user.get("sites") or {}):
        if only and site != only:
            continue
        root = os.path.realpath(os.path.join(WEB_ROOT, site))
        if not os.path.isdir(root) or os.path.dirname(root) != os.path.realpath(WEB_ROOT):
            continue
        environments = local_environment_folders(root)
        main = access.can(user, site, "main", action)
        if main:
            folders.append(root)
        for target, folder in environments.items():
            if access.can(user, site, target, action):
                if not (main and folder.startswith(root + os.sep)):
                    folders.append(folder)
            elif main and folder.startswith(root + os.sep):
                hidden.append(folder)
    return folders, hidden


# What a user's shell says to a command that is not theirs (No access), in /etc/profile.d, which their shell reads: it
# does anything only where HARBOR_SHELL is set, so root's and every other shell on the server are left alone
SHELL_PROFILE = os.path.join(os.path.dirname(BASE), "templates/shell/harbor-shell.sh")
SHELL_PROFILE_AT = "/etc/profile.d/harbor-shell.sh"


def shell_profile():
    """The release's harbor-shell.sh in /etc/profile.d, where it is not as the release has it"""
    try:
        with open(SHELL_PROFILE, encoding="utf-8") as stream:
            wanted = stream.read()
        try:
            with open(SHELL_PROFILE_AT, encoding="utf-8") as stream:
                if stream.read() == wanted:
                    return
        except OSError:
            pass
        temporary = SHELL_PROFILE_AT + ".new"
        with open(temporary, "w", encoding="utf-8") as stream:
            stream.write(wanted)
        os.chmod(temporary, 0o644)
        os.replace(temporary, SHELL_PROFILE_AT)
    except OSError:
        app.logger.exception("The users' shell profile was not put in /etc/profile.d")


def user_shell(site, cwd):
    """A shell as the user's own Linux user, locked to their sites (phase 8c): a systemd sandbox where /var/www holds
    only the sites they have Terminal on, /home only their own, /etc only what a shell needs, the rest of the system
    read-only, other processes invisible, and no way to become anyone else."""
    root = os.path.join(WEB_ROOT, site)
    inside = os.path.relpath(cwd, root)
    # Never the folders with Harbor's passwords; an environment may be in a folder of its own outside the site's
    if not inside.startswith("..") and inside.split(os.sep)[0] in ("scripts", ".vns-publish"):
        abort(403, "You do not have access to this folder.")
    user = me()
    name = linux_names().get(user["id"], "")
    if not name:
        # Made by the sync that runs after every change to the users; it may still be running
        linux_users_changed()
        abort(409, "Your Linux user is being made. Try again in a moment.")
    folders, hidden = shell_folders(user)
    # The folder it starts in is one they have Terminal on: the main site's (not an environment's in it), or an
    # environment's
    real = os.path.realpath(cwd)
    reaches = [folder for folder in folders if real == folder or real.startswith(folder + os.sep)]
    if not reaches or any(real == folder or real.startswith(folder + os.sep) for folder in hidden):
        abort(403, "You do not have access to do this.")
    properties = ["NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=tmpfs", "PrivateTmp=yes", "PrivateDevices=yes",
                  "ProtectProc=invisible", "ProtectKernelTunables=yes", "ProtectKernelLogs=yes", "ProtectKernelModules=yes",
                  "ProtectControlGroups=yes", "ProtectHostname=yes", "RestrictSUIDSGID=yes", "LockPersonality=yes",
                  "TemporaryFileSystem=/etc:ro", "TemporaryFileSystem=/var:ro",
                  *("BindReadOnlyPaths=-/etc/" + item for item in SHELL_ETC),
                  "BindPaths=/home/" + name, *("BindPaths=" + folder for folder in folders),
                  *("InaccessiblePaths=-" + item for item in (*SHELL_HIDDEN, *hidden)), "WorkingDirectory=" + cwd]
    shell_profile()
    argv = ["/usr/bin/systemd-run", "--quiet", "--pty", "--wait", "--collect", "--uid=" + name, "--gid=" + name]
    for item in properties:
        argv += ["-p", item]
    # HARBOR_SHELL: harbor-shell.sh says No access to what is not theirs
    for item in ("HARBOR_SHELL=1", "HOME=/home/" + name, "USER=" + name, "LOGNAME=" + name, "SHELL=/bin/bash", "TERM=xterm-256color", "LANG=C.UTF-8",
                 "PATH=/usr/local/bin:/usr/bin:/bin", "DOTNET_ROOT=/usr/lib/dotnet", "DOTNET_CLI_TELEMETRY_OPTOUT=1"):
        argv += ["-E", item]
    return argv + ["/bin/bash", "-l"]


@app.route("/api/users/<user_id>/sftp", methods=["GET", "POST"])
def api_user_sftp(user_id):
    """A user's SFTP address and public keys, and their password and keys set (harbor users sftp-password/-keys)"""
    require_admin()
    user = next((item for item in cfg.get("users", []) if item.get("id") == user_id), None)
    if user is None:
        return error("Unknown user.", 404)
    if request.method == "GET":
        name = linux_names().get(user_id, "")
        keys = ""
        if name:
            try:
                with open(f"/home/{name}/.ssh/authorized_keys") as handle:
                    keys = handle.read()
            except OSError:
                pass
        return jsonify(linux=name, keys=keys, host=request.host.split(":")[0], port=22)
    data = request.get_json(silent=True) or {}
    if not user.get("sftp"):
        return error("Turn on SFTP for the user first.")
    # Their Linux user and its SFTP rights first, as the sync after the save may still be running
    sync_linux_users()
    harbor = ["/usr/bin/python3", HARBOR_COMMAND, "users"]
    steps = []
    if isinstance(data.get("password"), str) and data["password"]:
        steps.append((harbor + ["sftp-password", user_id], None, {"HARBOR_SFTP_PASSWORD": data["password"]}))
    if isinstance(data.get("keys"), str):
        steps.append((harbor + ["sftp-keys", user_id], data["keys"], {}))
    for argv, given, env in steps:
        try:
            result = subprocess.run(argv, input=given or "", capture_output=True, text=True, timeout=60, env=os.environ | env)
        except (OSError, subprocess.SubprocessError) as exc:
            return error(f"SFTP could not be set: {exc}", 502)
        if result.returncode:
            return error((result.stderr or result.stdout).strip().splitlines()[-1] if (result.stderr or result.stdout).strip() else "SFTP could not be set.")
    audit("Changed SFTP of " + user["username"])
    return jsonify(ok=True)


def linux_names():
    """{admin user id: Linux user}"""
    try:
        with open(LINUX_USERS) as handle:
            found = json.load(handle)
        return {key: value.get("linux", "") for key, value in found.items() if isinstance(value, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


@app.route("/api/user-templates", methods=["POST"])
def api_user_templates():
    """A template saved: a new one, or the one its id names. Rules to start new users from: what they may do on each
    site and SQL connection they are given, never which."""
    require_admin()
    users_from_master()
    with CONFIG_LOCK:
        templates = access.templates(cfg)
        data = request.get_json(silent=True) or {}
        name = " ".join(str(data.get("name", "")).split())
        same = next((item for item in templates if item["id"] == data.get("id")), None) if data.get("id") else None
        if data.get("id") and same is None:
            return error("The template is gone. Close the window and open it again.", 404)
        if any(item["name"].casefold() == name.casefold() and item is not same for item in templates):
            return error("There is a template of that name already.", field="template_name")
        try:
            template = access.clean_template(data, existing=same)
        except ValueError as exc:
            return error(str(exc), field=getattr(exc, "field", None))
        cfg["user_templates"] = [template if item is same else item for item in templates] if same else templates + [template]
        save_config()
    audit("Saved the user template " + template["name"])
    return jsonify(template=template, templates=cfg["user_templates"])


@app.route("/api/user-templates/<template_id>", methods=["DELETE"])
def api_user_template(template_id):
    require_admin()
    users_from_master()
    with CONFIG_LOCK:
        templates = access.templates(cfg)
        gone = next((item for item in templates if item["id"] == template_id), None)
        if gone is None:
            abort(404, "No such template")
        cfg["user_templates"] = [item for item in templates if item is not gone]
        save_config()
    audit("Deleted the user template " + gone["name"])
    return jsonify(templates=cfg["user_templates"])


def push_master_users():
    """On a master: its users sent to its members, each with what it may there. {member: what it said}; nothing when
    this server has no members"""
    if not has_members():
        return {}
    from harbor.core.system import System
    from harbor.server import master
    try:
        # With each server's colour, so a member's own page shows them as the master's does
        return master.push_users(System(), cfg.get("users", []), tones=server_tones())
    except Exception as exc:  # noqa: BLE001  (a member that fails is said; the user is saved here)
        app.logger.exception("Could not send the users to the members")
        return {"members": {"error": str(exc)}}


def pushed_said(result):
    """What went wrong sending the users to the members, in a line: "" when nothing did"""
    # The error names its member already where it says why (linux-02 runs a Harbor without …)
    problems = [item["error"] if item["error"].startswith(name) else f"{name}: {item['error']}" for name, item in result.items() if item.get("error")]
    problems += [f"{name} kept out {', '.join(item['skipped'])}" for name, item in result.items() if item.get("skipped")]
    return "; ".join(problems)


def hosts_nothing(user):
    """On a master: what it does not host itself is not given here (their sites and SQL there are on the members, under
    servers). A master may host sites and SQL of its own: Web Server goes when it hosts no sites (none kept either),
    new sites when it takes none, SQL Server when it has no connection"""
    if has_members():
        state = web_state()
        if state == "off" and not site_environments():
            user.update(web=False, create_sites=False, sftp=False, sites={})
        elif state != "on":
            user.update(create_sites=False)
        if not sql_connection_ids():
            user.update(sql=False, manage_connections=False, connections={})
    return user


def mail_login(user, password, asked):
    """A user's login mailed to them, when it was asked for as they were made or changed: {mailed: to} or {mail_error:
    why}, nothing when it was not asked. The user is saved either way. With no password given now (a user changed, an
    email added later), their password is not known: the mail has a link to choose one, as Forgot password's, for days"""
    if not asked:
        return {}
    to = access.mail_of(user)
    if not to:
        return {"mail_error": "There is no email to send it to."}
    if not can_mail():
        return {"mail_error": "Harbor cannot send mail yet: set up the mail server under Notifications."}
    host = ADMIN_SITE or request.host
    link = f"https://{ADMIN_SITE}/" if ADMIN_SITE else request.host_url
    if user.get("disabled"):
        return {"mail_error": "The user is locked: unlock them first."}
    report = _keep_alive_module.report
    days = _password_reset.WELCOME_MINUTES // (24 * 60)
    choose = "" if password else reset_link(_password_reset.make(RESET_LINKS, user["id"], minutes=_password_reset.WELCOME_MINUTES))
    body = (f"{'Hi ' + user['name'] + '. ' if user.get('name') else ''}An account on Harbor ({host}) is ready for you.\n\n"
            f"Address: {link}\nUsername: {user['username']}\n"
            + (f"Password: {password}\n\nChange the password under Profile once you are in, and delete this mail.\n" if password
               else f"\nChoose your password with this link. It works once, within {days} days:\n{choose}\n"))
    try:
        report.send(report.load_mail(), [to], "Your login for Harbor", body,
                    html=report.login_mail_html(host, user.get("name", ""), user["username"], password, link, choose=choose or None, days=days))
    except Exception as exc:  # noqa: BLE001  (smtplib, ssl and socket each have their own: said, the user is saved)
        app.logger.exception("Could not mail the login")
        return {"mail_error": f"The user is saved, but the mail was not sent: {exc}"}
    audit(f"Mailed the login of {user['username']} to them")
    return {"mailed": to}


@app.route("/api/users", methods=["GET", "POST"])
def api_users():
    require_admin()
    if request.method == "GET":
        sites = site_environments()
        names = linux_names()
        logins = last_logins()
        listed = [dict(user, linux=names.get(user.get("id"), ""), last_login=logins.get(user.get("id"))) for user in access.visible_users(cfg, me())]
        return jsonify(users=listed, sites=sites, connections=sql_connections_public(),
                       site_actions=access.SITE_ACTIONS, sql_actions=access.SQL_ACTIONS, templates=access.templates(cfg),
                       dns_zones=dns_zone_names(), simply_zones=simply_zone_names(), **mail_domains_for_users(), can_mail=can_mail(),
                       # On a master: the members a user can be given access on, in the user window
                       members=member_names() if has_members() and not member_of() else [])
    users_from_master()
    data = request.get_json(silent=True) or {}
    password = data.get("password") or ""
    if len(password) < 12:
        return error("The password must be at least 12 characters.", field="password")
    with CONFIG_LOCK:
        try:
            user = access.clean(data, sites=site_environments(), connections=sql_connection_ids())
        except ValueError as exc:
            return error(str(exc), field=getattr(exc, "field", None))
        if access.taken(cfg, user["username"]):
            return error("That username is taken.", field="username")
        hosts_nothing(user)
        user["password_hash"] = generate_password_hash(password)
        user["created_by"] = me()["id"]
        cfg.setdefault("users", []).append(user)
        save_config()
    # The sites given them are handed over: locked for the administrators until one unlocks it
    if not access.is_admin(user):
        lock_handed_over(sorted(user.get("sites") or {}), f"given to {user['username']}")
    linux_users_changed()
    audit("Created user " + user["username"] + " (" + user["role"] + ")")
    # A size limit given or taken away: the hourly check runs while one is there
    try:
        sync_usage_job(check_now=True)
    except (OSError, subprocess.SubprocessError):
        app.logger.exception("Could not set the usage check's cron job")
    pushed = pushed_said(push_master_users())
    return jsonify(user=access.public(user), **mail_login(user, password, data.get("send_login") is True), **({"members_error": pushed} if pushed else {}))


def delete_user(user_id):
    """A user deleted: from the config under its lock, then its Linux user, the log and the members once the lock is let
    go. The members were told with the lock held: their colours (server_tones) take it again, so the request hung for
    good (the user deleted, its window never closed, the members never told, and every page that read the config
    waiting with it)"""
    with CONFIG_LOCK:
        users = cfg.setdefault("users", [])
        existing = next((user for user in users if user.get("id") == user_id), None)
        if existing is None:
            return error("Unknown user.", 404)
        if user_id == me()["id"]:
            return error("Change your own name and password under Profile. Another administrator can change your access.")
        users.remove(existing)
        save_config()
    linux_users_changed()
    audit("Deleted user " + existing["username"])
    pushed = pushed_said(push_master_users())
    return jsonify(ok=True, **({"members_error": pushed} if pushed else {}))


@app.route("/api/users/<user_id>", methods=["PUT", "DELETE"])
def api_user(user_id):
    require_admin()
    users_from_master()
    if request.method == "DELETE":
        return delete_user(user_id)
    with CONFIG_LOCK:
        users = cfg.setdefault("users", [])
        # Root is not among them: no one can change or remove it here, or learn that it exists
        existing = next((user for user in users if user.get("id") == user_id), None)
        if existing is None:
            return error("Unknown user.", 404)
        if user_id == me()["id"]:
            return error("Change your own name and password under Profile. Another administrator can change your access.")
        data = request.get_json(silent=True) or {}
        try:
            user = access.clean(data, existing, sites=site_environments(), connections=sql_connection_ids())
        except ValueError as exc:
            return error(str(exc), field=getattr(exc, "field", None))
        if access.taken(cfg, user["username"], user_id):
            return error("That username is taken.", field="username")
        hosts_nothing(user)
        password = data.get("password") or ""
        if password:
            if len(password) < 12:
                return error("The password must be at least 12 characters.", field="password")
            user["password_hash"] = generate_password_hash(password)
        # A new password ends the user's other sessions. Access is read again on every request, so a change to it
        # counts at once without logging them out; a locked user is turned away by the same check.
        user["version"] = existing.get("version", 1) + (1 if password else 0)
        for key in ("created_by", "start_view"):
            if key in existing:
                user[key] = existing[key]
        users[users.index(existing)] = user
        save_config()
    # A site given them now is handed over: locked for the administrators (one given before keeps its lock as it is)
    if not access.is_admin(user):
        lock_handed_over(sorted(set(user.get("sites") or {}) - set(existing.get("sites") or {})), f"given to {user['username']}")
    linux_users_changed()
    audit("Changed user " + user["username"])
    # A size limit given or taken away: the hourly check runs while one is there
    try:
        sync_usage_job(check_now=True)
    except (OSError, subprocess.SubprocessError):
        app.logger.exception("Could not set the usage check's cron job")
    pushed = pushed_said(push_master_users())
    return jsonify(user=access.public(user), **mail_login(user, password, data.get("send_login") is True), **({"members_error": pushed} if pushed else {}))


# ------------------------------------------------------------- terminal API

SESSIONS = {}
SESSIONS_LOCK = threading.Lock()
BUFFER_MAX = 400 * 1024
MAX_SESSIONS = 12
def dotnet_root_dir():
    """Where .NET is installed. Login shells get DOTNET_ROOT from /etc/profile.d, tasks started by the service do not."""
    if os.environ.get("DOTNET_ROOT"):
        return os.environ["DOTNET_ROOT"]
    exe = shutil.which("dotnet")
    return os.path.dirname(os.path.realpath(exe)) if exe else ""


DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def terminal_activity_sites(payload):
    kind = payload.get("kind")
    if kind in ("shell", "ai", "ai_login") or (kind == "remote_tool" and payload.get("tool") == "shell"):
        return []
    if kind in ("bulk", "delete_user_made"):
        return payload.get("sites", [])
    return [payload["site"]] if payload.get("site") else []


def terminal_targets(payload):
    """The environments a task works on, so only their cards show it. Empty is all of them."""
    kind = payload.get("kind")
    if kind in ("sync_env", "data_sync"):
        destination = payload.get("destination")
        items = destination if isinstance(destination, list) else str(destination or "").split(",")
        if "all" in items:
            return []
        return [str(item) for item in [payload.get("source"), *items] if item and item != "main"]
    if kind == "move_env":
        return [str(payload.get("environment_id") or "prod")]
    if kind in ("create_prod", "register_env"):
        return ["(new)"]  # A new environment has no card yet
    if kind == "data_sync_settings":
        return [] if payload.get("id") == "main" else [str(payload.get("id") or "prod")]
    if terminal_scope(payload) == "prod" and kind != "publish_both" and kind != "bulk":
        return [str(payload.get("target") or "prod")]
    return []


def terminal_process(payload):
    """An action, shown in a window of its own and listed under Processes, or a terminal to type in (a shell)"""
    return terminal_auto_close(payload) and payload.get("kind") not in ("shell", "remote_tool", "server_shell", "ai", "ai_login")


def terminal_scope(payload):
    kind = payload.get("kind")
    if kind == "publish_both" and payload.get("environments_only"):
        return "prod"
    if kind == "publish_both" or (kind == "bulk" and payload.get("action") in ("both", "clear_logs_all")):
        return "all"
    if kind == "bulk":
        return "prod" if payload.get("action") in ("prod", "clear_logs_prod") else "main"
    if kind == "move_site":
        return "all"
    if kind == "usync_import":
        return "main" if (payload.get("environment") or "main") == "main" else "prod"
    if payload.get("scope") in ("all", "prod", "test", "main"):
        return "main" if payload["scope"] == "test" else payload["scope"]
    if kind in ("remote_tool", "create_prod", "sync_env", "move_env", "register_env", "data_sync", "data_sync_settings", "env_script"):
        return "prod"
    if kind == "script":
        script = payload.get("script", "")
        if script.endswith("_prod.sh") or script == "create_prod.sh":
            return "prod"
    return "main"


def terminal_auto_close(payload):
    kind = payload.get("kind")
    if kind in ("shell", "server_shell", "ai", "ai_login", "create_site", "setup_site", "copy_site", "register_env", "create_prod", "sync_env", "data_sync", "data_sync_settings", "move_env", "move_site", "adopt_site", "release_site", "delete_site", "delete_user_made", "change_binding", "prod_action", "dotnet_package", "fix_permissions", "publish_both", "bulk", "update_package", "sql_action", "install_sql_tools", "server_tool", "servers",
                # Moving sites and environments from Windows: an action with its steps, not a terminal
                "windows_import", "windows_refresh", "windows_refresh_all", "windows_take_over",
                "windows_move", "windows_move_refresh", "windows_move_refresh_all", "windows_move_take_over",
                # A site's database converted (Settings, Convert); an HTML site made a Python or C# site
                "convert_site", "convert_delete", "convert_rollback", "convert_move", "sql_transfer", "sql_convert", "sql_convert_across", "site_export", "export_restore", "convert_kind", "to_environment",
                # A site or an environment here given a new name (harbor site rename, harbor env rename)
                "rename_site", "rename_env",
                # uSync imports a site's settings (Harbor's AI, after it changed them)
                "usync_import",
                # A domain's DNS moved between Simply.com and Cloudflare (harbor dns move)
                "dns_move"):
        return True
    if kind == "remote_tool":
        return payload.get("tool") == "shell"
    if kind == "apache":
        return payload.get("tool") == "restart"
    if kind == "env_script":
        return True
    if kind == "script":
        return payload.get("script") not in {
            "check_service.sh", "edit_service.sh", "edit_conf.sh",
        }
    return False


def terminal_output_problem(text):
    return _output_problem.output_problem(text)


class TermSession:
    def __init__(self, title, argv, cwd, extra_env=None, auto_close=False, update_root=None, sites=None, scope="main", targets=None,
                 owner=None, locked=False, after=None):
        self.id = uuid.uuid4().hex[:12]
        # Who started it; a locked task takes no keys (a user's), so Ctrl+C cannot leave it for a shell;
        # after runs when it has ended, with its exit status (what a user created becomes theirs)
        self.owner = owner
        self.locked = locked
        self.after = after
        self.title = title
        self.sites = sites or []
        self.scope = scope
        self.targets = targets or []
        self.created = time.time()
        self.exit = None
        self.auto_close = auto_close
        self.output_problem = False
        self.output_tail = ""
        self.update_root = update_root
        self.update_fingerprint = _publish_module.fingerprint(update_root) if update_root else None
        self.no_outdated = False
        self.buffer = bytearray()
        self.subscribers = set()
        self.lock = threading.Lock()
        env = {
            "TERM": "xterm-256color",
            "LANG": "C.UTF-8",
            "HOME": "/root",
            "USER": "root",
            "SHELL": "/bin/bash",
            "PATH": os.environ.get("PATH", DEFAULT_PATH),
            # harbor commands report their steps for the task window (harbor/core/system.py)
            "HARBOR_PROGRESS": "1",
        }
        dotnet_root = dotnet_root_dir()
        if dotnet_root:
            env["DOTNET_ROOT"] = dotnet_root
        env.update(extra_env or {})
        self.proc = ptyprocess.PtyProcess.spawn(argv, cwd=cwd, env=env, dimensions=(30, 120))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            try:
                data = os.read(self.proc.fd, 4096)
            except OSError:
                break
            if not data:
                break
            lines = (self.output_tail + decoder.decode(data)).split("\n")
            self.output_tail = lines.pop()
            if self.update_root:
                self.no_outdated |= "No outdated dependencies were detected" in "\n".join(lines + [self.output_tail])
            self.output_problem |= any(terminal_output_problem(line) for line in lines)
            if len(self.output_tail) > BUFFER_MAX:
                self.output_problem |= terminal_output_problem(self.output_tail)
                self.output_tail = self.output_tail[-4096:]
            with self.lock:
                self.buffer += data
                if len(self.buffer) > BUFFER_MAX:
                    del self.buffer[: len(self.buffer) - BUFFER_MAX]
                for q in list(self.subscribers):
                    q.put(data)
        try:
            self.proc.wait()
        except Exception:
            pass
        self.output_problem |= terminal_output_problem(self.output_tail + decoder.decode(b"", final=True))
        status = self.proc.exitstatus
        self.exit = status if status is not None else -(self.proc.signalstatus or 1)
        if getattr(self, "update_root", None):
            update_status = "error" if self.exit != 0 or self.output_problem else "current" if self.no_outdated else "available"
            try:
                _publish_module.record(self.update_root, "updates", self.update_fingerprint, status=update_status)
            except (OSError, ValueError):
                app.logger.exception("Could not save package update status for %s", self.update_root)
                self.output_problem = True
        REMOTE_STATUS.clear()
        keep_harbor_state()
        if getattr(self, "history_sites", None):
            threading.Thread(target=history_take_after, args=(self.history_sites,), daemon=True).start()
        if getattr(self, "after", None):
            try:
                with app.app_context():
                    self.after(self.exit)
            except Exception:
                app.logger.exception("Could not finish %s", self.title)
        # A site made, given or deleted: the site groups follow (phase 8b)
        linux_users_changed()
        with self.lock:
            for q in list(self.subscribers):
                q.put(None)

    @property
    def running(self):
        return self.exit is None

    def write(self, text):
        if self.running and not getattr(self, "locked", False):
            os.write(self.proc.fd, text.encode("utf-8"))

    def resize(self, rows, cols):
        if self.running:
            self.proc.setwinsize(max(2, min(rows, 500)), max(2, min(cols, 500)))

    def kill(self):
        if not self.running:
            return
        for sig in (signal.SIGHUP, signal.SIGKILL):
            try:
                os.killpg(self.proc.pid, sig)
            except OSError:
                break
            for _ in range(20):
                if not self.running:
                    return
                time.sleep(0.1)


def prune_sessions():
    now = time.time()
    with SESSIONS_LOCK:
        for sid, s in list(SESSIONS.items()):
            if not s.running and not s.subscribers and now - s.created > 3600:
                del SESSIONS[sid]


def site_arg(data):
    site = data.get("site", "")
    if site not in site_dirs():
        abort(400, "Unknown site")
    return site


DEFAULT_SITE_LINK = "/etc/apache2/sites-enabled/00-vns-default.conf"


def any_name_site(check_taken=True):
    """A site that answers any name no other site has (an empty binding) is the server's: an administrator's to make,
    and only one. A user is asked for a binding, and never told of a site they do not know."""
    if not access.is_admin(me()):
        abort(400, "Give the site a binding: the domain it answers on.")
    if check_taken and default_site_name():
        abort(400, default_site_name() + " already answers any name. Only one site can.")


def default_site_name():
    """The site that answers any name no other site has, as set up by create_site.sh with the binding *"""
    try:
        target = os.readlink(DEFAULT_SITE_LINK)
    except OSError:
        return ""
    name = os.path.basename(target)
    return name[:-5] if name.endswith(".conf") else ""


def dns_name(value, label, fully_qualified=False, short=False):
    """A site folder name, a fully qualified DNS name, or with short also one without a dot"""
    try:
        if short:
            return _normalize_dns_name(value).lower()
        return _normalize_dns_name(value, fully_qualified=True) if fully_qualified else _normalize_site_name(value)
    except ValueError as error:
        abort(400, "Invalid " + label + ": " + str(error))


def display_dns_name(value):
    try:
        return _display_dns_name(value)
    except UnicodeError as error:
        app.logger.warning("Could not decode DNS label %s: %s", value, error)
        return value


def windows_share(value):
    """Normalize \\\\server\\share\\folder to //server/share/folder. A folder below the share is required."""
    if not isinstance(value, str):
        abort(400, "Invalid Windows folder")
    share = value.strip().replace("\\", "/").rstrip("/")
    match = re.fullmatch(r"//([A-Za-z0-9][A-Za-z0-9.-]{0,252})((?:/[^/\x00-\x1f:*?\"<>|]+){2,})", share)
    if not match or any(part in (".", "..") for part in match.group(2).split("/")):
        abort(400, "The Windows folder must look like //server/share/folder")
    return share


def windows_site_folder(base, folder):
    """The IIS site's folder: the share the sites are in, and the site's folder name, like /var/www/<folder> on
    Linux. A share that already ends in the folder name is used as it is, so a full path is not doubled."""
    if not isinstance(base, str):
        abort(400, "Invalid Windows share")
    base = base.strip().replace("\\", "/").rstrip("/")
    if base.rsplit("/", 1)[-1].lower() == folder.lower() and base.count("/") >= 4:
        return windows_share(base)
    return windows_share(base + "/" + folder)


def adopt_instead(data):
    """Add environment with a folder here that is a site already, one that runs the dll this site builds (made an
    environment with Convert to environment…, or published before): it is adopted as it is (Move under main site), as a
    folder on another server that holds a site is. An administrator's only, as Move under main site is"""
    if not isinstance(data, dict) or data.get("kind") != "create_prod" or data.get("target", "local") != "local" or not is_admin():
        return data
    site, local_path = data.get("site"), data.get("local_path")
    if not isinstance(site, str) or not SITE_NAME_RE.fullmatch(site) or not isinstance(local_path, str) or not os.path.isabs(local_path):
        return data
    path = os.path.realpath(local_path)
    name = os.path.basename(path)
    if os.path.dirname(path) != os.path.realpath(WEB_ROOT) or name == site or not os.path.isdir(path) or not SITE_NAME_RE.fullmatch(name):
        return data
    projects = glob.glob(os.path.join(glob.escape(os.path.join(WEB_ROOT, site)), "*.csproj"))
    if (len(projects) != 1 or glob.glob(os.path.join(glob.escape(path), "*.csproj")) or managed_by(name) or target_ids(path)
            or not service_dll(name) or service_dll(name) != project_assembly(projects[0])):
        return data
    return {"kind": "adopt_site", "site": name, "main": site, "environment": data.get("environment", "")}


def production_setup_env(data, site, moving=False):
    """Validate modal input for create_prod.sh and keep credentials out of argv."""
    target = data.get("target", "")
    if target not in ("local", "remote", "windows", *(("same",) if moving else ())):
        abort(400, "Invalid production target")
    binding = dns_name(data.get("binding", ""), "production binding", fully_qualified=True)
    # On Windows the folder name is the IIS site's folder in the share, and its name in the admin
    folder = dns_name(data.get("folder", ""), "production site name")
    https = data.get("https", "y")
    if https not in ("y", "n"):
        abort(400, "Invalid production protocol")
    environment = data.get("environment", "Production")
    if environment not in ("Development", "Test", "Staging", "Production"):
        abort(400, "Invalid production environment")

    values = {
        "VNS_PROD_MODAL": "1",
        "VNS_PROD_TARGET": target,
        "VNS_PROD_FOLDER": folder,
        "VNS_PROD_BINDING": binding,
        "VNS_PROD_ENVIRONMENT": environment,
        "VNS_PROD_LOCAL_PATH": "",
        "VNS_PROD_IP": "",
        "VNS_PROD_USER": "",
        "VNS_PROD_PASSWORD": "",
        "VNS_PROD_SSH_PORT": "",
        "VNS_PROD_HTTPS": https,
        "VNS_PROD_SMB_SHARE": "",
        "VNS_PROD_SMB_USER": "",
        "VNS_PROD_SMB_PASSWORD": "",
        "VNS_PROD_SMB_DOMAIN": "",
    }
    test_binding = conf_binding(site).lower()
    if target == "local":
        takes_no_sites("put it")
        local_path = data.get("local_path", "")
        if not isinstance(local_path, str):
            abort(400, "Invalid local production folder")
        site_root = os.path.realpath(os.path.join(WEB_ROOT, site))
        target_path = os.path.realpath(local_path) if os.path.isabs(local_path) else ""
        try:
            within_site = os.path.commonpath((site_root, target_path)) == site_root
        except ValueError:
            within_site = False
        if within_site:
            # A subfolder of the main site's folder, as for a new environment; a copy or migration needs a new one
            if target_path == site_root:
                abort(400, "Choose a subfolder of this site's folder, or a folder of its own")
            if moving and os.path.exists(target_path):
                abort(400, "%s already exists" % target_path)
        else:
            # Outside this site it is a site of its own: its folder, service and Apache config share one name
            name = os.path.basename(target_path)
            if os.path.dirname(target_path) != os.path.realpath(WEB_ROOT):
                abort(400, "The folder must be directly under %s" % WEB_ROOT)
            if os.path.exists(target_path):
                abort(400, "%s already exists" % target_path)
            if moving:
                folder = dns_name(name, "production site name")
                values["VNS_PROD_FOLDER"] = folder
            elif name != folder:
                abort(400, "A folder outside this site must have the same name as the production site: %s/%s" % (WEB_ROOT, folder))
        if service_name(folder) == service_name(site) or binding == test_binding:
            abort(400, "A local production site needs a different name and binding than the test site")
        values["VNS_PROD_LOCAL_PATH"] = target_path
    elif target == "same":
        # move_env.sh uses the login saved for the source
        pass
    elif target == "windows":
        # Another server is one in Servers: what is made where stays known, and its login is kept in one place
        kept = kept_server(data, "windows")
        if not kept:
            abort(400, "Add the Windows server in Servers first, then choose it here")
        data = {**data, "smb_share": kept["share"], "smb_user": kept["user"], "smb_password": kept["password"], "smb_domain": kept["domain"]}
        user = data.get("smb_user", "")
        password = data.get("smb_password", "")
        domain = data.get("smb_domain", "")
        if not isinstance(user, str) or not re.fullmatch(r"[^\x00-\x1f\"/\\\[\]:;|=,+*?<>@]{1,104}", user):
            abort(400, "Invalid SMB username. Enter the domain separately.")
        if not isinstance(password, str) or not 1 <= len(password) <= 4096:
            abort(400, "Invalid SMB password")
        if not isinstance(domain, str) or not re.fullmatch(r"[A-Za-z0-9._-]{0,255}", domain):
            abort(400, "Invalid SMB domain")
        values.update({
            "VNS_PROD_SMB_SHARE": windows_site_folder(data.get("smb_share", ""), folder),
            "VNS_PROD_SMB_USER": user,
            "VNS_PROD_SMB_PASSWORD": password,
            "VNS_PROD_SMB_DOMAIN": domain,
        })
    else:
        if not data.get("remote_server"):
            abort(400, "Add the Linux server in Servers first, then choose it here")
        host, user, password, port = ssh_login(data)
        values.update({
            "VNS_PROD_IP": host,
            "VNS_PROD_USER": user,
            "VNS_PROD_PASSWORD": password,
            "VNS_PROD_SSH_PORT": port,
        })
    return values


def kept_server(data, kind):
    """A server chosen from Servers in a dialog, or None: Linux {host, user, port}, reached with Harbor's key; Windows
    {share, user, domain, password}, the password read here, never sent to the page"""
    name = data.get("windows_server" if kind == "windows" else "remote_server")
    if not name:
        return None
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
        abort(400, "Unknown server")
    from harbor.core.system import System
    from harbor.server import servers
    system = System()
    entry = servers.servers(system, kind).get(name)
    if not entry:
        abort(400, f"No {'Windows' if kind == 'windows' else 'Linux'} server {name} in Servers")
    if kind == "windows":
        share, user, password, domain = servers.windows_login(system, name)
        return {"share": share, "user": user, "password": password, "domain": domain}
    return {"host": entry["host"], "user": entry["user"], "port": str(entry["port"])}


@app.route("/api/servers/kept")
def api_servers_kept():
    """The servers in Servers, for the dialogs that choose one: never a password. A user (a master's) gets the Linux
    servers the master lets them make sites on, for an environment there, and no other"""
    user = me()
    from harbor.core.system import System
    from harbor.server import servers
    # One that hosts no sites (a SQL Server's), keeps its own and takes no new one, or is a mail server (mailcow there),
    # is no place for a site or an environment
    kept = {name: entry for name, entry in learnt_servers().items()
            if not entry.get("no_web") and not entry.get("closed") and not entry.get("mail") and not entry.get("mailcow")}
    if not access.is_admin(user):
        allowed = set(user.get("envs_on") or [])
        kept = {name: entry for name, entry in kept.items() if name in allowed and entry.get("kind") != "windows"}
    found = []
    for name, entry in sorted(kept.items()):
        if entry.get("kind") == "windows":
            found.append({"name": name, "kind": "windows", "label": entry.get("share", ""), "share": entry.get("share", ""),
                          "user": entry.get("user", ""), "domain": entry.get("domain", "")})
        else:
            found.append({"name": name, "kind": "linux", "label": f"{entry['user']}@{entry['host']}", "host": entry["host"],
                          "user": entry["user"], "port": entry["port"], "public": entry.get("public", ""), "fqdn": entry.get("fqdn", ""),
                          "names": entry.get("names") or []})
    return jsonify(servers=found)


@app.route("/api/servers/<name>/wildcard")
def api_server_wildcard(name):
    """The domain a server has a wildcard for: one of its names (admin.<name>) or its full name, where any name under
    it (a made-up one) resolves to the server's public address. Sites there are named under it: umb18.kikayo.dk."""
    require_admin()
    entry = learnt_servers().get(name)
    if not entry or entry.get("kind") == "windows":
        return error("Unknown server", 404)
    targets = {entry.get("public"), entry.get("host")} - {None, ""}
    probe = "harbor-check-" + secrets.token_hex(4)
    for domain in [*(entry.get("names") or []), entry.get("fqdn") or ""]:
        if not domain or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
            continue
        try:
            found = {info[4][0] for info in socket.getaddrinfo(f"{probe}.{domain}.", None, proto=socket.IPPROTO_TCP)}
        except (socket.gaierror, UnicodeError, OSError):
            continue
        if found & targets or via_cloudflare(sorted(found)):
            return jsonify(domain=domain)
    return jsonify(domain="")


# ---- Settings, Network (lib/network.py): the networks, with their names and VLANs, and what each address is used by.
# On any Harbor that is not a member: a member's network is its master's
NETWORK = os.path.join(DATA, "network.json")
NETWORK_LOCK = threading.Lock()


HOST_ADDRESSES = {}
HOST_ADDRESSES_LOCK = threading.Lock()


def host_address(host):
    """A server's host kept as a name (prod-01), as its IPv4 address: looked up, kept ten minutes ("" for one that
    does not resolve, five)"""
    with HOST_ADDRESSES_LOCK:
        cached = HOST_ADDRESSES.get(host)
        if cached and time.monotonic() < cached[1]:
            return cached[0]
    try:
        address = socket.gethostbyname(host)
    except (OSError, UnicodeError):
        address = ""
    with HOST_ADDRESSES_LOCK:
        HOST_ADDRESSES[host] = (address, time.monotonic() + (600 if address else 300))
    return address


def network_known():
    """The addresses the servers Harbor knows are on: this one (and the public address it is reached at) and those in
    Servers, a host kept as a name looked up"""
    from harbor.core.system import System
    from harbor.server import servers
    try:
        kept = servers.servers(System())
    except (OSError, ValueError):
        kept = {}
    # The public address set under Preferences, else the one found, as the header's External says
    public = cfg.get("public_address") or detected_public_address() or ""
    return _network.known_servers(kept, socket.gethostname().split(".")[0], server_addresses(), public, host_address)


def network_names():
    """{public or internal address: name} as Network has it: an address written there with a name (old-prod-01), or
    without one forwarded to a server it knows (linux-02 for its LXC's address). One with more than one name (several
    forwards on it, a NAT) names none: the address is shown, not a guess. Ranges are no one server's"""
    try:
        store = _network.load(NETWORK)
    except (OSError, ValueError):
        return {}
    known = network_known()
    found = {}
    for item in store["addresses"]:
        if item.get("last"):
            continue
        name = item.get("name") or ""
        if not name and item.get("forward"):
            there = {server["name"] for server in known.get(item["forward"], [])}
            name = next(iter(there)) if len(there) == 1 else ""
        if name:
            found.setdefault(item["ip"], set()).add(name)
    return {ip: next(iter(names)) for ip, names in found.items() if len(names) == 1}


def network_answer():
    store = _network.load(NETWORK)
    return {**_network.overview(store, network_known()), "member_of": (member_of() or {}).get("name", "")}


@app.route("/api/network", methods=["GET"])
def api_network():
    require_admin()
    return jsonify(network_answer())


@app.route("/api/network/networks", methods=["POST", "PUT", "DELETE"])
def api_network_networks():
    """A network added (POST), changed (PUT, by its id) or forgotten with what was written in for it (DELETE)"""
    require_admin()
    if member_of():
        return error("This server's network is kept on its master.", 409)
    data = request.get_json(silent=True) or {}
    with NETWORK_LOCK:
        store = _network.load(NETWORK)
        try:
            if request.method == "DELETE":
                gone = _network.remove_network(store, data.get("id"))
                said = f"Removed the network {gone['name']} ({gone['cidr']})"
            else:
                identifier = _network.edit_network(store, data, data.get("id") if request.method == "PUT" else None)
                found = next(item for item in store["networks"] if item["id"] == identifier)
                said = f"{'Changed' if request.method == 'PUT' else 'Added'} the network {found['name']} ({found['cidr']}" + (f", VLAN {found['vlan']})" if found.get("vlan") else ")")
        except ValueError as exc:
            return error(str(exc))
        _network.save(NETWORK, store)
    audit(said)
    return jsonify(network_answer())


@app.route("/api/network/addresses", methods=["POST", "PUT", "DELETE"])
def api_network_addresses():
    """An address written in (POST), changed (PUT, original: the address it had) or forgotten (DELETE)"""
    require_admin()
    if member_of():
        return error("This server's network is kept on its master.", 409)
    data = request.get_json(silent=True) or {}
    with NETWORK_LOCK:
        store = _network.load(NETWORK)
        try:
            if request.method == "DELETE":
                _network.remove_address(store, data.get("ip"), data.get("forward"), data.get("ports"))
                said = f"Forgot what {data.get('ip')} is used by"
            else:
                ip = _network.edit_address(store, data, data.get("original") or "" if request.method == "PUT" else "", network_known())
                name = str(data.get("name") or "").strip()
                said = f"Wrote in {ip}" + (f" as {name}" if name else "")
        except ValueError as exc:
            return error(str(exc), field="ip" if "address" in str(exc) and "used by" not in str(exc) else None)
        _network.save(NETWORK, store)
    audit(said)
    return jsonify(network_answer())


@app.route("/api/network/router")
def api_network_router():
    """A public address's forward as its network's router takes it, shown and never run: a RouterOS script to paste into
    the MikroTik in safe mode, or the fields of a Port Forwarding rule to type into UniFi"""
    require_admin()
    args = request.args
    try:
        store = _network.load(NETWORK)
        router = _network.router_of(store, args.get("ip", ""))
        found = (_network.unifi if router == "unifi" else _network.mikrotik)(store, args.get("ip", ""), args.get("forward", ""), args.get("ports", ""), network_known())
    except ValueError as exc:
        return error(str(exc))
    if router == "unifi":
        return jsonify(router=router, fields=[{"label": label, "value": value} for label, value in found])
    return jsonify(router=router, text=found)


@app.route("/api/network/export")
def api_network_export():
    """The networks as Markdown, to keep a copy outside Harbor (for when the servers it runs on are down)"""
    require_admin()
    name = socket.gethostname().split(".")[0]
    return jsonify(name=f"network-{name}.md", text=_network.markdown(_network.load(NETWORK), network_known(), f"Network of {name}"))


def learnt_servers():
    """The servers in Servers, with what their status learns (public address, full name) asked for the ones that do not
    have it yet: so a DNS check behind NAT, or a temporary alias, is right without opening Servers first"""
    from harbor.core.system import System
    from harbor.server import servers
    kept = servers.servers(System())
    missing = [name for name, entry in kept.items() if entry.get("kind") != "windows" and (not entry.get("public") or "fqdn" not in entry or "names" not in entry)]
    for name in missing:
        try:
            subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "status", name], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            pass
    return servers.servers(System()) if missing else kept


def ssh_login(data):
    """The server, username, password (empty: an SSH key) and port of a Linux server, as entered in a dialog, or the
    one chosen from Servers (Harbor's key, no password)"""
    kept = kept_server(data, "linux")
    if kept:
        return kept["host"], kept["user"], "", kept["port"]
    host = data.get("host", "")
    user = data.get("user", "")
    password = data.get("password", "")
    port = str(data.get("ssh_port", ""))
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host):
        abort(400, "Invalid remote host")
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", user):
        abort(400, "Invalid SSH username")
    if not isinstance(password, str) or len(password) > 4096:
        abort(400, "Invalid SSH password")
    if not port.isdecimal() or not 1 <= int(port) <= 65535:
        abort(400, "Invalid SSH port")
    return host, user, password, port


def create_prod_command(site):
    """harbor env create for this site, with what its installed files tell (what create_prod.sh was rendered with)"""
    root = os.path.realpath(os.path.join(WEB_ROOT, site))
    projects = sorted(glob.glob(os.path.join(root, "*.csproj")))
    if not projects:
        abort(400, "Could not find this site's C# project")
    binding = conf_binding(site)
    if not binding:
        abort(400, "Could not find this site's Apache binding")
    service_text = read_text(os.path.join(SERVICE_DIR, service_name(site) + ".service"))
    working = re.search(r"^WorkingDirectory=(\S+)", service_text, re.M)
    publish_folder = os.path.basename(working.group(1).rstrip("/")) if working else ""
    if not FOLDER_RE.match(publish_folder):
        abort(400, "Could not determine this site's publish folder")
    project_text = read_text(projects[0])
    admin_match = re.search(r"^\s*ServerAdmin\s+(\S+)", read_text(os.path.join(APACHE_SITES, site + ".conf")), re.M)
    admin_mail = admin_match.group(1) if admin_match else ""
    if not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", admin_mail):
        abort(400, "Could not determine this site's administrator email")
    umbraco = "umbraco" if "Umbraco.Cms" in project_text else "empty"

    # harbor env create with this site's values, as its create_prod.sh ran it
    return ["/usr/bin/python3", HARBOR_COMMAND, "env", "create", site, "--site-root", root, "--binding", binding,
            "--project", os.path.splitext(os.path.basename(projects[0]))[0], "--publish-folder", publish_folder,
            "--admin-mail", admin_mail, "--kind", umbraco]


def framework_of(project):
    """A project's target framework (net10.0), or "" when it says none Harbor reads (TargetFrameworks: the first)"""
    try:
        with open(project, encoding="utf-8-sig", errors="replace") as stream:
            text = stream.read()
    except OSError:
        return ""
    found = re.search(r"<TargetFrameworks?>\s*([^<;\s]+)", text, re.I)
    return found.group(1).strip().lower() if found else ""


def framework_fits(project, package):
    """Whether a package built for one framework runs in a project of another: .NET (net5.0 and later) up to its own
    version, and .NET Standard 2.0 and 2.1. "" (said by neither) fits"""
    if not project or not package:
        return True
    package = package.lower()
    if package.startswith(".netstandard") or package.startswith("netstandard"):
        return True
    def version(name):
        found = re.fullmatch(r"net(\d+)\.(\d+)(?:-[a-z]+.*)?", name)
        return (int(found.group(1)), int(found.group(2))) if found and int(found.group(1)) >= 5 else None
    mine, theirs = version(project), version(package)
    if mine is None or theirs is None:
        # .NET Framework (net48), .NETCoreApp and the like: not for a site's project, never chosen for it
        return mine is None and theirs is None
    return theirs <= mine


def package_version_key(version):
    return [int(part) if part.isdigit() else 0 for part in version.split("+")[0].split(".")]


def newest_package_version(package, project=""):
    """The newest stable version of a package on nuget.org that runs in the project (its target framework): the newest
    one is for a newer .NET (Umbraco.Forms 19 for .NET 11) than a site on .NET 10 can take. For a package added
    without a version"""
    name = urllib.parse.quote(package.lower())
    framework = framework_of(project) if project else ""

    def read(url):
        request = urllib.request.Request(url, headers={"User-Agent": "VNS-Harbor", "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(request, timeout=15) as response:
            data = response.read(16 * 1024 * 1024)
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
        return json.loads(data.decode("utf-8"))

    try:
        index = read(f"https://api.nuget.org/v3/registration5-gz-semver2/{name}/index.json")
    except (OSError, ValueError) as exc:
        app.logger.warning("Could not read the versions of %s on nuget.org: %s", package, exc)
        abort(400, "The versions of %s were not found on nuget.org. Give the version to install." % package)
    newest = None
    # The newest page first, read only when the ones after it had none that fits
    for page in reversed(index.get("items") or []):
        items = page.get("items")
        if items is None:
            try:
                items = read(page["@id"]).get("items") or []
            except (OSError, ValueError, KeyError) as exc:
                app.logger.warning("Could not read the versions of %s on nuget.org: %s", package, exc)
                continue
        for item in sorted(items, key=lambda entry: package_version_key(str((entry.get("catalogEntry") or {}).get("version", ""))), reverse=True):
            entry = item.get("catalogEntry") or {}
            version = str(entry.get("version", ""))
            if not VERSION_RE.fullmatch(version) or "-" in version or entry.get("listed") is False:
                continue
            newest = newest or version
            groups = [str(group.get("targetFramework") or "") for group in entry.get("dependencyGroups") or []]
            if not groups or any(framework_fits(framework, group) for group in groups):
                return version
    if newest:
        abort(400, f"No version of {package} runs on {framework} (the newest, {newest}, is for a newer .NET). Give the version to install.")
    abort(400, "The newest version of %s was not found on nuget.org. Give the version to install." % package)


# AI on a site: Claude Code in the site's folder, in a terminal of Harbor's own. Each administrator signs in to Claude once
# (/login there); their login is kept in a folder of their own here, so it is not asked again, and no one else uses it
AI_DIR = "/var/lib/harbor/ai"
AI_INSTALL = "https://claude.ai/install.sh"
AI_SCRIPT = r"""
claude_bin=$(command -v claude || true)
[ -z "$claude_bin" ] && [ -x /root/.local/bin/claude ] && claude_bin=/root/.local/bin/claude
if [ -z "$claude_bin" ]; then
    printf '\033[1mClaude Code is not on this server yet: installing it (%s)\033[0m\n' "$HARBOR_AI_INSTALL"
    curl -fsSL "$HARBOR_AI_INSTALL" | bash || { printf 'Claude Code could not be installed.\n'; exit 1; }
    claude_bin=/root/.local/bin/claude
    [ -x "$claude_bin" ] || { printf 'Claude Code was not found after it was installed.\n'; exit 1; }
fi
mkdir -p "$CLAUDE_CONFIG_DIR" && chmod 700 "$CLAUDE_CONFIG_DIR"
# Profile's Sign in…: Claude's own sign-in, and nothing more
if [ "${HARBOR_AI_RUN:-chat}" = login ]; then
    # A user's: in their sandbox (its arguments), as their own Linux user
    if [ "$#" -gt 0 ]; then
        exec "$@" /usr/bin/env "$HARBOR_AI_BIN/$(basename "$(readlink -f "$claude_bin")")" auth login
    fi
    cd "$CLAUDE_CONFIG_DIR" && exec "$claude_bin" auth login
fi
# Use on every server…: a token that lasts a year, for the servers in Servers (Harbor asks for it when this is done)
if [ "${HARBOR_AI_RUN:-chat}" = token ]; then
    printf '\033[1mSign in to Claude (press c to copy its link). When it shows the token, Harbor takes it and sends it to every server: Profile, AI says when it is done.\033[0m\n\n'
    cd "$CLAUDE_CONFIG_DIR" && "$claude_bin" setup-token || exit $?
    printf '\n\033[1mHarbor sends the token to every server now (Claude Code is installed where it is not yet): Profile, AI says when it is done. This window can be closed.\033[0m\n'
    exit 0
fi
if [ ! -s "$CLAUDE_CONFIG_DIR/.credentials.json" ]; then
    printf '\033[1mSign in to Claude once: choose your account, open the link it shows, and paste the code here. Your login is kept for the next time.\033[0m\n\n'
fi
# Never as root: in the sandbox given as the arguments (ai_sandbox), its own copy of the program by its version
version=$(basename "$(readlink -f "$claude_bin")")
exec "$@" /usr/bin/env "$HARBOR_AI_BIN/$version" --append-system-prompt "$HARBOR_AI_CONTEXT"
"""
# Claude runs as www-data (whose the sites' files are, so what it writes stays the sites'), in a systemd sandbox as a
# user's shell is: /var/www holds only the site it is opened on (Solution AI: none, it acts through harbor-ai), /etc
# only what a shell needs, the rest read-only, /root and Harbor's own folders unseen, other processes invisible, and no
# way to become root. Its login folder is bound in as its home; AI_DIR itself stays root's (0700), so the sites, as
# www-data too, cannot reach it from outside
AI_RUN_AS = "www-data"
AI_HOME = "/home/harbor-ai"
AI_BIN = "/home/.harbor-ai-bin"
AI_VERSIONS = "/root/.local/share/claude/versions"
AI_TOOL_IN = "/home/.harbor-ai-tool/ai_tool.py"
# Harbor's tools as an MCP server Claude starts itself (ai_mcp.py, beside ai_tool.py whose calls it shares)
AI_MCP_IN = "/home/.harbor-ai-tool/ai_mcp.py"
# Claude Code's own tools for what Harbor does: its scheduled prompts live only in its session (gone when the chat ends)
# and its cloud triggers outside Harbor, so Harbor's Scheduled jobs are used instead
AI_TOOLS_OFF = ("CronCreate", "CronDelete", "CronList", "RemoteTrigger", "ScheduleWakeup")
# Images pasted or dropped into a chat: root's (each user's in a folder of its own, under its content's hash), bound in
# read-only, so Claude sees them and nothing it runs can change them or point Harbor elsewhere through them
AI_IMAGES = os.path.join(AI_DIR, ".images")
AI_IMAGES_IN = "/home/.harbor-ai-images"
AI_IMAGE_MAX = 10 * 1024 * 1024
# An image no chat holds (added, then not sent): kept this long, for a message still being written
AI_IMAGE_UNSENT_KEPT = 86400
AI_IMAGE_RE = re.compile(r"[0-9a-f]{64}\.(?:png|jpg|gif|webp)")
AI_IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def ai_folder(data):
    """The site and the folder AI works in: the main site's, or a local environment's (by its path). The top AI (no
    site, over every site they may): "" and a folder of the user's own to work in"""
    if str(data.get("top") or "") in ("1", "true", "True"):
        # Solution AI: an administrator's or a user's it is given to
        if not access.ai_solution(me()):
            abort(403, "Solution AI is not given to you.")
        folder = os.path.join(AI_DIR, ai_uid(), "workspace")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        return "", folder
    site = site_arg(data)
    cwd = os.path.join(WEB_ROOT, site)
    if data.get("path"):
        cwd = safe_path(data["path"])
        if not os.path.isdir(cwd):
            abort(400, "Unknown folder")
    # A user: only a folder of the site they have AI on there (the main site's or an environment's), as their Terminal
    if not access.is_admin(me()):
        folders, hidden = shell_folders(me(), "ai", site)
        real = os.path.realpath(cwd)
        within = lambda folder: real == folder or real.startswith(folder + os.sep)
        if not any(within(folder) for folder in folders) or any(within(folder) for folder in hidden):
            abort(403, "AI is not given to you here.")
    return site, cwd


def ai_given():
    """What a call of the chat's gives: the request's own, or what harbor_api_ai set for the site's Umbraco (its own site
    and folder, whatever was sent)"""
    if g.get("ai_given") is not None:
        return g.ai_given
    return request.args if request.method == "GET" else (request.get_json(silent=True) or {})


def require_ai():
    """AI is theirs: an administrator's, Solution AI given them, or AI on a site of theirs"""
    user = me()
    if not (access.is_admin(user) or access.ai_solution(user)
            or any("ai" in (access.site_access(user, name) or {}).get("actions", []) for name in (user.get("sites") or {}))):
        abort(403, "AI is not given to you.")


def ai_owner(uid):
    """Who Claude runs as for a user's folder: an administrator's as www-data; a user's as their own Linux user, as their
    Terminal is (Harbor makes it), so it can do no more than they can there"""
    user = next((item for item in cfg.get("users", []) if re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id") or "")) == uid), None)
    if user is None or access.is_admin(user):
        return AI_RUN_AS
    name = linux_names().get(user["id"], "")
    if not name:
        # Made by the sync that runs after every change to the users; it may still be running
        linux_users_changed()
        abort(409, "Your Linux user is being made. Try again in a moment.")
    return name


def ai_command(data):
    # Claude's own terminal is their own login's: on Harbor's Claude there is none to sign in or out of
    if access.ai_harbor(me()):
        abort(403, "Your AI uses Harbor's Claude: it is used in the chat, not in a terminal.")
    site, cwd = ai_folder(data)
    env = ai_env(data)
    sandbox = ai_sandbox(ai_uid(), site, cwd, {"TERM": "xterm-256color", **ai_inside_env(env, "", run_as=ai_owner(ai_uid()))}, pty=True, user=me())
    return "AI: " + (site or socket.gethostname().split(".")[0]), ["/bin/bash", "-c", AI_SCRIPT, "harbor-ai", *sandbox], cwd


# Claude's memory (its CLAUDE.md, read at every start): how Harbor works and what it may do, written when the login
# folder is made or used, between these marks; what Claude or the user add outside them is kept
AI_MEMORY_START = "<!-- harbor:start (written by Harbor: changes here are replaced) -->"
AI_MEMORY_END = "<!-- harbor:end -->"
AI_MEMORY = """# VNS Harbor

You are opened from VNS Harbor, the admin that runs websites on Linux servers (Apache in front, a systemd service per
.NET/Umbraco site, static sites served by Apache). Each chat tells you where you are: one site (Site AI) or every
site (Solution AI).

## Where you run
- As www-data in a sandbox: Site AI sees only its site's folder in /var/www (not its scripts or publish settings);
  Solution AI its own folder and every site's folder on this server (not the admin site, scripts or publish
  settings). No sudo, no server settings.
- Files you write belong to www-data, as the site's own files do.

## How Harbor works
- A site's main folder is where it is developed. Its environments (test, production; on this server or another)
  get it by Publish in Harbor: never copy files into an environment's folder yourself.
- A publish builds the site and restarts its service. Umbraco keeps logs Harbor can clear.
- Everything Harbor does runs as a task, shown in Harbor's Processes, with its output.

## Harbor's actions: the harbor tools (mcp__harbor__*), or the command harbor-ai
Use Harbor's own tools for what Harbor does: mcp__harbor__harbor_site_task (publish, clear logs, packages),
mcp__harbor__harbor_service (restart, stop, start), mcp__harbor__harbor_import_settings (uSync's import of document
types, data types and templates after their files were changed, without a restart), mcp__harbor__harbor_content (Umbraco's pages, media and dictionary as
files: exported, changed and imported, without a restart) and, in Solution AI, harbor_sites, harbor_create_site,
harbor_run_task, harbor_api_routes and harbor_api. The command harbor-ai below does the same from a shell.
They are Harbor's way: never systemctl, dotnet publish, a crontab or Harbor's scripts, and never your own scheduled
prompts (CronCreate and the like are off): they live only in this chat. Solution AI makes a scheduled job with
Harbor's API (harbor_api_routes finds its route, e.g. with q "scheduled").
They act as the user chatting with you, with their rights: what they may not do in Harbor is refused to you too. Say what you will do, and ask before you publish to environments or change many sites.

On a site (Site AI), for that site alone:
- harbor-ai publish [both|main|environments]  Publish all (default both), the main site only, or the environments
- harbor-ai clear-logs                          Umbraco's logs cleared everywhere
- harbor-ai import-settings                     uSync imports what is in the site's uSync folder, without a restart
- harbor-ai export-content | import-content     Umbraco's content as files: written as it is now / those changed imported
- harbor-ai restart|stop|start [--unit UNIT | --target TARGET]  the main site, or an environment (the chat says which)
- harbor-ai check-packages / harbor-ai update-packages  package updates listed / installed and built

Over every site (Solution AI):
- harbor-ai sites  every site (on a master its members' too), with versions, environments and state
- harbor-ai create-site NAME --type html|python|csharp|umbraco [--binding NAME] [--no-https] [--server NAME]
  a new site, as New site makes it (the binding is its name when none is given; HTTPS unless --no-https)
- harbor-ai run '<task as JSON>' [--server NAME]  a task, waited for; NAME is a member's for its sites. Tasks:
  {"kind":"bulk","action":"check","sites":[...]}           package updates listed
  {"kind":"bulk","action":"outdated","sites":[...]}        packages updated, then built
  {"kind":"bulk","action":"both","sites":[...]}            Publish all
  {"kind":"bulk","action":"local","sites":[...]}           main sites published only
  {"kind":"bulk","action":"prod","sites":[...]}            environments published only
  {"kind":"bulk","action":"clear_logs_all","sites":[...]}  logs cleared everywhere
- harbor-ai restart|stop|start --site NAME [--unit UNIT | --target TARGET] [--server NAME]
- All else Harbor does (scheduled jobs, users, DNS, mail, SQL Server, backups, settings): harbor_api_routes lists
  Harbor's API with what each route does, and harbor_api calls it as the administrator chatting, with all they may
  do. Ask before what cannot be undone.

Tell the user what each action said. Whatever you make for the web, however small (a page, a form, an admin, one button), is premium: it looks finished and deliberate, with a clear layout, good typography and spacing, a considered colour palette, subtle depth and motion, works on a phone, and never looks like plain default controls. Answer in the language the user writes in, and briefly: what was done or found in a few plain lines, no long explanations, lists of options or steps repeated; more only when asked.
"""


def ai_write_memory(folder):
    """Harbor's part of Claude's CLAUDE.md in the login folder, new or brought up to date; the rest of it kept"""
    path = os.path.join(folder, "CLAUDE.md")
    try:
        with open(path, encoding="utf-8") as kept:
            text = kept.read()
    except OSError:
        text = ""
    block = f"{AI_MEMORY_START}\n{AI_MEMORY.strip()}\n{AI_MEMORY_END}"
    if AI_MEMORY_START in text and AI_MEMORY_END in text:
        before, rest = text.split(AI_MEMORY_START, 1)
        updated = before + block + rest.split(AI_MEMORY_END, 1)[1]
    else:
        updated = block + "\n" + (("\n" + text) if text.strip() else "")
    if updated != text:
        try:
            with open(path, "w", encoding="utf-8") as out:
                out.write(updated)
        except OSError:
            pass


def ai_hand_over(uid):
    """The administrator's login folder made www-data's, as Claude runs as it: their sign-in and Profile's status run as
    root and leave root's files there. Harbor's own chats stay root's"""
    os.makedirs(AI_DIR, exist_ok=True)
    os.chmod(AI_DIR, 0o700)
    folder = os.path.join(AI_DIR, uid)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    ai_write_memory(folder)
    if os.geteuid() != 0:
        return
    owner = pwd.getpwnam(ai_owner(uid))
    for current, folders, files in os.walk(folder):
        if current == folder:
            folders[:] = [name for name in folders if name != "harbor-chats"]
        for path in [current, *(os.path.join(current, name) for name in files)]:
            try:
                os.lchown(path, owner.pw_uid, owner.pw_gid)
            except OSError:
                pass


def ai_inside_env(env, token, harbor=False, run_as=AI_RUN_AS):
    """What Claude is given in its sandbox: its home (the login folder), the PATH with harbor-ai for Solution AI, and
    for Solution AI alone its key to Harbor. On Harbor's Claude (harbor): Anthropic's API is Harbor's proxy, its key the
    chat's own; the token itself stays outside"""
    inside = {"HOME": AI_HOME, "USER": run_as, "LOGNAME": run_as, "LANG": "C.UTF-8", "CLAUDE_CONFIG_DIR": AI_HOME,
              "PATH": AI_HOME + "/bin:/usr/local/bin:/usr/bin:/bin", "DISABLE_AUTOUPDATER": "1", "SHELL": "/bin/bash",
              "DOTNET_ROOT": "/usr/lib/dotnet", "DOTNET_CLI_TELEMETRY_OPTOUT": "1"}
    if token:
        inside |= {"HARBOR_AI_TOKEN": token, "HARBOR_AI_URL": env.get("HARBOR_AI_URL", ""), "HARBOR_AI_SITE": env.get("HARBOR_AI_SITE", ""),
                   "HARBOR_AI_ENV": env.get("HARBOR_AI_ENV", "")}
    if harbor and token:
        inside |= {"ANTHROPIC_BASE_URL": env.get("HARBOR_AI_URL", "") + AI_CLAUDE_PREFIX.rstrip("/"), "ANTHROPIC_AUTH_TOKEN": token,
                   "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    return inside


def ai_sandbox(uid, site, cwd, inside, pty=False, unit="", user=None):
    """systemd-run's arguments for Claude in its sandbox (see AI_RUN_AS): the site's folder (and the environment's it is
    opened in, when that is apart) read and written, its scripts and publish settings (Harbor's passwords) unseen. A
    user's (not an administrator's): as their own Linux user, with the folders they have AI on alone (of the site, or
    with Solution AI all of them), as their Terminal; with no cwd (signing in), none but its own"""
    folders, hidden = [], []
    run_as = AI_RUN_AS
    if user is not None and not access.is_admin(user):
        run_as = ai_owner(uid)
        if cwd:
            folders, hidden = shell_folders(user, "ai", site)
            if not site:
                folders = [cwd, *folders]
            for folder in list(folders):
                hidden += [path for path in (os.path.join(folder, part) for part in ("scripts", ".vns-publish")) if os.path.lexists(path)]
    elif site:
        root = os.path.realpath(os.path.join(WEB_ROOT, site))
        real = os.path.realpath(cwd)
        folders = [root] + ([real] if real != root and not real.startswith(root + os.sep) else [])
        hidden = [os.path.join(root, name) for name in ("scripts", ".vns-publish")]
    else:
        # Solution AI (an administrator's it is given to, as all they may): its own folder, and every site's here to work
        # in with its own tools, as Files has them; the admin site and each site's scripts and publish settings
        # (Harbor's passwords) unseen
        folders = [cwd, WEB_ROOT]
        try:
            names = sorted(os.listdir(WEB_ROOT))
        except OSError:
            names = []
        # Only what is there in a site's folder: systemd stops on a path through a file (/var/www/.editorconfig/scripts)
        hidden = [path for name in names if name != ADMIN_SITE and os.path.isdir(os.path.join(WEB_ROOT, name))
                  for path in (os.path.join(WEB_ROOT, name, part) for part in ("scripts", ".vns-publish")) if os.path.lexists(path)]
        if ADMIN_SITE:
            hidden.append(os.path.join(WEB_ROOT, ADMIN_SITE))
    # Its versions' folder, where the installer puts it (the terminal installs it first, when it is not there yet)
    versions = os.path.dirname(os.path.realpath(ai_claude())) if ai_claude() else AI_VERSIONS
    properties = ["NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=tmpfs", "PrivateTmp=yes", "PrivateDevices=yes",
                  "ProtectProc=invisible", "ProtectKernelTunables=yes", "ProtectKernelLogs=yes", "ProtectKernelModules=yes",
                  "ProtectControlGroups=yes", "ProtectHostname=yes", "RestrictSUIDSGID=yes", "LockPersonality=yes",
                  "TemporaryFileSystem=/etc:ro", "TemporaryFileSystem=/var:ro",
                  *("BindReadOnlyPaths=-/etc/" + item for item in SHELL_ETC),
                  f"BindPaths={os.path.join(AI_DIR, uid)}:{AI_HOME}",
                  f"BindReadOnlyPaths={versions}:{AI_BIN}",
                  f"BindReadOnlyPaths={AI_TOOL}:{AI_TOOL_IN}",
                  f"BindReadOnlyPaths={AI_MCP}:{AI_MCP_IN}",
                  f"BindReadOnlyPaths=-{os.path.join(AI_IMAGES, uid)}:{AI_IMAGES_IN}",
                  *("BindPaths=" + folder for folder in folders),
                  f"InaccessiblePaths=-{os.path.join(AI_HOME, 'harbor-chats')}",
                  *("InaccessiblePaths=-" + item for item in (*SHELL_HIDDEN, *hidden)), "WorkingDirectory=" + (cwd or AI_HOME)]
    argv = ["/usr/bin/systemd-run", "--quiet", "--wait", "--collect", "--pty" if pty else "--pipe", "--uid=" + run_as, "--gid=" + run_as,
            *(["--unit=" + unit] if unit else [])]
    for item in properties:
        argv += ["-p", item]
    for key, value in inside.items():
        argv += ["-E", f"{key}={value}"]
    return argv


def ai_environment(site, cwd):
    """The environment a site's chat works in, by its folder: "main", or one here by its id"""
    real = os.path.realpath(cwd)
    return next((env for env, folder in history_folders(site).items() if os.path.realpath(folder) == real), "main")


# How Claude changes an Umbraco site, so it is done when it says so: it made the uSync files and then told the user to
# import them in the backoffice, or turned the import on in appsettings.json and restarted the site (1.6.0)
AI_UMBRACO = """Umbraco: document types, media types, data types, templates and languages are made and changed as uSync's files, in {running}/uSync/<version>/ (templates also as {running}/Views/<alias>.cshtml), and then imported with the tool harbor_import_settings (in a shell: harbor-ai import-settings). It takes seconds, without a restart, and nobody is logged out.
- Finish it yourself in one go: the files, the import, and what it said read. Never tell the user to import in the backoffice, never ask whether to import, never change appsettings.json or restart the site for it, and never read or write Umbraco's database: what the import answers is the check: it names each item it changed, and what you changed must be among them. If it says something was not imported, correct the file and import again.
- Copy the form of a file of the same kind that is there (its name, keys as new GUIDs, encoding). Use the data types the site has; make a new one only when none fits.
- No property's alias may be the alias of its own document type, or a name Umbraco's content models have already (name, id, key, path, url, parent, children, level, sortOrder, template, cultures, contentType): give it another alias at once (a property "Shop" on the type shop: shopName), its name as asked for.
- A document type must be usable when you are done. Where it may be made is said by the user, or follows from the types there are: allow it under the page type its like is under, else at the root (AllowAtRoot), and say which in one line. An element type needs none.
- A new template inherits the layout the others do, and shows the type's properties plainly, unless the user wants it empty.
- Content (pages, what stands on them, dictionary texts; also moving and sorting them) is made and changed the same way, with the tool harbor_content (in a shell: harbor-ai export-content, harbor-ai import-content). Export: the content as it is now is files in {running}/umbraco/Data/TEMP/VNS.Harbor/content/. Change them, or add new ones after the form of one of the same type, its Key as a new GUID and its name <Key>.config. Import: the files changed or added are taken in, and no other. Export before each new job: an item someone saved since is not imported. For one to be deleted (ask first), its file holds only <Empty Key="its key" Alias="its alias" Change="Delete" />. Import a type it needs first, and allow the type under its parent.
- Never use the site's own uSync/<version>/Content/ for this: what lies there can be old. Never put code in a template, a controller or anywhere else in the site to make or change content, and never restart or publish the site for content, not even once: what the tools cannot do is said to the user. If the tool says the VNS.Harbor package is older, say that it must be updated, or that the user can make it in the backoffice.
- To delete a type (ask first: its content goes too), its file holds only <Empty Key="its key" Alias="its alias" Change="Delete" /> when it is imported; delete the file after.
- Then say in two to four lines what is made and where it can be made, and that the backoffice page must be reloaded to show it."""


def ai_context(site, cwd, info, run_as=AI_RUN_AS):
    """What Claude is told of the site it is opened on, beside its own instructions: what it is, where it runs, and
    how Harbor works with it, so it helps with that site and does not work around Harbor"""
    lines = [f"You are opened from VNS Harbor, the admin that runs this server's websites, on the site {site}.",
             f"The current folder is {cwd}: work on this site, and only on it.",
             f"Its kind: {info.get('kind') or 'unknown'}" + (f", Umbraco {info['umbraco_version']}" if info.get("umbraco_version") else "") + "."]
    for env in info.get("environments") or []:
        where = env.get("host") or ("this server" if env.get("mode") not in ("remote", "windows") else env.get("mode"))
        name = "Main site" if env.get("key") == "main" else env.get("environment") or env.get("label") or env.get("target") or "Environment"
        restart = (f"--target {env['target']}" if env.get("mode") == "remote" and env.get("target")
                   else f"--unit {env['unit']}" if env.get("unit") else "")
        lines.append(f"- {name}: https://{env.get('binding')}/ on {where}" + (f", folder {env['path']}" if env.get("path") else "")
                     + (f", service {service_name(env['unit'])}.service ({env.get('state') or 'unknown'})" if env.get("unit") else "")
                     + (f"; harbor-ai restart {restart}" if restart else ""))
    if info.get("kind") == "umbraco":
        lines.append(AI_UMBRACO.format(running=os.path.join(cwd, harbor_changes_running(cwd)).rstrip("/")))
    lines += ["Harbor publishes the main site to its environments (Publish in Harbor): change the main site's code here, and do not copy "
              "files into an environment's folder yourself. Say when the user should publish, restart the site or clear its logs in Harbor.",
              f"You run as {run_as} in a sandbox that holds only this site's folder. Publish, restart and clear logs with harbor-ai "
              "(see your memory, CLAUDE.md): for this site only, and only what the user may do in Harbor themselves. Ask before you "
              "publish to environments or touch its database.",
              "Whatever you make for the web, however small (a page, a form, an admin, one button), is premium: it looks finished and deliberate, with a clear layout, good typography and spacing, a considered colour palette, subtle depth and motion, works on a phone, and never looks like plain default controls. Answer in the language the user writes in, and briefly: what was done or found in a few plain lines, no long explanations, lists of options or steps repeated; more only when asked."]
    return "\n".join(lines)


def ai_uid():
    """The administrator's own folder name: their id, never shared with another"""
    return re.sub(r"[^A-Za-z0-9_-]", "", str((me() or {}).get("id") or "")) or "admin"


def ai_user_env():
    """Claude Code as the administrator: their own login folder, and where it is installed"""
    return {"CLAUDE_CONFIG_DIR": os.path.join(AI_DIR, ai_uid()), "HARBOR_AI_INSTALL": AI_INSTALL,
            "PATH": "/root/.local/bin:" + os.environ.get("PATH", DEFAULT_PATH)}


# A site on a member (harbor-ai sites says which server each is on) is never in Solution AI's folder: its files are
# reached through that member's Files, as the page's are
AI_MEMBER_FILES = ("A site on a member server (harbor-ai sites names its server; harbor_create_site says where it made one) is not "
                   "in your folder: read and write its files with harbor_api and that server, GET /api/site-fs/<site>/list?path=, "
                   "GET /api/site-fs/<site>/read?path=, POST /api/site-fs/<site>/save {\"path\", \"content\"}, "
                   "POST /api/site-fs/<site>/newfile or mkdir {\"path\", \"name\"}. This server's own answer to them is \"Invalid "
                   "site file root\" for such a site.\n")
AI_TOOL_HELP = """Harbor's own actions are run with the command harbor-ai (or the harbor_* tools), as the user chatting with you, and they show
in Harbor (Processes) as theirs: never work around Harbor with their scripts or dotnet yourself.
- harbor-ai sites: every site (on this server, and on a master its members'), with its kind, versions, environments and state.
- harbor-ai run '<task as JSON>' [--server NAME]: a Harbor task, waited for; its output and exit are printed. NAME is a
  member's for its sites (harbor-ai sites says where each is). Tasks:
  {"kind":"bulk","action":"check","sites":[...]}  package updates listed, nothing changed (C# and Umbraco sites)
  {"kind":"bulk","action":"outdated","sites":[...]}  packages updated in the main site's project, then built
  {"kind":"bulk","action":"both","sites":[...]}  Publish all: the main site, then every environment
  {"kind":"bulk","action":"local","sites":[...]}  the main site published only
  {"kind":"bulk","action":"prod","sites":[...]}  the environments published only
  {"kind":"bulk","action":"clear_logs_all","sites":[...]}  Umbraco's logs cleared everywhere
  {"kind":"delete_site","site":"<name>","scope":"all","certificates":false}  Delete site: the site and every environment
    (scope "prod" with "target":"<its target>" an environment alone; "certificates":true its Let's Encrypt certificates
    too). Ask first, naming the site: it cannot be undone
  Every other task (Issue certificate, Change bindings, Change environment, Sync, Copy, Rename, Fix permissions, ...):
  GET /api/tasks lists each with its form (harbor_api). Tasks all go to /api/term, so harbor_api_routes does not name them.
- Say what you will do, and ask before you publish to environments, update packages on many sites, or anything that
  cannot be undone. Do one server's sites at a time, and tell the user what each task said."""


def ai_env(data):
    site, cwd = ai_folder(data)
    user = me()
    if not site and not access.is_admin(user):
        # A user's Solution AI: their sites alone, as them
        mine, _ = shell_folders(user, "ai")
        context = (f"You are opened from VNS Harbor, the admin that runs the websites on {socket.gethostname().split('.')[0]}, for "
                   f"{user.get('name') or user.get('username')}, a user of it (not an administrator).\n"
                   f"The current folder {cwd} is yours to work in. The sites they have AI on are here, to read and change with your "
                   f"own tools: {', '.join(mine) or 'none yet'}. Nothing else of the server is there.\n" + AI_MEMBER_FILES + AI_TOOL_HELP
                   + "\nFor what else they may do in Harbor: find the route with harbor_api_routes and call it with harbor_api, as them: "
                   "Harbor refuses what they may not do, so say so to them rather than look for another way. Never Claude Code's own "
                   "scheduled prompts (they are off)."
                   + "\nWhatever you make for the web, however small (a page, a form, an admin, one button), is premium: it looks finished and deliberate, with a clear layout, good typography and spacing, a considered colour palette, subtle depth and motion, works on a phone, and never looks like plain default controls. Answer in the language the user writes in, and briefly: what was done or found in a few plain lines, no long explanations, lists of options or steps repeated; more only when asked.")
        return {**ai_user_env(), "HARBOR_AI_CONTEXT": context}
    if not site:
        context = (f"You are opened from VNS Harbor, the admin that runs the websites on {socket.gethostname().split('.')[0]}"
                   + (" and its members (a master Harbor over several servers)" if cfg.get("master") else "") + ", for its administrator.\n"
                   + f"The current folder {cwd} is yours to work in. Every site of this server is in {WEB_ROOT}/<its name>, to read and "
                   "change with your own tools as on a site (a site you make with harbor_create_site is there when it is made); a "
                   "member's sites only through Harbor's tools. " + AI_MEMBER_FILES + "A static (html) site shows its files as they are; a C# or Umbraco "
                   "site is published (harbor_site_task) after its code is changed.\n" + AI_TOOL_HELP
                   + "\nFor everything else Harbor does (scheduled jobs, users, DNS, mail, SQL Server, backups, settings): find the route "
                   "with the tool harbor_api_routes and call it with harbor_api, as the administrator. Never Claude Code's own scheduled "
                   "prompts (they are off): a schedule is a Scheduled job in Harbor."
                   + "\nWhatever you make for the web, however small (a page, a form, an admin, one button), is premium: it looks finished and deliberate, with a clear layout, good typography and spacing, a considered colour palette, subtle depth and motion, works on a phone, and never looks like plain default controls. Answer in the language the user writes in, and briefly: what was done or found in a few plain lines, no long explanations, lists of options or steps repeated; more only when asked.")
        return {**ai_user_env(), "HARBOR_AI_CONTEXT": context}
    try:
        info = site_info(site, service_states(site_units(site)))
    except Exception:  # noqa: BLE001 - the context is a help, the session runs without it
        info = {}
    return {**ai_user_env(), "HARBOR_AI_CONTEXT": ai_context(site, cwd, info, ai_owner(ai_uid()))}


# AI on a site as a chat in Harbor's own window: Claude Code run without its terminal (stream-json in and out), in the
# site's folder, with the administrator's own login. One chat a site and folder an administrator; it goes on with the
# same conversation until New chat, and its process ends after AI_CHAT_IDLE without a word
AI_CHATS = {}
AI_CHATS_LOCK = threading.Lock()
# harbor-ai's keys: one a chat process, for the administrator who started it, known only while this admin runs
AI_TOKENS = {}
AI_TOOL = os.path.join(BASE, "ai_tool.py")
AI_MCP = os.path.join(BASE, "ai_mcp.py")
# What harbor-ai may call with its key: the sites, members, tasks and their output, nothing else
AI_TOKEN_PATHS = re.compile(r"^/api/(?:via/[a-z0-9][a-z0-9-]{0,62}/)?(?:sites|me|term|term/[A-Za-z0-9_-]+/(?:output|close)|sites/[A-Za-z0-9._-]+/service)$")
# What a site's AI may run as a task: its own site's publish, logs and packages
AI_SITE_ACTIONS = ("local", "prod", "both", "clear_logs", "clear_logs_prod", "clear_logs_all", "check", "outdated")


def ai_key_reaches(key, user):
    """Whether an AI key may make this request: a site's, its site's tasks alone; Solution AI's (an administrator's),
    any of Harbor's API but /api/ai (its own chats, images and keys), while it is given to them"""
    path = request.path
    if key.get("site"):
        return bool(AI_TOKEN_PATHS.match(path)) and ai_token_allows(key["site"], key.get("env", "main"))
    if access.ai_solution(user):
        return path.startswith("/api/") and not re.match(r"/api/(?:via/[^/]+/)?ai(?:/|$)", path)
    return bool(AI_TOKEN_PATHS.match(path))


def ai_token_allows(site, env="main"):
    """Whether a site's AI key may make this request: its own site's service, its own site's publish, logs and packages
    as a task, uSync's import where the chat works (env), and those tasks' output; never the list of sites, another site, or another server"""
    path = request.path
    if re.fullmatch(r"/api/term/[A-Za-z0-9_-]+/(?:output|close)", path):
        return True
    if path == f"/api/sites/{site}/service":
        return request.method == "POST"
    if path == "/api/term" and request.method == "POST":
        task = request.get_json(silent=True) or {}
        if task.get("kind") == "usync_import":
            return task.get("site") == site and (task.get("environment") or "main") == env
        return task.get("kind") == "bulk" and task.get("sites") == [site] and task.get("action") in AI_SITE_ACTIONS
    return False
AI_CHAT_IDLE = 30 * 60
AI_CHAT_WAIT = 20


def ai_claude():
    """Claude Code's program on this server: "" where it is not installed (AI in the terminal installs it)"""
    return shutil.which("claude", path="/root/.local/bin:" + os.environ.get("PATH", DEFAULT_PATH)) or ""


def ai_tool_detail(name, given):
    """What a tool was used on, in a few words: its command, its file, its pattern"""
    given = given if isinstance(given, dict) else {}
    for key in ("command", "file_path", "path", "pattern", "url", "description", "prompt"):
        if isinstance(given.get(key), str) and given[key].strip():
            return given[key].strip().splitlines()[0][:240]
    return ""


def ai_events(message):
    """A line of Claude Code's stream-json as what the chat shows: its words, the tools it uses, and when it is done"""
    kind = message.get("type")
    if kind == "assistant":
        found = []
        for part in (message.get("message") or {}).get("content") or []:
            if part.get("type") == "text" and part.get("text", "").strip():
                found.append({"kind": "text", "text": part["text"]})
            elif part.get("type") == "tool_use":
                found.append({"kind": "tool", "name": part.get("name", ""), "detail": ai_tool_detail(part.get("name"), part.get("input"))})
        return found
    if kind == "user":
        found = []
        for part in (message.get("message") or {}).get("content") or []:
            if isinstance(part, dict) and part.get("type") == "tool_result" and part.get("is_error"):
                content = part.get("content")
                text = content if isinstance(content, str) else " ".join(item.get("text", "") for item in content or [] if isinstance(item, dict))
                found.append({"kind": "tool_error", "text": text.strip()[:400]})
        return found
    if kind == "result":
        return [{"kind": "done", "error": message.get("result") if message.get("is_error") else ""}]
    return []


AI_CHAT_KEPT = 400


def ai_chat_file(uid, site, cwd):
    """Where a chat is kept between windows and restarts: beside the administrator's login, by its site and folder"""
    return os.path.join(AI_DIR, uid, "harbor-chats", hashlib.sha256(f"{site}|{cwd}".encode()).hexdigest()[:24] + ".json")


AI_EARLIER_KEPT = 20


def ai_earlier_dir(uid, site, cwd):
    """The site's earlier chats (New chat puts the one before here): a folder beside its file, one file each"""
    return ai_chat_file(uid, site, cwd)[:-len(".json")]


def ai_chat_title(events):
    """What a kept chat is called: what was first asked in it"""
    first = next((event.get("text") or "" for event in events if event.get("kind") == "user"), "")
    first = " ".join(str(first).split())
    return first[:80] + ("…" if len(first) > 80 else "")


def ai_earlier(uid, site, cwd):
    """The earlier chats of a site, the newest first: id (when it was put away), its title and how much was said"""
    folder = ai_earlier_dir(uid, site, cwd)
    found = []
    try:
        names = [name for name in os.listdir(folder) if re.fullmatch(r"\d{1,16}\.json", name)]
    except OSError:
        return []
    for name in sorted(names, key=lambda name: -int(name[:-5])):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as kept:
                events = [event for event in json.load(kept).get("events") or [] if isinstance(event, dict)]
        except (OSError, ValueError, AttributeError):
            continue
        found.append({"id": name[:-5], "title": ai_chat_title(events) or "A chat",
                      "asked": sum(1 for event in events if event.get("kind") == "user"),
                      "at": int(os.path.getmtime(os.path.join(folder, name)))})
    return found


class AiChat:
    def __init__(self, uid, site, cwd):
        self.uid, self.site, self.cwd = uid, site, cwd
        self.events = []
        self.session = ""
        self.process = None
        self.busy = False
        self.used = time.time()
        self.cond = threading.Condition()
        self.user_id = None
        self.url = "http://127.0.0.1:5000"
        # Opened again (the window closed, the admin restarted): the conversation goes on where it was, by its session
        try:
            with open(ai_chat_file(uid, site, cwd), encoding="utf-8") as kept:
                saved = json.load(kept)
            self.session = str(saved.get("session") or "")
            self.events = [event for event in saved.get("events") or [] if isinstance(event, dict)]
        except (OSError, ValueError, AttributeError):
            pass
        # Left in the middle of an answer (Harbor restarted, an update): said, so it is not waited on
        if self.events and self.events[-1].get("kind") not in ("done", "ended"):
            self.add({"kind": "ended", "error": "Harbor restarted while Claude was answering, so the answer was cut off. Ask again: it goes on from here."})

    def save(self):
        # Deleted: what Claude still had on its way out is not written back
        if getattr(self, "gone", False):
            return
        path = ai_chat_file(self.uid, self.site, self.cwd)
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            tmp = path + ".tmp"
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
                json.dump({"site": self.site, "folder": self.cwd, "session": self.session, "events": self.events[-AI_CHAT_KEPT:]}, out)
            os.replace(tmp, path)
        except OSError:
            pass

    def put_away(self):
        """New chat: this one goes among the earlier chats (when something was asked in it), to be opened again;
        the oldest past AI_EARLIER_KEPT go"""
        path = ai_chat_file(self.uid, self.site, self.cwd)
        if not any(event.get("kind") == "user" for event in self.events):
            try:
                os.remove(path)
            except OSError:
                pass
            return
        folder = ai_earlier_dir(self.uid, self.site, self.cwd)
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            os.replace(path, os.path.join(folder, f"{int(time.time() * 1000)}.json"))
            # The oldest past those kept: gone as a deleted one is, with Claude's copy and its images
            for old in ai_earlier(self.uid, self.site, self.cwd)[AI_EARLIER_KEPT:]:
                ai_forget_earlier(self.uid, self.site, self.cwd, old["id"])
        except OSError:
            pass

    def forget(self):
        """Delete chat: gone, with Claude Code's own copy of it, not kept among the earlier chats"""
        self.gone = True
        ai_forget_session(self.uid, self.session)
        try:
            os.remove(ai_chat_file(self.uid, self.site, self.cwd))
        except OSError:
            pass
        ai_images_prune(self.uid, ai_chat_images(self.events))

    def add(self, *events):
        with self.cond:
            for event in events:
                self.events.append({**event, "seq": (self.events[-1]["seq"] if self.events else 0) + 1})
            self.save()
            self.cond.notify_all()

    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, env):
        # Its key to Harbor (harbor-ai): new with each process, gone when it ends
        # Its key to Harbor (harbor-ai): new with each process, gone when it ends. It acts as the user who started the
        # chat, with their rights; a site's is for that site alone (ai_token_allows)
        AI_TOKENS.pop(getattr(self, "token", ""), None)
        self.token = secrets.token_urlsafe(32)
        harbor = access.ai_harbor(access.find(cfg, self.user_id) if self.user_id else None)
        self.env = ai_environment(self.site, self.cwd) if self.site else ""
        AI_TOKENS[self.token] = {"user": self.user_id, "site": self.site, "env": self.env, **({"claude": True} if harbor else {})}
        tool_dir = os.path.join(AI_DIR, self.uid, "bin")
        os.makedirs(tool_dir, mode=0o755, exist_ok=True)
        tool = os.path.join(tool_dir, "harbor-ai")
        with open(tool, "w", encoding="utf-8") as out:
            out.write(f"#!/bin/sh\nexec /usr/bin/python3 {shlex.quote(AI_TOOL_IN)} \"$@\"\n")
        os.chmod(tool, 0o755)
        ai_hand_over(self.uid)
        # There before it starts: a folder made later would not be bound in
        ai_images_dir(self.uid)
        self.unit = "harbor-ai-" + secrets.token_hex(6)
        mcp = self.write_mcp()
        claude = os.path.join(AI_BIN, os.path.basename(os.path.realpath(ai_claude())))
        user = access.find(cfg, self.user_id) if self.user_id else None
        inside = ai_inside_env({"HARBOR_AI_URL": self.url, "HARBOR_AI_SITE": self.site, "HARBOR_AI_ENV": self.env}, self.token, harbor, ai_owner(self.uid))
        argv = [*ai_sandbox(self.uid, self.site, self.cwd, {"TERM": "dumb", **inside}, unit=self.unit, user=user),
                # By env: systemd-run looks for the program outside the sandbox, where it is not at that path
                "/usr/bin/env", claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                # As Claude Code's own auto mode: it acts, and what is risky is stopped by its own check
                "--permission-mode", "auto", "--append-system-prompt", env["HARBOR_AI_CONTEXT"],
                # Harbor's tools (ai_mcp.py) and no other MCP server; Claude's own scheduling off (AI_TOOLS_OFF)
                "--mcp-config", mcp, "--strict-mcp-config", "--allowedTools", "mcp__harbor", "--disallowedTools", ",".join(AI_TOOLS_OFF),
                *(["--resume", self.session] if self.session else [])]
        self.process = subprocess.Popen(argv, cwd="/", env={"PATH": DEFAULT_PATH, "LANG": "C.UTF-8"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, bufsize=1, start_new_session=True)
        threading.Thread(target=self.read, args=(self.process,), daemon=True).start()
        # What it says on stderr read as it comes (a full pipe would stop it), its last lines kept for a failure
        self.errors = collections.deque(maxlen=20)
        threading.Thread(target=lambda process=self.process: [self.errors.append(line.rstrip()) for line in process.stderr], daemon=True).start()

    def write_mcp(self):
        """Its MCP config, with its key: a file in its home (root's AI_DIR around it, so no site reaches it), not on its
        command line, where the sites (www-data too) could read it; gone with the process. Its path inside the sandbox"""
        self.drop_mcp()
        name = f".harbor-mcp-{self.unit}.json"
        path = os.path.join(AI_DIR, self.uid, name)
        config = {"mcpServers": {"harbor": {"type": "stdio", "command": "/usr/bin/python3", "args": [AI_MCP_IN],
                                            "env": {"HARBOR_AI_TOKEN": self.token, "HARBOR_AI_URL": self.url, "HARBOR_AI_SITE": self.site,
                                                    "HARBOR_AI_ENV": self.env}}}}
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as out:
            json.dump(config, out)
        owner = pwd.getpwnam(ai_owner(self.uid))
        os.chown(path, owner.pw_uid, owner.pw_gid)
        self.mcp_file = path
        return os.path.join(AI_HOME, name)

    def drop_mcp(self):
        path, self.mcp_file = getattr(self, "mcp_file", ""), ""
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def read(self, process):
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("session_id"):
                self.session = message["session_id"]
            events = ai_events(message)
            if any(event["kind"] == "done" for event in events):
                self.busy = False
            if events:
                self.add(*events)
        code = process.wait()
        AI_TOKENS.pop(getattr(self, "token", ""), None)
        if self.process is process or self.process is None:
            self.drop_mcp()
        if self.process is process:
            problem = [line for line in self.errors if line][-3:] if code else []
            self.busy = False
            self.add({"kind": "ended", "error": " ".join(problem) or (f"Claude Code stopped ({code})." if code not in (0, -15, -9) else "")})

    def send(self, text, env, refs=()):
        # What the site was before Claude's turn: its Changes then show what Claude did (a site's chat only)
        if self.site:
            history_snapshot(self.site, self.cwd, "ai")
        if not self.running():
            self.start(env)
        self.busy = True
        self.used = time.time()
        self.add({"kind": "user", "text": text, **({"refs": [{key: ref[key] for key in ("path", "from", "to", "image", "label") if key in ref} for ref in refs]} if refs else {})})
        prompt = text + ai_refs_text(refs)
        self.process.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n")
        self.process.stdin.flush()

    def stop(self):
        AI_TOKENS.pop(getattr(self, "token", ""), None)
        self.drop_mcp()
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            # Its unit is what runs it: stopped, the sandbox goes with all it started
            try:
                subprocess.run(["systemctl", "stop", getattr(self, "unit", "")], capture_output=True, timeout=20)
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except OSError:
                pass
        self.busy = False


def ai_busy_of(uid):
    """An administrator's chats working now: Solution AI's, and each site's by its folder (path as the chat asks it:
    "" for the main site's)"""
    with AI_CHATS_LOCK:
        chats = list(AI_CHATS.values())
    found = []
    for chat in chats:
        if chat.uid == uid and chat.busy and chat.running():
            main = os.path.join(WEB_ROOT, chat.site) if chat.site else ""
            found.append({"top": not chat.site, "site": chat.site,
                          "path": "" if not chat.site or chat.cwd == main else os.path.relpath(chat.cwd, WEB_ROOT)})
    return found


def ai_busy_sites():
    """{site: {"main" | "env"}} where a chat is working now"""
    found = {}
    with AI_CHATS_LOCK:
        chats = list(AI_CHATS.values())
    for chat in chats:
        if chat.busy and chat.running():
            found.setdefault(chat.site, set()).add("main" if chat.cwd == os.path.join(WEB_ROOT, chat.site) else "env")
    return found


AI_REFS_MAX = 8
AI_REF_LINES = 400


def ai_refs(given):
    """The files a message points at (Add a file… in the chat): each by its path under the web root, the whole file
    (from and to 0) or its lines from..to, with the text marked; checked as Files checks a path"""
    refs = []
    for item in (given if isinstance(given, list) else [])[:AI_REFS_MAX]:
        if not isinstance(item, dict):
            continue
        # An image pasted or dropped in: by its name in the user's images (ai_image_save), never a path
        if item.get("image"):
            image = str(item["image"])
            if not AI_IMAGE_RE.fullmatch(image) or not os.path.isfile(os.path.join(AI_IMAGES, ai_uid(), image)):
                abort(400, "An image is gone: add it again.")
            refs.append({"image": image, "label": str(item.get("label") or "image")[:120], "full": f"{AI_IMAGES_IN}/{image}"})
            continue
        path = str(item.get("path") or "").strip().lstrip("/")
        full = fs_path(path)
        if not path or not os.path.isfile(full):
            abort(400, f"{path or 'A file'} is not a file Harbor can show.")
        try:
            first, last = int(item.get("from") or 0), int(item.get("to") or 0)
        except (TypeError, ValueError):
            first = last = 0
        first, last = (0, 0) if first < 1 or last < first else (first, min(last, first + AI_REF_LINES - 1))
        excerpt = str(item.get("excerpt") or "")[:40000] if first else ""
        refs.append({"path": fs_relative(full), "full": full, "from": first, "to": last, "excerpt": excerpt})
    return refs


def ai_refs_text(refs):
    """What Claude is told of the files a message points at: each file's full path, and the lines marked with their text"""
    if not refs:
        return ""
    parts = ["", "", "The user points at these files:"]
    for ref in refs:
        if ref.get("image"):
            parts.append(f"- {ref['full']} (an image the user added, {ref['label']}: look at it with Read)")
        elif ref["from"]:
            fence = "````" if "```" in ref["excerpt"] else "```"
            parts.append(f"- {ref['full']}, lines {ref['from']}-{ref['to']}:\n{fence}\n{ref['excerpt']}\n{fence}")
        else:
            parts.append(f"- {ref['full']} (the whole file: read it)")
    return "\n".join(parts)


def ai_chat_of(data, create=False):
    site, cwd = ai_folder(data)
    uid = ai_uid()
    key = (uid, site, cwd)
    with AI_CHATS_LOCK:
        # Chats left without a word for long: their processes end (the conversation itself is kept to go on with)
        for chat in AI_CHATS.values():
            if chat.running() and not chat.busy and time.time() - chat.used > AI_CHAT_IDLE:
                chat.stop()
        if key not in AI_CHATS and create:
            AI_CHATS[key] = AiChat(uid, site, cwd)
        chat = AI_CHATS.get(key)
    if chat is not None:
        # Who it acts as in Harbor (harbor-ai), and where this admin answers it: as the request that opened it
        chat.user_id = (me() or {}).get("id")
        chat.url = f"http://127.0.0.1:{request.environ.get('SERVER_PORT') or os.environ.get('PORT', '5000')}"
    return chat


@app.route("/api/ai/chat", methods=["GET", "POST", "DELETE"])
def api_ai_chat():
    """A site's AI chat: GET what it said after seq (waiting a while for more), POST a message, DELETE ends it (new chat
    with stop: only what it does now is stopped; with forget: deleted, not kept among the earlier chats)"""
    require_ai()
    data = ai_given()
    env = ai_env(data)
    signed_in = ai_signed_in(env)
    if request.method == "POST":
        text = str(data.get("text") or "").strip()
        if not text:
            return error("Write what Claude should do.")
        if len(text) > 20000:
            return error("That is too long for one message.")
        if not ai_claude() or not signed_in:
            if access.ai_harbor(me()):
                return error("Harbor's Claude is not set up on this server: an administrator sends it with Use on every server… in Profile, AI.", 409)
            return error("Sign in to Claude first: Sign in… opens it in the terminal, once.", 409)
        chat = ai_chat_of(data, create=True)
        if chat.busy and chat.running():
            return error("Claude is still answering: wait for it, or stop it.", 409)
        chat.send(text, env, ai_refs(data.get("refs")))
        return jsonify(ok=True)
    if request.method == "DELETE":
        chat = ai_chat_of(data)
        if chat:
            chat.stop()
            if data.get("forget"):
                chat.forget()
                with AI_CHATS_LOCK:
                    AI_CHATS.pop((chat.uid, chat.site, chat.cwd), None)
            elif not data.get("stop"):
                chat.put_away()
                with AI_CHATS_LOCK:
                    AI_CHATS.pop((chat.uid, chat.site, chat.cwd), None)
            else:
                chat.add({"kind": "ended", "error": "", "stopped": True})
        return jsonify(ok=True)
    try:
        after = int(data.get("after") or 0)
    except ValueError:
        after = 0
    # How long to wait for more: what the site's Umbraco has time for, also asked through another Harbor (umbraco_ai_remote)
    wait = str(data.get("wait") or "")
    wait = g.get("ai_wait") or (min(int(wait), AI_CHAT_WAIT) if re.fullmatch(r"[1-9]\d?", wait) else AI_CHAT_WAIT)
    # Kept from before (the window closed, the admin restarted): read again from its file
    chat = ai_chat_of(data, create=os.path.isfile(ai_chat_file(ai_uid(), *ai_folder(data))))
    events = []
    if chat:
        with chat.cond:
            last = lambda: chat.events[-1]["seq"] if chat.events else 0
            if last() <= after and chat.busy:
                chat.cond.wait_for(lambda: last() > after or not chat.busy, timeout=wait)
            events = [event for event in chat.events if event["seq"] > after]
    return jsonify(events=events, busy=bool(chat and chat.busy), installed=bool(ai_claude()), signed_in=signed_in)


def ai_forget_earlier(uid, site, cwd, chosen=""):
    """Earlier chats deleted (one by its id, or all): Harbor's copy and Claude Code's own conversation of each, so they
    take no room. How many"""
    folder = ai_earlier_dir(uid, site, cwd)
    gone = 0
    images = set()
    for kept in ai_earlier(uid, site, cwd):
        if chosen and kept["id"] != chosen:
            continue
        path = os.path.join(folder, kept["id"] + ".json")
        try:
            with open(path, encoding="utf-8") as saved:
                session = str(json.load(saved).get("session") or "")
        except (OSError, ValueError, AttributeError):
            session = ""
        ai_forget_session(uid, session)
        images |= ai_chat_file_images(path)
        try:
            os.remove(path)
            gone += 1
        except OSError:
            pass
    # Their images too, those no other chat holds
    ai_images_prune(uid, images)
    return gone


def ai_forget_session(uid, session):
    """Claude Code's own copy of a conversation (its transcript and the files it kept to undo with): gone with the chat"""
    session = str(session or "")
    if not re.fullmatch(r"[0-9a-f-]{8,64}", session):
        return
    for found in glob.glob(os.path.join(AI_DIR, uid, "projects", "*", session + ".jsonl")):
        try:
            os.remove(found)
        except OSError:
            pass
    shutil.rmtree(os.path.join(AI_DIR, uid, "file-history", session), ignore_errors=True)


def ai_images_dir(uid):
    """The user's images folder, root's and readable (it is bound into the sandbox read-only)"""
    folder = os.path.join(AI_IMAGES, uid)
    os.makedirs(AI_DIR, mode=0o700, exist_ok=True)
    os.makedirs(folder, mode=0o755, exist_ok=True)
    os.chmod(AI_IMAGES, 0o755)
    os.chmod(folder, 0o755)
    return folder


def ai_image_path(uid, image):
    """One of the user's own images by its name, or "" when there is none"""
    path = os.path.join(AI_IMAGES, uid, str(image or ""))
    return path if AI_IMAGE_RE.fullmatch(str(image or "")) and os.path.isfile(path) else ""


def ai_image_kind(data):
    """An image's kind by its first bytes (never by its name), or "" """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def ai_image_save(uid, data):
    """An image kept for the chats: by its content's hash (the same image once), the old ones gone. Its name"""
    kind = ai_image_kind(data)
    if not kind:
        raise ValueError("Only PNG, JPEG, GIF and WebP images can be added.")
    if len(data) > AI_IMAGE_MAX:
        raise ValueError(f"The image is larger than {AI_IMAGE_MAX // (1024 * 1024)} MB.")
    folder = ai_images_dir(uid)
    name = f"{hashlib.sha256(data).hexdigest()}.{kind}"
    path = os.path.join(folder, name)
    if os.path.isfile(path):
        os.utime(path)
    else:
        tmp = os.path.join(folder, f".{secrets.token_hex(8)}.tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644), "wb") as out:
            out.write(data)
        os.replace(tmp, path)
    ai_images_prune(uid)
    return name


def ai_chat_images(events):
    """The images a chat's messages hold, by name"""
    return {str(ref.get("image")) for event in events if event.get("kind") == "user" for ref in event.get("refs") or []
            if isinstance(ref, dict) and AI_IMAGE_RE.fullmatch(str(ref.get("image") or ""))}


def ai_chat_file_images(path):
    try:
        with open(path, encoding="utf-8") as saved:
            return ai_chat_images(json.load(saved).get("events") or [])
    except (OSError, ValueError, AttributeError):
        return set()


def ai_images_prune(uid, gone=()):
    """The user's images no chat holds any longer (each site's chat and its earlier ones): those of a chat just deleted
    (gone) at once, any other once it is a day old (added to a message never sent). How many went"""
    folder = os.path.join(AI_IMAGES, uid)
    try:
        names = [name for name in os.listdir(folder) if AI_IMAGE_RE.fullmatch(name)]
    except OSError:
        return 0
    used = set()
    for path in glob.glob(os.path.join(AI_DIR, uid, "harbor-chats", "**", "*.json"), recursive=True):
        used |= ai_chat_file_images(path)
    with AI_CHATS_LOCK:
        for chat in AI_CHATS.values():
            if chat.uid == uid and not getattr(chat, "gone", False):
                used |= ai_chat_images(chat.events)
    removed = 0
    for name in names:
        path = os.path.join(folder, name)
        try:
            if name not in used and (name in gone or time.time() - os.path.getmtime(path) > AI_IMAGE_UNSENT_KEPT):
                os.remove(path)
                removed += 1
        except OSError:
            pass
    return removed


@app.route("/api/ai/image", methods=["GET", "POST"])
def api_ai_image():
    """Images for a chat: POST {data: base64 or a data: URL} keeps one (the chat holds only its name, never the image),
    GET ?image= shows one of the user's own"""
    require_ai()
    uid = ai_uid()
    if request.method == "GET":
        image = request.args.get("image", "")
        path = ai_image_path(uid, image)
        if not path:
            abort(404)
        response = send_file(path, mimetype=AI_IMAGE_TYPES[image.rsplit(".", 1)[1]], max_age=86400 * 30)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'"
        return response
    data = ai_given()
    text = str(data.get("data") or "")
    text = text.split(",", 1)[1] if text.startswith("data:") and "," in text else text
    if len(text) > AI_IMAGE_MAX * 4 // 3 + 16:
        return error(f"The image is larger than {AI_IMAGE_MAX // (1024 * 1024)} MB.", 413)
    try:
        raw = base64.b64decode(text, validate=True)
        name = ai_image_save(uid, raw)
    except ValueError as exc:  # binascii.Error is one too
        return error(str(exc) if str(exc).startswith(("Only", "The image")) else "That is not an image.")
    return jsonify(ok=True, image=name, size=len(raw))


@app.route("/api/ai/chats", methods=["GET", "POST", "DELETE"])
def api_ai_chats():
    """A site's earlier chats (New chat keeps the one before): GET lists them, POST {id} opens one again in the
    window's place, and the one there goes among the earlier; DELETE removes one ({id}) or all of them"""
    require_ai()
    data = ai_given()
    site, cwd = ai_folder(data)
    uid = ai_uid()
    if request.method == "GET":
        return jsonify(chats=ai_earlier(uid, site, cwd))
    if request.method == "DELETE":
        chosen = str(data.get("id") or "")
        if chosen and not re.fullmatch(r"\d{1,16}", chosen):
            return error("Unknown chat.", 404)
        return jsonify(ok=True, deleted=ai_forget_earlier(uid, site, cwd, chosen))
    chosen = str(data.get("id") or "")
    earlier = os.path.join(ai_earlier_dir(uid, site, cwd), chosen + ".json")
    if not re.fullmatch(r"\d{1,16}", chosen) or not os.path.isfile(earlier):
        return error("That chat is not kept any longer.", 404)
    with AI_CHATS_LOCK:
        chat = AI_CHATS.get((uid, site, cwd))
    if chat and chat.busy and chat.running():
        return error("Claude is still answering: wait for it, or stop it.", 409)
    if chat:
        chat.stop()
    # The one shown now is put away first (it is read from its file, as it was left)
    AiChat(uid, site, cwd).put_away()
    try:
        os.replace(earlier, ai_chat_file(uid, site, cwd))
    except OSError:
        return error("The chat could not be opened again.", 500)
    with AI_CHATS_LOCK:
        AI_CHATS.pop((uid, site, cwd), None)
    return jsonify(ok=True)


def ai_account():
    """The administrator's Claude login, as Claude Code says it (claude auth status): for Profile's AI. On Harbor's
    Claude: that it is used, and whether this server has it, nothing of the token"""
    claude = ai_claude()
    found = {"id": "claude", "name": "Claude", "installed": bool(claude), "signed_in": False}
    if access.ai_harbor(me()):
        return {**found, "harbor": True, "signed_in": bool(claude) and bool(ai_harbor_token())}
    if not claude:
        return found
    env = ai_user_env()
    if not os.path.isdir(env["CLAUDE_CONFIG_DIR"]):
        return found
    try:
        result = subprocess.run([claude, "auth", "status", "--json"], capture_output=True, text=True, timeout=20, cwd=env["CLAUDE_CONFIG_DIR"],
                                env={"HOME": "/root", "PATH": env["PATH"], "CLAUDE_CONFIG_DIR": env["CLAUDE_CONFIG_DIR"], "LANG": "C.UTF-8"})
        said = json.loads(result.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {**found, "error": "Claude Code did not say whether you are signed in."}
    finally:
        # Run as root, it may have written there: www-data's again, for the chats
        ai_hand_over(ai_uid())
    signed_in = bool(said.get("loggedIn"))
    try:
        with open(os.path.join(env["CLAUDE_CONFIG_DIR"], ".harbor-from"), encoding="utf-8") as stream:
            sent_from = stream.read().strip()[:63]
    except OSError:
        sent_from = ""
    found["from"] = sent_from
    found["spread"] = os.path.isfile(ai_spread_file(ai_uid()))
    found["sent"] = ai_spread_state(ai_uid())
    if signed_in and not sent_from:
        ai_renew(claude, env)
    return {**found, "signed_in": signed_in, "email": said.get("email") or "", "plan": said.get("subscriptionType") or "",
            "method": said.get("authMethod") or "", "expires": said.get("loginExpiresAt") or "",
            "usage": ai_usage(env["CLAUDE_CONFIG_DIR"]) if signed_in else []}


# Harbor's Claude (an administrator given it in the user window): Claude Code in their chat sends Anthropic's API to
# Harbor (ANTHROPIC_BASE_URL), with its chat's key; Harbor sends it on with the token sent with Use on every server,
# which never enters the sandbox, so it cannot be read, signed out of or used elsewhere
AI_CLAUDE_PREFIX = "/api/ai/claude/"
AI_CLAUDE_HOST = "api.anthropic.com"
AI_CLAUDE_BETA = "oauth-2025-04-20"
# What of Claude's request goes on: none of its own key, nor what says where it came from
AI_CLAUDE_DROP = {"host", "authorization", "x-api-key", "content-length", "cookie", "connection", "accept-encoding", "transfer-encoding",
                  "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "x-real-ip", "x-harbor-ai"}
AI_CLAUDE_BACK = ("content-type", "request-id", "retry-after", "x-should-retry")


def ai_harbor_token():
    """The token sent with Use on every server: kept here (the server it was made on; the newest when more than one
    administrator made one), or its copy as a login on the others. "" when there is none"""
    def newest(paths):
        return sorted(paths, key=lambda path: os.path.getmtime(path) if os.path.exists(path) else 0, reverse=True)
    for path in newest(glob.glob(os.path.join(AI_SPREAD_DIR, "*.token"))):
        try:
            with open(path, encoding="utf-8") as stream:
                token = stream.read().strip()
        except OSError:
            continue
        if AI_TOKEN_RE.fullmatch(token):
            return token
    for path in newest(glob.glob(os.path.join(AI_DIR, "*", ".harbor-from"))):
        try:
            with open(os.path.join(os.path.dirname(path), ".credentials.json"), encoding="utf-8") as stream:
                token = str((json.load(stream).get("claudeAiOauth") or {}).get("accessToken") or "")
        except (OSError, ValueError, AttributeError):
            continue
        if AI_TOKEN_RE.fullmatch(token):
            return token
    return ""


def ai_signed_in(env):
    """Whether a chat can start: Harbor's Claude here for one given it, else their own login"""
    if access.ai_harbor(me()):
        return bool(ai_harbor_token())
    return os.path.isfile(os.path.join(env["CLAUDE_CONFIG_DIR"], ".credentials.json"))


@app.route(AI_CLAUDE_PREFIX + "<path:rest>", methods=["GET", "POST"])
def api_ai_claude(rest):
    """Anthropic's API for a chat on Harbor's Claude (its key checked in protect): its request sent on with Harbor's
    token, its answer streamed back as it comes. Only the API itself (v1/), nothing of the account"""
    import http.client
    if not g.get("ai_claude"):
        abort(401)
    if not re.fullmatch(r"v1/[A-Za-z0-9_/.-]{1,120}", rest) or ".." in rest:
        return jsonify(type="error", error={"type": "not_found_error", "message": "Not part of the API Harbor passes on"}), 404
    token = ai_harbor_token()
    if not token:
        return jsonify(type="error", error={"type": "authentication_error", "message": "Harbor's Claude is not set up on this server"}), 401
    headers = {name: value for name, value in request.headers.items() if name.lower() not in AI_CLAUDE_DROP and name.lower() != "anthropic-beta"}
    beta = [item.strip() for item in request.headers.get("Anthropic-Beta", "").split(",") if item.strip()]
    headers |= {"Authorization": f"Bearer {token}", "anthropic-beta": ",".join([*beta, *([] if AI_CLAUDE_BETA in beta else [AI_CLAUDE_BETA])]),
                "Accept-Encoding": "identity"}
    path = "/" + rest + (("?" + request.query_string.decode("latin-1")) if request.query_string else "")
    connection = http.client.HTTPSConnection(AI_CLAUDE_HOST, timeout=600, context=ssl.create_default_context())
    try:
        connection.request(request.method, path, body=request.get_data() if request.method == "POST" else None, headers=headers)
        answer = connection.getresponse()
    except (OSError, http.client.HTTPException) as exc:
        connection.close()
        return jsonify(type="error", error={"type": "api_error", "message": f"Anthropic did not answer: {exc}"}), 502

    def stream():
        try:
            while True:
                chunk = answer.read1(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            connection.close()
    back = {name: value for name, value in answer.getheaders() if name.lower() in AI_CLAUDE_BACK or name.lower().startswith("anthropic-ratelimit-")}
    return Response(stream(), status=answer.status, headers=back, direct_passthrough=True)


# How much of the plan's limits the login has used (Claude Code's /usage), asked of Anthropic with its own token; kept a
# minute, so Profile opened again does not ask each time
AI_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
AI_USAGE_KEPT = 60
AI_USAGE = {}
AI_USAGE_LIMITS = (("five_hour", "Session (5 hours)"), ("seven_day", "Week (7 days)"), ("seven_day_opus", "Week, Opus"),
                   ("seven_day_sonnet", "Week, Sonnet"))
# A renewal that failed is not tried again for a while: Profile opened again waits no longer for it
AI_RENEW_WAIT = 600
AI_RENEWED = {}


def ai_login_expired(folder):
    """Whether the login's token (8 hours) has run out: Claude Code renews it only when it is used, so one not used for a
    while has, and its use cannot be asked with it"""
    try:
        with open(os.path.join(folder, ".credentials.json"), encoding="utf-8") as stream:
            login = json.load(stream).get("claudeAiOauth") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return bool(login.get("accessToken") and login.get("refreshToken")) and (login.get("expiresAt") or 0) / 1000 < time.time() + 60


def ai_renew(claude, env):
    """A run-out token renewed by Claude Code itself (its /usage, which asks no model), never by Harbor: Claude Code
    takes its own locks around it, so a chat renewing at the same time is not left with a token that is gone"""
    folder = env["CLAUDE_CONFIG_DIR"]
    if not ai_login_expired(folder) or time.time() - AI_RENEWED.get(folder, 0) < AI_RENEW_WAIT:
        return
    AI_RENEWED[folder] = time.time()
    try:
        subprocess.run([claude, "-p", "/usage"], capture_output=True, text=True, timeout=60, cwd=folder,
                       env={"HOME": "/root", "PATH": env["PATH"], "CLAUDE_CONFIG_DIR": folder, "LANG": "C.UTF-8"})
    except (OSError, subprocess.SubprocessError):
        return
    finally:
        # Run as root, it wrote the login anew: www-data's again, for the chats
        ai_hand_over(os.path.basename(folder))
    if not ai_login_expired(folder):
        AI_RENEWED.pop(folder, None)
        AI_USAGE.pop(folder, None)


def ai_usage(folder):
    """The plan's limits as used now: [{label, percent, resets}], or [] when it cannot be told. The token is used as it
    is, never renewed here (ai_renew lets Claude Code do it first)"""
    kept = AI_USAGE.get(folder)
    if kept and time.time() - kept[0] < (kept[2] if len(kept) > 2 else AI_USAGE_KEPT):
        return kept[1]
    # A token sent from another server (Use on every server…) is not let to read it: Anthropic says 429 for an hour
    # at a time. The account is the same, so its use is seen there (ai_account says where)
    if os.path.isfile(os.path.join(folder, ".harbor-from")):
        return []
    try:
        with open(os.path.join(folder, ".credentials.json"), encoding="utf-8") as stream:
            login = json.load(stream).get("claudeAiOauth") or {}
    except (OSError, ValueError, AttributeError):
        return []
    token = login.get("accessToken")
    if not token or (login.get("expiresAt") or 0) / 1000 < time.time():
        return []
    request_ = urllib.request.Request(AI_USAGE_URL, headers={"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20",
                                                             "User-Agent": "harbor", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request_, timeout=8) as answer:
            said = json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as exc:
        # Asked too often: not again until Anthropic says (an hour at most), as it was until then
        if exc.code == 429:
            wait = exc.headers.get("retry-after") or ""
            AI_USAGE[folder] = (time.time(), kept[1] if kept else [], min(int(wait) if wait.isdigit() else 600, 3600))
        return kept[1] if kept else []
    except (OSError, ValueError):
        return kept[1] if kept else []
    found = []
    for key, label in AI_USAGE_LIMITS:
        limit = said.get(key) if isinstance(said, dict) else None
        if isinstance(limit, dict) and isinstance(limit.get("utilization"), (int, float)):
            found.append({"label": label, "percent": max(0, min(100, round(limit["utilization"]))), "resets": limit.get("resets_at") or ""})
    AI_USAGE[folder] = (time.time(), found)
    return found


# Use on every server…: a token of Claude's that lasts a year (claude setup-token), kept here (root's) and written as the
# login of the same administrator on every Linux server in Servers, so AI there needs no sign-in of its own. Each copy
# says where it came from (.harbor-from), and Sign out here takes them off again
AI_SPREAD_DIR = "/etc/harbor/secrets/ai"
AI_TOKEN_RE = re.compile(r"sk-ant-oat01-[A-Za-z0-9_-]{20,400}")
AI_TOKEN_DAYS = 365


def ai_spread_file(uid):
    return os.path.join(AI_SPREAD_DIR, uid + ".token")


def ai_spread_command(uid, put):
    """What runs as root on a server: the login written (its JSON on stdin), or taken off where it came from here"""
    folder = shlex.quote(os.path.join(AI_DIR, uid))
    if not put:
        return f"sh -c {shlex.quote(f'd={folder}; if [ -f $d/.harbor-from ]; then rm -f $d/.credentials.json $d/.harbor-from; fi')}"
    here = shlex.quote(socket.gethostname().split(".")[0])
    # Claude Code itself where it is not yet, as the first sign-in installs it here (before umask: www-data runs it)
    install = (f"if [ ! -x /root/.local/bin/claude ]; then curl -fsSL {shlex.quote(AI_INSTALL)} | bash >/dev/null 2>&1"
               " || { echo 'Claude Code could not be installed there' >&2; exit 1; }; fi")
    script = (f"{install} && umask 077 && mkdir -p {shlex.quote(AI_DIR)} && chmod 700 {shlex.quote(AI_DIR)} && d={folder} && mkdir -p $d"
              f" && cat > $d/.credentials.json.new && mv -f $d/.credentials.json.new $d/.credentials.json && printf '%s\\n' {here} > $d/.harbor-from"
              " && if id www-data >/dev/null 2>&1; then chown www-data:www-data $d $d/.credentials.json $d/.harbor-from; fi")
    return f"sh -c {shlex.quote(script)}"


def ai_spread(uid, token, plan=""):
    """The token written on every Linux server in Servers (token None: taken off them): [{server, ok, error}]"""
    from concurrent.futures import ThreadPoolExecutor
    from harbor.core.system import System
    from harbor.server import master, servers
    targets = {name: entry for name, entry in servers.servers(System(), "linux").items() if isinstance(entry, dict) and entry.get("host")}
    login = None
    if token:
        login = json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": None, "expiresAt": int((time.time() + AI_TOKEN_DAYS * 86400) * 1000),
                                              "scopes": ["user:inference"], "subscriptionType": plan or None}})

    def one(name):
        entry = targets[name]
        entry = {**entry, "port": entry.get("port") or 22, "user": entry.get("user") or "root"}
        try:
            result = subprocess.run([*servers.ssh(entry), *master.on(entry, ai_spread_command(uid, token is not None))], input=login,
                                    capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"server": name, "ok": False, "error": str(exc)[:200]}
        said = (result.stderr or result.stdout or "").strip().splitlines()
        return {"server": name, "ok": result.returncode == 0, "error": "" if result.returncode == 0 else (said[-1] if said else "it did not answer")[:200]}
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(one, sorted(targets)))


def ai_spread_state(uid):
    """The last sending of the token: {at, running, servers: [{server, ok, error}]}, or None"""
    try:
        with open(os.path.join(AI_SPREAD_DIR, uid + ".sent.json"), encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def ai_spread_save(uid, state):
    os.makedirs(AI_SPREAD_DIR, mode=0o700, exist_ok=True)
    descriptor = os.open(os.path.join(AI_SPREAD_DIR, uid + ".sent.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        json.dump(state, out)


def ai_spread_keep(uid, token):
    os.makedirs(AI_SPREAD_DIR, mode=0o700, exist_ok=True)
    descriptor = os.open(ai_spread_file(uid), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        out.write(token + "\n")


def ai_plan(uid):
    """The plan of the administrator's own login here (Max, Pro), for the copies"""
    try:
        with open(os.path.join(AI_DIR, uid, ".credentials.json"), encoding="utf-8") as stream:
            return str((json.load(stream).get("claudeAiOauth") or {}).get("subscriptionType") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def ai_spread_run(uid, token):
    """The token sent to every server in the background, what each said kept for Profile (ai_spread_state)"""
    ai_spread_save(uid, {"at": int(time.time()), "running": True, "servers": []})
    try:
        results = ai_spread(uid, token, ai_plan(uid))
    except Exception as exc:  # noqa: BLE001 - said in Profile, not lost in a thread
        results = [{"server": "", "ok": False, "error": str(exc)[:200]}]
    ai_spread_save(uid, {"at": int(time.time()), "running": False, "servers": results})
    app.logger.info("Claude's token sent: %s", ", ".join(f"{item['server']} ({'done' if item['ok'] else item['error']})" for item in results))


def ai_token_in(text):
    """The token claude setup-token showed, from its output without colours: whole also where a narrow terminal broke it
    over lines (up to its next words, Store this token), or ""."""
    start = text.rfind("sk-ant-oat01-")
    if start < 0:
        return ""
    rest = text[start:]
    end = rest.find("Store this token")
    token = re.sub(r"\s+", "", rest[:end] if end > 0 else rest.split("\n\n", 1)[0])
    return token if AI_TOKEN_RE.fullmatch(token) else ""


def ai_token_taken(session, uid):
    """claude setup-token done (Use on every server…): the token it showed taken from its output, kept and sent"""
    with session.lock:
        text = bytes(session.buffer).decode("utf-8", "replace")
    text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\r", "", text)
    found = ai_token_in(text)
    if not found:
        ai_spread_save(uid, {"at": int(time.time()), "running": False, "servers": [],
                             "error": "Harbor did not find the token in what Claude showed. Try Use on every server… again."})
        return
    ai_spread_keep(uid, found)
    threading.Thread(target=ai_spread_run, args=(uid, found), daemon=True).start()


@app.route("/api/ai/spread", methods=["POST"])
def api_ai_spread():
    """Use on every server…: the token given (or the one kept from before) sent to every Linux server in Servers"""
    require_admin()
    uid = ai_uid()
    # As copied from the terminal: a long token comes broken over lines there, and spaces with it
    token = re.sub(r"\s+", "", str((request.get_json(silent=True) or {}).get("token") or ""))
    if token:
        if not AI_TOKEN_RE.fullmatch(token):
            return error("That is not a token of Claude's: it starts with sk-ant-oat01-. Copy all of it from the terminal.")
        ai_spread_keep(uid, token)
    else:
        try:
            with open(ai_spread_file(uid), encoding="utf-8") as stream:
                token = stream.read().strip()
        except OSError:
            return error("Make the token first: Use on every server… signs in to Claude for it.", 409)
    state = ai_spread_state(uid)
    if state and state.get("running") and time.time() - (state.get("at") or 0) < 900:
        return error("It is being sent now: Profile says when it is done.", 409)
    audit("Sending Claude's token to the servers")
    threading.Thread(target=ai_spread_run, args=(uid, token), daemon=True).start()
    return jsonify(ok=True)


@app.route("/api/ai/account", methods=["GET", "DELETE"])
def api_ai_account():
    """Profile's AI: the ways the user uses AI with (Claude now), signed in or not; DELETE signs out"""
    require_ai()
    if request.method == "DELETE":
        if access.ai_harbor(me()):
            return error("Your AI uses Harbor's Claude: there is nothing of your own to sign out of.", 403)
        claude = ai_claude()
        env = ai_user_env()
        if claude and os.path.isdir(env["CLAUDE_CONFIG_DIR"]):
            # Its chats end with the login: they cannot go on without it
            with AI_CHATS_LOCK:
                for chat in AI_CHATS.values():
                    if chat.uid == ai_uid():
                        chat.stop()
            subprocess.run([claude, "auth", "logout"], capture_output=True, text=True, timeout=30, cwd=env["CLAUDE_CONFIG_DIR"],
                           env={"HOME": "/root", "PATH": env["PATH"], "CLAUDE_CONFIG_DIR": env["CLAUDE_CONFIG_DIR"], "LANG": "C.UTF-8"})
        # The token sent from here to the servers goes with it, there too
        if os.path.isfile(ai_spread_file(ai_uid())):
            gone = ai_spread(ai_uid(), None)
            os.remove(ai_spread_file(ai_uid()))
            try:
                os.remove(os.path.join(AI_SPREAD_DIR, ai_uid() + ".sent.json"))
            except OSError:
                pass
            audit("Took Claude's token off the servers: " + ", ".join(item["server"] for item in gone if item["ok"]))
        audit("Signed out of Claude (AI)")
    return jsonify(providers=[ai_account()])


def build_command(data):
    """Validate a terminal request and return (title, argv, cwd). User input is never shell code."""
    kind = data.get("kind")
    bash = "/bin/bash"
    if kind == "dns_move":
        return dns_move_command(data)
    # Updating a Python site's packages: what pip said was outdated is asked again afterwards
    if kind == "script" and data.get("script") == "update_packages.sh":
        PIP_OUTDATED.pop(data.get("site"), None)
    if kind in ("windows_move", "windows_move_refresh", "windows_move_refresh_all", "windows_move_take_over"):
        # Environments on Windows moved to a Linux server Harbor knows (harbor/environments/windows_move.py)
        harbor = ["/usr/bin/python3", HARBOR_COMMAND, "env", "windows-move"]
        if kind == "windows_move":
            server = data.get("server")
            if not isinstance(server, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", server):
                abort(400, "Choose the Linux server")
            if any(learnt_servers().get(server, {}).get(flag) for flag in ("no_web", "closed")):
                abort(400, f"{server} takes no new sites: choose another server")
            windows_moves(data)
            return "Copy from Windows", [*harbor, "move", "--server", server], "/"
        pause = ["--pause"] if data.get("pause") is True else []
        if kind == "windows_move_refresh_all":
            return "Refresh from Windows: all moved", [*harbor, "refresh", *pause], "/"
        site = site_arg(data)
        target = target_arg(site, data)
        if kind == "windows_move_refresh":
            return f"Refresh from Windows: {site}", [*harbor, "refresh", site, target, *pause], "/"
        return f"Take over from Windows: {site}", [*harbor, "take-over", site, target], "/"
    if kind in ("windows_import", "windows_refresh", "windows_refresh_all", "windows_take_over"):
        # Sites moved from a live Windows server (harbor/sites/windows_import.py): an administrator's alone
        harbor = ["/usr/bin/python3", HARBOR_COMMAND, "windows"]
        if kind == "windows_import":
            if master_hosts_nothing():
                abort(400, "This server is a master: it hosts nothing. Import the sites on a member.")
            takes_no_sites("import the sites")
            server = windows_server(data)
            if server:
                return "Import from Windows", [*harbor, "import-all", "--server", server], "/"
            share, user, domain = windows_login(data)
            return "Import from Windows", [*harbor, "import-all", share, "--user", user, *(["--domain", domain] if domain else [])], "/"
        if kind == "windows_refresh_all":
            return "Refresh from Windows: all", [*harbor, "refresh-all", *(["--pause"] if data.get("pause") is True else [])], "/"
        site = site_arg(data)
        if kind == "windows_refresh":
            return "Refresh from Windows: " + site, [*harbor, "refresh", site, *(["--pause"] if data.get("pause") is True else [])], "/"
        return "Take over from Windows: " + site, [*harbor, "take-over", site], "/"
    if kind in ("site_export", "export_restore"):
        if not os.path.isfile(HARBOR_COMMAND):
            abort(500, "Harbor is missing. Update VNS first.")
        title, argv, _ = export_command(data)
        return title, argv, "/"
    if kind in ("sql_transfer", "sql_convert", "sql_convert_across"):
        if not os.path.isfile(HARBOR_COMMAND):
            abort(500, "Harbor is missing. Update VNS first.")
        title, argv, _ = {"sql_transfer": sql_transfer_command, "sql_convert": sql_convert_command, "sql_convert_across": sql_convert_across_command}[kind](data)
        return title, argv, "/"
    if kind in ("convert_site", "convert_delete", "convert_rollback", "convert_move"):
        if not os.path.isfile(HARBOR_COMMAND):
            abort(500, "Harbor is missing. Update VNS first.")
        title, argv, _ = convert_command(data)
        return title, argv, "/"
    if kind == "servers":
        if not os.path.isfile(HARBOR_COMMAND):
            abort(500, "Harbor is missing. Update VNS first.")
        title, argv, _ = servers_command(data)
        return title, argv, "/"
    if kind == "server_tool":
        if not os.path.isfile(HARBOR_COMMAND):
            abort(500, "Harbor is missing. Update VNS first.")
        title, argv, _ = server_tool_command(data)
        return title, argv, "/"
    if kind == "install_sql_tools" and master_hosts_nothing():
        abort(400, "This server is a master: it hosts nothing itself. Install the tools on a member.")
    if kind == "install_sql_tools":
        if not os.path.isfile(HARBOR_COMMAND):
            abort(500, "Harbor is missing. Update VNS first.")
        return "Install the Microsoft SQL Server tools", ["/usr/bin/python3", HARBOR_COMMAND, "sql", "install-sql-tools"], "/"
    if kind == "sql_action":
        identifier = data.get("connection")
        if not isinstance(identifier, str):
            abort(400, "Select a SQL connection")
        try:
            with SQL_LOCK:
                _sql_module.connection(SQL_CONNECTIONS, identifier)
            if data.get("action") not in ("create", "backup", "backup_all", "copy", "restore", "drop", "delete_backup"):
                abort(400, "Unknown SQL action")
            if data["action"] != "backup_all":
                _sql_module.identifier(data.get("database", ""))
            if data["action"] in ("copy", "restore"):
                _sql_module.identifier(data.get("target", ""))
            if data.get("login") is not None:
                if data["action"] not in ("create", "restore", "copy"):
                    abort(400, "SQL login creation is only supported for create, restore or copy")
                _sql_module.validate_restore_login(data)
        except ValueError as exc:
            abort(400, str(exc))
        # Never one a site here runs on: it would stop working
        if data["action"] == "drop":
            users = sql_database_usage(identifier).get(str(data.get("database", "")).casefold())
            if users:
                abort(400, f"{data['database']} is used by {', '.join(item['label'] for item in users)}: convert or move it first")
        payload = {key: data[key] for key in ("action", "database", "target", "backup_id", "overwrite", "confirmation", "login", "delete_backups", "delete_login") if key in data}
        # A user is not told whether a database or login of a name is there: one not theirs is not theirs to learn of
        if not is_admin():
            payload["private_names"] = True
        return "SQL: " + data["action"], [sys.executable, SQL_HELPER, SQL_CONNECTIONS, identifier, json.dumps(payload)], "/"
    if kind == "update_system":
        if not ADMIN_SITE:
            abort(400, "The admin site is not configured")
        if not os.path.isfile(HARBOR_COMMAND):
            abort(400, "Harbor is missing: install it on the server")
        # The newest release; the release that is fetched installs itself, the admin site too (harbor self update)
        target = update_target()
        if not target:
            abort(400, "There is no release to update to yet.")
        return "Update to " + target, ["/usr/bin/python3", HARBOR_COMMAND, "self", "update", "--ref", target], "/"
    if kind == "update_package":
        site = site_arg(data)
        info = site_info(site, {})
        if info["kind"] not in ("csharp", "umbraco") or info.get("admin"):
            abort(400, "Package updates require a C# site")
        package = data.get("package")
        if package is not None and (not isinstance(package, str) or not PACKAGE_RE.fullmatch(package)):
            abort(400, "Invalid package name")
        available = info.get("package_updates", [])
        if info["updates"] != "available" or not available or (
                package is not None and not any(item["name"].lower() == package.lower() for item in available)):
            abort(400, "Run Check before updating this package")
        root = os.path.join(WEB_ROOT, site)
        return "Update packages: " + site, [
            sys.executable, os.path.join(LIB_DIR, "publish_status.py"),
            "upgrade", root, *([package] if package else []),
        ], root
    if kind == "bulk":
        sites = data.get("sites")
        action = data.get("action")
        if (not isinstance(sites, list) or not sites or len(sites) > 100
                or any(not isinstance(site, str) for site in sites)
                or len(set(sites)) != len(sites)
                or action not in ("check", "add", "remove", "local", "prod", "both", "outdated",
                                  "clear_logs", "clear_logs_prod", "clear_logs_all", "sync_settings", "sync_data", "sync_all")):
            abort(400, "Invalid multi action selection")
        tasks = []
        for name in sites:
            site = site_arg({"site": name})
            # Locked: an administrator's multi action leaves it out (a user's does not: a lock is the administrators')
            admin = is_admin()
            if admin and site_lock(site):
                tasks.append({"site": site, "skip": "Locked: unlock it on its page first"})
                continue
            # Its main site locked alone: what is done to it is left out, its environments are not
            act = action
            if admin and env_lock(site, "main") and action not in ("prod", "clear_logs_prod"):
                if action not in ("both", "clear_logs_all") or not target_ids(os.path.join(WEB_ROOT, site)):
                    tasks.append({"site": site, "skip": "Its main site is locked: unlock it on its card first"})
                    continue
                act = {"both": "prod", "clear_logs_all": "clear_logs_prod"}[action]
            info = site_info(site, {})
            if info["kind"] not in ("csharp", "umbraco") or info.get("admin"):
                abort(400, "Multi actions require non-admin C# sites")
            if not any(os.path.isfile(path) for path in glob.glob(os.path.join(WEB_ROOT, site, "*.csproj"))):
                abort(400, "Multi actions require a C# project file in the site root")
            scripts = info["scripts"]
            targets = target_ids(os.path.join(WEB_ROOT, site))
            if act == "prod" and not targets:
                tasks.append({"site": site, "skip": "No production publish script"})
                continue
            # Publish all on a site with only its main site publishes the main site
            if act == "both" and not targets:
                action_here = "local"
            else:
                action_here = act
            if act.startswith("clear_logs"):
                # Umbraco's logs: of the main site, of every environment, or all of them, each with its own script.
                # Every environment is a task of its own, named after it in the output.
                if info["kind"] != "umbraco":
                    tasks.append({"site": site, "skip": "Not an Umbraco site"})
                    continue
                found = 0
                if act in ("clear_logs", "clear_logs_all"):
                    script = next((name for name in ("clear_logs_local.sh", "clear_logs.sh") if name in scripts), "")
                    if script:
                        _, argv, cwd = build_command({"kind": "script", "site": site, "script": script})
                        tasks.append({"site": site, "argv": argv, "cwd": cwd})
                        found += 1
                if act in ("clear_logs_prod", "clear_logs_all"):
                    root = os.path.join(WEB_ROOT, site)
                    for target in allowed_targets(site, publishable_targets(site, root), "clear_logs"):
                        if "clear_logs_prod.sh" not in target_scripts(site, target, info["kind"]):
                            continue
                        _, argv, cwd = build_command({"kind": "script", "site": site, "script": "clear_logs_prod.sh", "target": target})
                        tasks.append({"site": f"{site} · {target}", "argv": argv, "cwd": cwd})
                        found += 1
                if not found:
                    tasks.append({"site": site, "skip": "No logs to clear" if act == "clear_logs" else "No environment with a clear_logs script"})
                continue
            if act.startswith("sync_"):
                task = multi_sync_task(site, info, act)
                tasks.append({"site": site, **task})
                continue
            if act in ("add", "remove"):
                payload = {"kind": "dotnet_package", "site": site, "action": act,
                           "package": data.get("package"), "version": data.get("version", "")}
            elif act in ("check", "outdated"):
                projects = sorted(glob.glob(os.path.join(WEB_ROOT, site, "*.csproj")))
                if len(projects) != 1:
                    abort(400, "Expected exactly one C# project in this site")
                # Update outdated: checked and updated as Update packages does (the project file changed as text, the
                # restore the build user's), never dotnet outdated, which would restore the project as root
                argv = [sys.executable, os.path.join(LIB_DIR, "publish_status.py"), "check" if act == "check" else "update", os.path.dirname(projects[0])]
                tasks.append({"site": site, "argv": argv,
                              "cwd": os.path.dirname(projects[0])})
                continue
            elif action_here == "both":
                payload = {"kind": "publish_both", "site": site}
            elif act == "prod" and targets != ["prod"]:
                # One environment at a time: they build in the same project folder
                root = os.path.join(WEB_ROOT, site)
                for target in targets:
                    build_command({"kind": "script", "site": site, "script": "publish_prod.sh", "target": target})
                active = allowed_targets(site, publishable_targets(site, root), "publish")
                if not active:
                    tasks.append({"site": site, "skip": "Its environments no longer exist on their servers, or you have no access to them"})
                    continue
                tasks.append({"site": site, "cwd": root, "argv": [
                    sys.executable, os.path.join(LIB_DIR, "publish_status.py"), "both", root,
                    *(publish_entry(site, target) for target in active)]})
                continue
            else:
                if act == "prod" and not allowed_targets(site, ["prod"], "publish"):
                    tasks.append({"site": site, "skip": "You have no access to its environment"})
                    continue
                script = "publish_prod.sh" if action_here == "prod" else next(
                    (name for name in ("publish_local.sh", "publish.sh") if name in scripts), "")
                payload = {"kind": "script", "site": site, "script": script}
            _, argv, cwd = build_command(payload)
            tasks.append({"site": site, "argv": argv, "cwd": cwd})
        # One site's package check (its Check button) is named as what it is; several sites are a multi action
        sites_given = [task["site"] for task in tasks]
        title = (f"Check the NuGet packages of {sites_given[0]}" if action == "check" and len(sites_given) == 1
                 else "Check the NuGet packages" if action == "check" else "Multi action: " + action)
        return title, [
            sys.executable, os.path.join(LIB_DIR, "bulk_tasks.py"), json.dumps(tasks),
        ], WEB_ROOT
    if kind == "remote_tool":
        site = site_arg(data)
        target = data.get("target") or "prod"
        remote_site(site, target)
        tool = data.get("tool")
        if tool not in ("check_service", "edit_service", "edit_conf", "shell"):
            abort(400, "Unknown remote tool")
        REMOTE_STATUS.pop(remote_key(site, target), None)
        return "Remote %s: %s" % (tool.replace("_", " "), site), with_target([*harbor_argv("remote_site.sh"), site, tool], target), WEB_ROOT
    if kind == "ai":
        return ai_command(data)
    if kind == "ai_login":
        if access.ai_harbor(me()):
            abort(403, "Your AI uses Harbor's Claude: there is no login of your own to sign in to.")
        require_ai()
        if data.get("token") is True:
            require_admin()
        folder = os.path.join(AI_DIR, ai_uid())
        os.makedirs(folder, mode=0o700, exist_ok=True)
        ai_write_memory(folder)
        # A user signs in as their own Linux user, in a sandbox that holds their login folder alone
        if not is_admin():
            ai_hand_over(ai_uid())
            sandbox = ai_sandbox(ai_uid(), "", "", {"TERM": "xterm-256color", **ai_inside_env({}, "", run_as=ai_owner(ai_uid()))}, pty=True, user=me())
            return "Sign in to Claude", ["/bin/bash", "-c", AI_SCRIPT, "harbor-ai", *sandbox], folder
        return "Claude for every server" if data.get("token") is True else "Sign in to Claude", ["/bin/bash", "-c", AI_SCRIPT], folder
    if kind == "shell":
        site = data.get("site") or ""
        if site:
            site = site_arg(data)
            cwd = os.path.join(WEB_ROOT, site)
            title = "Shell: " + site
            if data.get("path"):
                cwd = safe_path(data["path"])
                if not os.path.isdir(cwd):
                    abort(400, "Unknown folder")
                title = "Shell: " + (data.get("label") or rel(cwd))[:60]
            if not is_admin():
                return title, user_shell(site, cwd), cwd
            return title, [bash, "-l"], cwd
        # Named by the server, as a shell on another one is: several servers' shells are told apart
        return "Shell: " + socket.gethostname().split(".")[0], [bash, "-l"], "/"
    if kind == "server_shell":
        # A shell on a Linux server in Servers (its card's More, Shell): over SSH with Harbor's own key, as its login
        # there, an administrator's alone
        from harbor.server.servers import ssh as server_ssh
        name = str(data.get("name") or "")
        entry = learnt_servers().get(name) if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name) else None
        if not entry or entry.get("kind") == "windows" or not entry.get("host"):
            abort(400, "Not a Linux server in Servers")
        entry = {**entry, "port": int(entry.get("port") or 22), "user": entry.get("user") or "root"}
        return f"Shell: {name}", [*server_ssh(entry), "-t", f"{entry['user']}@{entry['host']}"], "/"
    if kind == "publish_both":
        site = site_arg(data)
        local = publish_entry(site)
        # Publish all on the site page publishes the environments only. The multi action also publishes the main site.
        main_too = not data.get("environments_only")
        if main_too:
            if not local:
                abort(400, "This site has no test publish script")
            if not site_migrated(site):
                build_command({"kind": "script", "site": site, "script": os.path.basename(local)})
        root = os.path.join(WEB_ROOT, site)
        targets = target_ids(root)
        if not targets:
            abort(400, "Unknown script")
        for target in targets:
            build_command({"kind": "script", "site": site, "script": "publish_prod.sh", "target": target})
        # A user publishes to the environments they have access to; the others are left as they are. In the order
        # the work goes: the main site, then Development, Test, Staging and Production
        active = environment_order(root, allowed_targets(site, publishable_targets(site, root), "publish"))
        if not active and not main_too:
            abort(400, "No environment to publish to: they no longer exist on their servers")
        return ("Publish all: " if main_too else "Publish environments: ") + site, [
            sys.executable, os.path.join(LIB_DIR, "publish_status.py"),
            "both", root, *([local] if main_too else []),
            *(publish_entry(site, target) for target in active),
        ], root
    if kind == "env_script":
        # An environment's own custom script: here as root, from a folder only root may write; on another Linux server
        # over SSH, as Harbor's other actions there
        site = site_arg(data)
        target = target_arg(site, data)
        script = data.get("script", "")
        if not isinstance(script, str) or not CUSTOM_SCRIPT_RE.fullmatch(script):
            abort(400, "Unknown script")
        folder = env_scripts_dir(site, target)
        title = "%s · %s: %s" % (site, target, script)
        if folder is None:
            remote_site(site, target)
            return title, ["/usr/bin/env", "VNS_TARGET=" + target, "VNS_SCRIPT=" + script, *harbor_argv("remote_site.sh"), site, "run_script"], WEB_ROOT
        path = os.path.realpath(os.path.join(folder, script))
        if os.path.dirname(path) != os.path.realpath(folder) or not os.path.isfile(path):
            abort(400, "Unknown script")
        return title, [bash, runnable(path)], os.path.dirname(folder)
    if kind == "script" and (site_migrated(site_arg(data)) or harbor_clears_logs(site_arg(data), data.get("script"))):
        site = site_arg(data)
        script = data.get("script", "")
        if not SCRIPT_RE.match(script):
            abort(400, "Unknown script")
        target = target_arg(site, data) if data.get("target") else ("prod" if script in HARBOR_TARGET_SCRIPTS else "")
        argv = harbor_script_command(site, script, target)
        root = os.path.join(WEB_ROOT, site)
        if script in ("publish.sh", "publish_local.sh", "publish_prod.sh") and glob.glob(os.path.join(root, "*.csproj")):
            argv = [sys.executable, os.path.join(LIB_DIR, "publish_status.py"),
                    "run", root, target_scope(target) if script == "publish_prod.sh" else "test", *argv]
        return "%s: %s" % (site, script), argv, root
    if kind == "script":
        site = site_arg(data)
        script = data.get("script", "")
        target = target_arg(site, data) if data.get("target") else "prod"
        folder = target_folder(os.path.join(WEB_ROOT, site), target)
        # A site published from a machine: its own scripts in Harbor's state, where only root can write
        if target == "prod" and os.path.isfile(os.path.join(own_scripts_dir(site), script)):
            folder = own_scripts_dir(site)
        path = os.path.realpath(os.path.join(folder, script))
        if not SCRIPT_RE.match(script) or os.path.dirname(path) != os.path.realpath(folder) or not os.path.isfile(path):
            abort(400, "Unknown script")
        argv = [bash, runnable(path)]
        folder = os.path.join(WEB_ROOT, site) if folder == own_scripts_dir(site) else folder
        root = os.path.join(WEB_ROOT, site)
        if script in ("publish.sh", "publish_local.sh", "publish_prod.sh") and glob.glob(os.path.join(root, "*.csproj")):
            argv = [sys.executable, os.path.join(LIB_DIR, "publish_status.py"),
                    "run", root, target_scope(target) if script == "publish_prod.sh" else "test", *argv]
        return "%s: %s" % (site, script), argv, folder
    if kind == "dotnet_package":
        site = site_arg(data)
        if site_info(site, {})["kind"] not in ("csharp", "umbraco"):
            abort(400, "NuGet packages can only be managed for C# sites")
        action = data.get("action", "")
        package = data.get("package", "")
        # Removing can take several at once: one task, one restore after them
        packages = data.get("packages") if action == "remove" and isinstance(data.get("packages"), list) else [package]
        if (action not in ("add", "remove") or not packages or len(packages) > 50
                or any(not isinstance(item, str) or not PACKAGE_RE.fullmatch(item) for item in packages)):
            abort(400, "Invalid package action or name")
        package = packages[0]
        projects = sorted(glob.glob(os.path.join(WEB_ROOT, site, "*.csproj")))
        if len(projects) != 1:
            abort(400, "Expected exactly one C# project in this site")
        version = data.get("version", "")
        if action == "add":
            if not isinstance(version, str) or len(version) > 128 or (version and not VERSION_RE.fullmatch(version)):
                abort(400, "Invalid package version")
            # Without a version given, the newest stable one that runs on the project's .NET is named
            version = version or newest_package_version(package, projects[0])
            change = ["set", projects[0], package, version]
            title = "Add NuGet package: " + package
        else:
            change = ["remove", projects[0], *packages]
            title = "Remove NuGet package" + ("s: " + ", ".join(packages) if len(packages) > 1 else ": " + package)
        # The project file is changed as text, never with dotnet add/remove: dotnet reads the project with MSBuild, which
        # can run code, and this runs as root (lib/csproj_packages.py). The restore, which can run build steps, runs as
        # the build user, once after them
        edit = [sys.executable, os.path.join(LIB_DIR, "csproj_packages.py"), *change]
        restore = [sys.executable, os.path.join(LIB_DIR, "build_as.py"), "--", "dotnet", "restore"]
        argv = ["/bin/bash", "-c", " && ".join(" ".join(shlex.quote(item) for item in command) for command in (edit, restore))]
        return title + " (" + site + ")", argv, os.path.dirname(projects[0])
    if kind == "create_prod":
        site = site_arg(data)
        # api_term replaces the command with harbor env create and this site's values
        scripts = os.path.join(WEB_ROOT, site, "scripts")
        # A migrated site has no scripts folder (phase 6): it runs in the site's folder
        return "Add environment: " + site, [bash], scripts if os.path.isdir(scripts) else os.path.join(WEB_ROOT, site)
    if kind == "move_env":
        site = site_arg(data)
        target = target_arg(site, {"target": data.get("environment_id")})
        prod = parse_prod(os.path.join(WEB_ROOT, site), target) or {}
        if prod.get("PROD_TARGET") == "windows" and not data.get("copy"):
            abort(400, "An environment on a Windows server cannot be migrated")
        return ("Copy" if data.get("copy") else "Migrate") + " environment: " + site, [*harbor_argv("move_env.sh"), site, target], HARBOR_DIR
    if kind == "move_site":
        site = site_arg(data)
        if site == ADMIN_SITE:
            abort(400, "The admin site cannot be moved")
        if managed_by(site):
            abort(400, "This site is an environment of a main site on another server. Move it from there.")
        return ("Copy" if data.get("copy") else "Migrate") + " site: " + site, [*harbor_argv("move_site.sh"), site], HARBOR_DIR
    if kind == "adopt_site":
        site = site_arg(data)
        main = data.get("main", "")
        if not isinstance(main, str) or main not in site_dirs() or main == site:
            abort(400, "Unknown main site")
        environment = data.get("environment", "")
        if environment not in ("", "Development", "Test", "Staging", "Production"):
            abort(400, "Invalid environment")
        return "Move under %s: %s" % (main, site), [*harbor_argv("adopt_site.sh"), site, main, *(["--environment", environment] if environment else [])], HARBOR_DIR
    if kind == "release_site":
        site = site_arg(data)
        return "Move out: " + site, [*harbor_argv("adopt_site.sh --release"), site, target_arg(site, data),
                                     *(["--main-site"] if data.get("main_site") is True else [])], HARBOR_DIR
    if kind == "rename_site":
        # A site's name a mistake: its folder, service, config and Harbor's records under a new one (harbor/sites/rename.py)
        site = site_arg(data)
        new = str(data.get("new_name") or "").strip().lower()
        # Its C# project's new name too, when it is given one
        project = str(data.get("project") or "").strip()
        if project and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", project):
            abort(400, "A project name has letters, numbers, dots, hyphens and underscores")
        if not NAME_RE.fullmatch(new) or new in (".", "..") or (new == site and not project):
            abort(400, "Give it a new name: letters, numbers, dots and hyphens")
        if site == ADMIN_SITE:
            abort(400, "The admin site keeps its name")
        title = f"Rename {site} to {new}" if new != site else f"Rename the project of {site} to {project}"
        return title, ["/usr/bin/python3", HARBOR_COMMAND, "site", "rename", site, new, *(["--project", project] if project else []),
                       *(["--binding"] if data.get("binding") is True else [])], HARBOR_DIR
    if kind == "rename_env":
        # An environment here given a new name: its service, config and certificate's folder (harbor/sites/rename.py)
        site = site_arg(data)
        target = target_arg(site, data)
        new = str(data.get("new_name") or "").strip().lower()
        if not NAME_RE.fullmatch(new) or new in (".", ".."):
            abort(400, "Give it a new name: letters, numbers, dots and hyphens")
        return f"Rename {site} · {target} to {new}", with_target(["/usr/bin/python3", HARBOR_COMMAND, "env", "rename", site, new,
                                                                  *(["--binding"] if data.get("binding") is True else [])], target), HARBOR_DIR
    if kind == "to_environment":
        # A main site made an environment as it is laid out on a server, or back (harbor/sites/to_environment.py)
        site = site_arg(data)
        back = data.get("back") is True
        # It changes the site itself: its name typed to confirm, so it is never done by a slip
        if data.get("confirmation") != site:
            abort(400, f"Type {site} to confirm.")
        return ("Convert to main site: " if back else "Convert to environment: ") + site, \
            ["/usr/bin/python3", HARBOR_COMMAND, "site", "to-environment", site, *(["--back"] if back else [])], HARBOR_DIR
    if kind == "convert_kind" and data.get("to") == "html":
        # A Python or C# site whose folder's root holds HTML pages again, made an HTML site (harbor/sites/convert_kind.py)
        site = site_arg(data)
        rest = data.get("rest", "move")
        if rest not in ("move", "delete"):
            abort(400, "What the app left in the folder is moved out of it or deleted")
        return "Convert to HTML: " + site, ["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-kind", site, "--to", "html", "--rest", rest], HARBOR_DIR
    if kind == "convert_kind":
        # An HTML site whose folder now holds a Python app or a C# project or build (harbor/sites/convert_kind.py)
        site = site_arg(data)
        files = data.get("root_files", "keep")
        if files not in ("move", "delete", "keep"):
            abort(400, "The files in the folder's root are moved, deleted or kept")
        return "Convert to " + {"python": "Python", "csharp": "C#"}.get(site_convertible(site), "another kind") + ": " + site, \
            ["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-kind", site, "--root-files", files], HARBOR_DIR
    if kind == "setup_site":
        site = site_arg(data)
        certificate = data.get("certificate", "y")
        if certificate not in ("y", "n"):
            abort(400, "Invalid certificate option")
        binding = data.get("binding", "")
        if not isinstance(binding, str):
            abort(400, "Invalid binding")
        if binding in ("", "*"):
            any_name_site()
            binding = "*"
        else:
            binding = dns_name(binding, "binding", fully_qualified=certificate == "y", short=certificate == "n")
        environment = data.get("environment", "")
        if environment not in ("", "Development", "Test", "Staging", "Production"):
            abort(400, "Invalid environment")
        return "Set up site: " + site, [*harbor_argv("setup_site.sh"), site, binding, certificate, environment], HARBOR_DIR
    if kind == "data_sync_settings":
        site = site_arg(data)
        site_id = data_sync_id(site, data.get("id"))
        return "Sync setup: " + site, [*harbor_argv("data_sync.sh"), site, "settings", site_id], HARBOR_DIR
    if kind == "data_sync":
        site = site_arg(data)
        source = data_sync_id(site, data.get("source"))
        destinations = destination_list(data.get("destination"))
        config = _data_sync_module.load(os.path.join(WEB_ROOT, site))
        for destination in destinations:
            data_sync_id(site, destination)
            try:
                _data_sync_module.kinds(config, source, destination)
            except ValueError as exc:
                abort(400, str(exc))
        # Sync everything: the settings first where they are behind, in the same task
        first = ["--settings-first"] if data.get("settings_first") is True else []
        return "Sync data: " + site, [*harbor_argv("data_sync.sh"), site, "sync", source, ",".join(destinations), *first], HARBOR_DIR
    if kind == "sync_env":
        site = site_arg(data)
        source = data.get("source", "")
        destination = data.get("destination", "")
        targets = target_ids(os.path.join(WEB_ROOT, site))
        if source != "main" and source not in targets:
            abort(400, "Unknown source environment")
        if destination != "all":
            destinations = destination_list(destination)
            if any(item not in targets or item == source for item in destinations):
                abort(400, "Unknown destination environment")
            config = _data_sync_module.load(os.path.join(WEB_ROOT, site))
            for item in destinations:
                try:
                    _data_sync_module.settings_allowed(config, source, item)
                except ValueError as exc:
                    abort(400, str(exc) + ". Change it in Sync setup.")
            destination = ",".join(destinations)
        return "Sync: " + site, [*harbor_argv("sync_env.sh"), site, source, destination], HARBOR_DIR
    if kind == "usync_import":
        site = site_arg(data)
        environment = data.get("environment") or "main"
        if site == ADMIN_SITE or environment != "main" and environment not in target_ids(os.path.join(WEB_ROOT, site)):
            abort(400, "Unknown environment")
        content = data.get("content") or ""
        if content not in ("", "export", "import"):
            abort(400, "Export or import")
        if content:
            return content.capitalize() + " content: " + site, ["/usr/bin/python3", HARBOR_COMMAND, "site", "content", content, site, "--environment", environment], HARBOR_DIR
        return "Import settings: " + site, ["/usr/bin/python3", HARBOR_COMMAND, "site", "import-settings", site, "--environment", environment], HARBOR_DIR
    if kind == "unit_tool":
        site = site_arg(data)
        unit = data.get("unit", "")
        tool = data.get("tool", "")
        if unit not in site_units(site):
            abort(400, "Unknown service")
        service = "/etc/systemd/system/%s.service" % service_name(unit)
        conf = "/etc/apache2/sites-available/%s.conf" % unit
        if tool == "check_service":
            return "Service: " + unit, [bash, "-c", 'clear; systemctl status "$1" --no-pager -l', "x", service_name(unit)], WEB_ROOT
        if tool == "edit_service":
            code = ('clear; nano "$1"; read -r -p "Reload daemon and restart service? [Y/n]: " a; '
                    'if [[ ! $a =~ ^[nN] ]]; then systemctl daemon-reload && systemctl restart "$2"; systemctl status "$2" --no-pager; fi')
            return "Edit service: " + unit, [bash, "-c", code, "x", service, service_name(unit)], WEB_ROOT
        if tool == "edit_conf":
            code = ('clear; nano "$1"; read -r -p "Test config and reload apache? [Y/n]: " a; '
                    'if [[ ! $a =~ ^[nN] ]]; then apache2ctl configtest && systemctl reload apache2; fi')
            return "Edit config: " + unit, [bash, "-c", code, "x", conf], WEB_ROOT
        abort(400, "Unknown tool")
    if kind == "apache":
        tool = data.get("tool", "")
        if tool == "restart":
            return "Restart Apache", [bash, "-c", 'clear; apache2ctl configtest && systemctl restart apache2 && echo "Apache restarted" ; systemctl status apache2 --no-pager | head -n 12'], WEB_ROOT
        if tool == "configtest":
            return "Apache config test", [bash, "-c", "clear; apache2ctl configtest"], WEB_ROOT
        abort(400, "Unknown tool")
    if kind == "register_env":
        return "Add existing site: " + site_arg(data), [*harbor_argv("register_env.sh"), site_arg(data)], HARBOR_DIR
    if kind == "copy_site":
        takes_no_sites("make the copy")
        source = site_arg(data)
        if managed_by(source):
            abort(400, "This site is an environment of a main site on another server. Make the copy from there.")
        # A site with environments is copied without them: the copy is a site of its own
        if source == ADMIN_SITE:
            abort(400, "The admin site cannot be copied.")
        target = dns_name(data.get("target", ""), "site name")
        binding = dns_name(data.get("binding", ""), "binding", fully_qualified=True)
        if any(service_name(name) == service_name(target) for name in site_dirs()):
            abort(400, "The destination site already exists.")
        database = data.get("database", "")
        if not isinstance(database, str) or len(database) > 128 or any(char in database for char in "\0\r\n;\"'"):
            abort(400, "Invalid database name")
        connection = data.get("connection")
        if connection is not None:
            if not isinstance(connection, dict) or set(connection) != {"server", "database", "username", "password"}:
                abort(400, "Enter SQL server, database, username and password.")
            for key, value in connection.items():
                if not isinstance(value, str) or not value.strip() or len(value) > (128 if key == "database" else 4096) or any(
                        char in value for char in "\0\r\n"):
                    abort(400, "Invalid SQL connection field: " + key)
        argv = [*harbor_argv("copy_site.sh"), source, target, binding]
        project = data.get("project", "")
        if project:
            if not isinstance(project, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", project):
                abort(400, "Invalid project name")
            if len(glob.glob(os.path.join(glob.escape(os.path.join(WEB_ROOT, source)), "*.csproj"))) != 1:
                abort(400, "The site needs exactly one project to rename it")
        if database.strip():
            argv.append(database.strip())
        # A move: the copy takes over, and the site here is removed once it runs (only a site without environments)
        remove = data.get("remove_here")
        if remove:
            if target_ids(os.path.join(WEB_ROOT, source)):
                abort(400, "A site with environments cannot be moved this way: the copy leaves its environments out.")
            argv += ["--remove-source", "all" if data.get("delete_local") == "y" else "config"]
        elif data.get("stop_source"):
            argv.append("--stop-source")
        if project:
            argv = ["/usr/bin/env", "VNS_COPY_PROJECT=" + project, *argv]
        # Set up with HTTPS, as chosen in the dialog (offered when DNS points here)
        if data.get("https") in ("y", "n"):
            argv = ["/usr/bin/env", "VNS_COPY_HTTPS=" + data["https"], *argv]
        return "Copy site: " + source, argv, HARBOR_DIR
    if kind == "create_site":
        takes_no_sites("make the site")
        site = dns_name(data.get("site", ""), "site name")
        site_type = data.get("type", "")
        if site_type not in ("html", "python", "csharp"):
            abort(400, "Invalid site name, type or binding")
        if any(service_name(existing) == service_name(site) for existing in site_dirs()):
            abort(400, "The site already exists")
        certificate = data.get("certificate", "y")
        if certificate not in ("y", "n"):
            abort(400, "Invalid certificate option")
        # * is the site that answers any name. create_site.sh gives it this server's name, and refuses a
        # certificate when that name has no dot. A name without a dot is only for a site without a certificate.
        binding = data.get("binding", "")
        if not isinstance(binding, str):
            abort(400, "Invalid binding")
        if binding in ("", "*"):
            any_name_site()
            binding = "*"
        else:
            binding = dns_name(binding, "binding", fully_qualified=certificate == "y", short=certificate == "n")
            # The certificate is issued as the site is created: it fails while DNS points elsewhere
            if certificate == "y" and not points_here(binding):
                abort(400, display_dns_name(binding) + " does not point to this server yet, so no certificate can be issued. "
                      "Create the site with HTTP only, and use Issue certificate once DNS points here.")
        args = [site, site_type, "", "", "", binding, "", "", certificate]
        if site_type == "csharp" and data.get("external"):
            # Published from an external source: made now from an empty project's build, which its publishes replace
            project = data.get("project") or service_name(site)
            if project == data.get("site"):
                project = service_name(site)
            environment = data.get("environment") or "Production"
            if not isinstance(project, str) or not PROJECT_RE.match(project) or environment not in ("Development", "Test", "Staging", "Production"):
                abort(400, "Invalid project name or environment")
            return "Create: " + site, ["/usr/bin/python3", HARBOR_COMMAND, "site", "create-external", site, "--project", project,
                                       "--binding", binding, "--https", certificate, "--environment", environment], HARBOR_DIR
        if site_type == "csharp":
            legacy = "csharp" in data
            template = data.get("template") or ""
            version = data.get("version") or ""
            if not isinstance(template, str) or not isinstance(version, str):
                abort(400, "Invalid template name or version")
            template = template.strip()
            csharp = (data.get("csharp") or "umbraco") if legacy else ("umbraco" if template.lower() == "umbraco" else "empty")
            if csharp == "umbraco":
                template = ""
            project = data.get("project") or service_name(site)
            if project == data.get("site"):
                project = service_name(site)
            # A new site is where development happens: Development, published to _development
            publish = data.get("publish", "_development")
            if not isinstance(publish, str):
                abort(400, "Invalid publish folder")
            publish = publish.strip() or "."
            build = data.get("build") or "Debug"
            environment = data.get("environment") or ("Production" if build == "Release" else "Development")
            if environment not in ("Development", "Test", "Staging", "Production"):
                abort(400, "Invalid environment")
            version = version.strip()
            if csharp == "umbraco" and not version:
                version = default_umbraco_version()
                if not version:
                    abort(500, "The default Umbraco version could not be determined.")
            if legacy and csharp != "umbraco":
                version = ""
            if csharp not in ("umbraco", "empty") or build not in ("Debug", "Release"):
                abort(400, "Invalid C# options")
            if not PROJECT_RE.match(project) or (publish != "." and not FOLDER_RE.fullmatch(publish)):
                abort(400, "Invalid project name or publish folder")
            if version and not VERSION_RE.fullmatch(version):
                abort(400, "Invalid template version")
            if template and not PROJECT_RE.fullmatch(template):
                abort(400, "Invalid template name")
            if csharp == "empty":
                try:
                    match = next((item for item in installed_dotnet_templates()
                                  if item["short_name"].casefold() == (template or "web").casefold()), None)
                except (OSError, subprocess.SubprocessError, ValueError) as exc:
                    app.logger.error("Could not validate template: %s", exc)
                    abort(502, "Could not validate the template. Check server logs and try again.")
                if match is None:
                    abort(400, "Choose an installed web template by its exact short name.")
                if template:
                    template = match["short_name"]
            package = ""
            if csharp == "empty" and version:
                try:
                    metadata = installed_template_packages().get(template or "web", {})
                except (OSError, subprocess.SubprocessError, ValueError) as exc:
                    app.logger.error("Could not resolve template package: %s", exc)
                    abort(502, "Could not resolve the installed template package. Check server logs.")
                package = metadata.get("package", "")
                if not package or not PACKAGE_RE.fullmatch(package):
                    abort(400, "A version requires a template from an installed NuGet template package. SDK templates use the installed SDK version.")
            args = [site, site_type, csharp, version, project, binding, publish, build, certificate, template, environment]
            if package:
                args.append(package)
        return "Create: " + site, [*harbor_argv("create_site.sh"), *args], HARBOR_DIR
    if kind == "fix_permissions":
        site = site_arg(data)
        scope = data.get("scope", "test")
        if scope not in ("test", "prod") or site == ADMIN_SITE:
            abort(400, "Invalid permissions target")
        argv = [*harbor_argv("fix_permissions.sh"), site, scope]
        if scope == "prod":
            argv = with_target(argv, target_arg(site, data))
        return "Fix permissions: " + site, argv, HARBOR_DIR
    if kind == "change_binding":
        site = site_arg(data)
        # A name without a dot is allowed here: the script refuses it for a site with a certificate.
        # An empty binding or * makes the site answer any name, which only a site on this server can.
        binding = data.get("binding", "")
        if not isinstance(binding, str):
            abort(400, "Invalid binding")
        if binding in ("", "*"):
            if data.get("scope") == "prod":
                abort(400, "An environment needs a binding")
            any_name_site(check_taken=False)
            binding = "*"
        else:
            binding = dns_name(binding, "binding", short=True)
        argv = [*harbor_argv("change_binding.sh"), site, binding]
        if "aliases" in data:
            aliases = data["aliases"]
            if not isinstance(aliases, str) or len(aliases) > 4096:
                abort(400, "Invalid aliases")
            alias_names = []
            for alias in re.split(r"[\s,]+", aliases.strip()):
                if not alias:
                    continue
                alias = dns_name(alias, "alias", short=True)
                if alias != binding and alias not in alias_names:
                    alias_names.append(alias)
            if len(alias_names) > 99:
                abort(400, "A certificate can include at most 99 aliases")
            aliases = " ".join(alias_names)
            argv.append(aliases)
            argv.append("--yes")
        if data.get("scope") == "prod":
            argv[2:4] = HARBOR_WRAPPERS["change_binding_prod.sh"]
            return "Prod bindings: " + site, with_target(argv, target_arg(site, data)), HARBOR_DIR
        return "Bindings: " + site, argv, HARBOR_DIR
    if kind == "prod_action":
        site = site_arg(data)
        action = data.get("action", "")
        if action not in ("issue_certificate", "change_env"):
            abort(400, "Unknown action")
        args = []
        if action == "change_env":
            environment = data.get("environment", "")
            if environment not in ("Development", "Test", "Staging", "Production"):
                abort(400, "Invalid environment")
            args.append(environment)
        else:
            args.append("--yes")
            certificate_names_point(site, data)
        if data.get("scope") == "test":
            if not os.path.isdir(os.path.join(WEB_ROOT, site)):
                abort(404, "Unknown site")
            return "Test %s: %s" % (action.replace("_", " "), site), [*harbor_argv("test_action.sh"), site, action, *args], HARBOR_DIR
        return "Prod %s: %s" % (action.replace("_", " "), site), with_target([*harbor_argv("prod_action.sh"), site, action, *args], target_arg(site, data)), HARBOR_DIR
    if kind == "delete_user_made":
        # What a deleted user made, deleted with them when the administrator chose so: each site whole, each database
        # with its own login, as their Delete buttons do; a step each
        steps = []
        for site in data.get("sites") or []:
            if site not in site_dirs() or site == ADMIN_SITE:
                abort(400, "Unknown site")
            steps.append({"title": f"Delete {site}", "argv": [*harbor_argv("delete_site.sh"), site, "n", "all"]})
        databases = data.get("databases") or {}
        if not isinstance(databases, dict):
            abort(400, "Expected databases by connection")
        for connection, names in databases.items():
            try:
                with SQL_LOCK:
                    _sql_module.connection(SQL_CONNECTIONS, connection)
                for name in names:
                    _sql_module.identifier(name)
            except (ValueError, TypeError) as exc:
                abort(400, str(exc))
            for name in names:
                payload = {"action": "drop", "database": name, "confirmation": name, "delete_login": True}
                steps.append({"title": f"Delete the database {name}", "argv": [sys.executable, SQL_HELPER, SQL_CONNECTIONS, connection, json.dumps(payload)]})
        if not steps:
            abort(400, "Nothing to delete")
        return "Delete what the user made", [sys.executable, os.path.join(LIB_DIR, "run_steps.py"), json.dumps(steps)], "/"
    if kind == "delete_site":
        site = site_arg(data)
        if site == ADMIN_SITE:
            abort(400, "The admin site cannot delete itself")
        certificates = "y" if data.get("certificates") else "n"
        scope = data.get("scope") or "all"
        if scope not in ("all", "test", "prod"):
            abort(400, "Invalid scope")
        argv = [*harbor_argv("delete_site.sh"), site, certificates, scope]
        if scope == "prod":
            argv = with_target(argv, target_arg(site, data))
            # An environment on another server Harbor cannot reach: only removed here, its site there not touched
            if data.get("only_here") is True:
                argv = ["/usr/bin/env", "VNS_DELETE_ONLY_HERE=1", *argv]
        return "Delete " + scope + ": " + site, argv, HARBOR_DIR
    abort(400, "Unknown task")


def multi_sync_task(site, info, action):
    """Sync from a main site to its environments, as its Sync setup allows and where the user may: the settings
    (sync_settings), content and media (sync_data), or both, the settings first (sync_all). {"argv", "cwd"} or {"skip"}"""
    if info["kind"] != "umbraco":
        return {"skip": "Not an Umbraco site"}
    root = os.path.join(WEB_ROOT, site)
    targets = environment_order(root, target_ids(root))
    if not targets:
        return {"skip": "No environments"}
    config = _data_sync_module.load(root)

    def allowed(check, verb):
        found = []
        for target in allowed_targets(site, targets, verb):
            try:
                check(config, "main", target)
                found.append(target)
            except ValueError:
                pass
        return found

    settings_to = allowed(_data_sync_module.settings_allowed, "sync_settings") if action != "sync_data" else []
    data_to = allowed(_data_sync_module.kinds, "sync_data") if action != "sync_settings" else []
    commands = []
    if data_to:
        commands.append(build_command({"kind": "data_sync", "site": site, "source": "main", "destination": ",".join(data_to),
                                       "settings_first": action == "sync_all"})[1])
    # Settings to the environments that take settings but not data (sync_all), or to all that take them (sync_settings)
    settings_only = [target for target in settings_to if action == "sync_settings" or target not in data_to]
    if settings_only:
        commands.append(build_command({"kind": "sync_env", "site": site, "source": "main", "destination": ",".join(settings_only)})[1])
    if not commands:
        return {"skip": {"sync_settings": "No environment takes settings from it (Sync setup)",
                         "sync_data": "No environment takes content or media from it (Sync setup)"}.get(action, "Sync setup allows nothing from it")}
    if len(commands) == 1:
        return {"argv": commands[0], "cwd": HARBOR_DIR}
    # One after the other in the same task: both use the main site's uSync export
    script = "; ".join(f"{shlex.join(argv)} || failed=1" for argv in commands) + "; exit ${failed:-0}"
    return {"argv": ["/bin/bash", "-c", script], "cwd": HARBOR_DIR}


def allowed_targets(site, targets, action):
    """The environments of a site the logged-in user may do action on, and that are not locked (Publish all and the
    multi actions leave a locked one out)"""
    locked = env_locks(site) if is_admin() else {}
    return [target for target in targets if target not in locked and access.can(me(), site, target, action)]


def sees_session(s):
    """Administrators see every task; a user sees the ones they started"""
    return is_admin() or getattr(s, "owner", None) == me()["id"]


# Tasks that run as root by choice, or open a shell: only for administrators
ADMIN_TASKS = {"servers", "server_tool", "server_shell", "delete_user_made", "install_sql_tools", "update_system", "remote_tool", "move_env", "move_site", "adopt_site", "release_site",
               "setup_site", "convert_kind", "to_environment", "unit_tool", "apache", "register_env", "windows_import", "windows_refresh", "windows_refresh_all", "windows_take_over",
               "windows_move", "windows_move_refresh", "windows_move_refresh_all", "windows_move_take_over", "convert_site", "convert_delete", "convert_rollback", "convert_move",
               "sql_transfer", "sql_convert", "sql_convert_across", "site_export", "export_restore", "rename_site", "rename_env"}


def env_of(site, data, scope_key="scope"):
    """The environment a task is about: "main", or the environment named in it"""
    return (data.get("target") or "prod") if data.get(scope_key) == "prod" else "main"


# ---- who made what (1.0.82): connections, databases and logins, by anyone (an administrator too), for administrators to
# see. What users made before is in their own record (made, and a connection they own); an administrator's before is
# not known.
def note_made(kind, name, connection=None, user_id=None):
    """name of kind (connections, databases, logins), on connection, made now by user_id (the one asking)"""
    if not name:
        return
    with CONFIG_LOCK:
        place = cfg.setdefault("made_by", {}).setdefault(kind, {})
        if connection:
            place = place.setdefault(connection, {})
        place[name] = {"by": user_id or (me() or {}).get("id", ""), "at": int(time.time())}
        save_config()


def forget_made_by(kind, name, connection=None):
    """A site or database gone (deleted, dropped): out of the register of who made it, and out of every user's and
    template's grants, so no card shows it any more (a connection given every database, *, keeps that)"""
    changed = False
    with CONFIG_LOCK:
        place = (cfg.get("made_by") or {}).get(kind) or {}
        if connection:
            place = place.get(connection) or {}
        if place.pop(name, None) is not None:
            changed = True
        for item in [*cfg.get("users", []), *[template.get("access") or {} for template in cfg.get("user_templates", [])]]:
            if kind == "sites" and isinstance(item.get("sites"), dict) and name in item["sites"]:
                del item["sites"][name]
                changed = True
            if kind == "databases" and connection:
                grant = (item.get("connections") or {}).get(connection)
                if isinstance(grant, dict) and isinstance(grant.get("databases"), list) and name in grant["databases"]:
                    grant["databases"] = [database for database in grant["databases"] if database != name]
                    changed = True
        if changed:
            save_config()
    if changed and has_members():
        threading.Thread(target=push_master_users, daemon=True).start()


def rename_site_records(old, new):
    """A site renamed: the register of who made it, every user's and template's grant of it and their record of what
    they made, under its new name"""
    with CONFIG_LOCK:
        place = (cfg.get("made_by") or {}).get("sites") or {}
        if old in place:
            place[new] = place.pop(old)
        for item in [*cfg.get("users", []), *[template.get("access") or {} for template in cfg.get("user_templates", [])]]:
            if isinstance(item.get("sites"), dict) and old in item["sites"]:
                item["sites"][new] = item["sites"].pop(old)
            made = (item.get("made") or {}).get("sites")
            if isinstance(made, list) and old in made:
                made[made.index(old)] = new
        save_config()
    if has_members():
        threading.Thread(target=push_master_users, daemon=True).start()
    return True


def maker(kind, name, connection=None):
    """Who made it: {"name", "user"} (user: not an administrator), from the register, else a user's own record of what
    they made; None when not known"""
    place = (cfg.get("made_by") or {}).get(kind) or {}
    if connection:
        place = place.get(connection) or {}
    found = place.get(name)
    if isinstance(found, dict) and found.get("by"):
        person = access.find(cfg, found["by"])
        return {"name": access.label(cfg, found["by"]), "user": bool(person) and not access.is_admin(person)}
    for user in cfg.get("users", []):
        mine = ((kind == "connections" and ((user.get("connections") or {}).get(name) or {}).get("owned"))
                or (kind in ("databases", "logins") and name in (((user.get("made") or {}).get(kind) or {}).get(connection) or []))
                or (kind == "sites" and name in ((user.get("made") or {}).get("sites") or [])))
        if mine:
            return {"name": access.label(cfg, user.get("id")), "user": not access.is_admin(user)}
    return None


def claim_unknown_sites():
    """Once on each server (1.0.161): the sites Harbor was not told who made (made before it kept it, in 1.0.82, or
    imported from Windows, set up from a folder or migrated here) are its own administrator's, who set it up. Until then
    every site was theirs: Harbor ran at no customer's yet. A site made after it is noted as it is made."""
    if cfg.get("made_by_claimed"):
        return
    with CONFIG_LOCK:
        if cfg.get("made_by_claimed"):
            return
        place = cfg.setdefault("made_by", {}).setdefault("sites", {})
        now = int(time.time())
        for name in site_dirs():
            if name != ADMIN_SITE and name not in place and not maker("sites", name):
                place[name] = {"by": access.ROOT, "at": now}
        cfg["made_by_claimed"] = now
        save_config()


def made_by(kind, name, connection=None):
    """Who made it, by name; "" when not known"""
    return (maker(kind, name, connection) or {}).get("name", "")


def given_to(allowed):
    """The users (not administrators, not locked) a thing is given to, by name, for an administrator to see"""
    return sorted((access.label(cfg, user.get("id")) for user in cfg.get("users", [])
                   if isinstance(user, dict) and not access.is_admin(user) and not user.get("disabled") and allowed(user)), key=str.lower)


def remember_maker(data):
    """What a task makes or deletes, kept in the register when it has gone well: a site made or copied, or deleted; a
    database (and its login) made, copied or restored to, or dropped"""
    uid = (me() or {}).get("id", "")
    if data.get("kind") in ("create_site", "copy_site", "windows_import"):
        # The sites there are after it that were not before
        before = set(site_dirs())
        return lambda status: status == 0 and [note_made("sites", made, None, uid) for made in set(site_dirs()) - before]
    if data.get("kind") == "setup_site":
        # A folder there already, made a site: the one who set it up made it, unless Harbor knows another
        site = data.get("site", "")
        return lambda status: status == 0 and site in site_dirs() and not maker("sites", site) and note_made("sites", site, None, uid)
    if data.get("kind") == "delete_site" and (data.get("scope") or "all") == "all":
        return lambda status: status == 0 and not os.path.isdir(os.path.join(WEB_ROOT, data.get("site", ""))) and forget_made_by("sites", data.get("site", ""))
    if data.get("kind") != "sql_action":
        return None
    connection, action = data.get("connection"), data.get("action")
    if action in ("create", "copy", "restore"):
        made = data.get("database") if action == "create" else data.get("target")
        login = data.get("login") if isinstance(data.get("login"), str) else None
        def note(status):
            if status == 0:
                note_made("databases", made, connection, uid)
                if login:
                    note_made("logins", login, connection, uid)
        return note
    if action == "drop":
        return lambda status: status == 0 and forget_made_by("databases", data.get("database"), connection)
    return None


def authorize_task(data):
    """Stop a task the user may not start. Returns what to do when it has ended, when something the user creates
    should become theirs."""
    user = me()
    if access.is_admin(user):
        return None
    uid = user["id"]
    kind = data.get("kind")
    site = data.get("site", "")
    deny = lambda: abort(403, "You do not have access to do this.")
    need = lambda env, action: access.can(user, site, env, action) or deny()
    # An HTML site they made themselves, made a Python or C# site (or back): theirs, as everything on it is, while they
    # still have its files
    if kind == "convert_kind" and access.made_site(user, site):
        need("main", "files")
        return None
    if kind in ADMIN_TASKS:
        deny()
    if kind == "sql_action":
        identifier, action, database = data.get("connection"), data.get("action"), data.get("database")
        mapped = {"create": "create", "backup": "backup", "backup_all": "backup", "copy": "copy", "restore": "restore",
                  "drop": "delete", "delete_backup": "backup"}.get(action)
        if not mapped:
            deny()
        if action == "create":
            access.can_sql(user, identifier, None, "create") or deny()
        elif action == "backup_all":
            access.can_sql(user, identifier, "*", "backup") or deny()
        else:
            access.can_sql(user, identifier, database, mapped) or deny()
        # A database the user makes, copies to or restores as is theirs
        made = data.get("database") if action == "create" else data.get("target") if action in ("copy", "restore") else None
        if made:
            if action == "restore" and not access.can_sql(user, identifier, made, "view"):
                # Restoring over a database the user cannot see would replace someone else's
                databases = []
                try:
                    with SQL_LOCK:
                        databases = [item.get("name") for item in _sql_module.databases(_sql_module.connection(SQL_CONNECTIONS, identifier))]
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    pass
                if made in databases:
                    deny()
            # One more of their own: within how many they may make
            if made not in (((user.get("made") or {}).get("databases") or {}).get(identifier) or []):
                refused = access.may_make(user, "databases", connection=identifier)
                if refused:
                    abort(403, refused)
            return lambda status: status == 0 and grant(uid, lambda target: access.grant_database(target, identifier, made)
                                                       | access.record_made(target, "databases", made, identifier))
        if action == "drop":
            # One of theirs gone: it no longer counts against how many they may make
            return lambda status: status == 0 and grant(uid, lambda target: access.forget_made(target, "databases", database, identifier))
        return None
    if kind == "dns_move":
        # Moving a domain given them, where moving its DNS is theirs (Simply.com's Move to Cloudflare and back)
        name = str(data.get("domain") or "").strip().lower()
        if not (access.simply_part(user, "move") and access.dns_zone(user, name)):
            deny()
        return None
    if not (user.get("web")):
        deny()
    if kind == "shell":
        # The server's shell is an administrator's; a site's runs as the user's own Linux user (phase 8c)
        if not site:
            deny()
        need(env_of(site, data), "terminal")
    elif kind == "script":
        script = data.get("script", "")
        env = (data.get("target") or "prod") if script.endswith("_prod.sh") or data.get("target") else "main"
        # Only Harbor's own scripts are given by the right they stand for; any other runs as root as it is written, so
        # it is Run custom scripts, whatever its name (one called publish_x.sh, sent by a publish, is no publish)
        own = (isinstance(site, str) and bool(SCRIPT_RE.match(script)) and os.path.isfile(os.path.join(own_scripts_dir(site), script))
               or script not in HARBOR_SCRIPTS and script not in HARBOR_TARGET_SCRIPTS)
        action = ("scripts" if own else "publish" if script in ("publish.sh", "publish_local.sh", "publish_prod.sh")
                  else "clear_logs" if script in ("clear_logs.sh", "clear_logs_local.sh", "clear_logs_prod.sh")
                  else "sync_settings" if script == "sync_prod.sh" else "packages" if script == "outdated.sh" else "scripts")
        need(env, action)
    elif kind == "env_script":
        need(data.get("target") or "prod", "scripts")
    elif kind in ("dotnet_package", "update_package"):
        need("main", "packages")
    elif kind == "bulk":
        action = data.get("action")
        for name in data.get("sites") or []:
            site = name
            if action in ("check", "add", "remove", "outdated"):
                need("main", "packages")
            elif action in ("local", "clear_logs"):
                need("main", "publish" if action == "local" else "clear_logs")
            elif action.startswith("sync_"):
                # From the main site to the environments the user may sync to (the task leaves the rest out)
                verbs = {"sync_settings": ["sync_settings"], "sync_data": ["sync_data"]}.get(action, ["sync_settings", "sync_data"])
                any(access.can(user, name, "main", verb) for verb in verbs) or deny()
                any(access.can(user, name, env, verb) for env in target_ids(os.path.join(WEB_ROOT, name)) for verb in verbs) or deny()
            else:
                # Environments are published or cleared where the user has access (build_command leaves the rest out)
                verb = "publish" if action in ("prod", "both") else "clear_logs"
                if action in ("both", "clear_logs_all"):
                    need("main", verb)
                any(access.can(user, name, env, verb) for env in ["main", *target_ids(os.path.join(WEB_ROOT, name))]) or deny()
    elif kind == "publish_both":
        if not data.get("environments_only"):
            need("main", "publish")
        any(access.can(user, site, env, "publish") for env in target_ids(os.path.join(WEB_ROOT, site))) or deny()
    elif kind == "create_prod":
        any(access.can(user, site, env, "create_env") for env in ["main", *target_ids(os.path.join(WEB_ROOT, site))]) or deny()
        # Another server only one the master lets them make sites on (a master's user); a Windows server never a user's
        # A master's user: here only where this server hosts their environments, another server only one that does
        target = data.get("target", "local")
        if user.get("from_master"):
            if target == "windows" or target == "remote" and str(data.get("remote_server", "")) not in (user.get("envs_on") or []):
                deny()
            if target == "local" and not user.get("create_envs"):
                abort(403, "Their environments are not made on this server.")
        elif target in ("windows", "remote"):
            deny()
        before = set(target_ids(os.path.join(WEB_ROOT, site)))
        return lambda status: status == 0 and grant(uid, lambda target: [access.grant_environment(target, site, env)
                                                                    for env in set(target_ids(os.path.join(WEB_ROOT, site))) - before])
    elif kind == "usync_import":
        # What a publish does at its end, and a sync of settings to it
        env = data.get("environment") or "main"
        access.can(user, site, env, "publish") or need(env, "sync_data" if data.get("content") else "sync_settings")
    elif kind in ("data_sync_settings",):
        need(data.get("id") or "main", "sync_setup")
    elif kind == "data_sync":
        need(data.get("source") or "main", "sync_data")
        for env in str(data.get("destination", "")).split(","):
            need(env.strip(), "sync_data")
            # The settings first: from the main site, as Sync settings would
            if data.get("settings_first") is True:
                need("main", "sync_settings")
                need(env.strip(), "sync_settings")
    elif kind == "sync_env":
        need(data.get("source") or "main", "sync_settings")
        if data.get("destination") == "all":
            # "All" is every environment the user may sync to
            data["destination"] = ",".join(env for env in target_ids(os.path.join(WEB_ROOT, site))
                                           if env != data.get("source") and access.can(user, site, env, "sync_settings")) or deny()
        else:
            for env in str(data.get("destination", "")).split(","):
                need(env.strip(), "sync_settings")
    elif kind in ("create_site", "copy_site"):
        access.creates_sites(user) or deny()
        if kind == "copy_site":
            need("main", "files")
            if data.get("remove_here"):
                need("main", "delete")
        name = data.get("name") or data.get("folder") or data.get("new_site") or ""
        # One more of their own: within how many they may make (those still there count)
        refused = access.may_make(user, "sites", lambda made: os.path.isdir(os.path.join(WEB_ROOT, made)))
        if refused:
            abort(403, refused)
        before = set(site_dirs())
        username = user.get("username") or ""

        def made(status):
            if status != 0:
                return
            new = set(site_dirs()) - before
            grant(uid, lambda target: [access.grant_site(target, item) | access.record_made(target, "sites", item) for item in new])
            # Theirs: locked for the administrators from the start
            lock_handed_over(sorted(new), f"made by {username}")
        return made
    elif kind == "fix_permissions":
        need((data.get("target") or "prod") if data.get("scope") == "prod" else "main", "files")
    elif kind == "change_binding":
        need(env_of(site, data), "bindings")
    elif kind == "prod_action":
        need("main" if data.get("scope") == "test" else data.get("target") or "prod",
             "environment" if data.get("action") == "change_env" else "certificate")
    elif kind == "delete_site":
        scope = data.get("scope") or "all"
        if scope == "all":
            for env in ["main", *target_ids(os.path.join(WEB_ROOT, site))]:
                need(env, "delete")
            # Gone: it no longer counts against how many sites they may make
            return lambda status: status == 0 and not os.path.isdir(os.path.join(WEB_ROOT, site)) and grant(uid, lambda target: access.forget_made(target, "sites", site))
        else:
            need("main" if scope == "test" else data.get("target") or "prod", "delete")
    else:
        # No task a user may start (or none of Harbor's): said so, so its AI does not take it for a want of access
        abort(403, "That is no task you may start here: GET /api/tasks lists Harbor's tasks and their forms.")
    return None


def grant(user_id, change):
    """Give a user something they made, and save it. Runs when a task has ended, so the user is found by id."""
    with CONFIG_LOCK:
        user = access.find(cfg, user_id)
        if user is None or access.is_admin(user):
            return
        if change(user):
            save_config()


def describe(s):
    return {"id": s.id, "title": s.title, "running": s.running, "exit": s.exit,
            "auto_close": s.auto_close, "output_problem": s.output_problem, "sites": s.sites,
            "scope": s.scope, "targets": getattr(s, "targets", []), "process": getattr(s, "process", False),
            "input": not getattr(s, "locked", False), "keep_output": getattr(s, "keep_output", False)}


@app.route("/api/term", methods=["GET", "POST"])
def api_term():
    if request.method == "GET":
        prune_sessions()
        with SESSIONS_LOCK:
            return jsonify(sessions=[describe(s) for s in SESSIONS.values() if sees_session(s)])
    payload = adopt_instead(request.get_json(silent=True) or {})
    refuse_locked(payload)
    given, noted = authorize_task(payload), remember_maker(payload)
    # What the user made becomes theirs, and who made it is kept: both when it has ended
    # A domain moved between Simply.com and Cloudflare: Cloudflare's domains read again as it ends (one may have been added)
    moved = (lambda status: dns_zones_reread()) if payload.get("kind") == "dns_move" else None
    # A site renamed: who it is given to and who made it follow its new name
    if payload.get("kind") == "rename_site":
        old, new = payload.get("site", ""), str(payload.get("new_name") or "").strip().lower()
        moved = lambda status: status == 0 and new != old and os.path.isdir(os.path.join(WEB_ROOT, new)) and rename_site_records(old, new)
    after = (lambda status: [callback(status) for callback in (given, noted, moved) if callback]) if (given or noted or moved) else None
    title, argv, cwd = build_command(payload)
    extra_env = production_setup_env(payload, payload.get("site", "")) if payload.get("kind") == "create_prod" else None
    if payload.get("kind") == "server_tool":
        extra_env = server_tool_command(payload)[2]
    if payload.get("kind") == "ai":
        ai_hand_over(ai_uid())
        extra_env = {**ai_env(payload), "HARBOR_AI_BIN": AI_BIN}
    if payload.get("kind") == "ai_login":
        extra_env = {**ai_user_env(), "HARBOR_AI_RUN": "token" if payload.get("token") is True else "login", "HARBOR_AI_CONTEXT": "", "HARBOR_AI_BIN": AI_BIN}
    if payload.get("kind") == "servers":
        extra_env = servers_command(payload)[2]
    if payload.get("kind") in ("convert_site", "convert_delete", "convert_rollback", "convert_move"):
        extra_env = convert_command(payload)[2]
    if payload.get("kind") == "sql_transfer":
        extra_env = sql_transfer_command(payload)[2]
    if payload.get("kind") == "sql_convert":
        extra_env = sql_convert_command(payload)[2]
    if payload.get("kind") == "sql_convert_across":
        extra_env = sql_convert_across_command(payload)[2]
    if payload.get("kind") in ("site_export", "export_restore"):
        extra_env = export_command(payload)[2]
    if payload.get("kind") == "delete_site":
        extra_env = delete_databases_env(payload, site_arg(payload))
    if payload.get("kind") == "register_env":
        extra_env = production_setup_env(payload, payload.get("site", ""))
    if payload.get("kind") == "move_env":
        extra_env = production_setup_env(payload, payload.get("site", ""), moving=True)
        # On another Linux server it is set up with HTTP, and HTTPS, when chosen, comes once it runs there: if DNS does not
        # point there yet, it stays on HTTP and the move has still worked. IIS manages a Windows server's certificates.
        source = parse_prod(os.path.join(WEB_ROOT, payload["site"]), target_arg(payload["site"], {"target": payload.get("environment_id")})) or {}
        other_server = not (extra_env["VNS_PROD_TARGET"] == "same" or extra_env["VNS_PROD_TARGET"] == "local" and source.get("PROD_LOCAL_PATH"))
        if other_server and extra_env["VNS_PROD_TARGET"] != "windows":
            extra_env["VNS_MOVE_HTTPS"] = extra_env["VNS_PROD_HTTPS"]
            extra_env["VNS_PROD_HTTPS"] = "n"
        extra_env["VNS_MOVE_DELETE_LOCAL"] = "y" if payload.get("delete_local") == "y" else "n"
        if payload.get("copy"):
            extra_env["VNS_ENV_COPY"] = "1"
            extra_env["VNS_COPY_STOP"] = "y" if payload.get("stop_source") else "n"
            connection = payload.get("connection")
            if connection is not None:
                if (not isinstance(connection, dict) or set(connection) != {"server", "database", "username", "password"}
                        or any(not isinstance(value, str) or not value.strip() or len(value) > 4096 or any(char in value for char in "\0\r\n")
                               for value in connection.values())):
                    abort(400, "Enter SQL server, database, username and password.")
                extra_env["VNS_COPY_SQL"] = json.dumps(connection)
    if payload.get("kind") == "windows_move":
        extra_env = {**(extra_env or {}), "VNS_WINDOWS_MOVES": json.dumps(windows_moves(payload))}
    if payload.get("kind") == "windows_import":
        sites = windows_sites(payload)
        extra_env = {**(extra_env or {}), "VNS_WINDOWS_SITES": json.dumps(sites),
                     **({} if payload.get("server") else {"VNS_SMB_PASSWORD": str(payload.get("password") or "")})}
    if payload.get("kind") in ("sync_env", "data_sync") or (
            payload.get("kind") == "bulk" and str(payload.get("action") or "").startswith("sync_")):
        # Who started it, for the sync history the dashboard in Umbraco shows. A multi sync from the overview too:
        # its syncs inherit it from bulk_tasks
        # By id too: the history shows the user's name as it is now, also after they change it in Profile
        user = me() or {}
        who = user.get("name") or user.get("username", "")
        extra_env = {**(extra_env or {}), "HARBOR_SYNC_WHO": f"{who} (Harbor)" if who else "Harbor",
                     "HARBOR_SYNC_WHO_ID": user.get("id", "")}
    if payload.get("kind") == "move_site":
        host, user, password, port = ssh_login(payload)
        # Its folder, binding and project name on the new server. Environments run the build it makes, so only a
        # site without them can get a new project name.
        site = payload["site"]
        folder = dns_name(payload.get("folder") or site, "folder name")
        binding = dns_name(payload.get("binding") or conf_binding(site), "binding", fully_qualified=True)
        project = payload.get("project") or ""
        if project:
            if not isinstance(project, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", project):
                abort(400, "Invalid project name")
            projects = glob.glob(os.path.join(glob.escape(os.path.join(WEB_ROOT, site)), "*.csproj"))
            if len(projects) != 1:
                abort(400, "The site needs exactly one project to rename it")
            if os.path.splitext(os.path.basename(projects[0]))[0] == project:
                project = ""
            elif target_ids(os.path.join(WEB_ROOT, site)):
                abort(400, "A site with environments keeps its project name, as they run the build it makes")
        extra_env = {"VNS_MOVE_IP": host, "VNS_MOVE_USER": user, "VNS_MOVE_PASSWORD": password, "VNS_MOVE_SSH_PORT": port,
                     "VNS_MOVE_FOLDER": folder, "VNS_MOVE_BINDING": binding, "VNS_MOVE_PROJECT": project,
                     "VNS_MOVE_HTTPS": "y" if payload.get("https") == "y" else "n",
                     "VNS_MOVE_COPY": "1" if payload.get("copy") else "",
                     "VNS_MOVE_DELETE_LOCAL": "y" if not payload.get("copy") and payload.get("delete_local") == "y" else "n",
                     "VNS_COPY_STOP": "y" if payload.get("copy") and payload.get("stop_source") else "n"}
        # The environments that go (their ids), and for a migration what happens to those here that do not
        chosen = payload.get("environments")
        if chosen is not None:
            if not isinstance(chosen, list) or any(not isinstance(item, str) or not TARGET_RE.match(item) or item not in target_ids(os.path.join(WEB_ROOT, site))
                                                   for item in chosen):
                abort(400, "Unknown environment")
            extra_env["VNS_MOVE_ENVIRONMENTS"] = ",".join(chosen)
        bindings = payload.get("env_bindings") or {}
        if bindings:
            if not isinstance(bindings, dict) or any(key not in (chosen or []) or not isinstance(value, str) for key, value in bindings.items()):
                abort(400, "A new binding is for an environment that goes")
            extra_env["VNS_MOVE_ENV_BINDINGS"] = json.dumps({key: dns_name(value, "binding", fully_qualified=True) for key, value in bindings.items()})
        if payload.get("left") is not None:
            if payload.get("left") not in ("delete", "keep"):
                abort(400, "Choose what happens to the environments left here")
            extra_env["VNS_MOVE_LEFT"] = payload["left"]
    if payload.get("kind") == "sql_action" and payload.get("login") is not None:
        extra_env = {"VNS_SQL_LOGIN_PASSWORD": payload["login_password"]}
    if payload.get("kind") == "copy_site" and payload.get("connection") is not None:
        extra_env = {"VNS_COPY_SQL": json.dumps(payload["connection"])}
    if payload.get("kind") == "copy_site" and payload.get("environments"):
        # The environments here copied with it, each with its new binding: harbor checks the rest
        chosen = payload["environments"]
        known = target_ids(os.path.join(WEB_ROOT, site_arg(payload)))
        if (not isinstance(chosen, list) or len(chosen) > 20 or any(
                not isinstance(item, dict) or set(item) != {"id", "binding"} or item["id"] not in known or not isinstance(item["binding"], str)
                for item in chosen)):
            abort(400, "Choose the environments to copy, each with its binding")
        extra_env = {**(extra_env or {}), "VNS_COPY_ENVIRONMENTS": json.dumps([{"id": item["id"], "binding": dns_name(item["binding"], "binding", fully_qualified=True)}
                                                                              for item in chosen])}
    if payload.get("kind") == "create_prod":
        argv = create_prod_command(payload["site"])
    with SESSIONS_LOCK:
        if sum(1 for s in SESSIONS.values() if s.running) >= MAX_SESSIONS:
            return error("Too many running terminals. Close some first.")
        update_root = os.path.join(WEB_ROOT, payload["site"]) if payload.get("kind") == "script" and payload.get("script") == "outdated.sh" and glob.glob(os.path.join(WEB_ROOT, payload["site"], "*.csproj")) else None
        sites = terminal_activity_sites(payload)
        session_obj = TermSession(title, argv, cwd, extra_env, auto_close=terminal_auto_close(payload), update_root=update_root, sites=sites, scope=terminal_scope(payload), targets=terminal_targets(payload),
                                  # A user's tasks take no keys; their shell in a site does (it runs as their Linux user)
                                  owner=me()["id"], locked=not is_admin() and payload.get("kind") != "shell", after=after)
        session_obj.process = terminal_process(payload)
        # Use on every server…: the token Claude shows is taken from its output when it is done, and sent (ai_token_taken)
        if payload.get("kind") == "ai_login" and payload.get("token") is True:
            session_obj.after = lambda status, s=session_obj, uid=ai_uid(): ai_token_taken(s, uid) if status == 0 else None
        # A publish (or a package update): its sites' folders get a snapshot when it is done (their history)
        session_obj.history_sites = history_after_task(payload)
        # Marked as being published first: what the publish changes is its own, not a change made on the site
        if session_obj.history_sites:
            threading.Thread(target=history_take_before, args=(session_obj.history_sites,), daemon=True).start()
        # A custom script: its exit 10 is done, with its output kept open to read (KEEP_OPEN_EXIT in the page)
        session_obj.keep_output = payload.get("kind") in ("script", "env_script") and payload.get("keep_output") is True
        SESSIONS[session_obj.id] = session_obj
    audit("Started: " + title)
    return jsonify(describe(session_obj))


@app.route("/api/term/<sid>/output")
def api_term_output(sid):
    """A task's output as text (its colours and cursor moves taken out), its last 12000 characters: for harbor-ai"""
    with SESSIONS_LOCK:
        s = SESSIONS.get(sid)
    if s is None or not sees_session(s):
        abort(404)
    with s.lock:
        text = bytes(s.buffer).decode("utf-8", "replace")
    text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\r", "", text)
    return jsonify(running=s.running, exit=s.exit, title=s.title, output=text[-12000:])


@app.route("/api/term/<sid>/close", methods=["POST"])
def api_term_close(sid):
    with SESSIONS_LOCK:
        s = SESSIONS.get(sid)
        if s is not None and not sees_session(s):
            abort(404)
        s = SESSIONS.pop(sid, None)
    if s:
        s.kill()
    return jsonify(ok=True)


@sock.route("/ws/term/<sid>")
def ws_term(ws, sid):
    origin = request.headers.get("Origin", "")
    # The master's bridge (harbor master ws) is root here, as its calls are
    if me() is None or urlparse(origin).netloc != request.headers.get("Host", ""):
        return
    s = SESSIONS.get(sid)
    if s is None or not sees_session(s):
        return
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    q = queue.Queue()
    with s.lock:
        replay = bytes(s.buffer)
        s.subscribers.add(q)
        already_exited = not s.running
    try:
        if replay:
            ws.send(json.dumps({"o": decoder.decode(replay)}))
        if already_exited:
            ws.send(json.dumps({"x": s.exit, "output_problem": s.output_problem}))

        def pump():
            while True:
                data = q.get()
                if data is None:
                    ws.send(json.dumps({"x": s.exit, "output_problem": s.output_problem}))
                    return
                text = decoder.decode(data)
                if text:
                    ws.send(json.dumps({"o": text}))

        threading.Thread(target=pump, daemon=True).start()
        while True:
            message = json.loads(ws.receive())
            if message.get("t") == "i":
                s.write(str(message.get("d", "")))
            elif message.get("t") == "r":
                s.resize(int(message.get("rows", 30)), int(message.get("cols", 120)))
    except Exception:
        pass
    finally:
        with s.lock:
            s.subscribers.discard(q)


# ---------------------------------------------------------------- files API

MAX_EDIT_BYTES = 2 * 1024 * 1024


def destination_list(value):
    """One or more destinations, as a list or separated by commas, each once"""
    items = value if isinstance(value, list) else str(value or "").split(",")
    destinations = list(dict.fromkeys(item for item in items if isinstance(item, str) and item))
    if not destinations or len(destinations) > 50:
        abort(400, "Choose at least one destination")
    return destinations


def data_sync_id(site, value):
    """main, or one of the site's environments"""
    if value == "main":
        return value
    return target_arg(site, {"target": value})


@app.route("/api/sites/<site>/custom-scripts", methods=["GET", "POST"])
def custom_script_file(site):
    """Read, save, rename or delete a custom script of the main site or of an environment (?target=). An administrator's
    alone: a script runs as root. Saved as root's, in a folder only root may write, so it may be run."""
    require_admin()
    if site not in site_dirs():
        abort(400, "Unknown site")
    data = (request.get_json(silent=True) or {}) if request.method == "POST" else {"action": "read", "path": request.args.get("path", "")}
    if not isinstance(data, dict) or data.get("action") not in ("read", "save", "delete", "rename", "secure"):
        abort(400, "Expected read, save, rename, delete or secure")
    # secure: the whole folder made root's, no script named
    script = data.get("path") if data["action"] != "secure" else "folder.sh"
    names = [script, data.get("name")] if data["action"] == "rename" else [script]
    if any(not isinstance(name, str) or not CUSTOM_SCRIPT_RE.fullmatch(name) for name in names):
        abort(400, "Use letters, numbers, . _ and - for the script's name, ending in .sh")
    target = request.args.get("target") or "main"
    if target == "main":
        folder = custom_scripts_dir(site, script)
    else:
        target = target_arg(site, {"target": target})
        folder = env_scripts_dir(site, target)
    if folder is None:
        remote_site(site, target)
        REMOTE_STATUS.pop(remote_key(site, target), None)
        result = remote_command(site, "scripts", timeout=60, target=target, input=json.dumps(data).encode("utf-8"),
                                env={**os.environ, "VNS_TARGET": target, "VNS_SCRIPT": script})
        try:
            response = json.loads(result.stdout)
        except ValueError:
            abort(502, "Invalid answer from the server")
        if isinstance(response, dict) and response.get("error"):
            abort(400, response["error"])
        if data["action"] != "read":
            audit("Made the scripts of %s · %s root's" % (site, target) if data["action"] == "secure" else
                  "%s the script %s of %s · %s" % ({"save": "Saved", "delete": "Deleted", "rename": "Renamed"}[data["action"]],
                                                   script + (" to " + data["name"] if data["action"] == "rename" else ""), site, target))
        return jsonify(response)
    if data["action"] == "secure":
        folder = os.path.join(WEB_ROOT, site, "scripts") if target == "main" else folder
        # The main site's: its scripts folder, and the scripts a publish by a user sent (in Harbor's state)
        for each in [folder, *([own_scripts_dir(site)] if target == "main" else [])]:
            if os.path.isdir(each):
                make_root_only(each)
        audit("Made the scripts of %s · %s root's" % (site, target))
        return jsonify(ok=True)
    path = os.path.join(folder, script)
    if data["action"] == "read":
        try:
            with open(path, encoding="utf-8") as handle:
                return jsonify(content=handle.read())
        except FileNotFoundError:
            return jsonify(content="")
    if data["action"] == "delete":
        if os.path.isfile(path):
            os.remove(path)
        audit("Deleted the script %s of %s · %s" % (script, site, target))
        return jsonify(ok=True)
    if data["action"] == "rename":
        renamed = os.path.join(folder, data["name"])
        if not os.path.isfile(path):
            abort(404, "The script is gone.")
        if os.path.lexists(renamed):
            abort(400, data["name"] + " is there already.")
        os.rename(path, renamed)
        audit("Renamed the script %s of %s · %s to %s" % (script, site, target, data["name"]))
        return jsonify(ok=True)
    content = data.get("content", "")
    if not isinstance(content, str):
        abort(400, "Expected the script's text")
    # The script is saved as root's also in a folder someone else can change: the folder and the scripts not checked
    # are left as they are, and run only once an administrator makes them root's (Make them root's… in the menu)
    if not os.path.isdir(folder):
        os.makedirs(folder, mode=0o755)
        os.chown(folder, 0, 0)
        os.chmod(folder, 0o755)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(content)
    os.chown(path, 0, 0)
    os.chmod(path, 0o755)
    audit("Saved the script %s of %s · %s" % (script, site, target))
    return jsonify(ok=True, safe=scripts_safe(folder))


@app.route("/api/sites/<site>/data-sync", methods=["POST"])
def save_data_sync(site):
    if site not in site_dirs():
        abort(400, "Unknown site")
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        abort(400, "Expected data sync settings")
    site_id = data_sync_id(site, data.get("id"))
    if not access.can(me(), site, site_id, "sync_setup"):
        abort(403, "You do not have access to do this.")
    try:
        settings = _data_sync_module.save(os.path.join(WEB_ROOT, site), site_id, data["settings"])
    except (OSError, ValueError) as exc:
        app.logger.error("Could not save data sync settings for %s: %s", site, exc)
        abort(400, str(exc))
    return jsonify(settings=settings)


# //host/share/folder. It is passed to rclone as an argument, never through a shell, so an admin share such as d$ is fine
WINDOWS_SHARE_RE = re.compile(r"//[A-Za-z0-9][A-Za-z0-9.-]{0,252}/[^\x00-\x1f\"<>|]{1,400}")


def windows_server(data):
    """A Windows server kept in Servers, when the request names one: harbor reads its share and login itself"""
    name = data.get("server")
    if not name:
        return ""
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
        abort(400, "Unknown Windows server")
    from harbor.core.system import System
    from harbor.server import servers
    if name not in servers.servers(System(), "windows"):
        abort(400, "Unknown Windows server")
    return name


def windows_login(data):
    """The share and login of a Windows server, checked: the share as //host/share/folder"""
    share = str(data.get("share") or "").strip().replace("\\", "/").rstrip("/")
    user = str(data.get("user") or "").strip()
    domain = str(data.get("domain") or "").strip()
    if not WINDOWS_SHARE_RE.fullmatch(share):
        abort(400, "Give the share as //server/share/folder")
    if not re.fullmatch(r"[A-Za-z0-9._@\\-]{1,128}", user) or not re.fullmatch(r"[A-Za-z0-9._-]{0,128}", domain):
        abort(400, "Give the Windows login (and its domain, if it has one)")
    if not isinstance(data.get("password"), str) or not data["password"] or len(data["password"]) > 256:
        abort(400, "Give the Windows password")
    return share, user, domain


def windows_sites(data):
    """The folders chosen to import, with their bindings and temporary aliases, checked"""
    sites = data.get("sites")
    if not isinstance(sites, list) or not sites or len(sites) > 200:
        abort(400, "Choose the sites to import")
    checked = []
    for item in sites:
        if not isinstance(item, dict):
            abort(400, "Invalid site")
        folder = str(item.get("folder") or "")
        if not folder or len(folder) > 200 or any(char in folder for char in "/\\\x00") or folder in (".", ".."):
            abort(400, "Invalid folder")
        binding = dns_name(item.get("binding") or folder, "binding", fully_qualified=True)
        aliases = [dns_name(alias, "alias", fully_qualified=True) for alias in str(item.get("aliases") or "").replace(",", " ").split()]
        checked.append({"folder": folder, "binding": binding, "aliases": ",".join(aliases)})
    return checked


def windows_moves(data):
    """The environments on Windows chosen to move, with their temporary aliases, checked"""
    items = data.get("items")
    if not isinstance(items, list) or not items or len(items) > 200:
        abort(400, "Choose the environments to move")
    checked = []
    for item in items:
        if not isinstance(item, dict) or item.get("site") not in site_dirs():
            abort(400, "Unknown site")
        target = target_arg(item["site"], {"target": item.get("target")})
        alias = str(item.get("alias") or "").strip()
        checked.append({"site": item["site"], "target": target, "alias": dns_name(alias, "alias", fully_qualified=True) if alias else ""})
    return checked


@app.route("/api/windows-move")
def api_windows_move():
    """Every site's environments on Windows, and the Linux servers Harbor knows: for Copy from Windows"""
    require_admin()
    from harbor.core.system import System
    from harbor.environments import windows_move
    from harbor.server import servers
    system = System()
    linux = {name: entry for name, entry in learnt_servers().items() if entry.get("kind") != "windows"}
    return jsonify(environments=windows_move.candidates(system), servers=sorted(linux),
                   names={name: alias_domain(entry) for name, entry in linux.items()})


def alias_domain(entry):
    """What a temporary alias on a server goes under: of the names its admin is reached by (admin.<name>), the one whose
    DNS points to the server now (also while it borrows another server's address); else the first, else its full name"""
    names = [item for item in entry.get("names") or [] if isinstance(item, str)]
    addresses = {entry.get("public", ""), entry.get("host", "")} - {""}
    for name in names:
        try:
            if socket.gethostbyname(f"admin.{name}") in addresses:
                return name
        except OSError:
            continue
    return names[0] if names else entry.get("fqdn", "")


@app.route("/api/windows/list", methods=["POST"])
def api_windows_list():
    """The folders in a Windows share, and what each holds (harbor windows list): for Import from Windows"""
    require_admin()
    data = request.get_json(silent=True) or {}
    server = windows_server(data)
    if server:
        argv, password = ["--server", server], ""
    else:
        share, user, domain = windows_login(data)
        argv, password = [share, "--user", user, *(["--domain", domain] if domain else [])], data["password"]
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "windows", "list", *argv],
                                capture_output=True, text=True, timeout=180, env={**os.environ, "VNS_SMB_PASSWORD": password})
    except subprocess.TimeoutExpired:
        return error("The Windows server did not answer in time.", 504)
    if result.returncode != 0:
        lines = [line for line in (result.stdout + result.stderr).splitlines() if line.strip()]
        return error(lines[-1] if lines else "The share could not be read.", 400)
    try:
        found = json.loads(result.stdout[result.stdout.index("{"):])
    except ValueError:
        return error("The share could not be read.", 400)
    return jsonify(folders=found.get("folders", []), projects=found.get("projects", []), imported=windows_imported())


# ---- Settings, Convert (phase 11): each site's database, converted between SQLite and Microsoft SQL Server or
# PostgreSQL by harbor site convert. An administrator's alone. A site here (also an environment managed from another
# server's main site) is converted here; an environment on another Linux server is converted by the Harbor there, over
# SSH (harbor site convert-remote). Its conversions are kept where it runs, so either Harbor rolls them back.
def convert_units():
    """Each site here and its environments in a folder here, with its service: (site, unit, label, binding)"""
    found = []
    names = site_dirs()
    adopted = adopted_sites(names)
    for name in names:
        if name in adopted or name == ADMIN_SITE:
            continue
        root = os.path.join(WEB_ROOT, name)
        if os.path.isfile(os.path.join(SERVICE_DIR, service_name(name) + ".service")):
            # The environment it runs as (DOTNET_ENVIRONMENT or ASPNETCORE_ENVIRONMENT), as the badge on its page says
            found.append((name, name, convert_environment(name, "Production"), conf_binding(name) or name))
        if managed_by(name):
            continue
        for target in environment_order(root, target_ids(root)):
            prod = parse_prod(root, target) or {}
            unit = prod.get("PROD_FOLDER") or ""
            if prod.get("PROD_LOCAL_PATH") and NAME_RE.fullmatch(unit) and os.path.isfile(os.path.join(SERVICE_DIR, service_name(unit) + ".service")):
                found.append((name, unit, convert_environment(unit, prod.get("PROD_ENVIRONMENT") or ("Production" if target == "prod" else target.capitalize())),
                              prod.get("PROD_BINDING") or conf_binding(unit) or unit))
    return found


def convert_remote_units():
    """The environments of the sites here that run on another Linux server: (site, target, unit, label, binding, where,
    reach), where is the server's name in Servers (else its address), reach the SSH it is reached by"""
    from harbor.core.system import System
    from harbor.server import servers
    try:
        named = {(entry.get("host") or "").lower(): name for name, entry in servers.servers(System(), "linux").items()}
    except (OSError, ValueError):
        named = {}
    found = []
    names = site_dirs()
    adopted = adopted_sites(names)
    for name in names:
        if name in adopted or name == ADMIN_SITE or managed_by(name):
            continue
        root = os.path.join(WEB_ROOT, name)
        for target in environment_order(root, target_ids(root)):
            prod = parse_prod(root, target) or {}
            unit = prod.get("PROD_FOLDER") or ""
            if prod.get("PROD_LOCAL_PATH") or prod.get("PROD_TARGET") == "windows" or not prod.get("PROD_IP") or not NAME_RE.fullmatch(unit):
                continue
            host = prod["PROD_IP"]
            found.append((name, target, unit, prod.get("PROD_ENVIRONMENT") or ("Production" if target == "prod" else target.capitalize()),
                          prod.get("PROD_BINDING") or unit, named.get(host.lower()) or host, (host.lower(), prod.get("PROD_USER"), prod.get("PROD_SSH_PORT"))))
    return found


def convert_environment(unit, fallback):
    """The environment a service runs as; ASP.NET Core's own default, Production, when it sets none"""
    found = service_environment(unit)
    return fallback if found in ("", "Unknown") else found


def convert_remote_info(site, target, units):
    """harbor site convert-info on the server where these environments run, by its own Harbor: (info, error)"""
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-remote", site, target, "convert-info", *units],
                                capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, "The server did not answer in time."
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    if result.returncode != 0 or not lines:
        said = [line for line in (result.stderr + result.stdout).splitlines() if line.strip() and not line.startswith("Warning: Permanently added")]
        if any("invalid choice: 'convert-info'" in line or "convert-info" in line and "invalid choice" in line for line in said):
            return None, "Update Harbor on that server: it does not convert sites yet."
        return None, (said[-1] if said else "The server could not be reached.")
    try:
        found = json.loads(lines[-1])
    except ValueError:
        return None, "The server's answer could not be read."
    if "kept" not in found:
        return None, "Update Harbor on that server to convert its sites from here."
    return found, ""


CONVERT_LOCAL_HOSTS = {".", "localhost", "127.0.0.1", "::1", "(local)"}


def convert_host(host):
    """A host as compared: without brackets or a trailing dot (but . is SQL Server's own name for itself)"""
    host = (host or "").strip().strip("[]").casefold()
    return host if host == "." else host.rstrip(".")


# A database server's name looked up (DNS, /etc/hosts): {name: (until, addresses)}, kept five minutes
_HOST_ADDRESSES = {}


def host_addresses(host):
    """A database server's addresses: an address as it is, a name with what it resolves to (sql-01 and 172.23.3.21 are
    the same server). A name that does not resolve is itself"""
    host = convert_host(host)
    if not host or host in CONVERT_LOCAL_HOSTS or re.fullmatch(r"[0-9.]+|[0-9a-f:]+", host):
        return {host}
    kept = _HOST_ADDRESSES.get(host)
    if kept and kept[0] > time.time():
        return kept[1]
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        found = set()
    found = {host, *found}
    _HOST_ADDRESSES[host] = (time.time() + 300, found)
    return found


def same_host(one, other):
    """Whether two hosts are the same database server: by name or address, either way"""
    one, other = convert_host(one), convert_host(other)
    return one == other or bool(host_addresses(one) & host_addresses(other))


def convert_own_addresses():
    try:
        return set(subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=5).stdout.split())
    except (OSError, subprocess.SubprocessError):
        return set()


def convert_address_for(remote_host):
    """This server's address as another server reaches it: the one it sends from to that server (ip route get), else
    its first. A connection to this server's own SQL Server (localhost) is given to that server by it"""
    try:
        target = socket.gethostbyname(remote_host)
        found = re.search(r"\bsrc (\S+)", subprocess.run(["ip", "-o", "route", "get", target], capture_output=True, text=True, timeout=5).stdout)
        if found:
            return found[1]
    except (OSError, subprocess.SubprocessError):
        pass
    return next(iter(sorted(convert_own_addresses())), "")


def convert_connection(server, remote):
    """This admin's connection to the database server a conversion used: the same one by its id (made here), else one
    to the same engine, host and port. A server's own (localhost) is never another server's"""
    if not server:
        return None
    try:
        with SQL_LOCK:
            items = _sql_module.connections(SQL_CONNECTIONS)
    except (OSError, ValueError):
        return None
    host, engine, port = convert_host(server.get("host")), server.get("engine"), server.get("port")
    if not remote:
        for item in items:
            if server.get("connection") and item.get("id") == server["connection"]:
                return item
        # This server's own, by whichever of its names (., localhost, 127.0.0.1) or addresses
        if host in CONVERT_LOCAL_HOSTS or host in _sql_module.own_addresses():
            return next((item for item in items if _sql_module.engine(item) == engine and convert_host(item.get("host")) in CONVERT_LOCAL_HOSTS
                         and (not port or str(item.get("port") or "") == str(port))), None)
    if not host or remote and host in CONVERT_LOCAL_HOSTS:
        return None
    # On another server, this server's own SQL Server by this server's address: the localhost connection here, by it
    if remote and host in convert_own_addresses():
        for item in items:
            if _sql_module.engine(item) == engine and convert_host(item.get("host")) in CONVERT_LOCAL_HOSTS \
                    and (not port or str(item.get("port") or "") == str(port)):
                return {**item, "host": server.get("host")}
    for item in items:
        if _sql_module.engine(item) != engine or not same_host(item.get("host"), host):
            continue
        if port and str(item.get("port") or "") != str(port):
            continue
        if remote and convert_host(item.get("host")) in CONVERT_LOCAL_HOSTS:
            continue
        return item
    # None here: the database server's own, when it is a server in Servers (a member, say), lent by its admin
    return borrowed_connection(engine, host, port)


# Each server in Servers' own connections to its database servers, as its admin has them: {server: (until, [connection])},
# read again after a minute
_BORROWED = {}
_BORROWED_LOCK = threading.Lock()


def borrowed_connections():
    """The connections the Linux servers in Servers have to their own SQL Server and PostgreSQL (harbor sql
    own-connections over SSH, side by side, kept a minute): a site's database on one of them is converted with its
    connection, and needs no second one made here. Each by an id of its own (lent:<server>:<engine>:<port>), named
    as it is there, at the address this server reaches that server by"""
    from harbor.core.system import System
    from harbor.server import servers
    system = System()
    try:
        known = servers.servers(system, "linux")
    except (OSError, ValueError):
        return []

    def read(item):
        name, entry = item
        with _BORROWED_LOCK:
            kept = _BORROWED.get(name)
        if kept and kept[0] > time.time():
            return kept[1]
        found = []
        try:
            result = servers.remote(system, entry, REMOTE_HARBOR + "sql own-connections", check=False)
            lines = (result.stdout or "").strip().splitlines() if result.ok else []
            items = json.loads(lines[-1]) if lines else []
        except (OSError, ValueError, KeyError):
            items = []
        for connection in items if isinstance(items, list) else []:
            if not isinstance(connection, dict) or not connection.get("password"):
                continue
            engine = connection.get("engine") or "mssql"
            port = str(connection.get("port") or SQL_DEFAULT_PORTS.get(engine, ""))
            # Its backup files over SSH as Harbor reaches that server (its key, its known hosts): Move carries a backup there
            found.append({**connection, "id": f"lent:{name}:{engine}:{port}", "host": entry["host"], "lent_by": name,
                          "ssh_enabled": True, "ssh_host": entry["host"], "ssh_username": entry.get("user") or "root",
                          "ssh_port": int(entry.get("port") or 22), "ssh_password": "", "ssh_identity": servers.KEY,
                          "ssh_known_hosts": servers.KNOWN_HOSTS})
        with _BORROWED_LOCK:
            _BORROWED[name] = (time.time() + 60, found)
        return found
    if not known:
        return []
    with ThreadPoolExecutor(max_workers=6) as executor:
        return [connection for found in executor.map(read, sorted(known.items())) for connection in found]


def borrowed_connection(engine, host, port, identifier=""):
    """The database server's own connection, lent by that server (by its id, or by the server's engine, host and port)"""
    if not identifier and (not host or host in CONVERT_LOCAL_HOSTS):
        return None
    for item in borrowed_connections():
        if identifier:
            if item["id"] == identifier:
                return item
            continue
        if (item.get("engine") or "mssql") != engine or not same_host(item.get("host"), host):
            continue
        if port and str(item.get("port") or "") != str(port):
            continue
        return item
    return None


# This server's SQL Server keeps its databases and takes no new one from Convert, Move or Copy (harbor server sql)
SQL_CLOSED = "/var/lib/harbor/no-new-databases"
# Hosts no databases (harbor server sql off): SQL_CLOSED is there with it, so Convert, Move and Copy refuse it too
NO_SQL = "/var/lib/harbor/no-sql"


def keeps_its_databases(connection):
    """Whether a connection's server takes no new database from Convert, Move or Copy: this server's own when it is so
    set, or a server in Servers marked so (one it lends, or one this admin connects to)"""
    host = convert_host((connection or {}).get("host"))
    if host in CONVERT_LOCAL_HOSTS or host in _sql_module.own_addresses():
        return os.path.exists(SQL_CLOSED)
    from harbor.core.system import System
    from harbor.server import servers
    try:
        known = servers.servers(System(), "linux")
    except (OSError, ValueError):
        return False
    if (connection or {}).get("lent_by") in known:
        return bool(known[connection["lent_by"]].get("sql_closed"))
    return any(entry.get("sql_closed") and same_host(entry.get("host"), host) for entry in known.values())


def refuse_closed(connection, what):
    """Refused where a database would end up on a server whose SQL Server keeps its own"""
    if keeps_its_databases(connection):
        abort(400, f"{connection.get('name') or connection.get('host')} keeps its databases: {what} to another server "
                   "(Settings, Servers: SQL Server…)")


def convert_settings(identifier):
    """A connection Convert uses, chosen by its id: one here, or one another server lends"""
    if not isinstance(identifier, str):
        return None
    if identifier.startswith("lent:"):
        return borrowed_connection("", "", "", identifier)
    try:
        with SQL_LOCK:
            return _sql_module.connection(SQL_CONNECTIONS, identifier)
    except (OSError, ValueError):
        return None


def convert_kept_ready(item, remote):
    """What this admin can do with a kept database: roll back to it and delete it, or why not (a connection missing)"""
    missing = [server for server in item.get("servers") or [] if not convert_connection(server, remote)]
    if missing:
        # The server a connection is missing to: the page offers to add it, its host and port filled in
        item["rollback_needs"] = {key: missing[0].get(key) for key in ("engine", "host", "port")}
    old = item.get("server")
    item["can_delete"] = not old or bool(convert_connection(old, remote))
    if not item["can_delete"]:
        item["delete_needs"] = {key: old.get(key) for key in ("engine", "host", "port")}
    item["can_rollback"] = bool(item.get("rollback") and item.get("exists") and not missing)
    item.pop("servers", None)
    item.pop("server", None)
    return item


# ---- Delete site: the databases on servers the site and its environments being deleted run on, offered to be deleted
# with them (never one another site here uses too), by this admin's connection to their server
def database_server(item):
    """The host and port a site's database is on, as its connection string names them (Server=host,port)"""
    server = (item.get("server") or "").strip()
    host, _, port = server.partition(",")
    host = host.split("\\")[0].removeprefix("tcp:")
    return host, (port.strip() if port.strip().isdigit() else "")


def site_databases(site, scope, target):
    """[{unit, label, engine, database, host, port, connection, shared}] of what Delete site deletes"""
    from harbor.core.system import System
    from harbor.sites import convert
    system = System()
    root = os.path.join(WEB_ROOT, site)
    here, there = [], []
    if scope in ("all", "test") and os.path.isfile(os.path.join(SERVICE_DIR, service_name(site) + ".service")):
        here.append((site, convert_environment(site, "Production")))
    if scope in ("all", "prod"):
        for each in target_ids(root) if scope == "all" else [target]:
            prod = parse_prod(root, each) or {}
            unit = prod.get("PROD_FOLDER") or ""
            label = prod.get("PROD_ENVIRONMENT") or ("Production" if each == "prod" else each.capitalize())
            if prod.get("PROD_TARGET") == "windows" or not NAME_RE.fullmatch(unit):
                continue
            if prod.get("PROD_LOCAL_PATH"):
                here.append((unit, label))
            elif prod.get("PROD_IP"):
                there.append((each, unit, label, prod["PROD_IP"]))
    found = []
    def add(item, label, remote, where=""):
        if item.get("engine") not in ("mssql", "postgres") or not item.get("database"):
            return
        host, port = database_server(item)
        # One on the other server's own SQL Server (localhost there) is not reached from here
        own_there = remote and convert_host(host) in CONVERT_LOCAL_HOSTS
        connection = None if own_there else convert_connection({"engine": item["engine"], "host": host, "port": port}, remote)
        found.append({"unit": item.get("unit"), "label": label, "engine": item["engine"], "database": item["database"],
                      "host": f"{where} itself" if own_there else host, "port": port, "connection": (connection or {}).get("id"),
                      "reachable": not own_there, "shared": []})
    for unit, label in here:
        add(convert.describe(system, unit), label, False)
    for each, unit, label, host in there:
        info, _why = convert_remote_info(site, each, [unit])
        for item in (info or {}).get("sites", []):
            add(item, label, True, host)
    # Never one another site here runs on too: it is kept, and said so
    if found:
        deleted = {item["unit"] for item in found} | {unit for unit, _label in here}
        for _site, unit, _label, _binding in convert_units():
            if unit in deleted:
                continue
            other = convert.describe(system, unit)
            host, _port = database_server(other)
            for item in found:
                if other.get("engine") == item["engine"] and (other.get("database") or "").lower() == item["database"].lower() \
                        and (convert_host(host) == convert_host(item["host"]) or {convert_host(host), convert_host(item["host"])} <= CONVERT_LOCAL_HOSTS):
                    item["shared"].append(unit)
    return found


@app.route("/api/sites/<site>/databases")
def api_site_databases(site):
    """What Delete site can delete of the site's databases on servers: an administrator's (it needs the connections)"""
    if not access.is_admin(me()):
        return jsonify(databases=[])
    if site not in site_dirs():
        abort(400, "Unknown site")
    scope = request.args.get("scope") or "all"
    if scope not in ("all", "test", "prod"):
        abort(400, "Invalid scope")
    target = target_arg(site, request.args) if scope == "prod" else ""
    return jsonify(databases=site_databases(site, scope, target))


def delete_databases_env(data, site):
    """The databases chosen to be deleted with a site, with this admin's connection to each (in the task's
    environment, never its command line): only those Delete site offers"""
    chosen = data.get("databases")
    if not chosen or not access.is_admin(me()):
        return None
    if not isinstance(chosen, list) or not all(isinstance(item, str) for item in chosen):
        abort(400, "Choose the databases to delete")
    scope = data.get("scope") or "all"
    target = target_arg(site, data) if scope == "prod" else ""
    wanted = []
    try:
        with SQL_LOCK:
            items = {item["id"]: item for item in _sql_module.connections(SQL_CONNECTIONS)}
    except (OSError, ValueError):
        items = {}
    for item in site_databases(site, scope, target):
        if item["database"] not in chosen or item["shared"]:
            continue
        settings = items.get(item.get("connection") or "")
        if not settings:
            abort(400, f"Add a connection to {item['host']} on the SQL Server page to delete {item['database']}")
        if convert_host(settings.get("host")) in CONVERT_LOCAL_HOSTS and convert_host(item["host"]) not in CONVERT_LOCAL_HOSTS:
            settings = {**settings, "host": item["host"]}
        wanted.append({"engine": item["engine"], "database": item["database"], "connection": settings, "unit": item["unit"]})
    return {"VNS_DELETE_DATABASES": json.dumps(wanted)} if wanted else None


def convert_source(data, remote):
    """This admin's connection to the server a site's database is on now, as harbor describes the site"""
    from harbor.core.system import System
    from harbor.sites import convert
    if remote:
        found, why = convert_remote_info(remote[0], remote[1], [remote[2]])
        item = next((item for item in (found or {}).get("sites", []) if item.get("unit") == remote[2]), None)
        if not item:
            abort(400, why or "The site is not found on its server")
    else:
        item = convert.describe(System(), data.get("unit"))
    if item.get("engine") not in ("mssql", "postgres"):
        abort(400, "Only a database on Microsoft SQL Server or PostgreSQL is moved")
    host, port = database_server(item)
    if remote and convert_host(host) in CONVERT_LOCAL_HOSTS:
        abort(400, f"Its database is on {remote[3]}'s own server: move it from the Harbor there")
    source = convert_connection({"engine": item["engine"], "host": host, "port": port}, bool(remote))
    return item, source, host, port


def convert_move_command(data, unit, remote, run, where):
    """harbor site convert-move: the database to another server of its kind, the connection to the old one beside it"""
    item, source, host, port = convert_source(data, remote)
    if not source:
        abort(400, f"Add a connection to {host}{':' + port if port else ''} on the SQL Server page to move its database from here")
    # One of this server's connections, or one another server in Servers lends (sql-02's own): as Convert finds them
    target = convert_settings(data.get("connection"))
    if not target:
        abort(400, "Choose the server to move it to")
    refuse_closed(target, "move it")
    if _sql_module.engine(target) != item["engine"]:
        abort(400, "Move it to a server of its own kind: Convert changes its kind")
    if target.get("id") == source.get("id"):
        abort(400, "It is on that server already")
    if remote and convert_host(target.get("host")) in CONVERT_LOCAL_HOSTS:
        address = convert_address_for(next(entry for entry in convert_remote_units() if entry[5] == remote[3] and entry[2] == remote[2])[6][0])
        if not address:
            abort(400, "This server's address could not be found: add a connection to its SQL Server by its address")
        target = {**target, "host": address}
    database = data.get("database")
    if not isinstance(database, str) or not CONVERT_NAME.fullmatch(database):
        abort(400, "A database's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
    user = me() or {}
    argv = ["convert-move", unit, "--database", database, "--by", (user.get("name") or user.get("username") or "")[:120]]
    env = {"VNS_CONVERT_CONNECTION": json.dumps(target), "VNS_CONVERT_SOURCE": json.dumps(source)}
    if data.get("keep_login") is True:
        argv.append("--keep-login")
    else:
        login, password = data.get("login"), data.get("password")
        if not isinstance(login, str) or not CONVERT_NAME.fullmatch(login):
            abort(400, "A login's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
        if not isinstance(password, str) or not 8 <= len(password) <= 128 or any(char in password for char in "\0\r\n"):
            abort(400, "The login's password must be 8-128 characters without line breaks")
        argv += ["--login", login]
        env["VNS_CONVERT_LOGIN_PASSWORD"] = password
    # Its earlier backups taken along to the new server, where asked (else they are deleted with it)
    if data.get("with_backups") is True:
        env["VNS_CONVERT_WITH_BACKUPS"] = "1"
    return f"Move the database of {unit}{where} to {target.get('name') or target['host']}", run(*argv), env


@app.route("/api/convert/move")
def api_convert_move():
    """What Move needs to know first: whether this admin reaches the database's server, and whether its login is its
    alone (then it can go with it, by its name and password)"""
    require_admin()
    data = {"unit": request.args.get("unit", ""), "where": request.args.get("where", "")}
    remote = convert_remote_unit(data) if data["where"] else None
    if not remote and data["unit"] not in {unit for _site, unit, _label, _binding in convert_units()}:
        abort(400, "Choose a site here")
    if request.args.get("database"):
        # As Settings, Convert read it a moment ago: no second trip to the site's server. Only this admin's own connection
        # and its logins are looked at with it; the move itself reads the site again
        item = {"engine": request.args.get("engine"), "database": request.args.get("database"), "server": request.args.get("server", ""),
                "login": request.args.get("login", "")}
        if item["engine"] not in ("mssql", "postgres"):
            abort(400, "Only a database on Microsoft SQL Server or PostgreSQL is moved")
        host, port = database_server(item)
        own_there = bool(remote) and convert_host(host) in CONVERT_LOCAL_HOSTS
        source = None if own_there else convert_connection({"engine": item["engine"], "host": host, "port": port}, bool(remote))
    else:
        item, source, host, port = convert_source(data, remote)
    login = item.get("login") or ""
    alone = False
    if source and login:
        try:
            if item["engine"] == "mssql":
                alone = login in _sql_module.exclusive_database_logins(source, item["database"])
            else:
                alone = login in _sql_module.pg().exclusive_logins(source, item["database"])
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
            alone = False
    return jsonify(source=(source or {}).get("id"), host=host, port=port, engine=item["engine"], database=item["database"], login=login, alone=alone,
                   umbraco=item.get("umbraco"), server=item.get("server", ""))


@app.route("/api/convert")
def api_convert():
    """The sites' databases here and on the servers its environments run on, the connections they can be converted to
    or from (never a password), and the databases kept after a conversion"""
    require_admin()
    from harbor.core.system import System
    from harbor.sites import convert
    system = System()
    sites, kept = [], []
    # ?site=: only that site and its environments (Convert… on a site's page)
    only = request.args.get("site") or ""
    here = [entry for entry in convert_units() if not only or entry[0] == only]
    for site, unit, label, binding in here:
        item = convert.describe(system, unit)
        item.pop("folder", None)
        managed = managed_by(site) if unit == site else None
        sites.append({**item, "site": site, "label": label, "binding": binding, "where": "",
                      **({"managed": (managed.get("host") or "").split(".")[0].lower()} if managed else {})})
    for item in convert.kept(system, {unit for _site, unit, _label, _binding in here} if only else None):
        kept.append({**convert_kept_ready(item, False), "where": ""})
    # Each other server once, over the SSH of one of its environments: in parallel, as the sites' statuses are read
    groups = {}
    for entry in convert_remote_units():
        if not only or entry[0] == only:
            groups.setdefault(entry[6], []).append(entry)
    def read(entries):
        site, target = entries[0][0], entries[0][1]
        return entries, *convert_remote_info(site, target, sorted({entry[2] for entry in entries}))
    if groups:
        with ThreadPoolExecutor(max_workers=6) as executor:
            answers = list(executor.map(read, groups.values()))
        for entries, found, why in answers:
            described = {item.get("unit"): item for item in (found or {}).get("sites", [])}
            for site, target, unit, label, binding, where, _reach in entries:
                # One the server did not answer for is shown with why: it is there, only not reached
                item = described.get(unit) or {"unit": unit, "convertible": False, "unreached": True, "reason": why or "Not found on that server."}
                if found and not item.get("engine") and item.get("reason") and "no service" in item["reason"]:
                    continue
                sites.append({**item, "site": site, "target": target, "label": label, "binding": binding, "where": where})
            for item in (found or {}).get("kept", []):
                kept.append({**convert_kept_ready(item, True), "where": entries[0][5]})
    # The connection here to the server each site's database is on: Convert to SQLite reads it from there, no other
    for item in sites:
        if item.get("engine") in ("mssql", "postgres") and item.get("database"):
            host, port = database_server(item)
            remote = bool(item.get("where"))
            if not (remote and convert_host(host) in CONVERT_LOCAL_HOSTS):
                found = convert_connection({"engine": item["engine"], "host": host, "port": port}, remote)
                if found:
                    item["source"] = found["id"]
    return jsonify(sites=sites, connections=convert_connections_public(), kept=kept)


def convert_connections_public():
    """The connections Convert and Move choose among (never a password), and whether each reaches its backup files
    (here, or over SSH): Move carries a Microsoft SQL Server database's backup between two servers that do"""
    found = []
    for item in sql_connections_public():
        public = {key: item[key] for key in ("id", "name", "host", "port", "engine") if key in item}
        try:
            public["files"] = item.get("engine") == "postgres" or bool(_sql_module.backup_file_access(item))
        except (KeyError, ValueError):
            public["files"] = False
        found.append(public)
    for public in found:
        # Whether its server keeps its databases: no place to convert, move or copy one to (it is still read from)
        public["closed"] = keeps_its_databases(public)
    # The database servers' own, lent by the servers in Servers (one this admin has a connection to is not twice): Move
    # carries a backup to them over SSH, as Harbor reaches that server
    for item in borrowed_connections():
        mine = [entry for entry in found if not entry.get("lent_by") and (entry.get("engine") or "mssql") == item.get("engine", "mssql")
                and same_host(entry.get("host"), item["host"]) and str(entry.get("port") or "") == str(item.get("port") or "")]
        if mine:
            # Which server's own it is: Convert on Harbor Master has that server's Harbor load into it, with its tools
            for entry in mine:
                entry["server_of"] = item["lent_by"]
            continue
        found.append({**{key: item[key] for key in ("id", "name", "host", "port", "engine") if key in item}, "files": item.get("engine", "mssql") == "postgres" or bool(item.get("ssh_enabled")),
                      "lent_by": item["lent_by"],
                      "closed": keeps_its_databases(item)})
    return found


# ---- SQL Server page: which databases the sites run on, by their connection strings (here, and the environments on other
# servers as their status last said), so one in use is shown so and never deleted
SQL_DEFAULT_PORTS = {"mssql": "1433", "postgres": "5432"}


def sql_server_key(host, port, engine, there=""):
    """A database server as compared: this server's own (by any of its names or addresses) as one, another by its
    address, with its port (the engine's own when none is named)"""
    host = convert_host(host)
    if host in CONVERT_LOCAL_HOSTS:
        host = convert_host(there) if there else "this server"
    # A name by its address, so a connection to 172.23.3.21 and a site's sql-01 are the same server
    addresses = sorted((item for item in host_addresses(host) if item != host), key=lambda item: (":" in item, item))
    if addresses:
        host = addresses[0]
    if host in _sql_module.own_addresses():
        host = "this server"
    return host, str(port or SQL_DEFAULT_PORTS.get(engine, ""))


def sql_database_usage(connection_id, server=None):
    """{database (casefolded): [{label, site, unit, where}]} of the sites whose connection strings name a database on
    this connection's server; or on a server given as {host, port, engine} (a master asks each member so, for a
    database server on another member)"""
    from harbor.core.system import System
    from harbor.sites import convert
    if server:
        connection = server
    else:
        try:
            with SQL_LOCK:
                connection = _sql_module.connection(SQL_CONNECTIONS, connection_id)
        except (OSError, ValueError):
            return {}
    engine = _sql_module.engine(connection)
    key = sql_server_key(connection.get("host"), connection.get("port"), engine)
    found = {}
    def add(database, server, kind, label, site, unit, where="", there="", environment=""):
        if kind != engine or not database:
            return
        host, _, port = (server or "").partition(",")
        if sql_server_key(host.split("\\")[0].removeprefix("tcp:"), port.strip(), engine, there) == key:
            found.setdefault(database.casefold(), []).append({"label": label, "site": site, "unit": unit, "where": where, "environment": environment})
    system = System()
    for site, unit, label, _binding in convert_units():
        try:
            item = convert.describe(system, unit)
        except Exception:  # noqa: BLE001 - a site that cannot be read only shows nothing here
            continue
        add(item.get("database"), item.get("server"), item.get("engine"), f"{unit} ({label})", site, unit, environment=label)
    kinds = {"MS SQL": "mssql", "SQL Express": "mssql", "Azure SQL": "mssql", "PostgreSQL": "postgres"}
    remote = convert_remote_units()
    # Each environment on another server as its status says (read again when not read in the last 15 seconds), in parallel
    with ThreadPoolExecutor(max_workers=8) as executor:
        statuses = list(executor.map(lambda entry: remote_status(entry[0], entry[1]), remote))
    for (site, target, unit, label, _binding, where, reach), status in zip(remote, statuses):
        add(status.get("database_name"), status.get("database_server"), kinds.get(status.get("database")), f"{unit} ({label}, on {where})",
            site, unit, where, reach[0], label)
    return found


def sql_transfer_command(data):
    """harbor site convert-transfer: a database no site runs on copied or moved (move) to another connection of its
    kind, with a login of its own. One a site runs on is moved with its site (Settings, Convert's Move)"""
    # This server's own connections, or one another server in Servers lends
    source, target = convert_settings(data.get("connection")), convert_settings(data.get("target"))
    if not source or not target:
        abort(400, "Choose the server to copy it to")
    if source["id"] == target["id"]:
        abort(400, "That is the server it is on")
    if _sql_module.engine(source) != _sql_module.engine(target):
        abort(400, "Copy it to a server of its own kind")
    refuse_closed(target, "copy it")
    database, name, login, password = data.get("database"), data.get("name"), data.get("login"), data.get("password")
    try:
        _sql_module.identifier(database or "")
    except ValueError as exc:
        abort(400, str(exc))
    if not isinstance(name, str) or not CONVERT_NAME.fullmatch(name):
        abort(400, "A database's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
    if not isinstance(login, str) or not CONVERT_NAME.fullmatch(login):
        abort(400, "A login's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
    if not isinstance(password, str) or not 8 <= len(password) <= 128 or any(char in password for char in "\0\r\n"):
        abort(400, "The login's password must be 8-128 characters without line breaks")
    for settings in (source, target):
        if _sql_module.engine(settings) == "mssql" and not _sql_module.backup_file_access(settings):
            abort(400, f"Turn on SSH for backup files in the connection to {settings['host']}: the backup is carried between the servers' backup folders")
    move = data.get("move") is True
    if move:
        users = sql_database_usage(source["id"]).get(database.casefold())
        if users:
            abort(400, f"{database} is used by {', '.join(item['label'] for item in users)}: move it with its site in Settings, Convert DB")
    argv = ["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-transfer", database, "--name", name, "--login", login, *(["--move"] if move else [])]
    env = {"VNS_CONVERT_SOURCE": json.dumps(source), "VNS_CONVERT_CONNECTION": json.dumps(target), "VNS_CONVERT_LOGIN_PASSWORD": password,
           **({"VNS_CONVERT_WITH_BACKUPS": "1"} if move and data.get("with_backups") is True else {})}
    return f"{'Move' if move else 'Copy'} {database} to {target.get('name') or target['host']}", argv, env


def sql_convert_across_command(data):
    """harbor site convert-across, on Harbor Master: a member's database to another kind on another server (a member, or
    this one), each side converted by that server's Harbor with its own tools and connections. The master needs neither"""
    source, target = data.get("source") or {}, data.get("target") or {}
    for side in (source, target):
        if not isinstance(side, dict):
            abort(400, "Choose the servers")
        if side.get("server"):
            member_entry(side["server"])
    connection_id = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
    if not connection_id.fullmatch(str(source.get("connection") or "")):
        abort(400, "Choose the database's connection")
    if target.get("connection"):
        if not connection_id.fullmatch(str(target["connection"])):
            abort(400, "Choose the server to convert it to")
        to = ["--target-connection", target["connection"]]
    elif target.get("engine") in ("mssql", "postgres") and str(target.get("port") or "").isdigit():
        to = ["--target-engine", target["engine"], "--target-port", str(target["port"])]
    else:
        abort(400, "Choose the server to convert it to")
    database, name, login, password = data.get("database"), data.get("name"), data.get("login") or "", data.get("password")
    try:
        _sql_module.identifier(database or "")
    except ValueError as exc:
        abort(400, str(exc))
    if not isinstance(name, str) or not CONVERT_NAME.fullmatch(name):
        abort(400, "A database's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
    env = {}
    if login:
        if not isinstance(login, str) or not CONVERT_NAME.fullmatch(login):
            abort(400, "A login's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
        if not isinstance(password, str) or not 8 <= len(password) <= 128 or any(char in password for char in "\0\r\n"):
            abort(400, "The login's password must be 8-128 characters without line breaks")
        env["VNS_CONVERT_LOGIN_PASSWORD"] = password
    argv = ["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-across", database, "--source-connection", source["connection"],
            *(["--source-server", source["server"]] if source.get("server") else []), *(["--target-server", target["server"]] if target.get("server") else []),
            *to, "--name", name, *(["--login", login] if login else [])]
    return f"Convert {database} to {target.get('server') or 'this server'}", argv, env


def sql_convert_command(data):
    """harbor site convert-database: a database converted as it is, with no site (the SQL Server page's Convert…, for a
    Windows site's database too): to SQLite, a zip downloaded when it is done; or to the other kind of server, a new
    database there with a login of its own. The database itself is left as it is"""
    source = convert_settings(data.get("connection"))
    if not source:
        abort(400, "Choose the database's connection")
    database, name = data.get("database"), data.get("name")
    try:
        _sql_module.identifier(database or "")
    except ValueError as exc:
        abort(400, str(exc))
    env = {"VNS_CONVERT_SOURCE": json.dumps(source)}
    if data.get("to") == "sqlite":
        identifier = data.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{16}", identifier):
            abort(400, "That is not a conversion")
        if not isinstance(name, str) or not CONVERT_FILE.fullmatch(name):
            abort(400, "A SQLite file's name has letters, digits, . _ and -, and ends in .sqlite.db, .sqlite, .sqlite3 or .db")
        user = me() or {}
        argv = ["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-database", database, "--to", "sqlite", "--name", name, "--id", identifier,
                "--by", (user.get("name") or user.get("username") or "")[:120]]
        return f"Convert {database} to SQLite", argv, env
    target = convert_settings(data.get("target"))
    if not target:
        abort(400, "Choose the server to convert it to")
    refuse_closed(target, "convert it")
    if _sql_module.engine(source) == _sql_module.engine(target):
        abort(400, "Convert it to another kind of server: Copy puts it on one of its own kind")
    login, password = data.get("login") or "", data.get("password")
    if not isinstance(name, str) or not CONVERT_NAME.fullmatch(name):
        abort(400, "A database's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
    # A login of its own is a choice, as Create database has it: without, the connection's own login owns it
    if login:
        if not isinstance(login, str) or not CONVERT_NAME.fullmatch(login):
            abort(400, "A login's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
        if not isinstance(password, str) or not 8 <= len(password) <= 128 or any(char in password for char in "\0\r\n"):
            abort(400, "The login's password must be 8-128 characters without line breaks")
        env["VNS_CONVERT_LOGIN_PASSWORD"] = password
    argv = ["/usr/bin/python3", HARBOR_COMMAND, "site", "convert-database", database, "--to", "server", "--name", name, *(["--login", login] if login else [])]
    env["VNS_CONVERT_CONNECTION"] = json.dumps(target)
    return f"Convert {database} to {target.get('name') or target['host']}", argv, env


def sql_converted_items(connection_id):
    """The databases of a connection converted to SQLite (the SQL Server page's Convert…), newest first: each kept until
    it is deleted, listed under the database it was made from"""
    found = []
    for path in glob.glob(os.path.join(SQL_CONVERTED, "*", "meta.json")):
        identifier = os.path.basename(os.path.dirname(path))
        try:
            with open(path, encoding="utf-8") as stream:
                item = json.load(stream)
        except (OSError, ValueError):
            continue
        if not re.fullmatch(r"[0-9a-f]{16}", identifier) or not isinstance(item, dict) or item.get("connection") != connection_id:
            continue
        if not os.path.isfile(os.path.join(SQL_CONVERTED, identifier, item.get("file") or "")):
            continue
        found.append({"id": identifier, **{key: item.get(key) for key in ("database", "file", "sqlite", "at", "by", "size", "tables", "rows")}})
    return sorted(found, key=lambda item: item.get("at") or 0, reverse=True)


@app.route("/api/sql/converted/<identifier>", methods=["GET", "DELETE"])
def api_sql_converted(identifier):
    """A database converted to SQLite on the SQL Server page: its zip downloaded, or deleted (it is kept until then)"""
    require_admin()
    if not re.fullmatch(r"[0-9a-f]{16}", identifier):
        abort(400, "That is not a conversion")
    folder = os.path.join(SQL_CONVERTED, identifier)
    if request.method == "DELETE":
        if not os.path.isdir(folder):
            abort(404)
        shutil.rmtree(folder)
        return jsonify(ok=True)
    found = glob.glob(os.path.join(folder, "*.zip"))
    if not found:
        abort(404)
    return send_file(found[0], as_attachment=True, download_name=os.path.basename(found[0]), mimetype="application/zip", conditional=True)


# Its own folder: /var/lib/harbor/converted is what convert-kind and to-environment keep of a site
SQL_CONVERTED = "/var/lib/harbor/sql-converted"


# ---- Settings, Export: a site and its environments for a customer, without VNS Harbor (harbor site export)
EXPORTS_DIR = "/var/lib/harbor/exports"


def export_sites():
    """Each site here with the environments an export can take: [{site, managed, environments: [{target, unit, label,
    where, mode}]}]"""
    from harbor.core.system import System
    from harbor.server import servers
    try:
        named = {(entry.get("host") or "").lower(): server for server, entry in servers.servers(System(), "linux").items()}
    except (OSError, ValueError):
        named = {}
    found = []
    names = site_dirs()
    adopted = adopted_sites(names)
    for name in names:
        if name in adopted or name == ADMIN_SITE:
            continue
        root = os.path.join(WEB_ROOT, name)
        managed = managed_by(name)
        environments = [{"target": "main", "unit": name, "label": convert_environment(name, "Production") if unit_of(name) else "Site",
                         "where": "", "mode": "local"}]
        if not managed:
            for target in environment_order(root, target_ids(root)):
                prod = parse_prod(root, target) or {}
                unit = prod.get("PROD_FOLDER") or ""
                if not unit:
                    continue
                mode = "windows" if prod.get("PROD_TARGET") == "windows" else "local" if prod.get("PROD_LOCAL_PATH") else "remote"
                host = prod.get("PROD_IP", "")
                environments.append({"target": target, "unit": unit, "mode": mode, "where": named.get(host.lower()) or host if mode == "remote" else "",
                                     "label": prod.get("PROD_ENVIRONMENT") or ("Production" if target == "prod" else target.capitalize())})
        # One managed from another server is exported by the Harbor there (it has the project): only when that server is
        # in Servers, which reaches it
        manager = ""
        if managed:
            from harbor.sites.export import manager_server
            try:
                manager = (manager_server(System(), managed.get("host")) or ("",))[0]
            except (OSError, ValueError):
                manager = ""
        found.append({"site": name, "kind": site_kind(name), "managed": (managed.get("host") or "").split(".")[0].lower() if managed else "",
                      "manager": manager, "project": bool(glob.glob(os.path.join(glob.escape(root), "*.csproj"))), "environments": environments})
    return found


def manager_entry(server):
    """A Linux server in Servers by its name, for an export kept there: (entry, the ssh to it) or 404"""
    from harbor.core.system import System
    from harbor.server import servers
    entry = servers.servers(System(), "linux").get(server or "")
    if not entry:
        abort(404)
    return entry, [*servers.ssh(entry), f"{entry['user']}@{entry['host']}"], "" if entry["user"] == "root" else "sudo -n "


REMOTE_HARBOR = 'h=/usr/local/bin/harbor; [ -x "$h" ] || h=/opt/harbor/current/bin/harbor; exec "$h" '


def managed_export_items(sites):
    """The exports kept on other servers, each under its site here: of a site here managed from another server (made
    there), and of the environments of the sites here that run on servers in Servers (one made there before 1.0.85). One
    call a server, side by side"""
    from harbor.core.system import System
    from harbor.server import servers
    try:
        known = set(servers.servers(System(), "linux"))
    except (OSError, ValueError):
        known = set()
    groups = {}
    # Each environment's folder there, and the site here it is listed under
    under = {}
    for site in sites:
        if site.get("manager"):
            groups.setdefault(site["manager"], []).append(site["site"])
            under[(site["manager"], site["site"])] = site["site"]
        for env in site.get("environments") or []:
            if env.get("mode") == "remote" and env.get("where") in known:
                groups.setdefault(env["where"], []).append(env["unit"])
                under[(env["where"], env["unit"])] = site["site"]
    def read(server, units):
        try:
            _entry, ssh, sudo = manager_entry(server)
            result = subprocess.run([*ssh, sudo + "bash -c " + shlex.quote(REMOTE_HARBOR + "site export-list --units " + shlex.quote(",".join(units)))],
                                    capture_output=True, text=True, timeout=20)
            lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
            found = json.loads(lines[-1]).get("exports", []) if lines else []
        except (OSError, ValueError, subprocess.SubprocessError, HTTPException):
            return []
        items = []
        for item in found if isinstance(found, list) else []:
            unit = next((name for name in units if name in (item.get("environments") or [])), None) if isinstance(item, dict) else None
            if unit:
                # Named by the environment it is of (account.example.com), not the site it was made under there
                items.append({**item, "site": under[(server, unit)], "label": unit, "server": server, "deleted": False, "restorable": False})
        return items
    if not groups:
        return []
    with ThreadPoolExecutor(max_workers=4) as executor:
        return [item for found in executor.map(lambda pair: read(*pair), groups.items()) for item in found]


def site_layout_changes(name, kind, has_service):
    """{to_environment, to_main}: whether the site can be made an environment as it is laid out on a server, or a main
    site again (harbor/sites/to_environment.py). Only files are read"""
    if name == ADMIN_SITE or not has_service or kind not in ("csharp", "umbraco"):
        return {"to_environment": False, "to_main": False}
    try:
        from harbor.core.system import System
        from harbor.sites import to_environment
        system = System()
        return {"to_environment": not to_environment.problem(system, name), "to_main": not to_environment.back_problem(system, name)}
    except (ImportError, OSError, ValueError) as exc:
        app.logger.warning("Could not tell whether %s can be converted: %s", name, exc)
        return {"to_environment": False, "to_main": False}


def site_convertible(name):
    """What an HTML site's folder now holds, to make it a site of: "python", "csharp" or "" (its card's Convert button)"""
    try:
        from harbor.sites.convert_kind import convertible
        return convertible(os.path.join(WEB_ROOT, name), os.path.join(APACHE_SITES, name + ".conf"), os.path.join(SERVICE_DIR, service_name(name) + ".service"))
    except (ImportError, OSError):
        return ""


def site_html_convertible(name, environments):
    """A Python or C# site whose folder holds HTML pages and no app any more, with no environments: what the app left in its
    folder (to be moved out or deleted as it is made an HTML site), or None when it cannot be made one"""
    try:
        from harbor.sites.convert_kind import html_convertible, leftovers
        root = os.path.join(WEB_ROOT, name)
        if not html_convertible(root, os.path.join(APACHE_SITES, name + ".conf"), os.path.join(SERVICE_DIR, service_name(name) + ".service"), environments):
            return None
        return leftovers(root)
    except (ImportError, OSError):
        return None


def site_root_files(name):
    try:
        from harbor.sites.convert_kind import root_files
        return root_files(os.path.join(WEB_ROOT, name))
    except (ImportError, OSError):
        return []


def site_kind(name):
    """What a site is, as its card says: umbraco, csharp, python or html (from its project, else what it runs). An HTML
    site whose folder holds an app not converted yet is HTML still."""
    root = os.path.join(WEB_ROOT, name)
    if site_convertible(name):
        return "html"
    projects = [path for path in glob.glob(os.path.join(glob.escape(root), "*.csproj")) if os.path.isfile(path)]
    if projects:
        return "umbraco" if any("Umbraco.Cms" in read_text(path) for path in projects) else "csharp"
    service = read_text(os.path.join(SERVICE_DIR, service_name(name) + ".service"))
    if os.path.isfile(os.path.join(root, "app", "app.py")) or "/venv/bin/gunicorn " in service:
        return "python"
    published = published_project_info(root, service)
    return published["kind"] if published else "html"


def export_items():
    """The exports kept here, as the admin shows them (with the link to send, never the server's paths)"""
    items = []
    # Asked by a master it is at 127.0.0.1, which is no address to send
    base = f"https://{ADMIN_SITE}" if ADMIN_SITE and g.get("from_master") else request.host_url.rstrip("/")
    for path in sorted(glob.glob(os.path.join(EXPORTS_DIR, "*", "meta.json"))):
        try:
            with open(path, encoding="utf-8") as stream:
                item = json.load(stream)
        except (OSError, ValueError):
            continue
        if not isinstance(item, dict) or item.get("state") == "snapshot":
            continue
        keep = item.get("keep", 72 * 3600)
        items.append({key: item.get(key) for key in ("id", "site", "os", "at", "by", "environments", "size", "state", "deleted", "downloaded", "restored", "file")}
                     | {"link": base + "/download/" + item["token"] if item.get("token") and item.get("state") == "ready" else "",
                        "keep": keep, "expires": item["downloaded"] + keep if item.get("downloaded") and keep else None,
                        "restorable": bool(item.get("deleted") and os.path.isfile(os.path.join(os.path.dirname(path), "snapshot.tar.gz")))})
    return sorted(items, key=lambda item: item.get("at") or 0, reverse=True)


@app.route("/api/exports")
def api_exports():
    require_admin()
    sites = export_sites()
    exports = sorted(export_items() + managed_export_items(sites), key=lambda item: item.get("at") or 0, reverse=True)
    return jsonify(sites=sites, exports=exports)


@app.route("/api/exports/<identifier>", methods=["DELETE"])
def api_export_delete(identifier):
    """An export deleted now: its zip and its link, and its snapshot (Restore is not possible after it)"""
    require_admin()
    if not re.fullmatch(r"[0-9a-f]{16}", identifier):
        abort(400, "That is not an export")
    if request.args.get("server"):
        # One kept on the server an environment here is managed from: deleted there
        _entry, ssh, sudo = manager_entry(request.args["server"])
        result = subprocess.run([*ssh, sudo + "bash -c " + shlex.quote(REMOTE_HARBOR + "site export-forget " + identifier)],
                                capture_output=True, text=True, timeout=300)
    else:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "site", "export-forget", identifier], capture_output=True, text=True, timeout=300)
    if result.returncode:
        lines = [line for line in (result.stderr + result.stdout).splitlines() if line.strip()]
        return error(lines[-1] if lines else "The export could not be deleted.", 400)
    return jsonify(ok=True)


@app.route("/api/exports/<identifier>/zip")
def api_export_zip(identifier):
    """An export's zip for an administrator here: it is not the customer's download, so its time does not start"""
    require_admin()
    if not re.fullmatch(r"[0-9a-f]{16}", identifier):
        abort(400, "That is not an export")
    if request.args.get("server"):
        # One kept on the server an environment here is managed from: read from there as it is sent, never kept here
        name = request.args.get("file", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.zip", name):
            abort(400, "That is not an export")
        _entry, ssh, sudo = manager_entry(request.args["server"])
        process = subprocess.Popen([*ssh, f"{sudo}cat {shlex.quote(os.path.join(EXPORTS_DIR, identifier, name))}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        first = process.stdout.read(65536)
        if not first:
            process.wait()
            abort(404)
        def stream():
            try:
                yield first
                yield from iter(lambda: process.stdout.read(1024 * 1024), b"")
            finally:
                process.stdout.close()
                process.wait()
        return Response(stream(), mimetype="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})
    folder = os.path.join(EXPORTS_DIR, identifier)
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8") as stream:
            item = json.load(stream)
    except (OSError, ValueError):
        abort(404)
    archive = os.path.join(folder, item.get("file") or "")
    if item.get("state") != "ready" or not item.get("file") or not os.path.isfile(archive):
        abort(404)
    return send_file(archive, as_attachment=True, download_name=item["file"], mimetype="application/zip", conditional=True)


@app.route("/download/<token>", methods=["GET", "HEAD"])
def export_download(token):
    """An export's zip, by its link (the customer's): no login. Its first download starts its time (3 hours to 7 days, or never, as chosen), then it is
    deleted. An administrator's Download is /api/exports/<id>/zip, which does not"""
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", token):
        abort(404)
    for path in glob.glob(os.path.join(EXPORTS_DIR, "*", "meta.json")):
        try:
            with open(path, encoding="utf-8") as stream:
                item = json.load(stream)
        except (OSError, ValueError):
            continue
        if not isinstance(item, dict) or not item.get("token") or not hmac.compare_digest(item["token"], token):
            continue
        archive = os.path.join(os.path.dirname(path), item.get("file") or "")
        if item.get("state") != "ready" or not item.get("file") or not os.path.isfile(archive):
            break
        # Past its time (kept so long after its first download, 0 for always): gone, also before the cleanup has run
        keep = item.get("keep", 72 * 3600)
        if item.get("downloaded") and isinstance(keep, (int, float)) and keep and time.time() > item["downloaded"] + keep:
            break
        # A link previewed (HEAD) does not start the countdown; a download does
        if request.method == "GET" and not item.get("downloaded"):
            subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "site", "export-downloaded", item["id"]], capture_output=True, timeout=60)
        return send_file(archive, as_attachment=True, download_name=item["file"], mimetype="application/zip", conditional=True)
    return Response("This export is not here any more: it was deleted some time after it was first downloaded.", status=410, mimetype="text/plain")


def export_databases_env(site, labels):
    """The databases of the environments exported, with this admin's connection to each (in the task's environment,
    never its command line): {environment folder: {database, connection}}"""
    try:
        with SQL_LOCK:
            items = {item["id"]: item for item in _sql_module.connections(SQL_CONNECTIONS)}
    except (OSError, ValueError):
        items = {}
    wanted = {}
    for item in site_databases(site, "all", ""):
        if item["unit"] not in labels or not item.get("connection") or item["unit"] in wanted:
            continue
        settings = items.get(item["connection"])
        if not settings:
            continue
        if convert_host(settings.get("host")) in CONVERT_LOCAL_HOSTS and convert_host(item["host"]) not in CONVERT_LOCAL_HOSTS:
            settings = {**settings, "host": item["host"]}
        wanted[item["unit"]] = {"database": item["database"], "connection": settings}
    return wanted


def export_command(data):
    """harbor site export (with the databases' connections in its environment), or export-restore"""
    harbor = ["/usr/bin/python3", HARBOR_COMMAND, "site"]
    if data.get("kind") == "export_restore":
        identifier = data.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{16}", identifier):
            abort(400, "That is not an export")
        return "Restore the site of an export", [*harbor, "export-restore", identifier], None
    site = site_arg(data)
    entry = next((item for item in export_sites() if item["site"] == site), None)
    if not entry:
        abort(400, "Choose a site here")
    # Managed from another server: exported by the Harbor there, which this one reaches only when it is in Servers
    if entry["managed"] and not entry["manager"]:
        abort(400, f"{site} is managed from {entry['managed']}: add that server under Servers to export it from here")
    if entry["managed"] and data.get("delete") is True:
        abort(400, f"{site} is managed from {entry['managed']}: delete it from there")
    # A .NET site is built for the OS chosen; one that is not (HTML, Python) runs on either
    built = entry["kind"] in ("csharp", "umbraco")
    if built and data.get("os") not in ("windows", "linux"):
        abort(400, "Choose Windows or Linux")
    if not built:
        data = {**data, "os": "any"}
    targets = data.get("targets")
    known = {item["target"]: item for item in entry["environments"] if item["mode"] != "windows"}
    if not isinstance(targets, list) or not targets or any(target not in known for target in targets):
        abort(400, "Choose what to export")
    user = me() or {}
    keep = data.get("keep", 72)
    if keep not in (3, 6, 12, 24, 72, 168, 0):
        abort(400, "Choose how long it lives")
    argv = [*harbor, "export", site, "--os", data["os"], "--targets", ",".join(targets), "--by", (user.get("name") or user.get("username") or "")[:120],
            "--keep", str(keep), *(["--delete"] if data.get("delete") is True else [])]
    labels = {known[target]["unit"] for target in targets}
    databases = export_databases_env(site, labels)
    env = {"VNS_EXPORT_DATABASES": json.dumps(databases)} if databases else {}
    # Deleted with it: the databases chosen too (kept for Restore first, as Delete site takes them)
    if data.get("delete") is True and data.get("databases"):
        env.update(delete_databases_env({"databases": data["databases"], "scope": "all"}, site) or {})
    env = env or None
    return f"Export {site}" + ("" if data["os"] == "any" else f" for {'Windows' if data['os'] == 'windows' else 'Linux'}"), argv, env


@app.route("/api/sql/usage")
def api_sql_usage():
    """Which databases of a connection the sites run on: shown on the SQL Server page, an administrator's"""
    if not is_admin():
        return jsonify(usage={})
    identifier = request.args.get("connection", "")
    # A database server by its address (asked by a master for one on another member)
    host = request.args.get("host", "")
    if host:
        engine = request.args.get("engine", "mssql")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", host) or engine not in ("mssql", "postgres") or not re.fullmatch(r"[0-9]{0,5}", request.args.get("port", "")):
            return error("Give the database server's address, port and engine.")
        return jsonify(usage=sql_database_usage("", {"host": host, "port": request.args.get("port", ""), "engine": engine}))
    return jsonify(usage=sql_database_usage(identifier))


@app.route("/api/master/sql-usage")
def api_master_sql_usage():
    """(On a master) which sites on any member run on the databases of a member's connection: that member's own, and
    each other member's whose connection strings name its server (by the address the master reaches it at, which the
    members were given too). Each site said by its member, so its page opens there"""
    require_admin()
    server, identifier = request.args.get("server", ""), request.args.get("connection", "")
    if server not in member_names() or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identifier):
        return error("Name a member and its connection.")
    from urllib.parse import quote, urlencode
    from harbor.core.system import Stop, System
    from harbor.server import master
    system = System()
    members = master.members(system)
    found = {}

    def merge(usage, member):
        for database, users in (usage or {}).items():
            found.setdefault(database, []).extend({**item, "server": member, "label": f"{item.get('label')} · {member}"} for item in users if isinstance(item, dict))
    try:
        own = master.ask(system, server, members[server], "GET", f"/api/sql/usage?connection={quote(identifier)}")
        merge((own.get("body") or {}).get("usage"), server)
        listed = master.ask(system, server, members[server], "GET", "/api/sql/connections")
    except Stop as exc:
        return error(str(exc), 502)
    connection = next((item for item in (listed.get("body") or {}).get("connections") or [] if item.get("id") == identifier), None)
    if connection:
        # Its own server (localhost there) is, to the others, the address the master reaches it at
        host = str(connection.get("host") or "").strip("[]")
        if host.lower() in ("localhost", "127.0.0.1", "::1", ".", "(local)") or host.lower() == server.lower():
            host = master.reached_at(members[server]["host"])
        query = urlencode({"host": host, "port": connection.get("port") or "", "engine": connection.get("engine") or "mssql"})

        def ask_other(name):
            try:
                return name, (master.ask(system, name, members[name], "GET", f"/api/sql/usage?{query}").get("body") or {}).get("usage")
            except Stop:
                return name, None
        with ThreadPoolExecutor(max_workers=8) as executor:
            for name, usage in executor.map(ask_other, [name for name in members if name != server]):
                merge(usage, name)
    # An environment on one member managed from a site on another is told by both: once, as its site's (where its page
    # is on the master), not again as the member's own
    for database, users in found.items():
        kept = {}
        for item in users:
            key = (item.get("unit"), item.get("where") or item.get("server"))
            if key not in kept or (item.get("where") and not kept[key].get("where")):
                kept[key] = item
        found[database] = list(kept.values())
    return jsonify(usage=found)


@app.route("/api/convert/connections")
def api_convert_connections():
    require_admin()
    # Which engines' tools this server has: it converts what its SQL Server page's Convert… asks for, and says before
    # what it lacks
    return jsonify(connections=convert_connections_public(), tools={kind: bool(_sql_module.tools_path(kind)) for kind in _sql_module.ENGINES})


# A database's and login's name as a site's: letters, digits, . _ and - (a PostgreSQL name has 63 bytes at most)
CONVERT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")
# A SQLite file's name, as harbor site convert takes it
CONVERT_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(?:sqlite\.db|sqlite|sqlite3|db)")


def convert_remote_unit(data):
    """The environment on another server a task is for, by its server and service: (site, target, unit, where)"""
    where, unit = data.get("where"), data.get("unit")
    for site, target, found, _label, _binding, name, _reach in convert_remote_units():
        if name == where and found == unit:
            return site, target, unit, where
    abort(400, "Choose a site")


def convert_kept_item(identifier, remote):
    """A kept database as harbor tells it, here or on the environment's server"""
    from harbor.core.system import System
    from harbor.sites import convert
    if remote:
        site, target, unit, _where = remote
        found, why = convert_remote_info(site, target, [unit])
        if not found:
            abort(400, why)
        items = found["kept"]
    else:
        items = convert.kept(System())
    item = next((item for item in items if item.get("id") == identifier), None)
    if not item:
        abort(400, "That database is not kept after a conversion")
    return item


def convert_command(data):
    """harbor site convert, convert-rollback or convert-delete, with the connections and the new login's password in its
    environment; for an environment on another server, run there by its Harbor (convert-remote)"""
    harbor = ["/usr/bin/python3", HARBOR_COMMAND, "site"]
    remote = convert_remote_unit(data) if data.get("where") else None
    run = (lambda action, *rest: [*harbor, "convert-remote", remote[0], remote[1], action, *rest]) if remote \
        else (lambda action, *rest: [*harbor, action, *rest])
    where = f" on {remote[3]}" if remote else ""
    if data.get("kind") in ("convert_delete", "convert_rollback"):
        identifier = data.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
            abort(400, "Choose a database to delete")
        item = convert_kept_item(identifier, remote)
        env = None
        if data.get("kind") == "convert_rollback":
            # The database servers it deletes from, by the ids harbor knows them by: this admin's connection to each
            env = {}
            for server in item.get("servers") or []:
                found = convert_connection(server, bool(remote))
                if not found:
                    abort(400, f"Add a connection to {server.get('host') or 'its server'} on the SQL Server page to roll back here")
                env[server.get("connection") or ""] = found
            return f"Roll back {item.get('unit')}{where}", run("convert-rollback", identifier), {"VNS_CONVERT_CONNECTIONS": json.dumps(env)}
        # Delete reaches the old database's server
        if item.get("server"):
            found = convert_connection(item["server"], bool(remote))
            if not found:
                abort(400, f"Add a connection to {item['server'].get('host') or 'its server'} on the SQL Server page to delete it here")
            env = {"VNS_CONVERT_CONNECTION": json.dumps(found)}
        name = item.get("database") or os.path.basename(item.get("file") or "")
        return f"Delete {name}{where}", run("convert-delete", identifier), env
    unit = data.get("unit")
    if not remote and unit not in {unit for _site, unit, _label, _binding in convert_units()}:
        abort(400, "Choose a site here")
    if data.get("kind") == "convert_move":
        return convert_move_command(data, unit, remote, run, where)
    to = data.get("to")
    if to not in ("mssql", "postgres", "sqlite"):
        abort(400, "Choose what to convert to")
    settings = convert_settings(data.get("connection"))
    if not settings:
        abort(400, "Choose a connection")
    if to != "sqlite" and _sql_module.engine(settings) != to:
        abort(400, "The connection is not the server chosen")
    if to != "sqlite":
        refuse_closed(settings, "convert it")
    if remote and convert_host(settings.get("host")) in CONVERT_LOCAL_HOSTS:
        # This server's own SQL Server: the other server reaches it by this server's address
        address = convert_address_for(next(entry for entry in convert_remote_units() if entry[5] == remote[3] and entry[2] == remote[2])[6][0])
        if not address:
            abort(400, "This server's address could not be found: add a connection to its SQL Server by its address")
        settings = {**settings, "host": address}
    user = me() or {}
    argv = ["convert", unit, to, "--by", (user.get("name") or user.get("username") or "")[:120]]
    env = {"VNS_CONVERT_CONNECTION": json.dumps(settings)}
    if to == "sqlite":
        name = data.get("file") or ""
        if name and (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(?:sqlite\.db|sqlite|sqlite3|db)", name)):
            abort(400, "A SQLite file's name has letters, digits, . _ and -, and ends in .sqlite.db, .sqlite, .sqlite3 or .db")
        if name:
            argv += ["--file", name]
        title = f"Convert {unit}{where} to SQLite"
    else:
        database, login, password = data.get("database"), data.get("login"), data.get("password")
        if not isinstance(database, str) or not CONVERT_NAME.fullmatch(database):
            abort(400, "A database's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
        if not isinstance(login, str) or not CONVERT_NAME.fullmatch(login):
            abort(400, "A login's name has letters, digits, . _ and -, at most 63, and starts with a letter or digit")
        if not isinstance(password, str) or not 8 <= len(password) <= 128 or any(char in password for char in "\0\r\n"):
            abort(400, "The login's password must be 8-128 characters without line breaks")
        argv += ["--database", database, "--login", login]
        env["VNS_CONVERT_LOGIN_PASSWORD"] = password
        title = f"Convert {unit}{where} to {'Microsoft SQL Server' if to == 'mssql' else 'PostgreSQL'}"
    return title, run(*argv), env


# ---- A Windows server's sites listed on Web Server where they are (harbor/server/windows_sites.py): an administrator's.
# Where each is reached (its binding and backend) is a note kept here: nothing on Windows is changed but the files
WINDOWS_SITES_NOTES = os.path.join(DATA, "windows-sites.json")
# What each server listed last: {server: (until, answer)}, read again after two minutes or when asked
WINDOWS_SITES_SEEN = {}
WINDOWS_SITES_LOCK = threading.Lock()


def windows_folder_ok(folder):
    """A site's folder in a share by its name: never a path"""
    return isinstance(folder, str) and 0 < len(folder) <= 255 and bool(folder.strip()) and folder not in (".", "..") \
        and not any(char in '/\\:*?"<>|' or ord(char) < 32 for char in folder)


def windows_sites_notes():
    try:
        with open(WINDOWS_SITES_NOTES, encoding="utf-8") as stream:
            found = json.load(stream)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def windows_listing(name, everything=False, fresh=False):
    """A Windows server's sites (harbor windows sites): ([{folder, excluded}], why not)"""
    kept = WINDOWS_SITES_SEEN.get(name)
    if not everything and not fresh and kept and kept[0] > time.time():
        return kept[1]
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "windows", "sites", "--server", name, *(["--all"] if everything else [])],
                                capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return [], "The Windows server did not answer in time."
    if result.returncode:
        lines = [line for line in (result.stdout + result.stderr).splitlines() if line.strip()]
        answer = ([], lines[-1] if lines else "The share could not be read.")
    else:
        try:
            answer = (json.loads(result.stdout[result.stdout.index("{"):]).get("sites", []), "")
        except ValueError:
            answer = ([], "The share could not be read.")
    if not everything:
        WINDOWS_SITES_SEEN[name] = (time.time() + 120, answer)
    return answer


@app.route("/api/windows-sites")
def api_windows_sites():
    """The Windows servers whose sites are listed, each with its sites and where each is reached (as noted here)"""
    require_admin()
    from harbor.core.system import System
    from harbor.server import servers
    listed = {name: entry for name, entry in servers.servers(System(), "windows").items() if entry.get("list_sites")}
    fresh = request.args.get("fresh") == "1"
    with ThreadPoolExecutor(max_workers=4) as executor:
        answers = dict(zip(listed, executor.map(lambda name: windows_listing(name, fresh=fresh), listed)))
    # Read after the shares have answered (that can take seconds): a binding saved meanwhile is in the answer
    notes = windows_sites_notes()
    # How each answered keep-alive (asked by its binding), while the answer is recent
    states = keep_alive_states()
    found = []
    for name, entry in sorted(listed.items()):
        sites, why = answers[name]
        mine = notes.get(name) if isinstance(notes.get(name), dict) else {}
        found.append({"name": name, "share": entry.get("share", ""), "error": why,
                      "sites": [{"folder": item["folder"], "umbraco": bool(item.get("umbraco")),
                                 # What it is, read from its files: as the other sites' badges
                                 **{key: item.get(key, "") for key in ("kind", "umbraco_version", "dotnet", "framework")},
                                 "binding": (mine.get(item["folder"]) or {}).get("binding", ""),
                                 "keep_alive": states.get(f"windows/{name}/{item['folder']}"),
                                 "backend": (mine.get(item["folder"]) or {}).get("backend", "")} for item in sites]})
    return jsonify(servers=found)


@app.route("/api/windows-sites/<name>/folders")
def api_windows_site_folders(name):
    """Every folder in its share, the ones left out marked: for choosing what is listed"""
    require_admin()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
        abort(404)
    sites, why = windows_listing(name, everything=True)
    if why:
        return error(why, 400)
    return jsonify(folders=sites)


@app.route("/api/windows-sites/<name>/<path:folder>", methods=["PUT"])
def api_windows_site_note(name, folder):
    """Where a listed site is reached: its binding (a name) and its backend (an address), as noted here only"""
    require_admin()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name) or not windows_folder_ok(folder):
        abort(404)
    data = request.get_json(silent=True) or {}
    binding = str(data.get("binding") or "").strip().lower()
    backend = str(data.get("backend") or "").strip()
    if binding and not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", binding):
        return error("Give the binding as a name, such as www.example.com", 400)
    if backend and (len(backend) > 500 or not re.fullmatch(r"https?://[^\s\"<>]+", backend)):
        return error("Give the backend as an address starting with https://", 400)
    with WINDOWS_SITES_LOCK:
        notes = windows_sites_notes()
        if not isinstance(notes.get(name), dict):
            notes[name] = {}
        mine = notes[name]
        if binding or backend:
            mine[folder] = {"binding": binding, "backend": backend}
        else:
            mine.pop(folder, None)
        temporary = WINDOWS_SITES_NOTES + ".tmp"
        with open(temporary, "w", encoding="utf-8") as stream:
            json.dump(notes, stream, indent=2)
        os.chmod(temporary, 0o600)
        os.replace(temporary, WINDOWS_SITES_NOTES)
    audit(f"Windows site {folder} on {name}: binding {binding or 'none'}, backend {backend or 'none'}")
    return jsonify(binding=binding, backend=backend)


@app.route("/api/windows-fs/<name>/<path:folder>/<action>", methods=["GET", "POST"])
def windows_site_fs(name, folder, action):
    """Files of a listed Windows site, over SMB (lib/windows_files.py), answered as a Windows environment's are"""
    require_admin()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name) or not windows_folder_ok(folder):
        abort(404)
    if action not in ("list", "read", "download", "save", "mkdir", "newfile", "rename", "delete", "upload"):
        abort(400, "Unknown file action")
    if request.method == "GET":
        if action not in ("list", "read", "download"):
            abort(405)
        data = {"path": request.args.get("path", "")}
    elif action == "upload":
        data = {"path": request.form.get("path", ""), "files": [
            {"name": upload.filename or "", "content": base64.b64encode(upload.read()).decode("ascii")}
            for upload in request.files.getlist("files")]}
    else:
        data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        abort(400, "Expected a file operation object")
    data["action"] = action
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "windows", "site-files", "--server", name, folder],
                                input=json.dumps(data).encode("utf-8"), capture_output=True, timeout=150)
    except (OSError, subprocess.TimeoutExpired) as exc:
        app.logger.error("Windows file %s failed for %s on %s: %s", action, folder, name, exc)
        abort(502, "Could not reach the Windows server")
    try:
        response = json.loads(result.stdout)
    except ValueError:
        response = {"error": result.stderr.decode("utf-8", errors="replace").strip() or "Invalid response from the Windows server"}
    if result.returncode or not isinstance(response, dict) or "error" in response:
        message = response.get("error") if isinstance(response, dict) else None
        abort(502, message or "The Windows server refused the request")
    if action in ("save", "mkdir", "newfile", "rename", "delete", "upload"):
        audit(f"Windows site {folder} on {name}: {action} {data.get('path', '')}")
    if action == "download":
        return file_response(io.BytesIO(base64.b64decode(response["content"])), os.path.basename(data["path"]))
    return jsonify(response)


@app.route("/api/servers-fs")
def servers_fs_list():
    """The servers in Servers whose own files the header's Files open (Linux from /, Windows its share): no status asked"""
    require_admin()
    from harbor.core.system import System
    from harbor.server import servers
    found = [{"name": name, "kind": "windows" if entry.get("kind") == "windows" else "linux", "member": bool(entry.get("member")),
              "label": entry.get("share", "") if entry.get("kind") == "windows" else entry.get("host", "")}
             for name, entry in sorted(servers.servers(System()).items())
             if entry.get("kind") == "windows" or entry.get("host")]
    return jsonify(servers=found, name=socket.gethostname().split(".")[0])


@app.route("/api/servers-fs/<name>/<action>", methods=["GET", "POST"])
def servers_fs(name, action):
    """A server in Servers' own files, from the header's Files: a Linux server's from / over SSH, a Windows server's share
    over SMB (harbor servers files), answered as this server's own Files are"""
    require_admin()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
        abort(404)
    if action not in ("list", "read", "download", "save", "mkdir", "newfile", "rename", "delete", "upload"):
        abort(400, "Unknown file action")
    if request.method == "GET":
        if action not in ("list", "read", "download"):
            abort(405)
        data = {"path": request.args.get("path", "")}
    elif action == "upload":
        data = {"path": request.form.get("path", ""), "files": [
            {"name": upload.filename or "", "content": base64.b64encode(upload.read()).decode("ascii")}
            for upload in request.files.getlist("files")]}
    else:
        data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        abort(400, "Expected a file operation object")
    data["action"] = action
    try:
        result = subprocess.run(["/usr/bin/python3", HARBOR_COMMAND, "servers", "files", name],
                                input=json.dumps(data).encode("utf-8"), capture_output=True, timeout=150)
    except (OSError, subprocess.TimeoutExpired) as exc:
        app.logger.error("Server file %s failed on %s: %s", action, name, exc)
        abort(502, f"Could not reach {name}")
    try:
        response = json.loads(result.stdout)
    except ValueError:
        response = {"error": result.stderr.decode("utf-8", errors="replace").strip() or f"Invalid response from {name}"}
    if result.returncode or not isinstance(response, dict) or "error" in response:
        message = response.get("error") if isinstance(response, dict) else None
        abort(502, message or f"{name} refused the request")
    if action in ("save", "mkdir", "newfile", "rename", "delete", "upload"):
        audit(f"Server files on {name}: {action} {data.get('path', '')}")
    if action == "download":
        return file_response(io.BytesIO(base64.b64decode(response["content"])), os.path.basename(data["path"]))
    return jsonify(response)


@app.route("/api/windows/imported")
def api_windows_imported():
    """The sites imported and not taken over yet, and the Windows servers kept in Servers (never their passwords)"""
    require_admin()
    from harbor.core.system import System
    from harbor.server import servers
    kept = servers.servers(System(), "windows")
    return jsonify(imported=windows_imported(), name=socket.getfqdn().lower().rstrip("."),
                   servers=[{"name": name, "share": entry.get("share", ""), "user": entry.get("user", "")} for name, entry in sorted(kept.items())])


def windows_imported():
    """The sites here imported from Windows and not taken over yet"""
    try:
        return sorted(path.parent.name for path in Path(HARBOR_SITES).glob("*/windows-source.json"))
    except OSError:
        return []


def sync_diff_args(site):
    """The source, destination and data ("" for settings, else the kinds it merges) of the Sync dialog's What differs,
    checked as sync-status checks them: who may sync that from the source, and a destination Sync setup lets it send
    that to"""
    if site not in site_dirs():
        abort(400, "Unknown site")
    kind = request.args.get("kind") or "settings"
    if kind not in ("settings", "data"):
        abort(400, "Choose settings or data")
    source = data_sync_id(site, request.args.get("source") or "main")
    if not request.args.get("destination"):
        abort(400, "Choose a destination")
    destination = data_sync_id(site, request.args["destination"])
    if source == destination:
        abort(400, "The source and destination are the same.")
    if not access.can(me(), site, source, "sync_data" if kind == "data" else "sync_settings"):
        abort(403, "You do not have access to do this.")
    config = _data_sync_module.load(os.path.join(WEB_ROOT, site))
    try:
        if kind == "data":
            data = ",".join(_data_sync_module.kinds(config, source, destination))
        else:
            _data_sync_module.settings_allowed(config, source, destination)
            data = ""
    except ValueError as exc:
        abort(400, str(exc))
    if kind == "data" and not data:
        abort(400, "No data goes there")
    from harbor.core.system import System
    from harbor.sites.actions import site_named
    system = System()
    return system, site_named(system, site), source, destination, data


@app.route("/api/sites/<site>/sync-diff")
def sync_diff(site):
    """What a sync from the source (?kind=settings or data) would change on the destination, file by file, as it is
    there now: [{path, state, kind, name}], or why it cannot be told (unknown)"""
    from harbor.environments import compare
    system, named, source, destination, data = sync_diff_args(site)
    sync_same_forget(named.name, source, destination)
    try:
        return jsonify(files=sync_diff_files(system, named, source, destination, data), unknown="")
    except compare.Unknown as exc:
        return jsonify(files=[], unknown=str(exc))


@app.route("/api/sites/<site>/sync-diff/file")
def sync_diff_file(site):
    """One of those files, as the destination has it (before) and as the source has it (after)"""
    from harbor.environments import compare
    system, named, source, destination, _data = sync_diff_args(site)
    try:
        return jsonify(compare.pair(system, named, source, destination, request.args.get("path") or ""))
    except compare.Unknown as exc:
        return error(str(exc), 400)


@app.route("/api/sites/<site>/sync-files")
def sync_files(site):
    """The files a sync in the Sync dialog's history changed (?id=): their names and states as it was sent"""
    if site not in site_dirs():
        abort(400, "Unknown site")
    source = data_sync_id(site, request.args.get("source") or "main")
    kind = request.args.get("kind") or "settings"
    if kind not in ("settings", "data"):
        abort(400, "Choose settings or data")
    if not access.can(me(), site, source, "sync_data" if kind == "data" else "sync_settings"):
        abort(403, "You do not have access to do this.")
    from harbor.core.system import System
    from harbor.environments import history
    found = history.files_of(System(), site, source, request.args.get("id") or "", ("content", "media") if kind == "data" else ("settings",))
    return error("Unknown sync", 404) if found is None else jsonify(files=found)


@app.route("/api/sites/<site>/sync-history", methods=["DELETE"])
def sync_history_clear(site):
    """Clear history… in the Sync dialog's history: the syncs it lists (its source's, of its kind) and their files. Each
    destination's own last sync stays on its card"""
    require_admin()
    if site not in site_dirs():
        abort(400, "Unknown site")
    source = data_sync_id(site, request.args.get("source") or "main")
    kind = request.args.get("kind") or "settings"
    if kind not in ("settings", "data"):
        abort(400, "Choose settings or data")
    from harbor.core.system import System
    from harbor.environments import history
    cleared = history.clear(System(), site, source, ("content", "media") if kind == "data" else ("settings",))
    audit(f"Sync history of {site} · {source} cleared ({kind}, {cleared})")
    return jsonify(ok=True, cleared=cleared)


@app.route("/api/sites/<site>/sync-status")
def sync_status(site):
    """For the Sync dialog: each destination's last syncs from the source, whether the source has changed since, and
    (for data) whether its settings are behind; and the newest syncs from or to the source. As the dashboard in
    Umbraco shows them (harbor/environments/history.py)."""
    if site not in site_dirs():
        abort(400, "Unknown site")
    source = data_sync_id(site, request.args.get("source") or "main")
    kind = request.args.get("kind") or "settings"
    if kind not in ("settings", "data"):
        abort(400, "Choose settings or data")
    if not access.can(me(), site, source, "sync_data" if kind == "data" else "sync_settings"):
        abort(403, "You do not have access to do this.")
    from harbor.core.system import System
    from harbor.environments import history
    system = System()
    root = os.path.join(WEB_ROOT, site)
    config = _data_sync_module.load(root)
    mine = current_prints(site, source)
    found = {}
    for destination in ["main", *target_ids(root)]:
        if destination == source:
            continue
        if kind == "data":
            try:
                kinds = _data_sync_module.kinds(config, source, destination)
            except ValueError:
                continue
            found[destination] = {"history": name_history(confirm_history(site, source, destination, history.between(system, site, source, destination, kinds, mine), mine)),
                                  "settings_behind": settings_behind(system, site, destination, config, source, kinds)}
        else:
            found[destination] = {"history": name_history(confirm_history(site, source, destination,
                                                                          history.between(system, site, source, destination, ["settings"], mine), mine))}
    try:
        recent = recent_syncs(site, source, count=50, kinds=("content", "media") if kind == "data" else ("settings",))
    except (OSError, ValueError):
        recent = []
    return jsonify(destinations=found, recent=recent)


SYNC_WAITING_LOCK = threading.Lock()


def sync_waits(site, may):
    """What a site has changed since it was last synced, "settings" and "data": as the Sync dialog's Changes not synced.
    From any of its environments whose files are here to any it may sync to. Never synced is nothing waiting, and only
    what has changed by its fingerprint is compared with the destination. may(source, action): what the user may sync"""
    from harbor.core.system import System
    from harbor.environments import history
    system = System()
    synced = {(entry.get("from"), entry.get("to")) for entry in history.entries(system, site) if entry.get("ok")}
    if not synced:
        return []
    root = os.path.join(WEB_ROOT, site)
    config = _data_sync_module.load(root)
    ids = ["main", *target_ids(root)]
    waiting = set()
    for source, destination in sorted((source, destination) for source, destination in synced if source in ids and destination in ids):
        kinds = []
        try:
            _data_sync_module.settings_allowed(config, source, destination)
            kinds += ["settings"] if may(source, "sync_settings") else []
        except ValueError:
            pass
        try:
            kinds += _data_sync_module.kinds(config, source, destination) if may(source, "sync_data") else []
        except ValueError:
            pass
        # One known already is not compared again: the list asks whether, not where
        kinds = [kind for kind in kinds if ("settings" if kind == "settings" else "data") not in waiting]
        prints = current_prints(site, source) if kinds else {}
        changed = {kind: found for kind, found in history.between(system, site, source, destination, kinds, prints).items() if found["changed"]}
        for kind, found in confirm_history(site, source, destination, changed, prints).items():
            if found["changed"]:
                waiting.add("settings" if kind == "settings" else "data")
    return sorted(waiting, reverse=True)


@app.route("/api/sync-waiting")
def api_sync_waiting():
    """The sites with changes not synced, for the filter above the sites: {site: ["settings", "data"]}, those with none
    left out. Asked beside the sites, never with them: what has changed is compared with its destination, over SSH where
    that is another server. One at a time, as the next finds what the first compared"""
    user = me()

    def waits(site):
        try:
            return sync_waits(site, lambda source, action: access.can(user, site, source, action))
        except Exception:  # noqa: BLE001  (one site that cannot be read does not hide the others)
            app.logger.exception("What waits to be synced on %s", site)
            return []
    names = [name for name in site_dirs() if name != ADMIN_SITE]
    with SYNC_WAITING_LOCK, ThreadPoolExecutor(max_workers=4) as executor:
        return jsonify(sites={name: found for name, found in zip(names, executor.map(waits, names)) if found})


@app.route("/api/sites/<site>/config/<kind>", methods=["GET", "POST"])
def managed_config(site, kind):
    # A service file or an Apache config can start programs as root: administrators only
    require_admin()
    if site not in site_dirs() or kind not in ("service", "conf"):
        abort(400, "Unknown site or configuration type")
    data = (request.get_json(silent=True) or {}) if request.method == "POST" else {}
    if not isinstance(data, dict):
        abort(400, "Expected a configuration object")
    action = data.get("action") if request.method == "POST" else "read"
    if action not in ("read", "save", "apply"):
        abort(400, "Unknown configuration action")
    payload = {"kind": kind, "action": action, "content": data.get("content")}
    if action == "read" and "encoding" in request.args:
        payload["encoding"] = request.args["encoding"]
    scope = request.args.get("scope", "local")
    if scope not in ("local", "remote"):
        abort(400, "Unknown configuration scope")
    target = request.args.get("target") or "prod"
    if scope == "remote":
        remote_site(site, target)
        result = remote_command(site, "config", timeout=150, target=target, text=True, input=json.dumps(payload))
    else:
        unit = request.args.get("unit") or site
        if unit not in site_units(site):
            abort(400, "Unknown service")
        try:
            result = subprocess.run(
                [sys.executable, os.path.join(LIB_DIR, "managed_config.py")],
                input=json.dumps(payload), text=True, capture_output=True, timeout=150,
                env={**os.environ, "SITE": unit})
        except (OSError, subprocess.TimeoutExpired) as exc:
            app.logger.error("Configuration %s failed for %s: %s", action, unit, exc)
            abort(502, "Configuration operation failed")
    try:
        response = json.loads(result.stdout)
    except ValueError:
        app.logger.error("Invalid configuration response for %s: %s", site, result.stderr)
        abort(502, "Invalid configuration response")
    if result.returncode:
        app.logger.error("Configuration %s failed for %s: %s", action, site, response)
        abort(502, response.get("error", "Configuration operation failed"))
    if response.get("encoding_required"):
        app.logger.warning("Configuration for %s is not UTF-8; requesting an explicit encoding", site)
    if action == "apply":
        REMOTE_STATUS.pop(remote_key(site, target), None)
    return jsonify(response)


APACHE_CONF = "/etc/apache2/apache2.conf"


@app.route("/api/server/apache-configtest", methods=["POST"])
def apache_configtest():
    """apache2ctl configtest, answered as it is: whether Apache would start with the configs as they are, and what it
    said (Syntax OK, its warnings, or the error with the file and line)"""
    require_admin()
    from harbor.core import apache_lock
    try:
        # Not while a site or certificate changes Apache's configs: it would read them half written
        with apache_lock.held():
            test = subprocess.run(["apache2ctl", "configtest"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError, TimeoutError) as exc:
        return error(f"apache2ctl could not be run: {exc}", 502)
    lines = [line for line in (test.stdout + test.stderr).splitlines() if line.strip()]
    return jsonify(ok=test.returncode == 0, lines=lines[-60:],
                   warnings=[line for line in lines if re.match(r"^(AH\d+|\[[^\]]*warn)", line) or "Warning" in line])


@app.route("/api/server/apache-config", methods=["GET", "POST"])
def apache_config():
    """Apache's own config (apache2.conf) in the editor, as a site's config: read, saved, and applied only when
    apache2ctl configtest passes. Administrators only: it can start programs as root."""
    require_admin()
    data = (request.get_json(silent=True) or {}) if request.method == "POST" else {"action": "read"}
    action = data.get("action") if isinstance(data, dict) else None
    if action == "read":
        try:
            with open(APACHE_CONF, encoding="utf-8") as stream:
                return jsonify(path=APACHE_CONF, content=stream.read(), encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return error(f"{APACHE_CONF} could not be read: {exc}", 502)
    if action == "save":
        content = data.get("content")
        if not isinstance(content, str) or "\0" in content:
            return error("Expected the config as text")
        # In place, so its owner and rights stay
        with open(APACHE_CONF, "w", encoding="utf-8") as stream:
            stream.write(content)
        audit("Saved " + APACHE_CONF)
        return jsonify(ok=True)
    if action == "apply":
        from harbor.core import apache_lock
        # One change to Apache at a time on the server, and Apache running after the reload (harbor/core/apache_lock.py)
        stopped = []
        try:
            with apache_lock.held():
                test = subprocess.run(["apache2ctl", "configtest"], capture_output=True, text=True, timeout=60)
                if test.returncode:
                    return error("The config test failed, so Apache was not reloaded: " + (test.stderr or test.stdout).strip(), 502)
                ran = apache_lock.active()
                subprocess.run(["systemctl", "reload", "apache2"], capture_output=True, text=True, timeout=60, check=False)
                if ran:
                    apache_lock.ensure_running(said=stopped.append)
        except TimeoutError as exc:
            return error(str(exc), 503)
        return jsonify(ok=True, output=test.stdout + test.stderr + "".join(f"\n{line}" for line in stopped))
    return error("Unknown configuration action")


def windows_files(site, target, data):
    """A file operation on an environment on a Windows server, over SMB, answered like a remote Linux one"""
    try:
        result = subprocess.run([*harbor_argv("windows_files.sh"), site],
                                input=json.dumps(data).encode("utf-8"), capture_output=True, timeout=150,
                                env={**os.environ, "VNS_TARGET": target})
    except (OSError, subprocess.TimeoutExpired) as exc:
        app.logger.error("Windows file %s failed for %s: %s", data.get("action"), site, exc)
        abort(502, "Could not reach the Windows server")
    try:
        response = json.loads(result.stdout)
    except ValueError:
        response = {"error": result.stderr.decode("utf-8", errors="replace").strip() or "Invalid response from the Windows server"}
    if result.returncode or not isinstance(response, dict) or "error" in response:
        message = response.get("error") if isinstance(response, dict) else None
        app.logger.error("Windows file %s failed for %s: %s", data.get("action"), site, message)
        abort(502, message or "The Windows server refused the request")
    return response


@app.route("/api/remote-fs/<site>/<action>", methods=["GET", "POST"])
def remote_fs(site, action):
    # The file manager addresses an environment as site@id
    site, _, target = site.partition("@")
    target = target or "prod"
    body = request.get_json(silent=True) if request.method != "GET" and action != "upload" else None
    file_access(site, target, action, request.args.get("path") if request.method == "GET" else request.form.get("path") if action == "upload"
                else body.get("path") if isinstance(body, dict) else "")
    windows = site in site_dirs() and TARGET_RE.match(target) and (parse_prod(os.path.join(WEB_ROOT, site), target) or {}).get("PROD_TARGET") == "windows"
    if not windows:
        remote_site(site, target)
    if action not in ("list", "read", "download", "save", "mkdir", "newfile", "rename", "delete", "upload"):
        abort(400, "Unknown file action")
    if request.method == "GET":
        if action not in ("list", "read", "download"):
            abort(405)
        data = {"path": request.args.get("path", "")}
    elif action == "upload":
        data = {"path": request.form.get("path", ""), "files": [
            {"name": upload.filename or "", "content": base64.b64encode(upload.read()).decode("ascii")}
            for upload in request.files.getlist("files")]}
    else:
        data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        abort(400, "Expected a file operation object")
    data["action"] = action
    if windows:
        response = windows_files(site, target, data)
    else:
        result = remote_command(site, "files", timeout=120, target=target, input=json.dumps(data).encode("utf-8"))
        try:
            response = json.loads(result.stdout)
        except ValueError:
            app.logger.error("Invalid remote file response for %s", site)
            abort(502, "Invalid remote file response")
    if action == "download":
        return file_response(io.BytesIO(base64.b64decode(response["content"])), os.path.basename(data["path"]))
    if action == "list" and isinstance(response.get("items"), list):
        folder = str(data.get("path") or "").replace("\\", "/").strip("/")
        response["items"] = [item for item in response["items"] if not hidden_from_user(folder + "/" + str(item.get("name", "")))]
    return jsonify(response)


@app.route("/api/fs/list")
@app.route("/api/site-fs/<path:root>/list")
@app.route("/api/server-fs/list")
def fs_list(root=None):
    full = fs_path(request.args.get("path", ""))
    if not os.path.isdir(full):
        return error("Not a folder", 404)
    items = []
    site, env = (None, None) if server_files() or is_admin() else file_env(full)
    for entry in os.scandir(full):
        if site and hidden_from_user(os.path.relpath(entry.path, file_env_root(site, env))):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        is_dir = entry.is_dir(follow_symlinks=server_files())
        try:
            editable = not is_dir and not entry.is_symlink() and entry.is_file() and editable_file(Path(entry.path), info.st_size)
            has_editable_files = (True if server_files() else contains_editable_files(Path(entry.path))) if is_dir else False
        except OSError as exc:
            app.logger.warning("Could not check file editability for %s: %s", entry.path, exc)
            editable = False
            has_editable_files = is_dir
        items.append({"name": entry.name, "dir": is_dir, "size": 0 if is_dir else info.st_size,
                      "modified": int(info.st_mtime), "editable": editable, "has_editable_files": has_editable_files,
                      **file_metadata(info)})
    items.sort(key=lambda i: (i["name"].lower(), i["name"]))
    return jsonify(path=fs_relative(full), items=items)


@app.route("/api/fs/read")
@app.route("/api/site-fs/<path:root>/read")
@app.route("/api/server-fs/read")
def fs_read(root=None):
    full = fs_path(request.args.get("path", ""))
    if not os.path.isfile(full):
        return error("Not a file", 404)
    if os.path.getsize(full) > MAX_EDIT_BYTES:
        return error("The file is too large to edit here. Download it instead.")
    with open(full, "rb") as f:
        data = f.read()
    if b"\0" in data:
        return error("Binary file. Download it instead.")
    return jsonify(content=data.decode("utf-8", errors="replace"))


@app.route("/api/fs/save", methods=["POST"])
@app.route("/api/site-fs/<path:root>/save", methods=["POST"])
@app.route("/api/server-fs/save", methods=["POST"])
def fs_save(root=None):
    data = request.get_json(silent=True) or {}
    full = fs_path(data.get("path", ""))
    if os.path.isdir(full) or not os.path.isdir(os.path.dirname(full)):
        return error("Invalid path")
    existed = os.path.exists(full)
    # Written in place, so owner and permissions of an existing file are kept
    with open(full, "w", encoding="utf-8", newline="") as f:
        f.write(data.get("content", ""))
    if not existed:
        own_like_parent(full)
    return jsonify(ok=True)


def valid_name(name):
    return bool(name) and name not in (".", "..") and "/" not in name and "\0" not in name


@app.route("/api/fs/mkdir", methods=["POST"])
@app.route("/api/fs/newfile", methods=["POST"])
@app.route("/api/site-fs/<path:root>/mkdir", methods=["POST"])
@app.route("/api/site-fs/<path:root>/newfile", methods=["POST"])
@app.route("/api/server-fs/mkdir", methods=["POST"])
@app.route("/api/server-fs/newfile", methods=["POST"])
def fs_create(root=None):
    data = request.get_json(silent=True) or {}
    parent = fs_path(data.get("path", ""))
    name = data.get("name", "")
    if not valid_name(name) or not os.path.isdir(parent):
        return error("Invalid name")
    full = os.path.join(parent, name)
    if os.path.lexists(full):
        return error("It already exists")
    if request.path.endswith("mkdir"):
        os.mkdir(full)
    else:
        open(full, "x").close()
    own_like_parent(full)
    return jsonify(ok=True)


@app.route("/api/fs/rename", methods=["POST"])
@app.route("/api/site-fs/<path:root>/rename", methods=["POST"])
@app.route("/api/server-fs/rename", methods=["POST"])
def fs_rename(root=None):
    data = request.get_json(silent=True) or {}
    full = fs_path(data.get("path", ""))
    name = data.get("name", "")
    if full == "/":
        return error("The filesystem root cannot be renamed.")
    if is_site_root(full):
        return error("Sites cannot be renamed here. Use change binding or create a new site.")
    if not valid_name(name) or not os.path.lexists(full):
        return error("Invalid name")
    target = os.path.join(os.path.dirname(full), name)
    if os.path.lexists(target):
        return error("It already exists")
    os.rename(full, target)
    return jsonify(ok=True)


@app.route("/api/fs/delete", methods=["POST"])
@app.route("/api/site-fs/<path:root>/delete", methods=["POST"])
@app.route("/api/server-fs/delete", methods=["POST"])
def fs_delete(root=None):
    full = fs_path((request.get_json(silent=True) or {}).get("path", ""))
    if full == "/":
        return error("The filesystem root cannot be deleted.")
    if is_site_root(full):
        return error("Sites cannot be deleted here. Use Delete site.")
    if os.path.islink(full) or os.path.isfile(full):
        os.remove(full)
    elif os.path.isdir(full):
        shutil.rmtree(full)
    else:
        return error("Not found", 404)
    return jsonify(ok=True)


@app.route("/api/fs/upload", methods=["POST"])
@app.route("/api/site-fs/<path:root>/upload", methods=["POST"])
@app.route("/api/server-fs/upload", methods=["POST"])
def fs_upload(root=None):
    parent = fs_path(request.form.get("path", ""))
    if not os.path.isdir(parent):
        return error("Not a folder")
    count = 0
    for upload in request.files.getlist("files"):
        name = os.path.basename(upload.filename or "")
        if not valid_name(name):
            continue
        target = fs_path(os.path.join(fs_relative(parent), name))
        existed = os.path.exists(target)
        upload.save(target)
        if not existed:
            own_like_parent(target)
        count += 1
    return jsonify(ok=True, count=count)


@app.route("/api/fs/download")
@app.route("/api/site-fs/<path:root>/download")
@app.route("/api/server-fs/download")
def fs_download(root=None):
    full = fs_path(request.args.get("path", ""))
    if not os.path.isfile(full):
        return error("Not a file", 404)
    return file_response(full, os.path.basename(full))


# What the file browser shows itself (?inline=1): pictures and PDFs, never SVG or HTML, which could run in the admin
PREVIEW_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
                 ".avif": "image/avif", ".bmp": "image/bmp", ".ico": "image/x-icon", ".pdf": "application/pdf"}


def file_response(source, name):
    """A file to download, or with ?inline=1 one of PREVIEW_TYPES to show; source is a path or a file object"""
    kind = PREVIEW_TYPES.get(os.path.splitext(name)[1].lower())
    if request.args.get("inline") != "1":
        return send_file(source, as_attachment=True, download_name=name)
    if not kind:
        abort(400, "Only pictures and PDFs are shown here: download it")
    response = send_file(source, mimetype=kind, as_attachment=False, download_name=name)
    response.headers["X-Harbor-Preview"] = "1"
    return response


def configure_sql_startup_on_admin_start():
    try:
        subprocess.run([sys.executable, os.path.join(LIB_DIR, "sql_startup.py"),
                        "--scan", WEB_ROOT, "--exclude", ADMIN_SITE], check=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        app.logger.exception("Automatic SQL startup configuration failed; inspect the admin service log.")


threading.Thread(target=configure_sql_startup_on_admin_start, daemon=True).start()
# Each site's history: a snapshot every night where something changed (phase 19)
if os.geteuid() == 0:
    threading.Thread(target=history_nightly, daemon=True).start()
threading.Thread(target=sync_linux_users, daemon=True).start()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), threaded=True)
