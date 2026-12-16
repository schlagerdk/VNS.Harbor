// Harbor Changes in the backoffice's Settings section: what has changed in this site's files since it was last
// published or accepted, each file's versions and what changed in each, and Accept or Roll back of one file, as
// Harbor's Changes has them. The site asks Harbor itself (VNS.Harbor's API, with the site's token). Only users with
// access to Settings see it and may: the files are the templates, views, scripts and stylesheets edited there.
import { LitElement, html, css, nothing } from "@umbraco-cms/backoffice/external/lit";
import { UmbElementMixin } from "@umbraco-cms/backoffice/element-api";
import { UMB_AUTH_CONTEXT } from "@umbraco-cms/backoffice/auth";
import { umbConfirmModal } from "@umbraco-cms/backoffice/modal";
import { UMB_NOTIFICATION_CONTEXT } from "@umbraco-cms/backoffice/notification";

const API = "/umbraco/management/api/v1/vns-harbor/changes";
// What the user may do with Harbor here (Accept and Roll back)
const ACCESS = "/umbraco/management/api/v1/vns-harbor/access";
// The files Settings edits, as its tree has them (Templates, Partial Views, Scripts, Stylesheets, by Umbraco's own names
// and icons), first and in that order; the others after them by their paths
const KINDS = [
	["templates", /^Views\/([^/]+)\.cshtml$/i, "icon-document-html"],
	["partialViews", /^Views\/Partials\/(.+)$/i, "icon-document-html"],
	["scripts", /^wwwroot\/scripts\/(.+)$/i, "icon-document-js"],
	["stylesheets", /^wwwroot\/css\/(.+)$/i, "icon-brush"],
];

// Where a file is, as Settings shows it: its kind, its name (a template's without .cshtml) and the folder in that kind
export function whereOf(path) {
	for (const [kind, pattern, icon] of KINDS) {
		const found = path.match(pattern);
		if (found) {
			const at = found[1].lastIndexOf("/");
			return { kind, icon, name: found[1].slice(at + 1), folder: at > 0 ? found[1].slice(0, at) : "", inside: found[1] };
		}
	}
	const at = path.lastIndexOf("/");
	return { kind: "other", icon: "icon-document", name: path.slice(at + 1), folder: "/" + path.slice(0, Math.max(at, 0)), inside: "/" + path };
}
// Lines of context kept around each change; longer runs of unchanged lines fold
const CONTEXT = 3;
// Beyond this (lines before × lines after) the change is shown as all removed and all added
const DIFF_LIMIT = 2_000_000;

// The lines of two texts as a list of [kind, text, old line, new line]: " " kept, "-" removed, "+" added
export function diffLines(before, after) {
	const a = before === null || before === undefined || before === "" ? [] : before.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n");
	const b = after === null || after === undefined || after === "" ? [] : after.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n");
	let start = 0;
	while (start < a.length && start < b.length && a[start] === b[start]) start++;
	let endA = a.length;
	let endB = b.length;
	while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
		endA--;
		endB--;
	}
	const x = a.slice(start, endA);
	const y = b.slice(start, endB);
	const middle = [];
	if (x.length * y.length > DIFF_LIMIT) {
		x.forEach((text) => middle.push(["-", text]));
		y.forEach((text) => middle.push(["+", text]));
	} else {
		// The longest run of lines both have (LCS), read back from the end
		const width = y.length + 1;
		const table = new Uint32Array((x.length + 1) * width);
		for (let i = x.length - 1; i >= 0; i--) {
			for (let j = y.length - 1; j >= 0; j--) {
				table[i * width + j] = x[i] === y[j] ? table[(i + 1) * width + j + 1] + 1 : Math.max(table[(i + 1) * width + j], table[i * width + j + 1]);
			}
		}
		let i = 0;
		let j = 0;
		while (i < x.length || j < y.length) {
			if (i < x.length && j < y.length && x[i] === y[j]) {
				middle.push([" ", x[i]]);
				i++;
				j++;
			} else if (i < x.length && (j === y.length || table[(i + 1) * width + j] >= table[i * width + j + 1])) {
				// What went comes before what came in its place
				middle.push(["-", x[i++]]);
			} else {
				middle.push(["+", y[j++]]);
			}
		}
	}
	const lines = [...a.slice(0, start).map((text) => [" ", text]), ...middle, ...a.slice(endA).map((text) => [" ", text])];
	let old = 0;
	let now = 0;
	return lines.map(([kind, text]) => [kind, text, kind === "+" ? null : ++old, kind === "-" ? null : ++now]);
}

// The line numbers a diff has: before and after, only those with any (a new file has none before, and an empty column
// was only room at its left), each as wide as its longest number
export function diffColumns(lines) {
	const widest = (at) => lines.reduce((most, line) => line[0] === "fold" || line[at] === null || line[at] === undefined ? most : Math.max(most, String(line[at]).length), 0);
	const [before, after] = [widest(2), widest(3)];
	return { before: before > 0, after: after > 0,
		grid: "grid-template-columns:" + [before, after].filter(Boolean).map((digits) => `calc(${Math.max(digits, 2)}ch + 16px) `).join("") + "20px auto" };
}

// The lines shown: each change with CONTEXT lines around it, and the runs between folded to their count
export function foldLines(lines) {
	const near = new Uint8Array(lines.length);
	lines.forEach(([kind], index) => {
		if (kind === " ") return;
		for (let k = Math.max(0, index - CONTEXT); k <= Math.min(lines.length - 1, index + CONTEXT); k++) near[k] = 1;
	});
	const shown = [];
	let folded = 0;
	lines.forEach((line, index) => {
		if (near[index]) {
			if (folded) shown.push(["fold", folded]);
			folded = 0;
			shown.push(line);
		} else folded++;
	});
	if (folded && shown.length) shown.push(["fold", folded]);
	return shown;
}

export default class VnsHarborChanges extends UmbElementMixin(LitElement) {
	static properties = { _state: { state: true }, _file: { state: true }, _busy: { state: true }, _accepts: { state: true } };

	constructor() {
		super();
		this._state = null;
		// The file looked at: {path, state, versions, chosen, diff}
		this._file = null;
		this._busy = false;
		this._accepts = false;
		this.consumeContext(UMB_AUTH_CONTEXT, (auth) => {
			this._auth = auth;
			this.#load();
		});
		this.consumeContext(UMB_NOTIFICATION_CONTEXT, (notifications) => {
			this._notifications = notifications;
		});
	}

	// Asked again when the tab is looked at again, and every half minute while it is: a template saved in another tab
	// shows here without reloading the page. Not while something is being done.
	#refresh = () => {
		if (document.visibilityState === "visible" && this._auth && !this._busy) this.#load(true);
	};

	connectedCallback() {
		super.connectedCallback();
		document.addEventListener("visibilitychange", this.#refresh);
		window.addEventListener("focus", this.#refresh);
		this._timer = setInterval(this.#refresh, 30000);
		if (this._auth) this.#load();
	}

	disconnectedCallback() {
		document.removeEventListener("visibilitychange", this.#refresh);
		window.removeEventListener("focus", this.#refresh);
		clearInterval(this._timer);
		super.disconnectedCallback();
	}

	async #call(path, options = {}, api = API) {
		const token = await this._auth.getLatestToken();
		const response = await fetch(api + path, {
			...options,
			headers: { Authorization: "Bearer " + token, "Content-Type": "application/json", ...(options.headers || {}) },
		});
		const body = await response.json().catch(() => ({}));
		return { ok: response.ok, status: response.status, body };
	}

	// The list, and the file looked at with it (its versions anew: a save adds one)
	async #load(again = false) {
		// What they may with it, as chosen in Harbor: Accept and Roll back are there for those who were given them
		const [{ ok, body }, access] = await Promise.all([this.#call(""), this.#call("", {}, ACCESS)]);
		if (access.ok && access.body.reachable !== false) this._accepts = Boolean(access.body.changes?.accept);
		this._state = ok ? body : { allowed: false, failed: true };
		if (again && this._file && !this._busy) await this.#versions(this._file.path, this._file.chosen?.id ?? null);
	}

	#t(key, ...args) {
		return this.localize.term("vnsHarbor_changes_" + key, ...args);
	}

	#lang() {
		try {
			return Intl.getCanonicalLocales(this.localize.lang?.() || document.documentElement.lang || "en")[0];
		} catch {
			return "en";
		}
	}

	#time(seconds) {
		return new Date(seconds * 1000).toLocaleString(this.#lang(), { dateStyle: "medium", timeStyle: "short" });
	}

	// When, in words: "5 minutes ago", "yesterday", or the date
	#ago(seconds) {
		const past = Math.max(0, Date.now() / 1000 - seconds);
		const words = new Intl.RelativeTimeFormat(this.#lang(), { numeric: "auto" });
		if (past < 60) return this.localize.term("vnsHarbor_justNow");
		if (past < 3600) return words.format(-Math.round(past / 60), "minute");
		if (past < 86400) return words.format(-Math.round(past / 3600), "hour");
		if (past < 30 * 86400) return words.format(-Math.max(1, Math.round(past / 86400)), "day");
		return new Date(seconds * 1000).toLocaleDateString(this.#lang());
	}

	// Why a snapshot was taken, in the user's language: Harbor says it in English ("Saved in Umbraco by Jane Doe")
	#said(version) {
		const key = "reason_" + String(version.reason || "").replace(/-/g, "_");
		const said = String(version.said || "");
		const at = said.indexOf(" by ");
		const who = at >= 0 ? said.slice(at + 4) : "";
		const text = this.localize.term("vnsHarbor_changes_" + key, who);
		if (text === "vnsHarbor_changes_" + key) return said;
		return who ? this.#t("by", text, who) : text;
	}

	#notify(color, headline, message = "") {
		this._notifications?.peek(color, { data: { headline, message } });
	}

	async #open(file) {
		this._file = { path: file.path, state: file.state, versions: null, chosen: null, diff: null };
		await this.#versions(file.path, "");
	}

	// A file's versions, the newest first (Now first when it differs from the newest snapshot), and one of them shown:
	// the one chosen before (by id, "" for Now), else Now, else the newest
	async #versions(path, keep) {
		const { ok, body } = await this.#call("/versions?path=" + encodeURIComponent(path));
		if (this._file?.path !== path) return;
		if (!ok) {
			this._file = { ...this._file, versions: [], error: body?.error || this.#t("noAnswer") };
			return;
		}
		const listed = body.versions || [];
		const older = listed.filter((version) => version.id);
		// Always Now at the top, as Harbor shows it: unchanged since the newest version, that version is what is there,
		// shown as Now (when and why it was made under it), and the one before it is the first to go back to
		const versions = listed[0]?.id === "" ? listed : older.length ? [{ ...older[0], id: "", same: true }, ...older.slice(1)] : [];
		const chosen = versions.find((version) => keep !== null && version.id === keep) || versions[0] || null;
		this._file = { ...this._file, versions, older, error: "" };
		if (chosen) await this.#show(chosen);
	}

	// A version with its own change: the one before it beside it (Now beside the newest snapshot)
	async #show(version) {
		const file = this._file;
		const older = file.older;
		// Now unchanged since the newest version shows that version's own change: the one before it beside it
		const before = version.id ? older[older.indexOf(version) + 1] || null : (version.same ? older[1] : older[0]) || null;
		this._file = { ...file, chosen: version, diff: null };
		const query = `/file?path=${encodeURIComponent(file.path)}&since=${encodeURIComponent(before?.id || version.id || older[0]?.id || "")}&until=${encodeURIComponent(version.id || "")}`;
		const { ok, body } = await this.#call(query);
		if (this._file?.chosen !== version) return;
		if (!ok) {
			this._file = { ...this._file, diff: { error: body?.error || this.#t("noAnswer") } };
			return;
		}
		// The first version of a file: all its lines, with nothing before them
		this._file = { ...this._file, diff: before ? body : { ...body, before: null, existed: false } };
	}

	async #accept() {
		const path = this._file.path;
		this._busy = true;
		const { ok, body } = await this.#call("/accept", { method: "POST", body: JSON.stringify({ path }) });
		this._busy = false;
		if (!ok) return this.#notify("danger", this.#t("acceptFailed"), body?.error || "");
		this.#notify("positive", this.#t("accepted"), this.#named(path));
		this.#closeFile();
		await this.#load();
	}

	// A file is looked at in a dialog over the list, as What differs shows one: Esc or Close goes back to the list
	updated() {
		const dialog = this.renderRoot.querySelector("dialog.file-modal");
		if (dialog && !dialog.open) dialog.showModal();
	}

	#closeFile() {
		const dialog = this.renderRoot.querySelector("dialog.file-modal");
		if (dialog?.open) dialog.close();
		else this._file = null;
	}

	// Every file listed accepted, as Harbor's Accept all changes: asked first, then each of them as its own Accept does
	// (only those Umbraco lists: the site's other files stay as Harbor lists them)
	async #acceptAll() {
		const files = this._state?.changes?.files || [];
		if (!files.length) return;
		try {
			await umbConfirmModal(this, {
				headline: this.#t("acceptAllTitle"),
				content: this.#t("acceptAllText", files.length),
				confirmLabel: this.#t("acceptAll"),
				color: "positive",
			});
		} catch {
			return;
		}
		this._busy = true;
		let failed = "";
		for (const file of files) {
			const { ok, body } = await this.#call("/accept", { method: "POST", body: JSON.stringify({ path: file.path }) });
			if (!ok) {
				failed = body?.error || this.#t("noAnswer");
				break;
			}
		}
		this._busy = false;
		if (failed) this.#notify("danger", this.#t("acceptFailed"), failed);
		else this.#notify("positive", this.#t("acceptedAll"), this.#t("acceptAllDone", files.length));
		await this.#load();
	}

	async #rollback(version) {
		const path = this._file.path;
		try {
			await umbConfirmModal(this, {
				headline: this.#t("rollbackTitle"),
				content: this.#t("rollbackText", this.#named(path), this.#time(version.at)),
				confirmLabel: this.#t("rollback"),
				color: "danger",
			});
		} catch {
			return;
		}
		this._busy = true;
		const { ok, body } = await this.#call("/rollback", { method: "POST", body: JSON.stringify({ path, since: version.id }) });
		this._busy = false;
		if (!ok) return this.#notify("danger", this.#t("rollbackFailed"), body?.error || "");
		this.#notify("positive", this.#t("rolledBack"), this.#named(path));
		await this.#load();
		if (this._file?.path === path) await this.#versions(path, "");
	}

	#notice(icon, title, text) {
		return html`<uui-box class="notice"><div class="notice-body"><uui-icon name=${icon}></uui-icon>
			<div><strong>${title}</strong><p>${text}</p></div></div></uui-box>`;
	}

	#lines(version) {
		if (version.state === "deleted" || version.state === "added" || version.added === null || version.added === undefined) return nothing;
		return html`<span class="lines" title=${this.#t("linesTitle", version.added, version.removed)}>
			<span class="added ${version.added ? "" : "none"}">+${version.added}</span><span class="removed ${version.removed ? "" : "none"}">−${version.removed}</span></span>`;
	}

	// A kind's name as Umbraco's tree says it, in the user's language (Skabeloner, Partial Views …)
	#kind(kind) {
		return kind === "other" ? this.#t("other") : this.localize.term("treeHeaders_" + kind);
	}

	// A file as Settings would name it: "Skabeloner › ROOT", "Partial Views › singleblock/default.cshtml", "/appsettings.json"
	#named(path) {
		const where = whereOf(path);
		return where.kind === "other" ? where.inside : `${this.#kind(where.kind)} › ${where.inside}`;
	}

	#fileRow(file) {
		const where = whereOf(file.path);
		return html`<button type="button" class="file ${file.state}" @click=${() => this.#open(file)}>
			<span class="state-icon" aria-hidden="true"><uui-icon name=${where.icon}></uui-icon></span>
			<span class="path"><span class="name">${where.name}</span><span class="folder">/${file.path}</span></span>
			<span class="meta"><span class="when" title=${file.changed ? this.#time(file.changed) : ""}>${file.changed ? this.#ago(file.changed) : ""}</span>
				<span class="state">${this.#t("state_" + file.state)}</span></span>
			<uui-icon class="open" name="icon-arrow-right"></uui-icon>
		</button>`;
	}

	#list(changes) {
		const files = changes.files || [];
		// Since the last Accept of all. The history's own start says nothing to an editor: not shown
		const base = changes.base?.reason === "start" ? null : changes.base;
		const since = base ? html`${this.#t("since", this.#said(base), this.#time(base.at))}` : nothing;
		if (!files.length) {
			return html`<div class="empty"><uui-icon name="icon-check"></uui-icon><div><strong>${this.#t("none")}</strong><span>${since}</span></div></div>`;
		}
		// Accept all at the right of the first heading, not on a line of its own with nothing beside it
		const acceptAll = !this._accepts ? nothing : html`<uui-button look="primary" class="tone accept" label=${this.#t("acceptAll")} ?disabled=${this._busy} title=${this.#t("acceptAllHint")}
			@click=${() => this.#acceptAll()}><uui-icon name="icon-check"></uui-icon> ${this.#t("acceptAll")}</uui-button>`;
		const groups = [...KINDS, ["other", null, "icon-folder"]].map(([kind, , icon]) => ({ kind, icon, items: files.filter((file) => whereOf(file.path).kind === kind) }))
			.filter((group) => group.items.length);
		return html`${base ? html`<p class="since"><uui-icon name="icon-time"></uui-icon><span>${since}</span></p>` : nothing}
			${groups.map(({ kind, icon, items }, index) => {
				const heading = html`<h3 class="section"><uui-icon name=${icon}></uui-icon>${this.#kind(kind)} <span class="count">${items.length}</span></h3>`;
				return html`${index ? heading : html`<div class="list-head">${heading}${acceptAll}</div>`}
					<div class="files">${items.map((file) => this.#fileRow(file))}</div>`;
			})}`;
	}

	#diffView(diff) {
		if (!diff) return html`<uui-loader-bar></uui-loader-bar>`;
		if (diff.error) return html`<p class="message">${diff.error}</p>`;
		if (diff.binary) return html`<p class="message">${this.#t("binary")}</p>`;
		const shown = foldLines(diffLines(diff.existed ? diff.before : null, diff.exists ? diff.after : null));
		if (!shown.length) return html`<p class="message">${this.#t("same")}</p>`;
		const columns = diffColumns(shown);
		return html`<div class="diff" role="table"><div class="diff-lines">${shown.map((line) => line[0] === "fold"
			? html`<div class="fold">${this.#t("unchanged", line[1])}</div>`
			: html`<div class="line ${line[0] === "+" ? "add" : line[0] === "-" ? "del" : ""}" style=${columns.grid}>${columns.before ? html`<span class="no">${line[2] ?? ""}</span>` : nothing}${columns.after ? html`<span class="no">${line[3] ?? ""}</span>` : nothing}<span class="sign">${line[0] === " " ? "" : line[0] === "-" ? "−" : "+"}</span><span class="text">${line[1]}</span></div>`)}</div></div>`;
	}

	#fileView() {
		const file = this._file;
		const where = whereOf(file.path);
		const listed = (this._state?.changes?.files || []).some((item) => item.path === file.path);
		const chosen = file.chosen;
		// One action at its foot, for the version chosen: Now's Accept (while it is listed), an older one's Roll back
		const canRollback = Boolean(chosen?.id) && this._accepts;
		return html`<dialog class="modal file-modal ${file.state}" aria-labelledby="file-title" @close=${() => { this._file = null; }}>
			<header class="modal-head">
				<span class="state-icon" aria-hidden="true"><uui-icon name=${where.icon}></uui-icon></span>
				<div class="title"><h3 id="file-title">${where.name}</h3>
					<span class="kind">${where.kind === "other" ? where.folder : this.#kind(where.kind) + (where.folder ? ` › ${where.folder}` : "")}</span></div>
				${listed ? html`<span class="state">${this.#t("state_" + file.state)}</span>` : nothing}
			</header>
			<div class="modal-body">
			${file.error ? html`<p class="message">${file.error}</p>` : nothing}
			${!file.versions ? html`<uui-loader-bar></uui-loader-bar>` : html`<div class="compare">
				<ol class="versions">${file.versions.map((version) => html`<li><button type="button" class=${version === chosen ? "chosen" : ""} @click=${() => this.#show(version)}>
					<span class="when"><strong>${version.id ? this.#time(version.at) : this.#t("now")}</strong>${this.#lines(version)}</span>
					${!version.id && version.at ? html`<small>${this.#time(version.at)}</small>` : nothing}
					<small class="why">${[version.id || version.same ? this.#said(version) : "", version.state === "added" && version.reason !== "start" ? this.#t("state_added") : version.state === "deleted" ? this.#t("state_deleted") : "",
						version.endings ? this.#t("endings") : ""].filter(Boolean).join(" · ")}</small>
				</button></li>`)}</ol>
				<div class="diff-box">${chosen ? this.#diffView(file.diff) : nothing}</div>
			</div>`}
			</div>
			<footer class="modal-foot">
				<uui-button look="secondary" label=${this.#t("close")} @click=${() => this.#closeFile()}>${this.#t("close")}</uui-button>
				${canRollback ? html`<uui-button look="primary" class="tone rollback" label=${this.#t("rollback")} ?disabled=${this._busy}
					title=${this.#t("rollbackHint")} @click=${() => this.#rollback(chosen)}><uui-icon name="icon-undo"></uui-icon> ${this.#t("rollback")}</uui-button>`
				: listed && chosen && !chosen.id && this._accepts ? html`<uui-button look="primary" class="tone accept" label=${this.#t("accept")} ?disabled=${this._busy}
					title=${this.#t("acceptHint")} @click=${() => this.#accept()}><uui-icon name="icon-check"></uui-icon> ${this.#t("accept")}</uui-button>` : nothing}
			</footer>
		</dialog>`;
	}

	render() {
		const state = this._state;
		if (!state) return html`<uui-loader-bar></uui-loader-bar>`;
		let body;
		const changes = state.changes;
		if (state.failed) body = this.#notice("icon-alert", this.#t("failedTitle"), this.#t("failedText"));
		else if (!state.allowed) body = this.#notice("icon-lock", this.#t("noAccessTitle"), this.#t("noAccessText"));
		else if (!state.connected) body = this.#notice("icon-plug", this.#t("notConnectedTitle"), this.#t("notConnectedText"));
		else if (!changes) body = this.#notice(state.answer === 409 ? "icon-block" : "icon-wifi", this.#t(state.answer === 409 ? "offTitle" : "unreachableTitle"),
			state.answer === 409 ? this.#t("offText") : state.error || this.#t("unreachableText"));
		else body = this.#list(changes);
		return html`<div class="page">
			<header><h2>Harbor Changes</h2><p>${this.#t("intro")}</p></header>
			<div class="card">${body}</div>
			${this._file && changes ? this.#fileView() : nothing}
			<footer class="powered"><a href="https://vns.dk" target="_blank" rel="noopener">
				<img src="/App_Plugins/VNS.Harbor/vns-logo.png" width="30" height="21" alt="VNS - vital new software"><span>Powered by VNS</span></a></footer>
		</div>`;
	}

	static styles = css`
		:host { display: block; padding: var(--uui-size-layout-1); --vns-green: #1f883d; --vns-red: #cf222e; --vns-purple: #6f4fc7; }
		.page { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--uui-size-space-5); }
		header h2 { margin: 0 0 4px; font-size: 1.4rem; }
		header p { margin: 0; color: var(--uui-color-text-alt); }
		.card { background: var(--uui-color-surface); border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius);
			box-shadow: var(--uui-shadow-depth-1); padding: var(--uui-size-space-5); min-width: 0; }
		/* Fixed sizes, as What differs in the Sync dashboard has them: the backoffice's rem is larger than its text */
		.since { display: flex; align-items: center; gap: 6px; margin: 0 0 18px; color: var(--uui-color-text-alt); font-size: 13px; line-height: 20px; }
		.since uui-icon { font-size: 14px; }
		.section { display: flex; align-items: center; gap: 8px; margin: 22px 0 8px; font-size: 11px; line-height: 18px;
			font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--uui-color-text-alt); }
		.list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin: 0 0 10px; }
		.list-head .section { margin: 0; }
		.section uui-icon { font-size: 14px; }
		.section .count { min-width: 18px; padding: 0 6px; box-sizing: border-box; border-radius: 999px; background: var(--uui-color-surface-alt);
			color: var(--uui-color-text); text-align: center; letter-spacing: 0; }
		.files { display: grid; gap: 6px; }
		/* The file's own icon (a template, a script …) in the colour of what happened to it: the state says the rest */
		.file { display: grid; grid-template-columns: 28px minmax(0, 1fr) auto 14px; align-items: center; gap: 12px; width: 100%; box-sizing: border-box;
			padding: 8px 12px; border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius); background: var(--uui-color-surface);
			font: inherit; font-size: 14px; line-height: 20px; color: inherit; text-align: left; cursor: pointer; transition: background .15s, border-color .15s; }
		.file:hover { background: var(--uui-color-surface-emphasis); border-color: var(--uui-color-border-emphasis); }
		.state-icon { width: 28px; height: 28px; border-radius: 7px; display: grid; place-items: center; font-size: 14px; --tone: #8a6d00;
			background: color-mix(in srgb, var(--tone) 14%, transparent); color: var(--tone); }
		.file.added .state-icon { --tone: var(--vns-green); }
		.file.deleted .state-icon { --tone: var(--vns-red); }
		.path { display: grid; min-width: 0; }
		.path .name { font-size: 14px; line-height: 20px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.path .folder { color: var(--uui-color-text-alt); font-size: 12px; line-height: 16px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.file .state { font-size: 11px; line-height: 18px; font-weight: 700; padding: 0 8px; border-radius: 999px; background: #fff4dc; color: #7a4f00; white-space: nowrap; }
		.file.added .state { background: #e3f4e8; color: #1f7a3d; }
		.file.deleted .state { background: #fde7e5; color: #a3261c; }
		/* Its time, then its state: right-aligned together, so the states end on one line whatever the time says */
		.file .meta { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
		.file .when { color: var(--uui-color-text-alt); font-size: 12px; line-height: 18px; white-space: nowrap; font-variant-numeric: tabular-nums; }
		.file .open { color: var(--uui-color-text-alt); font-size: 12px; }
		.empty { display: flex; align-items: center; gap: var(--uui-size-space-4); padding: var(--uui-size-space-4); }
		.empty > uui-icon { font-size: 22px; color: var(--uui-color-positive); }
		.empty div { display: grid; gap: 2px; }
		.empty strong { font-size: 14px; line-height: 20px; }
		.empty span { color: var(--uui-color-text-alt); font-size: 13px; line-height: 18px; }
		/* A file's versions and changes: a dialog as the Sync dashboard's What differs is, wide and of one height */
		dialog.modal { width: min(1080px, calc(100vw - 48px)); height: min(760px, calc(100vh - 48px)); max-width: none; max-height: none; padding: 0;
			border: 0; border-radius: calc(var(--uui-border-radius) * 3); background: var(--uui-color-surface); color: var(--uui-color-text);
			box-shadow: var(--uui-shadow-depth-5, 0 20px 60px rgba(0, 0, 0, .3)); font-size: 14px; overflow: hidden; }
		dialog.modal[open] { display: flex; flex-direction: column; }
		dialog.modal::backdrop { background: rgba(0, 0, 0, .4); }
		.modal-head { display: flex; align-items: center; gap: 14px; padding: 18px 24px; border-bottom: 1px solid var(--uui-color-border); }
		.modal-head .state-icon { width: 36px; height: 36px; border-radius: 9px; font-size: 16px; flex: none; }
		.file-modal.added .state-icon { --tone: var(--vns-green); }
		.file-modal.deleted .state-icon { --tone: var(--vns-red); }
		.modal-head .title { flex: 1; display: grid; min-width: 0; }
		.modal-head h3 { margin: 0; font-size: 17px; line-height: 24px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.modal-head .kind { color: var(--uui-color-text-alt); font-size: 12px; line-height: 16px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.modal-head .state { flex: none; font-size: 11px; line-height: 22px; font-weight: 700; padding: 0 10px; border-radius: 999px; background: #fff4dc; color: #7a4f00; }
		.file-modal.added .modal-head .state { background: #e3f4e8; color: #1f7a3d; }
		.file-modal.deleted .modal-head .state { background: #fde7e5; color: #a3261c; }
		.modal-body { flex: 1; min-height: 0; overflow: hidden; padding: 20px 24px; display: flex; flex-direction: column; }
		.modal-foot { display: flex; justify-content: flex-end; gap: var(--uui-size-space-3); padding: 14px 24px; border-top: 1px solid var(--uui-color-border);
			background: var(--uui-color-surface-alt); }
		.modal-foot uui-button:first-child { margin-right: auto; }
		uui-button uui-icon { margin-right: 4px; }
		uui-button.accept { --uui-button-background-color: var(--vns-green); --uui-button-background-color-hover: #1a7f37;
			--uui-button-contrast: #fff; --uui-button-contrast-hover: #fff; }
		/* Roll back brings an older version back: purple, filled, as Harbor's (it is the one action then) */
		uui-button.rollback { --uui-button-background-color: var(--vns-purple); --uui-button-background-color-hover: #5b3fb0;
			--uui-button-contrast: #fff; --uui-button-contrast-hover: #fff; }
		.compare { flex: 1; min-height: 0; display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: var(--uui-size-space-4); }
		.versions { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; min-height: 0; overflow-y: auto; }
		.versions button { display: grid; gap: 2px; width: 100%; padding: 8px 10px; border: 1px solid transparent; border-radius: var(--uui-border-radius);
			background: none; font: inherit; color: inherit; text-align: left; cursor: pointer; }
		.versions button:hover { background: var(--uui-color-surface-emphasis); }
		.versions button.chosen { border-color: var(--uui-color-selected); background: color-mix(in srgb, var(--uui-color-selected) 8%, transparent); }
		.versions .when { display: flex; align-items: baseline; gap: 8px; }
		.versions small { color: var(--uui-color-text-alt); font-size: 0.8rem; }
		.lines { display: inline-flex; gap: 6px; margin-left: auto; font-size: 0.78rem; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
		.lines .added { color: var(--vns-green); }
		.lines .removed { color: var(--vns-red); }
		.lines .none { opacity: .4; }
		.diff-box { min-width: 0; min-height: 0; display: flex; flex-direction: column; align-self: stretch; border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius); overflow: hidden; }
		/* A scrollbar that is seen: the browser's own can be white on white, an empty strip beside the lines */
		.diff, .versions, .modal-body { scrollbar-width: thin; scrollbar-color: #8c8c96 var(--uui-color-surface-alt); }
		.diff { flex: 1; min-height: 0; overflow: auto; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; line-height: 1.55; }
		/* The lines as wide as the longest, at least the box: their colours reach across as it scrolls sideways */
		.diff-lines { display: inline-block; min-width: 100%; vertical-align: top; }
		.line { display: grid; }
		.line .no { padding: 0 8px; text-align: right; color: var(--uui-color-text-alt); opacity: .7; user-select: none; }
		.line .sign { text-align: center; user-select: none; }
		.line .text { white-space: pre; padding-right: 16px; }
		.line.add { background: #e6ffec; }
		.line.add .sign { color: var(--vns-green); }
		.line.del { background: #ffebe9; }
		.line.del .sign { color: var(--vns-red); }
		.fold { padding: 3px 12px; background: var(--uui-color-surface-alt); color: var(--uui-color-text-alt); font-family: var(--uui-font-family, inherit); font-size: 0.8rem; }
		.message { margin: var(--uui-size-space-3); color: var(--uui-color-text-alt); }
		.notice-body { display: flex; gap: var(--uui-size-space-4); align-items: flex-start; }
		.notice-body uui-icon { font-size: 1.6rem; color: var(--uui-color-text-alt); margin-top: 2px; }
		.notice-body p { margin: 4px 0 0; color: var(--uui-color-text-alt); }
		.card > uui-box.notice { box-shadow: none; }
		.powered { display: flex; justify-content: center; padding-top: var(--uui-size-space-3); }
		.powered a { display: inline-flex; align-items: center; gap: 8px; color: var(--uui-color-text-alt); font-size: 12px; font-weight: 600;
			text-decoration: none; opacity: .6; transition: opacity .2s; }
		.powered a:hover { opacity: 1; }
		.powered img { display: block; width: 30px; height: auto; filter: brightness(0); opacity: .7; }
		@media (max-width: 720px) {
			:host { padding: var(--uui-size-space-4); }
			.card { padding: var(--uui-size-space-4); }
			dialog.modal { width: calc(100vw - 24px); height: calc(100vh - 24px); }
			.modal-head, .modal-body, .modal-foot { padding-left: 16px; padding-right: 16px; }
			.modal-body { overflow-y: auto; }
			.compare { flex: none; grid-template-columns: minmax(0, 1fr); }
			.versions { max-height: 200px; }
			.diff { max-height: 60vh; }
			.file { grid-template-columns: 32px minmax(0, 1fr) auto; }
			.file .when, .file .open { display: none; }
		}
	`;
}

// Also imported by the Sync dashboard for its diffs (by the same address, so one module): defined once
if (!customElements.get("vns-harbor-changes")) customElements.define("vns-harbor-changes", VnsHarborChanges);
