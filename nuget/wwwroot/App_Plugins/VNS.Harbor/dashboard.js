// VNS Harbor in the backoffice: sync this site's settings or data to its environments, through the Harbor that manages
// it. The site asks Harbor itself (VNS.Harbor's API, with the site's token); Sync setup in Harbor decides what may go.
import { LitElement, html, css, nothing } from "@umbraco-cms/backoffice/external/lit";
import { UmbElementMixin } from "@umbraco-cms/backoffice/element-api";
import { UMB_AUTH_CONTEXT } from "@umbraco-cms/backoffice/auth";
import { umbConfirmModal } from "@umbraco-cms/backoffice/modal";

const API = "/umbraco/management/api/v1/vns-harbor/";
const COLORS = { development: "#6ca6f8", test: "#d6a54a", staging: "#a97cf2", production: "#e5574d", main: "#3fb950" };
// Each environment's own icon, in its colour
const ICONS = { development: "icon-lab", test: "icon-checkbox", staging: "icon-server-alt", production: "icon-globe", main: "icon-home" };
// A sync that went well closes by itself after this long, as Harbor's tasks do
const CLOSE_AFTER = 6000;
// What differs shows a file's change as Harbor Changes does, with its diffLines and foldLines: changes.js by the same
// address the package loads it with (its ?v=), so it is one module and its element is defined once
const CHANGES = new URL("./changes.js" + new URL(import.meta.url).search, import.meta.url).href;
// What differs grouped by what each file is (Harbor's type), in Umbraco's order and with its icons: the code as Settings
// has it, then the settings, then the data
const DIFF_TYPES = [["template", "icon-document-html"], ["partialView", "icon-document-html"], ["view", "icon-document-html"],
	["script", "icon-document-js"], ["stylesheet", "icon-brush"], ["documentType", "icon-document-dashed-line"], ["elementType", "icon-brick"],
	["dataType", "icon-autofill"], ["mediaType", "icon-picture"], ["memberType", "icon-user"], ["relationType", "icon-trafic"],
	["language", "icon-globe"], ["content", "icon-document"], ["dictionary", "icon-book-alt"], ["media", "icon-picture"],
	["mediaFile", "icon-picture"], ["other", "icon-folder"]];
// A file by what it is, and under it where: a uSync file (a document type, a page) by its name alone, never by uSync's
// own folders and key, which say nothing to someone who edits the site (its group says what it is); any other by its
// name and path. A template's uSync file is told from its view by what it holds: the template's settings
const diffName = (file, t) => file.kind ? [file.name || file.path.split("/").pop(), file.type === "template" ? t("type_templateSettings") : ""]
	: [file.path.split("/").pop(), "/" + file.path];
const DIFF_STATES = { added: ["changes_state_added"], changed: ["changes_state_modified"], deleted: ["changes_state_deleted"] };

// The way a sync goes, drawn: the backoffice's font has no arrow, and one borrowed from another sits under the middle
const ARROW = html`<svg class="arrow" viewBox="0 0 18 10" width="18" height="10" aria-hidden="true"><path d="M1 5h15M12 1l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"></path></svg>`;

export default class VnsHarborDashboard extends UmbElementMixin(LitElement) {
	static properties = { _state: { state: true }, _task: { state: true }, _busy: { state: true }, _forced: { state: true }, _closing: { state: true },
		_diff: { state: true }, _tab: { state: true }, _opened: { state: true } };

	constructor() {
		super();
		this._state = null;
		this._task = null;
		this._busy = false;
		this._tab = "sync";
		// History's rows opened, by their sync's id, and the files of each asked for
		this._opened = {};
		this._synced = new Map();
		// The environments Sync anyway was chosen for: their buttons are on although nothing has changed here
		this._forced = new Set();
		this.consumeContext(UMB_AUTH_CONTEXT, (auth) => {
			this._auth = auth;
			this.#load();
		});
	}

	// The status is asked again when the tab is looked at again, and every half minute while it is: a change saved in
	// another section (a document type) shows as something to sync without reloading the page. Not while a sync runs.
	#refresh = () => {
		if (document.visibilityState === "visible" && this._auth && !this._busy) this.#load();
	};

	connectedCallback() {
		super.connectedCallback();
		document.addEventListener("visibilitychange", this.#refresh);
		window.addEventListener("focus", this.#refresh);
		this._timer = setInterval(this.#refresh, 30000);
		// Opened again from another section: as it is now
		if (this._auth) this.#load();
	}

	disconnectedCallback() {
		document.removeEventListener("visibilitychange", this.#refresh);
		window.removeEventListener("focus", this.#refresh);
		clearInterval(this._timer);
		super.disconnectedCallback();
	}

	async #call(path, options = {}) {
		const token = await this._auth.getLatestToken();
		const response = await fetch(API + path, {
			...options,
			headers: { Authorization: "Bearer " + token, "Content-Type": "application/json", ...(options.headers || {}) },
		});
		const body = await response.json().catch(() => ({}));
		return { ok: response.ok, status: response.status, body };
	}

	async #load() {
		const { ok, body } = await this.#call("status");
		this._state = ok ? body : { allowed: false, failed: true };
	}

	// A text in the user's backoffice language (lang/en.js, lang/da.js), as Umbraco picks it
	#t(key, ...args) {
		return this.localize.term("vnsHarbor_" + key, ...args);
	}

	#lang() {
		try {
			return Intl.getCanonicalLocales(this.localize.lang?.() || document.documentElement.lang || "en")[0];
		} catch {
			return "en";
		}
	}

	// A kind by name (Settings, Content, Media, Data); one Harbor knows that the texts do not keeps its own name
	#kind(kind) {
		const name = this.#t("kind_" + kind);
		return name === "vnsHarbor_kind_" + kind ? kind.charAt(0).toUpperCase() + kind.slice(1) : name;
	}

	// "a, b and c" in the user's language
	#list(items) {
		return new Intl.ListFormat(this.#lang(), { type: "conjunction" }).format(items);
	}

	#time(time) {
		return new Date(time).toLocaleString(this.#lang());
	}

	// One sync as a task, or settings and then data (Sync everything): Harbor only merges data into a site whose
	// settings are in sync, so the data waits until the settings are there, and a failed settings sync stops it
	async #sync(destination, what, title = "") {
		const kinds = Array.isArray(what) ? what : [what];
		if (!(await this.#confirmSync(destination, kinds, title))) return;
		this.#stopClosing();
		this._busy = true;
		// From where to where, shown above the steps; with more than one kind, each has its own heading
		this._task = { title: title || (kinds[0] === "settings" ? this.#t("syncSettings") : this.#t("syncKinds", this.#kind(kinds[0]).toLowerCase())), from: this.#from(), to: destination.environment, steps: [], running: true };
		// In a dialog of its own, as What differs is, over the cards
		await this.updateComplete;
		const dialog = this.renderRoot.querySelector("dialog.task-modal");
		if (dialog && !dialog.open) dialog.showModal();
		// What it sends, as What differs lists it: asked before it starts (after it, the destination has them), and shown
		// under its steps once it went well, instead of uSync's folders. One destination's: all's have their own lists
		if (destination.id !== "all") this._task = { ...this._task, sent: await this.#differences(destination, kinds) };
		let done = [];
		for (const kind of kinds) {
			if (kinds.length > 1) done = [...done, { type: "heading", text: this.#kind(kind) }];
			this._task = { ...this._task, steps: done };
			const started = await this.#call("sync", { method: "POST", body: JSON.stringify({ destination: destination.id, what: kind }) });
			if (!started.ok) {
				this._task = { ...this._task, running: false, failed: true, message: started.body?.error || this.#t("notStarted") };
				break;
			}
			let body = null;
			while (true) {
				await new Promise((resolve) => setTimeout(resolve, 1500));
				const answer = await this.#call("task/" + started.body.task);
				if (!answer.ok) {
					this._task = { ...this._task, running: false, failed: true, message: this.#t("noAnswer") };
					break;
				}
				body = answer.body;
				this._task = { ...this._task, steps: [...done, ...(body.steps || [])], running: true };
				if (!body.running) break;
			}
			if (this._task.failed) break;
			done = this._task.steps;
			if (body.exit !== 0) {
				this._task = { ...this._task, running: false, failed: true };
				break;
			}
		}
		if (!this._task.failed) this._task = { ...this._task, running: false };
		this._busy = false;
		this._forced = new Set();
		// A sync that went well, without warnings, closes by itself after a moment, unless Keep open stops it
		if (!this._task.failed && !this._task.steps.some((step) => step.type === "warn")) this.#startClosing();
		await this.#load();
	}

	// The files a sync of kinds would send to destination, grouped as What differs groups them; null when not known
	async #differences(destination, kinds) {
		const whats = [...(kinds.includes("settings") ? ["settings"] : []), ...(kinds.some((kind) => kind !== "settings") ? ["data"] : [])];
		const found = await Promise.all(whats.map(async (what) => {
			const { ok, body } = await this.#call(`diff?destination=${encodeURIComponent(destination.id)}&what=${what}`);
			return ok && !body.unknown ? { what, files: body.files || [] } : null;
		}));
		return found.every(Boolean) ? found : null;
	}

	// What a sync sent, once it went well: a report under each kind's name, each file a line with its check as the steps
	// have them, in What differs' order (nothing to click). Its folder at the right, so two of one name tell apart
	#sentView(sent) {
		const files = sent.flatMap((group) => group.files);
		if (!files.length) return html`<p class="message">${this.#t("sentNone")}</p>`;
		const typeOf = (file) => DIFF_TYPES.some(([key]) => key === file.type) ? file.type : "other";
		// Each line in turn, checked as it comes, as the steps were: its place in the list (--i) sets when
		let at = 0;
		return html`<p class="sent-title">${this.#t("sentTitle")} · ${files.length}</p>
			${DIFF_TYPES.map(([type]) => {
				const items = files.filter((file) => typeOf(file) === type);
				return items.length ? html`<div class="sent-kind" style="--i:${at}">${this.#t("type_" + type)}</div>
					<ul class="steps sent">${items.map((file) => {
						const [title, sub] = diffName(file, (key) => this.#t(key));
						const folder = sub.startsWith("/") ? sub.slice(0, sub.lastIndexOf("/")) : sub;
						const state = file.state === "added" || file.state === "deleted" ? this.#t((DIFF_STATES[file.state] || [])[0]) : "";
						return html`<li style="--i:${at++}"><uui-icon name="icon-check"></uui-icon><span class="name">${title}</span>
							<span class="what">${[folder, state].filter(Boolean).join(" · ")}</span></li>`;
					})}</ul>` : nothing;
			})}`;
	}

	// Asked first, as Umbraco asks before what cannot be undone, so a sync is never started by a slip: what it does there,
	// and how many files differ where Harbor has compared them. Settings in red: they are mirrored, and what the
	// destination has that this site has not is deleted. Data merges, nothing is deleted.
	async #confirmSync(destination, kinds, title) {
		// To all: its own button's words, and data by that name (each environment may take other kinds)
		const all = destination.id === "all";
		const data = all || !(destination.data || []).length ? this.#kind("data").toLowerCase() : this.#list(destination.data.map((kind) => this.#kind(kind).toLowerCase()));
		const label = title || (all ? this.#t(kinds[0] === "settings" ? "syncSettingsToAll" : "syncDataToAll")
			: kinds[0] === "settings" ? this.#t("syncSettings") : this.#t("syncKinds", data));
		const said = kinds.map((kind) => kind === "settings" ? this.#t("confirmSettings", this.#from()) : this.#t("confirmData", data)).join(" ");
		const counts = [...(kinds.includes("settings") ? ["settings"] : []), ...(kinds.includes("data") ? destination.data || [] : [])]
			.map((kind) => destination.history?.[kind]?.differs).filter((count) => Number.isInteger(count));
		const count = counts.reduce((all, item) => all + item, 0);
		try {
			await umbConfirmModal(this, {
				headline: all ? `${label}?` : this.#t("confirmTitle", label, destination.environment),
				content: count ? `${said} ${this.#t("diffCount", count)}.` : said,
				confirmLabel: label,
				color: kinds.includes("settings") ? "danger" : "positive",
			});
			return true;
		} catch {
			return false;
		}
	}

	#startClosing() {
		const task = this._task;
		// The seconds left, in the middle of the ring that runs out
		this._closing = CLOSE_AFTER / 1000;
		clearInterval(this._closeTick);
		this._closeTick = setInterval(() => { if (this._closing > 1) this._closing--; }, 1000);
		this._closeTimer = setTimeout(() => {
			if (this._task === task || this._task?.title === task.title) this._task = null;
			this.#stopClosing();
		}, CLOSE_AFTER);
	}

	#stopClosing() {
		clearTimeout(this._closeTimer);
		clearInterval(this._closeTick);
		this._closing = 0;
	}

	#close() {
		this.#stopClosing();
		this._task = null;
	}

	// When, in words and in the user's language: "5 minutes ago", "yesterday", or the date
	#ago(time) {
		const seconds = Math.max(0, (Date.now() - new Date(time).getTime()) / 1000);
		const words = new Intl.RelativeTimeFormat(this.#lang(), { numeric: "auto" });
		if (seconds < 60) return this.localize.term("vnsHarbor_justNow");
		if (seconds < 3600) return words.format(-Math.round(seconds / 60), "minute");
		if (seconds < 86400) return words.format(-Math.round(seconds / 3600), "hour");
		if (seconds < 30 * 86400) return words.format(-Math.max(1, Math.round(seconds / 86400)), "day");
		return new Date(time).toLocaleDateString(this.#lang());
	}

	// One line for each kind between two sites: when it was last synced, and whether the sending site has changed since
	#status(history, sender, receiving) {
		if (!history) return nothing;
		return html`<ul class="status">${Object.entries(history).map(([kind, found]) => {
			const last = found.last;
			const state = !last ? ["never", this.#t(receiving ? "neverReceived" : "neverSynced")]
				: !last.ok ? ["failed", this.#t("lastSyncFailed")]
				: found.changed === true ? ["changed", this.#t("changesNotSynced")]
				: found.changed === false ? ["current", this.#t("upToDate")] : ["unknown", ""];
			return html`<li class=${state[0]}>
				<span class="kind">${this.#kind(kind)}</span>
				<span class="when" title=${last ? (last.who ? this.#t("syncedBy", this.#time(last.time), last.who) : this.#time(last.time)) : ""}>${last ? this.#ago(last.time) : ""}</span>
				${state[1] ? html`<span class="pill" title=${state[0] === "changed" ? this.#t("changedSince", sender) : state[1]}>${state[1]}</span>` : html`<span></span>`}</li>`;
		})}</ul>`;
	}

	// The sites that may sync to this one: when they last did, and whether they have changed since
	#source(source) {
		const name = (source.environment || source.id).toLowerCase();
		return html`<div class="destination source" style="--tone:${COLORS[name] || "var(--uui-color-text-alt)"}">
			<div class="name"><span class="badge"><uui-icon name=${ICONS[name] || "icon-server"}></uui-icon></span>${source.environment}</div>
			<div class="route">
				<span class="from" style="--tone:${this.#tone(source.environment)}">${source.environment}</span>
				${ARROW}
				<span class="from" style="--tone:${this.#tone(this.#from())}">${this.#from()}</span>
			</div>
			${this.#status(source.history, source.environment, true)}
		</div>`;
	}

	// The newest syncs from or to this site, on a tab of their own. Where each went by its address too: two environments
	// can have the same name
	#history(recent) {
		if (!recent.length) return html`<div class="recent"><p class="message none">${this.#t("historyNone")}</p></div>`;
		const names = (kinds) => kinds.map((kind) => this.#kind(kind)).join(", ");
		const addresses = recent.some((entry) => entry.binding);
		return html`<div class="recent"><table>
			<thead><tr><th>${this.#t("historyWhen")}</th><th>${this.#t("historyWay")}</th>${addresses ? html`<th>${this.#t("historyAddress")}</th>` : nothing}
				<th>${this.#t("historyWhat")}</th><th>${this.#t("historyWho")}</th><th></th></tr></thead>
			<tbody>${recent.map((entry) => {
				// Opened by a click anywhere on it: the files it changed there. Not one from before Harbor kept them
				const open = entry.files && entry.files in this._opened;
				const toggle = entry.files ? () => this.#toggleSynced(entry.files) : null;
				return html`<tr class="${entry.ok ? "" : "failed"} ${entry.files ? "opens" : ""} ${open ? "open" : ""}" @click=${toggle}>
				<td class="when" title=${this.#time(entry.time)}><span>${this.#ago(entry.time)}</span></td>
				<td><span style="--tone:${this.#tone(entry.from)}" class="tone">${entry.from}</span> ${ARROW} <span style="--tone:${this.#tone(entry.to)}" class="tone">${entry.to}</span></td>
				${addresses ? html`<td class="address">${entry.binding || ""}</td>` : nothing}
				<td>${names(entry.kinds || [])}${Number.isInteger(entry.count) && !entry.files ? html`<span class="files-count"> · ${this.#t("historyFiles", entry.count)}</span>` : nothing}</td>
				<td class="who">${entry.who || ""}</td>
				<td class="result"><span>${entry.files ? this.#foldButton(open, entry.count) : nothing}${entry.ok ? html`<uui-icon name="icon-check"></uui-icon>` : html`<uui-icon name="icon-alert"></uui-icon> ${this.#t("failed")}`}</span></td>
			</tr>${open ? html`<tr class="synced"><td colspan=${addresses ? 6 : 5}><div class="synced-in">${this.#syncedView(this._opened[entry.files], entry.count)}
				${this._opened[entry.files]?.files?.length > 6 ? html`<div class="fold-end">${this.#foldButton(true, entry.count, () => this.#toggleSynced(entry.files, true))}</div>` : nothing}</div></td></tr>` : nothing}`;
			})}</tbody></table></div>`;
	}

	// What opens a sync's files and closes them again, named for what a click does: in its row (whose click does the same),
	// and under a long list, where the row is out of sight
	#foldButton(open, count, close) {
		const files = Number.isInteger(count) ? this.#t("historyFiles", count) : "";
		return html`<button type="button" class="fold-files ${open ? "open" : ""}" aria-expanded=${open ? "true" : "false"} @click=${close}>
			${this.#t(open ? "historyHide" : "historyShow", files)}
			<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"></path></svg></button>`;
	}

	// A sync's files asked for the first time it is opened, and kept: they do not change
	async #toggleSynced(id, below = false) {
		if (id in this._opened) {
			// Closed from under its list: its row may be far above, and what comes after the list jumps up past it
			const row = below ? this.renderRoot.querySelector(".recent tr.open") : null;
			const { [id]: _closed, ...others } = this._opened;
			this._opened = others;
			if (row) this.updateComplete.then(() => row.scrollIntoView({ block: "nearest" }));
			return;
		}
		// One at a time: which sync the files are of is never in doubt
		this._opened = { [id]: this._synced.get(id) || null };
		// The one open above it closed: its row may have gone up out of sight with it
		this.updateComplete.then(() => this.renderRoot.querySelector(".recent tr.open")?.scrollIntoView({ block: "nearest" }));
		if (this._synced.has(id)) return;
		const { ok, body } = await this.#call("synced/" + id);
		const found = ok ? { files: body.files || [] } : { error: body?.error || this.#t("noAnswer") };
		if (ok) this._synced.set(id, found);
		if (id in this._opened) this._opened = { ...this._opened, [id]: found };
	}

	// Under its row: the files under each kind's name, as What differs has them, by name alone (nothing to click)
	#syncedView(found, count) {
		if (!found) return html`<uui-loader-bar></uui-loader-bar>`;
		if (found.error) return html`<p class="message">${found.error}</p>`;
		const typeOf = (file) => DIFF_TYPES.some(([key]) => key === file.type) ? file.type : "other";
		return html`${DIFF_TYPES.map(([type, icon]) => {
			const items = found.files.filter((file) => typeOf(file) === type);
			return items.length ? html`<h5 class="diff-type"><uui-icon name=${icon}></uui-icon>${this.#t("type_" + type)}<span class="count">${items.length}</span></h5>
				<ul class="synced-files">${items.map((file) => {
					const [title, sub] = diffName(file, (key) => this.#t(key));
					const [state] = DIFF_STATES[file.state] || DIFF_STATES.changed;
					const by = this.#diffBy(file);
					return html`<li><span class="diff-path"><span class="name" title=${title}>${title}</span>${sub ? html`<span class="folder" title=${sub}>${sub}</span>` : nothing}</span>
						${by ? html`<span class="diff-by" title=${by.title}><span class="by-who">${by.text}</span><span class="by-when">${by.ago}</span></span>` : nothing}
						<span class="diff-state ${file.state}">${this.#t(state)}</span></li>`;
				})}</ul>` : nothing;
		})}${count > found.files.length ? html`<p class="message">${this.#t("historyMore", count - found.files.length)}</p>` : nothing}`;
	}

	// Tabs of its own: uui-tab keeps its colours, weight and mark inside it, where they cannot be changed from here
	#tabs(shown) {
		const tab = (key, icon) => html`<button type="button" role="tab" aria-selected=${shown === key ? "true" : "false"} @click=${() => { this._tab = key; }}>
			<uui-icon name=${icon}></uui-icon><span data-text=${this.#t("tab_" + key)}>${this.#t("tab_" + key)}</span></button>`;
		return html`<div class="tabs" role="tablist">${tab("sync", "icon-sync")}${tab("history", "icon-time")}</div>`;
	}

	#notice(icon, title, text) {
		return html`<uui-box class="notice"><div class="notice-body"><uui-icon name=${icon}></uui-icon>
			<div><strong>${title}</strong><p>${text}</p></div></div></uui-box>`;
	}

	#destination(destination) {
		const name = (destination.environment || destination.id).toLowerCase();
		const tone = COLORS[name] || COLORS.production;
		const mine = this.#mine(destination);
		const kinds = this.#list(mine.data.map((kind) => this.#kind(kind).toLowerCase()));
		const link = (label, url, text) => html`<div class="link"><span class="label">${label}</span>
			<a href=${url} target="_blank" rel="noopener" title=${text}><span class="address">${text}</span><uui-icon name="icon-out"></uui-icon></a></div>`;
		return html`<div class="destination" style="--tone:${tone}">
			<div class="route route-top" title=${this.#t("routeTitle", this.#from(), destination.environment)}>
				<span class="from" style="--tone:${this.#tone(this.#from())}">${this.#from()}</span>
				${ARROW}
				<span class="to">${destination.environment}</span>
			</div>
			<div class="name"><span class="badge"><uui-icon name=${ICONS[name] || "icon-server"}></uui-icon></span>${destination.environment}</div>
			<div class="links">${destination.url
				? html`${link(this.#t("frontend"), destination.url, destination.binding)}${link(this.#t("backend"), destination.url + "umbraco", destination.binding + "/umbraco")}`
				: html`<span class="label">${destination.binding || destination.id}</span>`}</div>
			${this.#status(destination.history, this.#from(), false)}
			<div class="actions">${this.#diffButton(destination)}${mine.settings || kinds ? this.#buttons(mine, kinds) : nothing}</div>
		</div>`;
	}

	// What differs: what a sync would change there, file by file, before it is run. Not where every kind is up to date,
	// nor where Harbor compared them and nothing differs; with how many files, so the cards are told apart at a glance
	#diffButton(destination) {
		const kinds = [...(destination.settings ? ["settings"] : []), ...(destination.data || [])];
		if (!kinds.length || kinds.every((kind) => this.#current(destination, kind))) return nothing;
		const counts = kinds.map((kind) => destination.history?.[kind]?.differs).filter((count) => Number.isInteger(count));
		const count = counts.length === kinds.length ? counts.reduce((all, item) => all + item, 0) : null;
		if (count === 0) return nothing;
		// One of the card's buttons, as wide as they are, above them: looked at before a sync
		return html`<uui-button look="outline" class="diff-button" label=${this.#t("diff")} ?disabled=${this._busy}
			title=${this.#t("diffTitle", this.#from(), destination.environment)} @click=${() => this.#openDiff(destination)}>
			<uui-icon name="icon-eye"></uui-icon>${this.#t("diff")}${count ? html`<span class="count">${count}</span>` : nothing}</uui-button>`;
	}

	// The environment asked about: itself, or for all of them one that stands for the rest (#shared)
	#diffId(destination, what) {
		return destination.asked ? destination.asked[what] : destination.id;
	}

	// All environments as one for What differs, where they differ in the same files that hold the same there (Harbor's
	// differs_print: the same count is not enough): settings, data or both, and how many files. Null when neither
	#shared(settings, data) {
		const print = (destination, kind) => this.#current(destination, kind) ? "current" : destination.history?.[kind]?.differs_print || null;
		const same = (destinations, kindsOf) => {
			if (destinations.length < 2) return false;
			const prints = destinations.map((destination) => kindsOf(destination).map((kind) => [kind, print(destination, kind)]));
			return prints.every((one) => one.every(([, value]) => value)) && new Set(prints.map((one) => JSON.stringify(one))).size === 1;
		};
		const withSettings = same(settings, () => ["settings"]);
		const withData = same(data, (destination) => [...destination.data].sort());
		if (!withSettings && !withData) return null;
		const differs = (destination, kinds) => kinds.reduce((all, kind) => all + (this.#current(destination, kind) ? 0 : destination.history[kind].differs || 0), 0);
		return { id: "all", environment: this.#t("allEnvironments"), settings: withSettings, data: withData ? data[0].data : [],
			asked: { settings: settings[0]?.id, data: data[0]?.id },
			// Only one of the two is the same on them all: the button says which
			only: settings.length > 1 && data.length > 1 && withSettings !== withData ? this.#kind(withSettings ? "settings" : "data").toLowerCase() : "",
			count: (withSettings ? differs(settings[0], ["settings"]) : 0) + (withData ? differs(data[0], data[0].data) : 0) };
	}

	// Settings and data each asked of Harbor, as a sync of each would send them; shown in a dialog, as Harbor shows it
	async #openDiff(destination) {
		const whats = [...(destination.settings ? ["settings"] : []), ...((destination.data || []).length ? ["data"] : [])];
		const diff = { destination, groups: null, file: null };
		this._diff = diff;
		await this.updateComplete;
		const dialog = this.renderRoot.querySelector("dialog.diff-modal");
		if (dialog && !dialog.open) dialog.showModal();
		const groups = await Promise.all(whats.map(async (what) => {
			const { ok, body } = await this.#call(`diff?destination=${encodeURIComponent(this.#diffId(destination, what))}&what=${what}`);
			return { what, files: ok ? body.files || [] : [], unknown: ok ? body.unknown || "" : body?.error || this.#t("noAnswer") };
		}));
		if (this._diff !== diff) return;
		this._diff = { ...diff, groups };
	}

	// Back to the list where it was left, not at its top: the next file is beside the one just looked at
	async #backToFiles() {
		this._diff = { ...this._diff, file: null };
		await this.updateComplete;
		const list = this.renderRoot.querySelector("dialog.diff-modal .modal-body");
		if (list) list.scrollTop = this._listTop || 0;
	}

	async #openDiffFile(what, file) {
		this._listTop = this.renderRoot.querySelector("dialog.diff-modal .modal-body")?.scrollTop || 0;
		const diff = { ...this._diff, file: { ...file, what, shown: null } };
		this._diff = diff;
		const query = `destination=${encodeURIComponent(this.#diffId(diff.destination, what))}&what=${what}&path=${encodeURIComponent(file.path)}`;
		const [{ ok, body }, { diffLines, foldLines, diffColumns }] = await Promise.all([this.#call(`diff?${query}`), import(CHANGES)]);
		if (this._diff?.file?.path !== file.path) return;
		const shown = !ok ? { error: body?.error || this.#t("noAnswer") } : body.binary ? { binary: true } : { lines: foldLines(diffLines(body.before, body.after)) };
		if (shown.lines) shown.columns = diffColumns(shown.lines);
		this._diff = { ...this._diff, file: { ...this._diff.file, shown } };
	}

	#closeDiff() {
		this.renderRoot.querySelector("dialog.diff-modal")?.close();
	}

	// Esc in a file goes back to the list, as Harbor's does; in the list it closes the dialog
	#diffCancel(event) {
		if (!this._diff?.file) return;
		event.preventDefault();
		this.#backToFiles();
	}

	// The files that differ, each opened beside what the destination has, as Harbor Changes shows a change: a dialog of
	// its own (wide, of one height, so it does not jump between the list and a file), its header, the list or the file,
	// and Close under it
	#diffView() {
		const diff = this._diff;
		if (!diff) return nothing;
		const count = diff.groups ? diff.groups.reduce((all, group) => all + group.files.length, 0) : null;
		return html`<dialog class="modal diff-modal" aria-labelledby="diff-title" @close=${() => { this._diff = null; }} @cancel=${(event) => this.#diffCancel(event)}>
			<header class="modal-head" style="--tone:${this.#tone(diff.destination.environment)}">
				<span class="badge"><uui-icon name="icon-eye"></uui-icon></span>
				<div><h3 id="diff-title">${this.#t("diff")}</h3>
					<p class="route"><span class="from" style="--tone:${this.#tone(this.#from())}">${this.#from()}</span>${ARROW}<span>${diff.destination.environment}</span>
						${count === null ? nothing : html`<span class="diff-count">${this.#t("diffCount", count)}</span>`}</p></div>
			</header>
			<div class="modal-body">${!diff.groups ? html`<uui-loader-bar></uui-loader-bar><p class="message">${this.#t("diffComparing")}</p>`
				: diff.file ? this.#diffFile(diff.file) : diff.groups.map((group) => this.#diffGroup(diff, group))}</div>
			${diff.file ? nothing : html`<footer class="modal-foot"><uui-button look="secondary" class="close" label=${this.#t("close")} @click=${() => this.#closeDiff()}>${this.#t("close")}</uui-button>${this.#diffSync(diff)}</footer>`}
		</dialog>`;
	}

	// What differs seen, synced from here: the card's own buttons for what differs (settings; data where the settings
	// are not behind), each asked first as there, the dialog closed for the sync's own
	#diffSync(diff) {
		if (!diff.groups) return nothing;
		const destination = this.#mine(diff.destination);
		const differs = (what) => diff.groups.some((group) => group.what === what && (group.files.length || group.unknown));
		const data = this.#list((destination.data || []).map((kind) => this.#kind(kind).toLowerCase()));
		const all = destination.id === "all";
		const settingsLabel = this.#t(all ? "syncSettingsToAll" : "syncSettings");
		const dataLabel = all ? this.#t("syncDataToAll") : this.#t("syncKinds", data);
		const sync = (what) => () => {
			this.#closeDiff();
			this.#sync(destination, what);
		};
		return html`${destination.settings && differs("settings") ? html`<uui-button look="primary" label=${settingsLabel} ?disabled=${this._busy}
				title=${this.#t("settingsTitle")} @click=${sync("settings")}>${settingsLabel}</uui-button>` : nothing}
			${(destination.data || []).length && differs("data") && !destination.settings_behind ? html`<uui-button look="primary" color="positive" label=${dataLabel}
				?disabled=${this._busy} title=${this.#t("mergesTitle", data)} @click=${sync("data")}>${dataLabel}</uui-button>` : nothing}`;
	}

	#diffGroup(diff, { what, files, unknown }) {
		return html`${diff.groups.length > 1 ? html`<h4 class="diff-kind">${this.#kind(what)}</h4>` : nothing}
			${unknown ? html`<p class="message">${this.#t("diffUnknown", unknown)}</p>` : !files.length ? html`<p class="message">${this.#t("diffNone")}</p>`
				: DIFF_TYPES.map(([type, typeIcon]) => {
					const items = files.filter((file) => (DIFF_TYPES.some(([key]) => key === file.type) ? file.type : "other") === type);
					return items.length ? html`<h5 class="diff-type"><uui-icon name=${typeIcon}></uui-icon>${this.#t("type_" + type)}<span class="count">${items.length}</span></h5>
						<div class="diff-files">${items.map((file) => this.#diffRow(what, file))}</div>` : nothing;
				})}`;
	}

	// Who last changed it here, and when: in Umbraco by name, else how it came here (a publish, a sync) where Harbor knows
	#diffBy(file) {
		if (!file.by) return null;
		const { who, at, what } = file.by;
		const known = ["saved", "published", "unpublished", "moved", "deleted", "publish", "synced"].includes(what) ? what : "changed";
		const said = this.#t("by_" + known);
		const time = at * 1000;
		// What was done and by whom, as one: a name alone does not say why it is there
		const text = who ? this.#t("changes_by", said, who) : said;
		return { text, ago: this.#ago(time), title: `${text}, ${this.#time(time)}` };
	}

	#diffRow(what, file) {
		const [state] = DIFF_STATES[file.state] || DIFF_STATES.changed;
		const [title, sub] = diffName(file, (key) => this.#t(key));
		// Its own kind's icon (a template, a data type …) in the colour of what a sync does to it: the state says the rest
		const icon = (DIFF_TYPES.find(([key]) => key === file.type) || DIFF_TYPES[DIFF_TYPES.length - 1])[1];
		const by = this.#diffBy(file);
		return html`<button type="button" class="diff-row ${file.state}" @click=${() => this.#openDiffFile(what, file)}>
			<span class="state-icon" aria-hidden="true"><uui-icon name=${icon}></uui-icon></span>
			<span class="diff-path"><span class="name">${title}</span>${sub ? html`<span class="folder">${sub}</span>` : nothing}</span>
			${by ? html`<span class="diff-by" title=${by.title}><span class="by-who">${by.text}</span><span class="by-when">${by.ago}</span></span>` : html`<span></span>`}
			<span class="diff-state">${this.#t(state)}</span><uui-icon class="open" name="icon-arrow-right"></uui-icon></button>`;
	}

	// One file: Back beside its name, as Harbor Changes has it, and its lines under it
	#diffFile(file) {
		const [title, sub] = diffName(file, (key) => this.#t(key));
		const [state] = DIFF_STATES[file.state] || DIFF_STATES.changed;
		const shown = file.shown;
		const by = this.#diffBy(file);
		// Back to the list, as Esc does. No foot while a file is looked at: neither Close nor Sync (which syncs them all,
		// not this file alone)
		return html`<div class="diff-file-head">
				<uui-button look="outline" compact class="back" label=${this.#t("changes_back")} @click=${() => this.#backToFiles()}>
					<uui-icon name="icon-arrow-left"></uui-icon>${this.#t("changes_back")}</uui-button>
				<span class="diff-path"><span class="name">${title}</span><span class="folder">${[this.#t("type_" + (DIFF_TYPES.some(([key]) => key === file.type) ? file.type : "other")), sub].filter(Boolean).join(" · ")}</span></span>
				${by ? html`<span class="diff-by" title=${by.title}><span class="by-who">${by.text}</span><span class="by-when">${by.ago}</span></span>` : html`<span></span>`}
				<span class="diff-state ${file.state}">${this.#t(state)}</span></div>
			<div class="diff-box">${!shown ? html`<uui-loader-bar></uui-loader-bar>` : shown.error ? html`<p class="message">${shown.error}</p>`
				: shown.binary ? html`<p class="message">${this.#t("changes_binary")}</p>` : !shown.lines.length ? html`<p class="message">${this.#t("changes_same")}</p>`
				: html`<div class="diff" role="table"><div class="diff-lines">${shown.lines.map((line) => line[0] === "fold"
					? html`<div class="fold">${this.#t("changes_unchanged", line[1])}</div>`
					: html`<div class="line ${line[0] === "+" ? "add" : line[0] === "-" ? "del" : ""}" style=${shown.columns.grid}>${shown.columns.before ? html`<span class="no">${line[2] ?? ""}</span>` : nothing}${shown.columns.after ? html`<span class="no">${line[3] ?? ""}</span>` : nothing}<span class="sign">${line[0] === " " ? "" : line[0] === "-" ? "−" : "+"}</span><span class="text">${line[1]}</span></div>`)}</div></div>`}</div>`;
	}

	// Whether a kind is known to be up to date there: synced, and this site has not changed since
	#current(destination, kind) {
		return destination.history?.[kind]?.last?.ok === true && destination.history[kind].changed === false;
	}

	// A destination with only what the user may sync there: one who only sees sync has its status and What differs
	#mine(destination) {
		const may = this._state.site.access.sync;
		return { ...destination, settings: destination.settings && may.settings, data: may.data ? destination.data || [] : [] };
	}

	// The buttons a card has. What is up to date says so on its button, which is off, with "Sync … anyway" under it for
	// that one alone: Harbor only knows this site has not changed since, not whether someone changed the destination.
	// Sync everything is there whenever both may go, and skips what is up to date.
	#buttons(destination, kinds) {
		const forced = (what) => this._forced.has(`${destination.id}:${what}`) || this._forced.has(`${destination.id}:all`);
		const force = (what) => () => { this._forced = new Set([...this._forced, `${destination.id}:${what}`]); };
		const capitalKinds = kinds ? kinds.charAt(0).toUpperCase() + kinds.slice(1) : "";
		const settingsCurrent = destination.settings && this.#current(destination, "settings");
		const dataCurrent = kinds && (destination.data || []).every((kind) => this.#current(destination, kind));
		const settings = destination.settings && (forced("settings") || !settingsCurrent);
		const data = kinds && (forced("data") || !dataCurrent);
		const anyway = (text, what) => html`<button type="button" class="anyway" ?disabled=${this._busy}
			title=${this.#t("anywayTitle")}
			@click=${force(what)}>${text}</button>`;
		if (!settings && !data) {
			const what = destination.settings && kinds ? this.#t("everything") : destination.settings ? this.#kind("settings").toLowerCase() : kinds;
			return html`<div class="nothing-to-sync"><span><uui-icon name="icon-check"></uui-icon>${this.#t("nothingToSync")}</span>${anyway(this.#t("syncWhatAnyway", what), "all")}</div>`;
		}
		// Data only goes to a site whose settings are in sync with the main site's: Harbor tells why when they are not
		const behind = destination.settings_behind || "";
		// Sync everything: the settings where they are not up to date (or behind), then the data
		const everything = [...(settings || behind ? ["settings"] : []), ...(data ? ["data"] : [])];
		return html`
			${destination.settings ? (settings ? html`<uui-button look="primary" label=${this.#t("syncSettings")} ?disabled=${this._busy}
				title=${this.#t("settingsTitle")}
				@click=${() => this.#sync(destination, "settings")}>${this.#t("syncSettings")}</uui-button>`
				: this.#upToDate(this.#t("kindUpToDate", this.#kind("settings")), anyway(this.#t("syncAnyway"), "settings"))) : nothing}
			${kinds ? (data ? html`<uui-button look="primary" color="positive" label=${this.#t("syncKinds", kinds)} ?disabled=${this._busy || behind}
				title=${behind ? this.#t("behindTitle", behind) : this.#t("mergesTitle", kinds)}
				@click=${() => this.#sync(destination, "data")}>${this.#t("syncKinds", kinds)}</uui-button>`
				: this.#upToDate(this.#t("kindUpToDate", capitalKinds), anyway(this.#t("syncAnyway"), "data"))) : nothing}
			${kinds && data && behind ? html`<p class="settings-first"><uui-icon name="icon-alert"></uui-icon><span>${this.#t("settingsFirst", behind)}</span></p>` : nothing}
			${destination.settings && kinds ? html`<hr class="divider">
				<uui-button look="primary" class="everything" label=${this.#t("syncEverything")} ?disabled=${this._busy || !everything.length}
					title=${everything.length === 2 ? this.#t("everythingBoth", kinds) : everything[0] === "settings" ? this.#t("everythingSettings", kinds) : this.#t("everythingData", kinds)}
					@click=${() => this.#sync(destination, everything, this.#t("syncEverything"))}>${this.#t("syncEverything")}</uui-button>` : nothing}`;
	}

	// What is up to date has no button: a line that says so, and a link to sync it anyway
	#upToDate(text, anyway) {
		return html`<div class="up-to-date" title=${this.#t("upToDateTitle")}>
			<uui-icon name="icon-check"></uui-icon><span>${text}</span><span class="dot" aria-hidden="true">·</span>${anyway}</div>`;
	}

	// The environment this site is, by name: Harbor tells it (an older Harbor only its id)
	#from() {
		const site = this._state.site;
		return site.environment_name || (site.environment === "main" ? this.#t("thisSite") : site.environment.charAt(0).toUpperCase() + site.environment.slice(1));
	}

	// This site itself: what Sync setup lets it send and receive. Receiving is marked: others may overwrite it there.
	#thisSite() {
		const site = this._state.site;
		const setup = site.setup;
		const name = this.#from();
		const list = (part) => [...(part.settings ? ["settings"] : []), ...(part.data || [])].map((kind) => this.#kind(kind));
		const sends = setup ? list(setup.sends) : [];
		const receives = setup ? list(setup.receives) : [];
		const key = name.toLowerCase();
		return html`<div class="this-site" style="--tone:${this.#tone(name)}">
			<span class="badge"><uui-icon name=${ICONS[key] || "icon-server"}></uui-icon></span>
			<div class="who"><span class="label">${this.#t("thisSite")}</span><strong>${name}</strong></div>
			${setup ? html`<div class="flow"><span class="label">${this.#t("sends")}</span><span>${sends.length ? sends.join(" · ") : this.#t("nothing")}</span></div>
				<div class="flow ${receives.length ? "receives" : "none"}"><span class="label">${this.#t("receives")}</span>
					<span>${receives.length ? receives.join(" · ") : this.#t("nothing")}</span></div>
				${receives.length ? html`<p class="overwrite"><uui-icon name="icon-alert"></uui-icon>${
					this.#t("overwrite", this.#list(receives.map((kind) => kind.toLowerCase())))}</p>` : nothing}` : nothing}
		</div>`;
	}

	#tone(name) {
		return COLORS[(name || "").toLowerCase()] || "var(--uui-color-text-alt)";
	}

	// One sync to every environment that may receive it, when more than one has something to sync: at the right, settings
	// rightmost. An environment known to be up to date does not count.
	#everywhere(destinations) {
		const settings = destinations.filter((destination) => destination.settings && !this.#current(destination, "settings"));
		const data = destinations.filter((destination) => (destination.data || []).length && !destination.settings_behind
			&& !destination.data.every((kind) => this.#current(destination, kind)));
		if (settings.length < 2 && data.length < 2) return nothing;
		const all = { id: "all", environment: this.#t("allEnvironments") };
		const shared = this.#shared(settings, data);
		const may = this._state.site.access.sync;
		const toSettings = may.settings && settings.length > 1, toData = may.data && data.length > 1;
		if (!shared && !toSettings && !toData) return nothing;
		const look = shared ? this.#t("diff") + (shared.only ? ` (${shared.only})` : "") : "";
		return html`<div class="everywhere">
			<div><strong>${this.#t("allEnvironments")}</strong><span>${toSettings ? this.#t("settingsTo", settings.map((item) => item.environment).join(", ")) : ""}${
				toSettings && toData ? " · " : ""}${toData ? this.#t("dataTo", data.map((item) => item.environment).join(", ")) : ""}</span></div>
			<div class="actions">
				${shared ? html`<uui-button look="outline" class="diff-button" label=${look} ?disabled=${this._busy} title=${this.#t("diffAllTitle")}
					@click=${() => this.#openDiff(shared)}><uui-icon name="icon-eye"></uui-icon>${look}${shared.count ? html`<span class="count">${shared.count}</span>` : nothing}</uui-button>` : nothing}
				${toData ? html`<uui-button look="primary" color="positive" label=${this.#t("syncDataToAll")} ?disabled=${this._busy} @click=${() => this.#sync(all, "data")}>${this.#t("syncDataToAll")}</uui-button>` : nothing}
				${toSettings ? html`<uui-button look="primary" label=${this.#t("syncSettingsToAll")} ?disabled=${this._busy} @click=${() => this.#sync(all, "settings")}>${this.#t("syncSettingsToAll")}</uui-button>` : nothing}
			</div>
		</div>`;
	}

	// A sync's steps in a dialog over the cards: Esc does nothing while it runs (it goes on in Harbor regardless), and once
	// it has ended Close, Esc or the time it closes by itself after
	#taskView() {
		const task = this._task;
		if (!task) return nothing;
		const status = this.#t(task.running ? "running" : task.failed ? "failed" : "done");
		const last = task.steps.length - 1;
		return html`<dialog class="modal task-modal" aria-labelledby="task-title" @close=${() => this.#close()}
			@cancel=${(event) => { if (this._task?.running) event.preventDefault(); }}>
			<header class="modal-head" style="--tone:${this.#tone(task.to)}">
				<span class="badge"><uui-icon name="icon-sync"></uui-icon></span>
				<div><h3 id="task-title">${task.title}</h3>
					<p class="route"><span class="from" style="--tone:${this.#tone(task.from)}">${task.from}</span>${ARROW}
						<span class="from" style="--tone:${this.#tone(task.to)}">${task.to}</span></p></div>
				<span class="task-state ${task.running ? "running" : task.failed ? "failed" : "done"}">${status}</span>
			</header>
			<div class="modal-body">
				${task.running && !task.steps.filter((step) => step.type !== "heading").length ? html`<uui-loader-bar></uui-loader-bar>` : nothing}
				<ol class="steps">${task.steps.map((step, index) => step.type === "heading"
					? html`<li class="heading">${step.text}</li>`
					: html`<li class=${step.type === "warn" ? "warn" : index === last && task.running ? "current" : ""}>
					${index === last && task.running ? html`<uui-loader-circle></uui-loader-circle>` : html`<uui-icon name=${step.type === "warn" ? "icon-alert" : "icon-check"}></uui-icon>`}
					<span>${step.text}</span></li>`)}</ol>
				${task.message ? html`<p class="message">${task.message}</p>` : nothing}
				${!task.running && !task.failed && task.sent ? this.#sentView(task.sent) : nothing}
			</div>
			<footer class="modal-foot">
				${this._closing ? html`<div class="closing"><span class="ring" aria-hidden="true"><svg viewBox="0 0 32 32" width="32" height="32">
						<circle cx="16" cy="16" r="14"></circle><circle class="left" cx="16" cy="16" r="14" pathLength="100" style="animation-duration:${CLOSE_AFTER}ms"></circle></svg><b>${this._closing}</b></span>
					<span>${this.#t("closesByItself")}</span></div>
					<uui-button look="outline" label=${this.#t("keepOpen")} @click=${() => this.#stopClosing()}>${this.#t("keepOpen")}</uui-button>` : nothing}
				<uui-button look="outline" label=${this.#t("close")} ?disabled=${task.running} @click=${() => this.renderRoot.querySelector("dialog.task-modal")?.close()}>${this.#t("close")}</uui-button>
			</footer>
		</dialog>`;
	}

	render() {
		const state = this._state;
		// The tab is there before Harbor has answered (condition.js)
		if (!state) return html`<div class="page"><header><h2>Harbor Sync</h2><p>${this.#t("intro")}</p></header>
			<div class="loading" role="status"><uui-loader-circle></uui-loader-circle><span>${this.#t("loading")}</span></div></div>`;
		let body;
		if (state.failed) body = this.#notice("icon-alert", this.#t("failedTitle"), this.#t("failedText"));
		else if (!state.allowed) body = this.#notice("icon-lock", this.#t("noAccessTitle"), this.#t("noAccessText"));
		else if (!state.connected) body = this.#notice("icon-plug", this.#t("notConnectedTitle"), this.#t("notConnectedText"));
		else if (!state.reachable) body = this.#notice("icon-wifi", this.#t("unreachableTitle"), this.#t("unreachableText"));
		else if (!state.site.syncs) body = this.#notice("icon-settings", this.#t("noSyncTitle"), this.#t("noSyncText"));
		else {
			const site = state.site;
			// Only what the user was given in Harbor: the syncs, the history, or both on a tab each
			const may = site.access.sync;
			const tabs = [...(may.see || may.settings || may.data ? ["sync"] : []), ...(may.history ? ["history"] : [])];
			const tab = tabs.includes(this._tab) ? this._tab : tabs[0];
			const none = !site.destinations.length && !site.sources.length;
			// The dialogs on both: one open stays open whichever tab is under it
			body = html`${tabs.length > 1 ? this.#tabs(tab) : nothing}${tab === "history" ? this.#history(site.recent || []) : none ? this.#notice("icon-settings", this.#t("noSyncTitle"), this.#t("noSyncForYou")) : html`${this.#thisSite()}
				${site.destinations.length && !may.settings && !may.data ? html`<p class="see-only"><uui-icon name="icon-eye"></uui-icon>${this.#t("seeOnly")}</p>` : nothing}
				${site.destinations.length ? html`<h3 class="section">${this.#t("syncTo")}</h3>${this.#everywhere(site.destinations)}
					<div class="destinations">${site.destinations.map((destination) => this.#destination(destination))}</div>` : nothing}
				${(site.sources || []).length ? html`<h3 class="section">${this.#t("receivesFrom")}</h3>
					<div class="destinations">${site.sources.map((source) => this.#source(source))}</div>` : nothing}`}
				${this.#diffView()}
				${this.#taskView()}`;
		}
		return html`<div class="page">
			<header><h2>Harbor Sync</h2><p>${this.#t("intro")}</p></header>
			${body}
			<footer class="powered"><a href="https://vns.dk" target="_blank" rel="noopener">
				<img src="/App_Plugins/VNS.Harbor/vns-logo.png" width="30" height="21" alt="VNS - vital new software"><span>Powered by VNS</span></a></footer>
		</div>`;
	}

	static styles = css`
		:host { display: block; padding: var(--uui-size-layout-1); }
		.page { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--uui-size-space-5); }
		.loading { display: grid; justify-items: center; align-content: center; gap: 14px; min-height: 260px; color: var(--uui-color-text-alt); font-size: 14px; }
		.loading uui-loader-circle { font-size: 32px; color: var(--uui-color-interactive); }
		header h2 { margin: 0 0 4px; font-size: 1.4rem; }
		header p { margin: 0; color: var(--uui-color-text-alt); }
		.see-only { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--uui-color-text-alt); }
		.destinations { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: var(--uui-size-space-4); }
		.destination { background: var(--uui-color-surface); border: 1px solid var(--uui-color-border); border-top: 3px solid var(--tone);
			border-radius: var(--uui-border-radius); padding: var(--uui-size-space-5); display: flex; flex-direction: column; gap: var(--uui-size-space-3);
			box-shadow: var(--uui-shadow-depth-1); }
		/* The buttons start right under the status on every card, and Sync everything stands at the bottom of every card */
		.destination .actions { flex: 1; display: flex; flex-direction: column; flex-wrap: nowrap; gap: var(--uui-size-space-2); margin-top: 0;
			padding-top: var(--uui-size-space-3); }
		.destination .actions uui-button { width: 100%; }
		.route { display: flex; align-items: center; gap: 8px; margin-bottom: var(--uui-size-space-1); font-size: 0.75rem; font-weight: 700;
			letter-spacing: 0.06em; text-transform: uppercase; color: var(--tone); }
		.route .from { color: var(--tone); }
		/* Level with the middle of the letters, in a line of text too */
		.arrow { flex: none; color: var(--uui-color-text-alt); vertical-align: calc(.36em - 5px); }
		/* The way a sync goes, first on the card, in a band of the destination's colour */
		.route-top { margin: calc(var(--uui-size-space-5) * -1) calc(var(--uui-size-space-5) * -1) var(--uui-size-space-2);
			justify-content: center; padding: 10px var(--uui-size-space-5); font-size: 0.85rem; background: color-mix(in srgb, var(--tone) 10%, transparent);
			border-bottom: 1px solid color-mix(in srgb, var(--tone) 25%, transparent); }
		.divider { width: 100%; margin: auto 0 var(--uui-size-space-2); padding-top: var(--uui-size-space-3); border: 0; border-bottom: 1px dashed var(--uui-color-border-emphasis); box-sizing: content-box; height: 0; }
		.destination .actions .nothing-to-sync, .destination .actions .anyway-row { margin-top: 0; }
		uui-button.everything { --uui-button-background-color: #6f4fc7; --uui-button-background-color-hover: #5d3fb3;
			--uui-button-contrast: #fff; --uui-button-contrast-hover: #fff; }
		.everywhere { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--uui-size-space-4);
			background: var(--uui-color-surface); border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius);
			padding: var(--uui-size-space-4) var(--uui-size-space-5); box-shadow: var(--uui-shadow-depth-1); }
		.everywhere strong { display: block; font-size: 1.05rem; }
		.everywhere span { color: var(--uui-color-text-alt); font-size: 0.9rem; }
		.everywhere .actions { margin-top: 0; }
		.this-site { display: flex; flex-wrap: wrap; align-items: center; gap: var(--uui-size-space-3) var(--uui-size-space-6);
			background: var(--uui-color-surface); border: 1px solid var(--uui-color-border); border-left: 4px solid var(--tone);
			border-radius: var(--uui-border-radius); padding: var(--uui-size-space-4) var(--uui-size-space-5); box-shadow: var(--uui-shadow-depth-1); }
		.this-site .who, .this-site .flow { display: grid; gap: 2px; }
		.this-site .who strong { font-size: 1.1rem; }
		.this-site .flow span:last-child { font-size: 0.95rem; }
		.this-site .flow.none span:last-child { color: var(--uui-color-text-alt); }
		.this-site .flow.receives span:last-child { color: #a86b00; font-weight: 700; }
		.this-site .overwrite { flex-basis: 100%; display: flex; align-items: center; gap: 8px; margin: 0; padding: 8px 12px;
			border-radius: var(--uui-border-radius); background: #fff4dc; color: #7a4f00; font-size: 0.9rem; }
		.section { margin: var(--uui-size-space-1) 0 calc(var(--uui-size-space-4) * -1); font-size: 0.75rem; font-weight: 700;
			letter-spacing: 0.06em; text-transform: uppercase; color: var(--uui-color-text-alt); }
		.name { display: flex; align-items: center; gap: 12px; font-weight: 700; font-size: 1.1rem; }
		/* Three columns shared by every line: the kinds as wide as the widest (Indstillinger), the time, the state at the
		   right. The state is never wider than the card: a long one is cut, and says itself in full on hover. */
		.status { list-style: none; margin: var(--uui-size-space-2) 0 0; padding: 0; display: grid;
			grid-template-columns: max-content minmax(0, 1fr) auto; align-items: center; gap: 6px 10px; font-size: 0.85rem; }
		.status li { display: contents; }
		.status .kind { font-weight: 700; }
		.status .when { min-width: 0; color: var(--uui-color-text-alt); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.status .pill { justify-self: end; max-width: 100%; box-sizing: border-box; padding: 1px 8px; border-radius: 999px; font-size: 0.72rem;
			font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.status li.current .pill { background: #e3f4e8; color: #1f7a3d; }
		.status li.changed .pill { background: #fff4dc; color: #7a4f00; }
		.status li.failed .pill { background: #fde7e5; color: #a3261c; }
		.status li.never .pill { background: var(--uui-color-surface-alt); color: var(--uui-color-text-alt); }
		.source .route { margin-top: auto; }
		.nothing-to-sync { display: grid; justify-items: center; gap: 4px; margin: var(--uui-size-space-2) 0 0;
			padding: 10px; border: 1px dashed var(--uui-color-border-emphasis); border-radius: var(--uui-border-radius);
			color: var(--uui-color-text-alt); font-weight: 700; }
		.nothing-to-sync span { display: flex; align-items: center; gap: 8px; }
		.nothing-to-sync uui-icon { color: var(--uui-color-positive); }
		.anyway { padding: 0; border: 0; background: none; color: var(--uui-color-interactive); font: inherit; font-size: 0.85rem;
			font-weight: 400; text-decoration: underline; cursor: pointer; }
		.anyway:disabled { color: var(--uui-color-disabled-contrast); cursor: default; }
		.anyway-row { display: flex; justify-content: center; margin: 2px 0 var(--uui-size-space-2); }
		.up-to-date { box-sizing: border-box; min-height: 33px; display: flex; align-items: center; justify-content: center; gap: 6px; flex-wrap: wrap; padding: 2px 12px;
			border: 1px dashed var(--uui-color-border-emphasis); border-radius: var(--uui-border-radius); color: var(--uui-color-text-alt);
			font-size: 0.85rem; font-weight: 700; white-space: nowrap; }
		.up-to-date uui-icon { color: var(--uui-color-positive); }
		.settings-first { display: flex; align-items: center; gap: 6px; margin: 0; color: #7a4f00; font-size: 0.8rem; }
		.closing { display: flex; align-items: center; gap: 12px; margin-right: auto; color: var(--uui-color-text-alt); font-size: 0.85rem; }
		.closing .ring { position: relative; display: grid; place-items: center; flex: none; width: 32px; height: 32px; }
		.closing .ring svg { position: absolute; inset: 0; transform: rotate(-90deg); }
		.closing .ring circle { fill: none; stroke: var(--uui-color-border); stroke-width: 2.5; }
		.closing .ring .left { stroke: var(--uui-color-positive); stroke-linecap: round; stroke-dasharray: 100; animation: vns-close linear forwards; }
		.closing .ring b { position: relative; color: var(--uui-color-text); font-size: 13px; line-height: 1; font-variant-numeric: tabular-nums; }
		@keyframes vns-close { from { stroke-dashoffset: 0; } to { stroke-dashoffset: 100; } }
		.recent { background: var(--uui-color-surface); border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius);
			box-shadow: var(--uui-shadow-depth-1); overflow-x: auto; }
		.recent table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
		/* The chosen one in bold with its mark on the line; under the pointer another only darkens */
		.tabs { display: flex; gap: 24px; border-bottom: 1px solid var(--uui-color-border); }
		.tabs button { position: relative; display: inline-flex; align-items: center; gap: 8px; padding: 8px 2px 12px; border: 0; background: none;
			color: var(--uui-color-text-alt); font: inherit; font-size: 15px; line-height: 20px; cursor: pointer; transition: color .15s; }
		/* As wide as in bold, so the tabs do not move when another is chosen */
		.tabs span { display: inline-grid; }
		.tabs span::after { content: attr(data-text); height: 0; overflow: hidden; visibility: hidden; font-weight: 700; }
		.tabs button:hover { color: var(--uui-color-text); }
		.tabs button[aria-selected="true"] { color: var(--uui-color-interactive); font-weight: 700; cursor: default; }
		.tabs button[aria-selected="true"]::after { content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 3px;
			border-radius: 3px 3px 0 0; background: var(--uui-color-interactive); }
		.tabs button:focus-visible { outline: 2px solid var(--uui-color-focus, var(--uui-color-interactive)); outline-offset: 2px; border-radius: 3px; }
		.recent th { padding: 10px 14px; text-align: left; white-space: nowrap; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.06em;
			text-transform: uppercase; color: var(--uui-color-text-alt); }
		.recent .address { color: var(--uui-color-text-alt); }
		.recent .none { margin: 0; padding: var(--uui-size-space-5); }
		.recent td { padding: 8px 14px; border-top: 1px solid var(--uui-color-border); white-space: nowrap; }
		.recent .when, .recent .who { color: var(--uui-color-text-alt); }
		.recent .tone { color: var(--tone); font-weight: 700; }
		.recent .result { text-align: right; color: var(--uui-color-positive); }
		.recent .files-count { color: var(--uui-color-text-alt); }
		/* The table is wider than a narrow window and scrolls sideways: what opens and closes a row stays in sight, and
		   the files are as wide as what is seen of it */
		.recent { container-type: inline-size; }
		.recent td.result { position: sticky; right: 0; background: var(--uui-color-surface); }
		.recent .synced-in { position: sticky; left: 14px; box-sizing: border-box; width: calc(100cqw - 28px); }
		.recent .result > span { display: flex; align-items: center; justify-content: flex-end; gap: 14px; }
		.fold-files { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border: 1px solid color-mix(in srgb, var(--uui-color-interactive) 45%, transparent);
			border-radius: 999px; background: var(--uui-color-surface); color: var(--uui-color-interactive); font: inherit; font-size: 12px; font-weight: 700; line-height: 18px; white-space: nowrap; cursor: pointer; }
		.fold-files.open, .recent tr.opens:hover .fold-files, .fold-files:hover { border-color: var(--uui-color-interactive); background: color-mix(in srgb, var(--uui-color-interactive) 10%, var(--uui-color-surface)); }
		.fold-files svg { transition: transform .15s; }
		.fold-files.open svg { transform: rotate(180deg); }
		.fold-end { display: flex; justify-content: center; margin-top: 14px; }
		.recent tr.opens { cursor: pointer; }
		.recent tr.opens:hover td, .recent tr.open td { background: var(--uui-color-surface-alt); }
		.recent tr.synced > td { padding: 4px 14px 16px; border-top: 0; background: var(--uui-color-surface-alt); white-space: normal; }
		/* One with no files to open is quieter than those that have them */
		.recent tbody tr:not(.opens):not(.synced) > td:not(.result) { color: var(--uui-color-text-alt); opacity: .75; }
		.recent tr.opens > td:nth-child(2) { font-weight: 700; }
		/* The open one marked down its side, its row and its files as one */
		.recent tr.open > td:first-child, .recent tr.synced > td { box-shadow: inset 3px 0 0 var(--uui-color-interactive); }
		.recent tr.open > td { font-weight: 700; }
		.synced-files { list-style: none; margin: 6px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(440px, 100%), 1fr)); gap: 6px; }
		.synced-files li .diff-path { flex: 1; }
		.synced-files li { display: flex; align-items: center; gap: 12px; padding: 6px 12px; border: 1px solid var(--uui-color-border);
			border-radius: var(--uui-border-radius); background: var(--uui-color-surface); }
		.recent tr.failed .result { color: var(--uui-color-danger); }
		/* Powered by VNS under it all, as the Harbor admin has it; the logo is white, made dark for the backoffice's light page */
		.powered { display: flex; justify-content: center; padding-top: var(--uui-size-space-3); }
		.powered a { display: inline-flex; align-items: center; gap: 8px; color: var(--uui-color-text-alt); font-size: 12px; font-weight: 600;
			text-decoration: none; opacity: .6; transition: opacity .2s; }
		.powered a:hover { opacity: 1; }
		.powered img { display: block; width: 30px; height: auto; filter: brightness(0); opacity: .7; }
		.badge { width: 40px; height: 40px; border-radius: 10px; display: grid; place-items: center; flex: none;
			background: color-mix(in srgb, var(--tone) 16%, transparent); color: var(--tone); font-size: 1.35rem; }
		.links { display: grid; gap: 8px; font-size: 0.9rem; }
		.link { display: grid; gap: 1px; min-width: 0; }
		.label { font-size: 0.7rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--uui-color-text-alt); }
		.link a { color: var(--uui-color-interactive); text-decoration: none; display: flex; align-items: center; gap: 5px; min-width: 0; }
		.link .address { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.link a:hover { color: var(--uui-color-interactive-emphasis); text-decoration: underline; }
		.link a uui-icon { font-size: 0.8em; opacity: 0.6; flex: none; }
		.actions { display: flex; flex-wrap: wrap; gap: var(--uui-size-space-2); margin-top: var(--uui-size-space-2); }
		.notice-body { display: flex; gap: var(--uui-size-space-4); align-items: flex-start; }
		.notice-body uui-icon { flex: none; font-size: 1.6rem; color: var(--uui-color-text-alt); margin-top: 2px; }
		.notice-body p { margin: 4px 0 0; color: var(--uui-color-text-alt); }
		.steps { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
		/* Each check of one size, never squeezed by a step of two lines, and level with its first line */
		.steps li { display: flex; align-items: flex-start; gap: 10px; font-size: 14px; line-height: 22px; }
		.steps li > uui-icon, .steps li > uui-loader-circle { flex: none; width: 16px; height: 16px; margin-top: 3px; font-size: 16px; }
		.steps li uui-icon { color: var(--uui-color-positive); }
		.steps li.warn uui-icon, .steps li.warn { color: var(--uui-color-warning-emphasis); }
		.steps li.current { font-weight: 600; }
		.steps li.heading { margin-top: var(--uui-size-space-3); font-size: 0.75rem; font-weight: 700; letter-spacing: 0.06em;
			text-transform: uppercase; color: var(--uui-color-text-alt); }
		.steps li.heading:first-child { margin-top: 0; }
		.message { margin: var(--uui-size-space-3) 0 0; color: var(--uui-color-text-alt); }
		code { background: var(--uui-color-surface-alt); padding: 1px 5px; border-radius: 3px; }
		/* What differs: one of the card's buttons, and its dialog, built here in the backoffice's colours and sizes (Umbraco's
		   dialog layout keeps it narrow), its rows and diff as Harbor Changes has them */
		.diff-button .count { margin-left: 8px; min-width: 20px; padding: 0 6px; border-radius: 999px; box-sizing: border-box;
			background: color-mix(in srgb, var(--uui-color-interactive) 12%, transparent); font-size: 0.75rem; font-weight: 700; line-height: 20px; }
		dialog.modal { width: min(640px, calc(100vw - 48px)); max-height: calc(100vh - 48px); max-width: none; padding: 0;
			border: 0; border-radius: calc(var(--uui-border-radius) * 3); background: var(--uui-color-surface); color: var(--uui-color-text);
			box-shadow: var(--uui-shadow-depth-5, 0 20px 60px rgba(0, 0, 0, .3)); font-size: 14px; overflow: hidden; }
		dialog.modal[open] { display: flex; flex-direction: column; }
		dialog.modal::backdrop { background: rgba(0, 0, 0, .4); }
		/* What differs: wide, of one height, so it does not jump between the list and a file */
		dialog.diff-modal { width: min(1080px, calc(100vw - 48px)); height: min(760px, calc(100vh - 48px)); }
		.modal-head { display: flex; align-items: center; gap: 14px; padding: 18px 24px; border-bottom: 1px solid var(--uui-color-border); }
		.modal-head > div { flex: 1; min-width: 0; }
		.modal-head h3 { margin: 0; font-size: 17px; line-height: 24px; }
		.modal-head .route { display: flex; align-items: center; gap: 8px; margin: 2px 0 0; font-size: 12px; text-transform: none; letter-spacing: 0; }
		.modal-head .route span:not(.from):not(.diff-count) { color: var(--tone); }
		.task-state { flex: none; padding: 0 10px; border-radius: 999px; font-size: 11px; line-height: 22px; font-weight: 700;
			background: var(--uui-color-surface-alt); color: var(--uui-color-text-alt); }
		.task-state.done { background: #e3f4e8; color: #1f7a3d; }
		.task-state.failed { background: #fde7e5; color: #a3261c; }
		.task-modal .modal-body { font-size: 14px; }
		.task-modal .modal-foot { align-items: center; }
		.task-modal .modal-foot uui-button { flex: none; white-space: nowrap; }
		.diff-count { margin-left: 6px; color: var(--uui-color-text-alt); font-weight: 400; }
		.modal-body { flex: 1; min-height: 0; overflow-y: auto; padding: 20px 24px; display: flex; flex-direction: column; gap: 8px; }
		.modal-foot { display: flex; justify-content: flex-end; gap: var(--uui-size-space-3); padding: 14px 24px; border-top: 1px solid var(--uui-color-border);
			background: var(--uui-color-surface-alt); }
		/* Close at the left, the actions at the right, as Harbor Changes' file dialog has them */
		.modal-foot > uui-button.close { margin-right: auto; }
		.diff-kind { margin: 8px 0 0; font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--uui-color-text-alt); }
		.diff-kind:first-child { margin-top: 0; }
		.diff-type { display: flex; align-items: center; gap: 8px; margin: 14px 0 0; font-size: 11px; line-height: 18px; font-weight: 700;
			letter-spacing: 0.06em; text-transform: uppercase; color: var(--uui-color-text-alt); }
		.diff-type:first-child, .diff-kind + .diff-type { margin-top: 0; }
		.diff-type uui-icon { font-size: 14px; }
		.diff-type .count { min-width: 18px; padding: 0 6px; box-sizing: border-box; border-radius: 999px; background: var(--uui-color-surface-alt);
			color: var(--uui-color-text); text-align: center; letter-spacing: 0; }
		.diff-files { display: grid; gap: 6px; }
		.diff-row { display: grid; grid-template-columns: 28px minmax(0, 1fr) auto auto 14px; align-items: center; gap: 12px; width: 100%;
			padding: 8px 12px; border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius); background: var(--uui-color-surface);
			font: inherit; font-size: 14px; color: inherit; text-align: left; cursor: pointer; transition: background .15s, border-color .15s; }
		.diff-row:hover { background: var(--uui-color-surface-emphasis); border-color: var(--uui-color-border-emphasis); }
		/* What a sync sent, under its steps: lines with their checks, as the steps are (a report, nothing to click) */
		.sent-title { margin: 10px 0 0; padding-top: 12px; border-top: 1px solid var(--uui-color-border); color: var(--uui-color-text-alt);
			font-size: 11px; line-height: 18px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; }
		/* Fixed sizes, as the steps' text (the cards' .name is larger, and the backoffice's rem too) */
		.steps.sent { gap: 4px; padding-left: 16px; }
		.sent-kind { margin: 8px 0 0; font-size: 13px; line-height: 20px; font-weight: 700; }
		/* One after the other, quickly (at most about a second for all), each check set as its line is there */
		.sent-kind, .steps.sent li { opacity: 0; animation: sent-in .25s ease-out forwards; animation-delay: calc(min(var(--i), 15) * 60ms); }
		.steps.sent li uui-icon { transform: scale(0); animation: sent-check .3s cubic-bezier(.3, 1.6, .5, 1) forwards;
			animation-delay: calc(min(var(--i), 15) * 60ms + 120ms); }
		@keyframes sent-in { from { opacity: 0; transform: translateY(3px); } to { opacity: 1; transform: none; } }
		@keyframes sent-check { from { transform: scale(0); } to { transform: scale(1); } }
		@media (prefers-reduced-motion: reduce) {
			.sent-kind, .steps.sent li, .steps.sent li uui-icon { opacity: 1; transform: none; animation: none; }
		}
		.steps.sent li { min-width: 0; }
		.steps.sent .name { display: block; min-width: 0; font-size: 14px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.steps.sent .what { margin-left: auto; padding-left: 12px; flex: none; color: var(--uui-color-text-alt); font-size: 12px; }
		.state-icon { width: 28px; height: 28px; border-radius: 7px; display: grid; place-items: center; font-size: 14px; --tone: #8a6d00;
			background: color-mix(in srgb, var(--tone) 14%, transparent); color: var(--tone); }
		.diff-row.added .state-icon { --tone: #1f7a3d; }
		.diff-row.deleted .state-icon { --tone: #a3261c; }
		.diff-path { display: grid; min-width: 0; }
		.diff-path .name { font-size: 14px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.diff-path .folder { color: var(--uui-color-text-alt); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.diff-state { font-size: 11px; font-weight: 700; padding: 1px 8px; border-radius: 999px; background: #fff4dc; color: #7a4f00; white-space: nowrap; }
		.diff-row.added .diff-state, .diff-state.added { background: #e3f4e8; color: #1f7a3d; }
		.diff-row.deleted .diff-state, .diff-state.deleted { background: #fde7e5; color: #a3261c; }
		.diff-row .open { color: var(--uui-color-text-alt); font-size: 12px; }
		.diff-by { display: grid; max-width: 300px; text-align: right; }
		.diff-by span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.diff-by .by-who { font-size: 13px; font-weight: 600; }
		.diff-by .by-when { color: var(--uui-color-text-alt); font-size: 12px; }
		@media (max-width: 640px) { .diff-by { max-width: 130px; } }
		/* The same room over the file's line as under it */
		.modal-body:has(> .diff-file-head) { padding-top: 14px; gap: 14px; }
		.diff-file-head { display: grid; grid-template-columns: auto minmax(0, 1fr) auto auto; align-items: center; gap: 14px; }
		.diff-box { flex: 1; min-height: 0; display: flex; flex-direction: column; border: 1px solid var(--uui-color-border); border-radius: var(--uui-border-radius); overflow: hidden; }
		.diff-box .message { margin: 0; padding: 16px; }
		/* A scrollbar that is seen: the browser's own can be white on white, an empty strip beside the lines */
		.diff, .modal-body { scrollbar-width: thin; scrollbar-color: #8c8c96 var(--uui-color-surface-alt); }
		.diff { flex: 1; min-height: 0; overflow: auto; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; line-height: 1.55; }
		/* The lines as wide as the longest, at least the box: their colours reach across, and it scrolls sideways as one */
		.diff-lines { display: inline-block; min-width: 100%; vertical-align: top; }
		.line { display: grid; }
		.line .no { padding: 0 8px; text-align: right; color: var(--uui-color-text-alt); opacity: .7; user-select: none; }
		.line .sign { text-align: center; user-select: none; }
		.line .text { white-space: pre; padding-right: 16px; }
		.line.add { background: #e6ffec; }
		.line.add .sign { color: #1f7a3d; }
		.line.del { background: #ffebe9; }
		.line.del .sign { color: #a3261c; }
		.fold { padding: 3px 12px; background: var(--uui-color-surface-alt); color: var(--uui-color-text-alt); font-family: var(--uui-font-family, inherit); font-size: 12px; }
		uui-button uui-icon { margin-right: 6px; }
		/* Compact has 6px beside its text: the same room at both ends instead (the arrow has some of its own), the arrow by its word */
		uui-button.back { --uui-button-padding-left-factor: 2; --uui-button-padding-right-factor: 2.5; }
		uui-button.back uui-icon { margin-right: 3px; }
	`;
}

customElements.define("vns-harbor-dashboard", VnsHarborDashboard);
