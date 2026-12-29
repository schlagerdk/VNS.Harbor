"""What keep-alive found wrong with the sites, kept as a log, and mailed to those who want to know.

Each run gives its results: a site or environment by name, and its problems by check:

  down              it did not answer, or answered with a server error
  certificate       its certificate is expired, for another name, or not trusted
  certificate_soon  its certificate expires within SOON_DAYS
  service           its service has failed (stopped by itself)
  stopped           its service is stopped while Apache still serves it: visitors see the page that says it is updating

A problem that starts, and one that ends, is an event in the log (log.jsonl in keep-alive's state folder). Mail goes
out as the report settings say: when something breaks or comes back (change), once a day with what is wrong and what
broke in the last day (daily), or both, for the checks chosen. The mail server is Harbor's (MAIL, root only).
"""
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import smtplib
import socket
import ssl
import sys
import tempfile
import time

CHECKS = {
    "down": "Not answering",
    "certificate": "Certificate error",
    "certificate_soon": "Certificate expires soon",
    "service": "Service failed",
    "stopped": "Site stopped",
}
WHEN = ("change", "daily", "both")
SECURITY = ("starttls", "ssl", "none")
SOON_DAYS = 14
DAILY_HOUR = 7
LOG_LINES = 2000
MAIL = Path("/etc/harbor/secrets/mail.json")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


# ---- the settings
def validate_report(report):
    """{enabled, emails, when, checks}: who gets the mail, when, and for which checks"""
    if not isinstance(report, dict) or set(report) - {"enabled", "emails", "when", "checks"}:
        raise ValueError("The report has enabled, emails, when and checks")
    enabled = report.get("enabled", False)
    emails = report.get("emails", [])
    when = report.get("when", "change")
    checks = report.get("checks", list(CHECKS))
    if not isinstance(enabled, bool):
        raise ValueError("The report is on or off")
    if not isinstance(emails, list) or len(emails) > 20 or not all(isinstance(item, str) and EMAIL.fullmatch(item) for item in emails):
        raise ValueError("Each recipient must be an e-mail address")
    if enabled and not emails:
        if not default_recipients():
            raise ValueError("Give at least one e-mail address for the report, or default recipients on the mail server")
    if when not in WHEN:
        raise ValueError("The report goes out on change, daily or both")
    if not isinstance(checks, list) or not checks or any(item not in CHECKS for item in checks):
        raise ValueError("Choose at least one thing for the report")
    return {"enabled": enabled, "emails": emails, "when": when, "checks": list(dict.fromkeys(checks))}


def load_mail(path=MAIL):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def default_recipients(settings=None):
    """Who is mailed where a notification names no one: the mail server's default recipients"""
    found = (load_mail() if settings is None else settings).get("to")
    return [item for item in found if isinstance(item, str) and EMAIL.fullmatch(item)] if isinstance(found, list) else []


def recipients(emails, settings=None):
    """Who a mail goes to: the addresses given, else the mail server's default recipients"""
    return list(emails) if emails else default_recipients(settings)


def checked_emails(value, what="recipient"):
    if not isinstance(value, list) or len(value) > 20 or not all(isinstance(item, str) and EMAIL.fullmatch(item.strip()) for item in value):
        raise ValueError(f"Each {what} must be an e-mail address")
    return list(dict.fromkeys(item.strip() for item in value))


def validate_mail(data, current=None):
    """{host, port, security, user, password, sender, to}; an empty password keeps the one saved; to: the default
    recipients, mailed where a notification names no one"""
    current = current or {}
    if not isinstance(data, dict):
        raise ValueError("Expected the mail server's settings")
    host = str(data.get("host", "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise ValueError("Enter the mail server's host name")
    port = data.get("port", 587)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("The port is a number from 1 to 65535")
    security = data.get("security", "starttls")
    if security not in SECURITY:
        raise ValueError("Security is STARTTLS, SSL or none")
    user = str(data.get("user", "")).strip()
    password = data.get("password", "")
    if not isinstance(password, str) or len(password) > 512 or "\n" in password or len(user) > 256:
        raise ValueError("Invalid login")
    sender = str(data.get("sender", "")).strip()
    if not EMAIL.fullmatch(sender):
        raise ValueError("The sender must be an e-mail address")
    to = checked_emails(data.get("to", current.get("to", [])), "default recipient")
    return {"host": host, "port": port, "security": security, "user": user,
            "password": password or (current.get("password", "") if user else ""), "sender": sender, "to": to}


def save_mail(settings, path=MAIL):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".mail-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(settings, stream, indent=2)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def with_links(body, html):
    """The text part with each link of the HTML part, as often as the HTML has it, under Links: the spam filter counts
    the links of both and scores an odd number (URI_COUNT_ODD), and parts that differ. Its own words stay first"""
    from collections import Counter
    wanted = Counter(re.findall(r'href="(https?://[^"\s]+)"', html or ""))
    missing = []
    for link, count in wanted.items():
        missing += [link] * max(0, count - body.count(link))
    if not missing:
        return body
    return body.rstrip("\n") + "\n\nLinks:\n" + "".join(f"  {link}\n" for link in missing)


class _Text(HTMLParser):
    """The words of an HTML mail as its reader sees them: what is in <head> left out, a block on a line of its own, the
    cells of a row beside each other"""
    BLOCKS = {"p", "div", "tr", "table", "br", "h1", "h2", "h3", "h4", "li", "ul", "ol", "hr", "pre", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "style", "script", "title"):
            self.skip += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n")
        elif tag in ("td", "span"):
            # Spaced in the page by their margins, not by a space between them
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("head", "style", "script", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")
        elif tag in ("td", "span"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_text(page_html):
    """An HTML mail as plain text with the same words, for its text part: the spam filter scores parts that differ
    (R_PARTS_DIFFER)"""
    reader = _Text()
    reader.feed(page_html or "")
    reader.close()
    lines = (re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in "".join(reader.parts).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def failure(exc):
    """Why a mail was not sent, as one reads it: each address refused with the mail server's answer, not Python's"""
    def said(code, message):
        return f"{code} {message.decode(errors='replace') if isinstance(message, bytes) else message}"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "; ".join(f"{address}: {said(*answer)}" for address, answer in exc.recipients.items())
    if isinstance(exc, smtplib.SMTPResponseException):
        return said(exc.smtp_code, exc.smtp_error)
    return str(exc)


def send(settings, to, subject, body, html=None):
    """One mail through the mail server, as text and, when given, as HTML beside it; raises when it cannot be sent.
    With HTML, the text part is made from it (its words the same, its links under Links), not from body: a text written
    apart says less than the HTML, and the spam filter scores parts that differ"""
    if not settings.get("host"):
        raise RuntimeError("No mail server is set up")
    message = EmailMessage()
    message["From"] = settings["sender"]
    message["To"] = ", ".join(to)
    message["Subject"] = subject
    # Python adds neither, and spam filters score a mail without them up (MISSING_DATE, MISSING_MID)
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=parseaddr(settings["sender"])[1].rpartition("@")[2] or socket.getfqdn())
    message.set_content(with_links(html_text(html), html) if html else body)
    if html:
        message.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    if settings.get("security") == "ssl":
        server = smtplib.SMTP_SSL(settings["host"], settings["port"], timeout=30, context=context)
    else:
        server = smtplib.SMTP(settings["host"], settings["port"], timeout=30)
    with server:
        if settings.get("security") == "starttls":
            server.starttls(context=context)
        if settings.get("user"):
            server.login(settings["user"], settings.get("password", ""))
        server.send_message(message)


# ---- the mail as HTML: tables and inline styles, as mail programs need, light with a dark variant where it is read
# (Apple Mail, iOS, Outlook.com); the text part beside it says the same
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
# tone: (colour, light tint, dark tint, colour on dark)
TONES = {
    "red": ("#dc2626", "#fef2f2", "#341417", "#f87171"),
    "green": ("#16a34a", "#f0fdf4", "#0f2a19", "#4ade80"),
    "amber": ("#d97706", "#fffbeb", "#2f2209", "#fbbf24"),
    "blue": ("#2563eb", "#eff6ff", "#0f1d3a", "#60a5fa"),
    "purple": ("#7c3aed", "#f5f3ff", "#221637", "#a78bfa"),
    "grey": ("#6b7280", "#f3f4f6", "#21262d", "#9ca3af"),
}
ICONS = {"red": "!", "amber": "!", "green": "&#10003;", "blue": "i", "purple": "i", "grey": "i"}
RECOVERED = {
    "down": "Answering again",
    "certificate": "Certificate fixed",
    "certificate_soon": "Certificate renewed",
    "service": "Service running again",
    "stopped": "Site started again",
}


def esc(text):
    return html.escape(str(text), quote=True)


def duration(seconds):
    """How long, in words: 2 d 3 h, 4 h 12 min, 9 min"""
    minutes = max(0, int(seconds) // 60)
    if minutes < 1:
        return "under a minute"
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    if days:
        return f"{days} d {hours} h" if hours else f"{days} d"
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return f"{minutes} min"


def pill(text, tone):
    colour, light, _, _ = TONES[tone]
    return (f'<span class="t-{tone}-pill" style="display:inline-block;padding:3px 10px;border-radius:999px;background:{light};'
            f'color:{colour};font-size:11px;line-height:16px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;'
            f'white-space:nowrap">{esc(text)}</span>')


def shown(name, urls=None):
    """What a site or environment is called in a mail: the address it answers at (an environment on another server is
    known here as site/environment, which is no address), or its name when no address is known"""
    url = (urls or {}).get(name)
    return url.split("://", 1)[-1].rstrip("/") if url else name


def place(name, urls=None):
    """Which site or environment an address is, when its address does not say it already"""
    if shown(name, urls) == name:
        return ""
    parts = name.split("/")
    if parts[0] == "windows" and len(parts) == 3:
        return f"{parts[2]} on {parts[1]}"
    if len(parts) == 2:
        return f"{parts[0]}, environment {parts[1]}"
    return f"site {name}"


def named(name, urls=None):
    """The name as the text part writes it: its address, and which site or environment it is"""
    where = place(name, urls)
    return shown(name, urls) + (f" ({where})" if where else "")


def link(name, urls=None):
    """A site's address, linked to it, and which site or environment it is when the address does not say it"""
    url = (urls or {}).get(name) or f"https://{name}"
    where = place(name, urls)
    return (f'<a href="{esc(url)}" class="tx" style="color:#111827;text-decoration:none;'
            f'word-break:break-word">{esc(shown(name, urls))}</a>'
            + (f'<span class="mu" style="font-size:13px;font-weight:400;color:#6b7280"> &middot; {esc(where)}</span>' if where else ""))


def row(tone, label, title, detail="", meta=""):
    """One thing that is wrong or was: a card with its tone down the left side, a label, a title, why, and when"""
    colour = TONES[tone][0]
    parts = [pill(label, tone),
             f'<div style="margin-top:8px;font-size:16px;line-height:22px;font-weight:600">{title}</div>']
    if detail:
        parts.append(f'<div class="tx2" style="margin-top:2px;font-size:14px;line-height:20px;color:#374151;word-break:break-word">{esc(detail)}</div>')
    if meta:
        parts.append(f'<div class="mu" style="margin-top:6px;font-size:12px;line-height:18px;color:#6b7280">{meta}</div>')
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="rw" '
            f'style="margin:0 0 10px;border-collapse:separate;background:#f9fafb;border:1px solid #e5e7eb;border-left:4px solid {colour};'
            f'border-radius:10px"><tr><td style="padding:14px 16px">{"".join(parts)}</td></tr></table>')


def section(heading, content, count=None, note=""):
    badge = (f' <span class="cnt" style="display:inline-block;margin-left:6px;padding:0 8px;border-radius:999px;background:#f3f4f6;'
             f'color:#6b7280;font-size:12px;line-height:20px;font-weight:600;vertical-align:1px">{count}</span>') if count is not None else ""
    lead = f'<div class="mu" style="margin:-4px 0 12px;font-size:13px;line-height:19px;color:#6b7280">{esc(note)}</div>' if note else ""
    return (f'<tr><td class="pd" style="padding:8px 32px 14px">'
            f'<div class="tx" style="margin:0 0 12px;font-size:13px;line-height:18px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;'
            f'color:#111827">{esc(heading)}{badge}</div>{lead}{content}</td></tr>')


def chips(names, urls=None):
    """Names that are fine, side by side"""
    return "".join(f'<span class="rw rl" style="display:inline-block;margin:0 6px 6px 0;padding:5px 11px;border:1px solid #e5e7eb;border-radius:8px;'
                   f'background:#f9fafb;font-size:13px;line-height:18px"><span style="color:#16a34a">&#9679;</span>&nbsp;{link(name, urls)}</span>'
                   for name in names)


def page(host, tone, title, lead, sections, footer, kind="Keep-alive"):
    """A whole mail: Harbor and the server on top, what it is about in one line on its tone, the sections, and a footer"""
    colour, light, dark, on_dark = TONES[tone]
    dark_css = "".join(
        f".t-{name}-hero{{background:{values[2]} !important}}.t-{name}-pill{{background:{values[2]} !important;color:{values[3]} !important}}"
        f".t-{name}-icon{{background:{values[3]} !important;color:#0d1117 !important}}"
        for name, values in TONES.items())
    style = ("<style>:root{color-scheme:light dark;supported-color-schemes:light dark}"
             "@media (max-width:620px){.pd{padding-left:18px !important;padding-right:18px !important}.hh{font-size:20px !important;line-height:26px !important}}"
             "@media (prefers-color-scheme:dark){.cd{background:#161b22 !important;border-color:#30363d !important}"
             ".rw{background:#1c2128 !important;border-top-color:#30363d !important;border-right-color:#30363d !important;border-bottom-color:#30363d !important}"
             ".tx,.tx a{color:#e6edf3 !important}.tx2{color:#c9d1d9 !important}.mu,.mu a{color:#8b949e !important}"
             ".rl{border-left-color:#30363d !important}.cnt,.sv{background:#21262d !important;color:#8b949e !important}.ln{border-color:#30363d !important}" + dark_css + "}</style>")
    # No hidden preheader for the inbox's preview: spam filters score a hidden part (MANY_INVISIBLE_PARTS)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark"><title>{esc(title)}</title>{style}</head>'
        f'<body style="margin:0;padding:0;font-family:{FONT};color:#111827;-webkit-text-size-adjust:100%">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        '<tr><td align="center" style="padding:24px 10px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="cd" '
        'style="max-width:600px;background:#ffffff;border:1px solid #e5e7eb;border-radius:16px;border-collapse:separate;overflow:hidden">'
        # Harbor, and the server it is about
        '<tr><td class="pd ln" style="padding:18px 32px;border-bottom:1px solid #e5e7eb">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        '<td style="vertical-align:middle"><span style="display:inline-block;width:28px;height:28px;border-radius:8px;background:#7c3aed;'
        'color:#ffffff;font-size:15px;line-height:28px;text-align:center;vertical-align:middle">&#9875;</span>'
        f'<span class="tx" style="margin-left:10px;font-size:15px;font-weight:700;vertical-align:middle;color:#111827">Harbor</span>'
        f'<span class="mu" style="margin-left:6px;font-size:13px;vertical-align:middle;color:#6b7280">{esc(kind)}</span></td>'
        f'<td align="right" style="vertical-align:middle"><span class="sv" style="display:inline-block;padding:4px 10px;border-radius:8px;'
        f'background:#f3f4f6;color:#374151;font-size:12px;font-weight:700;letter-spacing:.04em;font-family:ui-monospace,Menlo,Consolas,monospace">'
        f'{esc(host.upper())}</span></td></tr></table></td></tr>'
        # What it is about, in one line on its tone
        f'<tr><td class="pd" style="padding:24px 32px 18px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'class="t-{tone}-hero" style="background:{light};border-radius:12px;border-collapse:separate"><tr>'
        f'<td width="44" style="padding:18px 0 18px 18px;vertical-align:top"><div class="t-{tone}-icon" style="width:36px;height:36px;border-radius:50%;'
        f'background:{colour};color:#ffffff;font-size:20px;line-height:36px;font-weight:700;text-align:center">{ICONS[tone]}</div></td>'
        f'<td style="padding:16px 18px 16px 14px;vertical-align:top"><div class="tx hh" style="font-size:22px;line-height:28px;font-weight:700;color:#111827;'
        f'word-break:break-word">{esc(title)}</div>'
        f'<div class="tx2" style="margin-top:4px;font-size:14px;line-height:21px;color:#374151">{esc(lead)}</div></td></tr></table></td></tr>'
        + "".join(sections) +
        f'<tr><td class="pd mu ln" style="padding:18px 32px 22px;border-top:1px solid #e5e7eb;font-size:12px;line-height:18px;color:#6b7280">'
        f'{footer}</td></tr>'
        '</table></td></tr></table></body></html>')


def plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


# ---- the checks
def certificate_problems(name, connect=None, port=443, now=None, timeout=10):
    """The certificate a name is served with: {certificate: why} when it is not good, {certificate_soon: when} when it
    expires within SOON_DAYS, else nothing. Not reached at all is not the certificate's problem (down tells it)."""
    context = ssl.create_default_context()
    try:
        with socket.create_connection((connect or name, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=name) as tls:
                found = tls.getpeercert()
    except ssl.SSLCertVerificationError as exc:
        return {"certificate": exc.verify_message or str(exc)}
    except (OSError, ssl.SSLError):
        return {}
    days = (ssl.cert_time_to_seconds(found["notAfter"]) - (now or time.time())) / 86400
    if days < SOON_DAYS:
        return {"certificate_soon": f"Expires in {max(0, int(days))} day{'' if int(days) == 1 else 's'} ({found['notAfter']})"}
    return {}


# ---- the log and the report
def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix="." + path.stem + "-")
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)


def events(state, since=0):
    """The log's events, oldest first: {at, name, check, event (failed or recovered), message}"""
    found = []
    try:
        lines = (Path(state) / "log.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("at", 0) >= since:
            found.append(item)
    return found


def append_events(state, new):
    if not new:
        return
    path = Path(state) / "log.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    lines += [json.dumps(item) for item in new]
    path.write_text("\n".join(lines[-LOG_LINES:]) + "\n", encoding="utf-8")


def record(results, report=None, state=Path("/var/lib/vns/keep-alive"), now=None, mail=None, sender=send, hostname=None):
    """This run's results ([{name, problems: {check: message}}]) against what was wrong before: the problems that
    started or ended (not those of a site that is busy: published, restarted) go into the log, and to the report's recipients as it says. What is wrong now is kept in
    report.json, with the last mail error and the last daily report."""
    now = now or time.time()
    state = Path(state)
    saved = read_json(state / "report.json", {})
    previous = saved.get("open", {}) if isinstance(saved.get("open"), dict) else {}
    checked = {item["name"] for item in results}
    busy = {item["name"] for item in results if item.get("busy")}
    current = {f"{item['name']}|{check}": message for item in results for check, message in item["problems"].items()}
    opened, new = {}, []
    for key, message in current.items():
        name, check = key.split("|", 1)
        if key in previous:
            opened[key] = {**previous[key], "message": message}
        else:
            opened[key] = {"since": int(now), "message": message}
            new.append({"at": int(now), "name": name, "check": check, "event": "failed", "message": message})
    for key, value in previous.items():
        name, check = key.split("|", 1)
        if key in current:
            continue
        if name in busy and check in ("down", "service", "stopped"):
            # Worked on now: neither solved nor new, until it can be told
            opened[key] = value
            continue
        if name in checked:
            new.append({"at": int(now), "name": name, "check": check, "event": "recovered", "message": value.get("message", ""),
                        "since": value.get("since")})
        # Not checked this run (its service turned off, the site gone): it is not open any more, and says nothing
    append_events(state, new)
    saved["open"] = opened
    saved["checked"] = int(now)
    # Each one's address as this run found it, kept while it is checked or wrong: the mail links and names it by that
    known = {name: url for name, url in (saved.get("urls") or {}).items() if isinstance(url, str)} if isinstance(saved.get("urls"), dict) else {}
    known.update({item["name"]: item["url"] for item in results if isinstance(item.get("url"), str)})
    keep = checked | {key.split("|", 1)[0] for key in opened}
    urls = saved["urls"] = {name: url for name, url in sorted(known.items()) if name in keep}
    report = report or {}
    settings = (load_mail() if mail is None else mail) if report.get("enabled") else {}
    to = recipients(report.get("emails"), settings) if report.get("enabled") else []
    if to:
        wanted = set(report.get("checks") or CHECKS)
        host = hostname or socket.gethostname()
        try:
            if report.get("when") in ("change", "both"):
                # What is wrong and not told yet (it broke now, or before the report took it in: turned on, or the
                # check chosen later), and what was told and is solved now. Told once each.
                mailed = set(saved.get("mailed") or [])
                key = lambda item: item["name"] + "|" + item["check"]
                fresh = {key(item) for item in new}
                changed = [item for item in new if item["check"] in wanted and (item["event"] == "failed" or key(item) in mailed)]
                changed += [{"at": value["since"], "name": k.split("|", 1)[0], "check": k.split("|", 1)[1], "event": "failed", "message": value["message"]}
                            for k, value in sorted(opened.items()) if k.split("|", 1)[1] in wanted and k not in mailed and k not in fresh]
                if changed:
                    sender(settings, to, change_subject(changed, host, urls), change_body(changed, opened, wanted, host, now, urls),
                           html=change_html(changed, opened, wanted, host, now, urls))
                saved["mailed"] = sorted(k for k in opened if k.split("|", 1)[1] in wanted)
            if report.get("when") in ("daily", "both"):
                today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
                if saved.get("daily") != today and datetime.fromtimestamp(now).hour >= DAILY_HOUR:
                    saved["daily"] = today
                    day = [item for item in events(state, now - 86400) if item["check"] in wanted and item["event"] == "failed"]
                    still = {key: value for key, value in opened.items() if key.split("|", 1)[1] in wanted}
                    if day or still:
                        sender(settings, to, f"[{host}] Daily site report: {plural(len(still), 'problem')}"
                               + ("" if still else ", all fine now"),
                               daily_body(day, still, host, now, urls), html=daily_html(day, still, host, now, urls))
            saved.pop("mail_error", None)
        except (OSError, RuntimeError, smtplib.SMTPException, ssl.SSLError, ValueError, KeyError) as exc:
            saved["mail_error"] = {"at": int(now), "error": str(exc)}
            print(f"Keep-alive could not send its report: {exc}", file=sys.stderr)
    write_json(state / "report.json", saved)
    return new


def stamp(at):
    return datetime.fromtimestamp(at).strftime("%d.%m.%Y %H:%M")


def tone_of(check):
    """An expiring certificate is a warning, the rest is wrong"""
    return "amber" if check == "certificate_soon" else "red"


def hero_tone(checks):
    checks = set(checks)
    return ("red" if checks - {"certificate_soon"} else "amber") if checks else "green"


def since_text(since, now):
    return f"Since {stamp(since)}" + (f" &middot; {duration(now - since)}" if now - since >= 60 else "")


def footer_text(host, now, extra=""):
    return (f"Keep-alive on <strong>{esc(host)}</strong> checks the sites every few minutes. {extra}"
            f"Sent {stamp(now)}. What is mailed, and to whom, is chosen under Settings, Notifications in Harbor.")


def change_subject(changed, host, urls=None):
    failed = [item for item in changed if item["event"] == "failed"]
    if failed:
        names = sorted({shown(item["name"], urls) for item in failed})
        mark = "\U0001F534" if hero_tone(item["check"] for item in failed) == "red" else "\U0001F7E1"
        return f"[{host}] {mark} {', '.join(names[:3])}{' and more' if len(names) > 3 else ''}: {CHECKS[failed[0]['check']].lower()}"
    names = sorted({shown(item["name"], urls) for item in changed})
    if len(changed) == 1:
        return f"[{host}] ✅ {names[0]}: {RECOVERED[changed[0]['check']].lower()}"
    return f"[{host}] ✅ {plural(len(changed), 'site problem')} solved: {', '.join(names[:3])}{' and more' if len(names) > 3 else ''}"


def lasted(item):
    return f" (it lasted {duration(item['at'] - item['since'])})" if item.get("since") else ""


def change_body(changed, opened, wanted, host, now=None, urls=None):
    now = now or time.time()
    lines = [f"Keep-alive on {host} found a change.", ""]
    for item in changed:
        if item["event"] == "failed":
            lines.append(f"Started: {named(item['name'], urls)} - {CHECKS[item['check']]}" + (f": {item['message']}" if item["message"] else ""))
        else:
            lines.append(f"Solved: {named(item['name'], urls)} - {RECOVERED[item['check']]}, was {CHECKS[item['check']].lower()}"
                         + (f": {item['message']}" if item["message"] else "") + lasted(item))
    told = {item["name"] + "|" + item["check"] for item in changed if item["event"] == "failed"}
    still = sorted(key for key in opened if key.split("|", 1)[1] in wanted)
    rest = [key for key in still if key not in told]
    if not still:
        lines += ["", "Nothing is wrong now."]
    elif rest:
        lines += ["", "Also wrong now:"]
        for key in rest:
            name, check = key.split("|", 1)
            lines.append(f"  {named(name, urls)} - {CHECKS[check]} since {stamp(opened[key]['since'])} ({duration(now - opened[key]['since'])}): {opened[key]['message']}")
    return "\n".join(lines) + "\n"


def change_html(changed, opened, wanted, host, now=None, urls=None):
    now = now or time.time()
    failed = [item for item in changed if item["event"] == "failed"]
    solved = [item for item in changed if item["event"] != "failed"]
    still = sorted(key for key in opened if key.split("|", 1)[1] in wanted)
    tone = hero_tone(key.split("|", 1)[1] for key in still)
    if len(changed) == 1:
        item = changed[0]
        title = f"{shown(item['name'], urls)}: " + (CHECKS if failed else RECOVERED)[item["check"]].lower()
    elif failed and solved:
        title = f"{plural(len(failed), 'problem')} started, {len(solved)} solved"
    elif failed:
        title = f"{plural(len(failed), 'new problem')}"
    else:
        title = f"{plural(len(solved), 'problem')} solved"
    sites = len({key.split("|", 1)[0] for key in still})
    lead = f"{plural(len(still), 'problem')} on {plural(sites, 'site')} right now." if still else "Nothing is wrong now: every site checked is fine."
    rows = []
    for item in changed:
        if item["event"] == "failed":
            rows.append(row(tone_of(item["check"]), CHECKS[item["check"]], link(item["name"], urls), item["message"], since_text(item["at"], now)))
        else:
            was = f"Was {CHECKS[item['check']].lower()}" + (f": {item['message']}" if item["message"] else "")
            meta = f"Solved {stamp(item['at'])}" + (f" &middot; it lasted {duration(item['at'] - item['since'])}" if item.get("since") else "")
            rows.append(row("green", RECOVERED[item["check"]], link(item["name"], urls), was, meta))
    sections = [section("What changed", "".join(rows), len(changed))]
    told = {item["name"] + "|" + item["check"] for item in failed}
    rest = [key for key in still if key not in told]
    if rest:
        sections.append(section("Also wrong now", "".join(
            row(tone_of(key.split("|", 1)[1]), CHECKS[key.split("|", 1)[1]], link(key.split("|", 1)[0], urls), opened[key]["message"],
                since_text(opened[key]["since"], now)) for key in rest), len(rest)))
    return page(host, tone, title, lead, sections, footer_text(host, now))


def daily_body(day, still, host, now=None, urls=None):
    now = now or time.time()
    lines = [f"Keep-alive on {host}, the last day.", "", "Wrong now:" if still else "Nothing is wrong now."]
    for key in sorted(still):
        name, check = key.split("|", 1)
        lines.append(f"  {named(name, urls)} - {CHECKS[check]} since {stamp(still[key]['since'])} ({duration(now - still[key]['since'])}): {still[key]['message']}")
    if day:
        lines += ["", "Broke in the last day:"]
        lines += [f"  {stamp(item['at'])}  {named(item['name'], urls)} - {CHECKS[item['check']]}: {item['message']}"
                  + ("" if item["name"] + "|" + item["check"] in still else " (solved)") for item in day]
    return "\n".join(lines) + "\n"


def daily_html(day, still, host, now=None, urls=None):
    now = now or time.time()
    keys = sorted(still)
    tone = hero_tone(key.split("|", 1)[1] for key in keys)
    title = f"{plural(len(keys), 'problem')} right now" if keys else "All sites are fine"
    solved = [item for item in day if item["name"] + "|" + item["check"] not in still]
    lead = (f"{plural(len(day), 'problem')} started in the last day" + (f", {len(solved)} of them solved." if day else ".")) if day \
        else "Nothing new broke in the last day."
    sections = []
    if keys:
        sections.append(section("Wrong now", "".join(
            row(tone_of(key.split("|", 1)[1]), CHECKS[key.split("|", 1)[1]], link(key.split("|", 1)[0], urls), still[key]["message"],
                since_text(still[key]["since"], now)) for key in keys), len(keys)))
    if day:
        sections.append(section("Started in the last day", "".join(
            row("grey" if item in solved else tone_of(item["check"]), CHECKS[item["check"]], link(item["name"], urls), item["message"],
                f"{stamp(item['at'])} &middot; " + ("solved since" if item in solved else "still wrong")) for item in reversed(day)), len(day)))
    return page(host, tone, title, lead, sections, footer_text(host, now, "This is its report of the last day. "), "Daily report")


def test_report(results, report, host, mail=None, sender=send, now=None):
    """A report of how every site is now, as a test of what the mail looks like: sent to the report's recipients when
    there are any and a mail server, and returned as (subject, body, sent to, error). The log is not touched."""
    now = now or time.time()
    wanted = set((report or {}).get("checks") or CHECKS)
    urls = {item["name"]: item["url"] for item in results if isinstance(item.get("url"), str)}
    wrong = [(item["name"], check, message) for item in results for check, message in item["problems"].items() if check in wanted]
    fine = sorted(item["name"] for item in results if not any(check in wanted for check in item["problems"]))
    subject = f"[{host}] TEST: {plural(len(wrong), 'problem')} on {plural(len(results), 'site')}"
    lines = [f"A test run of keep-alive on {host}: this is how its reports look.", "",
             "Wrong now:" if wrong else "Nothing is wrong now."]
    lines += [f"  {named(name, urls)} - {CHECKS[check]}: {message}" for name, check, message in sorted(wrong)]
    if fine:
        lines += ["", "Answering, nothing wrong:"] + [f"  {named(name, urls)}" for name in fine]
    checked = [CHECKS[check] for check in CHECKS if check in wanted]
    lines += ["", "Checked: " + ", ".join(checked) + "."]
    body = "\n".join(lines) + "\n"
    sections = []
    if wrong:
        sections.append(section("Wrong now", "".join(row(tone_of(check), CHECKS[check], link(name, urls), message)
                                                     for name, check, message in sorted(wrong)), len(wrong)))
    if fine:
        sections.append(section("Answering, nothing wrong", chips(fine, urls), len(fine)))
    sections.append(section("Checked", "".join(f'<span style="display:inline-block;margin:0 6px 6px 0">{pill(name, "purple")}</span>' for name in checked)))
    markup = page(host, "blue", f"Test: {plural(len(wrong), 'problem')} on {plural(len(results), 'site')}",
                  "A test run of keep-alive: this is how its reports look. Nothing was logged.", sections,
                  footer_text(host, now), "Test report")
    to = recipients((report or {}).get("emails") or [], load_mail() if mail is None else mail)
    error = ""
    if not to:
        error = "No recipients yet: set up the email report to have the test sent."
    else:
        try:
            sender(load_mail() if mail is None else mail, to, subject, body, html=markup)
        except (OSError, RuntimeError, smtplib.SMTPException, ssl.SSLError, ValueError, KeyError) as exc:
            error = f"Not sent: {exc}"
    return {"subject": subject, "body": body, "to": to if not error else [], "error": error}


def reset_mail_html(host, username, link, minutes, now=None):
    """A link to set a new password (the sign-in page's Forgot password): one button, and the link written out under it"""
    now = now or time.time()
    button = (f'<a href="{esc(link)}" style="display:inline-block;padding:12px 22px;border-radius:10px;background:#7c3aed;color:#ffffff;'
              f'font-size:15px;font-weight:700;text-decoration:none">Set a new password</a>'
              f'<div class="mu" style="margin-top:14px;font-size:12px;line-height:18px;color:#6b7280;word-break:break-all">'
              f'Or open this link: {esc(link)}</div>')
    return page(host, "blue", "Set a new password",
                f"Someone asked to set a new password for {username}. The link works once, within {minutes} minutes.",
                [section("Your account", button,
                         note="If it was not you, do nothing: your password stays as it is, and the link runs out by itself.")],
                f"Sent from <strong>{esc(host)}</strong> {stamp(now)}.", "Sign-in")


def code_mail_html(host, username, code, minutes, purpose, now=None):
    """A code for two-step sign-in (to sign in, or to turn email codes on): the code large, to be typed or copied"""
    now = now or time.time()
    shown = (f'<div class="rw tx" style="display:inline-block;padding:14px 24px;border-radius:12px;background:#f3f4f6;border:1px solid #e5e7eb;'
             f'font-family:ui-monospace,Menlo,Consolas,monospace;font-size:30px;line-height:36px;font-weight:700;letter-spacing:.3em;'
             f'color:#111827">{esc(code)}</div>')
    return page(host, "blue", f"Your code: {code}",
                f"The code {purpose} for {username}. It works for {minutes} minutes.",
                [section("Your code", shown,
                         note="If it was not you, someone has your password: change it under Profile in Harbor.")],
                f"Sent from <strong>{esc(host)}</strong> {stamp(now)}.", "Sign-in")


def login_mail_html(host, name, username, password, link, now=None, choose=None, days=7):
    """A user's login, mailed when they are made or changed: one framed box with where to log in, the username and the
    password given them (or, as their password is not known, a link to choose one), a button to either, and what to do
    after under it. In the page's own classes, so a mail program's dark mode keeps it readable"""
    now = now or time.time()
    mono = "font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
    # An address a mail program would make a mail link of is an anchor already: it is left as it is
    plain = 'style="color:inherit;text-decoration:none"'

    def line(label, value, first=False):
        border = "" if first else "border-top:1px solid #e5e7eb;"
        return (f'<tr><td class="mu{"" if first else " ln"}" style="{border}padding:14px 18px;width:112px;font-size:11px;line-height:18px;font-weight:700;'
                f'letter-spacing:.08em;text-transform:uppercase;color:#6b7280;vertical-align:middle">{label}</td>'
                f'<td class="tx{"" if first else " ln"}" style="{border}padding:14px 18px;font-size:15px;line-height:22px;font-weight:600;color:#111827;{mono};'
                f'word-break:break-all;vertical-align:middle">{value}</td></tr>')
    rows = [line("Address", f'<a href="{esc(link)}" {plain}>{esc(link.rstrip("/").replace("https://", ""))}</a>', first=True),
            line("Username", f'<a href="{esc(link)}" {plain}>{esc(username)}</a>')]
    if password:
        rows.append(line("Password", f'<span style="letter-spacing:.04em">{esc(password)}</span>'))
    box = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="rw" style="border-collapse:separate;'
           f'border:1px solid #e5e7eb;border-radius:12px;background:#f9fafb;margin:0 0 20px">{"".join(rows)}</table>')
    button = (f'<a href="{esc(choose or link)}" style="display:inline-block;padding:13px 24px;border-radius:10px;background:#7c3aed;color:#ffffff;'
              f'font-size:15px;font-weight:700;text-decoration:none">{"Choose your password" if choose else "Log in to Harbor"}</a>')
    after = (f'Choose your password with the button: it works once, within {days} days.' if choose
             else 'Change the password under Profile once you are in, and delete this mail.')
    fallback = (f'<div class="mu" style="margin-top:12px;font-size:12px;line-height:18px;color:#6b7280;word-break:break-all">'
                f'Or open this link: {esc(choose)}</div>') if choose else ""
    note = f'<div class="mu" style="margin-top:18px;font-size:13px;line-height:19px;color:#6b7280">{esc(after)}</div>'
    return page(host, "blue", "Your login for Harbor",
                f"{'Hi ' + name + '. ' if name else ''}An account on Harbor is ready for you. This is how you log in.",
                [section("Your login", box + button + fallback + note)],
                f"Sent from <strong>{esc(host)}</strong> {stamp(now)}.", "Sign-in")


def mailbox_setup_text(address, mail_host, password="", automatic=True):
    """How a mailbox is set up, as plain text (beside the HTML). The automatic setup only where the domain's DNS has
    its autodiscover and autoconfig records: else the servers are typed in"""
    return "\n".join([f"Your mailbox {address} is ready.", "",
                      f"Webmail: https://{mail_host}/", "",
                      *(["In Outlook, Apple Mail, Thunderbird or on a phone: add the account with the address and its password; the program finds the server itself.", "",
                         "If it asks for the servers:"] if automatic else ["In Outlook, Apple Mail, Thunderbird or on a phone, set it up by hand with these:"]), f"Username: {address}", *([f"Password: {password}"] if password else []),
                      f"Incoming (IMAP): {mail_host}, port 993, SSL/TLS", f"Outgoing (SMTP): {mail_host}, port 465, SSL/TLS (or 587, STARTTLS)",
                      "The outgoing server logs in with the same username and password.",
                      *([] if password else ["", "The password is sent to you on its own."])])


def mailbox_setup_html(host, address, mail_host, password="", now=None, automatic=True):
    """A mailbox's setup, mailed to another address of its user (the new one is not set up yet): webmail as a button,
    and the address, its password when given, and the servers in one framed box, as the login mail has them"""
    now = now or time.time()
    mono = "font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
    webmail = f"https://{mail_host}/"

    def line(label, value, first=False):
        border = "" if first else "border-top:1px solid #e5e7eb;"
        return (f'<tr><td class="mu{"" if first else " ln"}" style="{border}padding:13px 18px;width:120px;font-size:11px;line-height:18px;font-weight:700;'
                f'letter-spacing:.08em;text-transform:uppercase;color:#6b7280;vertical-align:middle">{label}</td>'
                f'<td class="tx{"" if first else " ln"}" style="{border}padding:13px 18px;font-size:14px;line-height:21px;font-weight:600;color:#111827;{mono};'
                f'word-break:break-all;vertical-align:middle">{value}</td></tr>')
    plain = 'style="color:inherit;text-decoration:none"'
    rows = [line("Address", f'<span {plain}>{esc(address)}</span>', first=True)]
    if password:
        rows.append(line("Password", f'<span style="letter-spacing:.04em">{esc(password)}</span>'))
    rows += [line("Incoming", f"{esc(mail_host)} &middot; IMAP &middot; port 993 &middot; SSL/TLS"),
             line("Outgoing", f"{esc(mail_host)} &middot; SMTP &middot; port 465 &middot; SSL/TLS<br>"
                              f'<span class="mu" style="font-weight:500;color:#6b7280">or port 587 &middot; STARTTLS</span>')]
    box = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="rw" style="border-collapse:separate;'
           f'border:1px solid #e5e7eb;border-radius:12px;background:#f9fafb;margin:0 0 16px">{"".join(rows)}</table>')
    button = (f'<a href="{esc(webmail)}" style="display:inline-block;padding:13px 24px;border-radius:10px;background:#2563eb;color:#ffffff;'
              f'font-size:15px;font-weight:700;text-decoration:none">Open webmail</a>')
    note = lambda text: f'<div class="mu" style="margin-top:12px;font-size:13px;line-height:19px;color:#6b7280">{esc(text)}</div>'
    automatic = note("In Outlook, Apple Mail, Thunderbird or on a phone, add the account with the address and its password: "
                     "the program finds the server itself. The servers above are for one that asks.") if automatic else note(
        "Set it up by hand in your mail program, with the servers above: choose IMAP, not POP or Exchange.")
    after = note("The outgoing server logs in with the same address and password." + ("" if password else " The password is sent to you on its own."))
    return page(host, "blue", f"Your mailbox {address}",
                "It is ready. This is how you read and send its mail, in a browser or in your mail program.",
                [section("Webmail", button + note("In any browser: log in with the address and its password.")),
                 section("In a mail program", box + automatic + after)],
                f"Sent from <strong>{esc(host)}</strong> {stamp(now)}.", "Mailbox")


def zerotier_invite_html(host, name, network, now=None):
    """An invitation to a ZeroTier network: its ID in a box, to copy, and the three things to do"""
    now = now or time.time()
    shown = (f'<div class="rw tx" style="display:inline-block;margin:0 0 18px;padding:14px 20px;border-radius:12px;background:#f3f4f6;border:1px solid #e5e7eb;'
             f'font-family:ui-monospace,Menlo,Consolas,monospace;font-size:20px;line-height:28px;font-weight:700;letter-spacing:.06em;color:#111827">{esc(network)}</div>')
    button = ('<div><a href="https://www.zerotier.com/download/" style="display:inline-block;padding:13px 24px;border-radius:10px;background:#2563eb;color:#ffffff;'
              'font-size:15px;font-weight:700;text-decoration:none">Get ZeroTier</a></div>')
    steps = "".join(f'<div class="tx" style="margin-top:12px;font-size:14px;line-height:21px;color:#111827">{number}. {esc(text)}</div>' for number, text in enumerate(
        ("Install ZeroTier on your computer or phone.", "Choose Join New Network in it, and paste the network ID.", "Say to the one who invited you that you have joined: they let you in."), 1))
    return page(host, "blue", f"Join {name}", f"You are invited to the private network {name}.",
                [section("Network ID", shown + button + steps)], f"Sent from <strong>{esc(host)}</strong> {stamp(now)}.", "Network")


def test_mail_html(host, now=None):
    """The test of the mail server, from Settings"""
    now = now or time.time()
    return page(host, "green", "The mail server works",
                "This is a test from Harbor. Harbor's mail, such as keep-alive's reports and usage alerts, comes through this mail server.",
                [], f"Sent from <strong>{esc(host)}</strong> {stamp(now)}.", "Test mail")
