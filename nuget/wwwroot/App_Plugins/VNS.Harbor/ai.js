// Harbor AI in the backoffice: the chat with Claude about this site, as Harbor's own window has it (the same chat, so it
// can be gone on with in either). Claude runs in Harbor, in the site's folder, for the Harbor user who is logged in here.
// The site only passes the words on: Harbor decides of each call whose it is.
import { LitElement, html, css, nothing } from "@umbraco-cms/backoffice/external/lit";
import { UmbElementMixin } from "@umbraco-cms/backoffice/element-api";
import { UMB_AUTH_CONTEXT } from "@umbraco-cms/backoffice/auth";
import { UMB_CURRENT_USER_CONTEXT } from "@umbraco-cms/backoffice/current-user";
import { umbConfirmModal } from "@umbraco-cms/backoffice/modal";
import { UMB_NOTIFICATION_CONTEXT } from "@umbraco-cms/backoffice/notification";

const API = "/umbraco/management/api/v1/vns-harbor/ai";
const RETRY = 4000;
// How long Stop is asked again while the site does not answer (a publish Claude was asked for restarts it)
const STOP_PATIENCE = 120000;
const DRAFT = "vns-harbor-ai-draft";
// What Harbor takes with one message
const MAX_REFS = 8;
const MAX_IMAGE = 10 * 1024 * 1024;
// The images shown, by their names in Harbor: asked for once, also when the tab is made anew
const IMAGES = new Map();
// What a step is, by the tool Claude used: Umbraco's icons
const STEP_ICONS = { Bash: "icon-terminal", Read: "icon-document", Edit: "icon-edit", Write: "icon-edit", MultiEdit: "icon-edit",
	Glob: "icon-search", Grep: "icon-search", WebFetch: "icon-globe", WebSearch: "icon-globe", TodoWrite: "icon-check" };

// What is written and not sent yet: Umbraco makes the tab anew each time its section is opened. Kept for this browser tab
// and by the user, as the next one may log in in the same tab: theirs alone, and gone once another is there
export function draftOf(user) {
	try {
		const draft = JSON.parse(sessionStorage.getItem(DRAFT) || "null");
		if (draft?.user === user) return { text: draft.text || "", refs: draft.refs || [] };
		sessionStorage.removeItem(DRAFT);
	} catch { /* none */ }
	return { text: "", refs: [] };
}

export function keepDraft(user, text, refs = []) {
	if (!user) return;
	try { text || refs.length ? sessionStorage.setItem(DRAFT, JSON.stringify({ user, text, refs })) : sessionStorage.removeItem(DRAFT); } catch { /* not kept */ }
}

// Claude's words as they are written: paragraphs, lists, headings and code blocks, each a block of its own
export function blocksOf(text) {
	const blocks = [];
	const item = /^\s*(?:[-*]|\d+\.)\s+/;
	String(text).split(/^```[^\n]*\n?/m).forEach((part, index) => {
		if (index % 2) {
			blocks.push({ type: "pre", text: part.replace(/\n$/, "") });
			return;
		}
		for (const piece of part.split(/\n{2,}/)) {
			let open = null;
			for (const line of piece.split("\n").filter((each) => each.trim())) {
				if (item.test(line)) {
					const type = /^\s*\d+\./.test(line) ? "ol" : "ul";
					// A list goes on whatever its points begin with: only its first decides
					if (!open?.items) blocks.push(open = { type, items: [] });
					open.items.push(line.replace(item, ""));
				} else if (/^#{1,4}\s/.test(line)) {
					blocks.push({ type: "h", text: line.replace(/^#+\s*/, "") });
					open = null;
				} else if (open?.items && /^\s{2,}\S/.test(line)) {
					open.items[open.items.length - 1] += " " + line.trim();
				} else {
					if (!open?.lines) blocks.push(open = { type: "p", lines: [] });
					open.lines.push(line);
				}
			}
		}
	});
	return blocks;
}

// A line's pieces: `code`, **bold** and links to the web; all else is plain words
export function piecesOf(text) {
	return String(text).split(/(`[^`\n]+`|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>()`]*[^\s<>()`.,;:!?])/).filter(Boolean).map((piece) => {
		if (piece.length > 2 && piece.startsWith("`") && piece.endsWith("`")) return { type: "code", text: piece.slice(1, -1) };
		if (piece.length > 4 && piece.startsWith("**") && piece.endsWith("**")) return { type: "strong", text: piece.slice(2, -2) };
		const link = piece.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
		if (link) return { type: "a", text: link[1], href: link[2] };
		if (/^https?:\/\//.test(piece)) return { type: "a", text: piece, href: piece };
		return { type: "text", text: piece };
	});
}

// The chat's events as what is shown: what was said, and between it the steps Claude took, gathered to one line
export function rowsOf(events) {
	const rows = [];
	for (const event of events) {
		const last = rows[rows.length - 1];
		if (event.kind === "tool" || event.kind === "tool_error") {
			const steps = last?.type === "steps" ? last : { type: "steps", seq: event.seq, steps: [] };
			if (steps !== last) rows.push(steps);
			if (event.kind === "tool") steps.steps.push({ name: event.name || "", detail: event.detail || "", problem: "" });
			// What went wrong belongs to the step it was said of
			else if (steps.steps.length) steps.steps[steps.steps.length - 1].problem = event.text || " ";
		} else if (event.kind === "user" || event.kind === "text") rows.push({ type: event.kind, seq: event.seq, text: event.text || "", refs: event.refs || [] });
		else if (event.error) rows.push({ type: "error", seq: event.seq, text: event.error });
		else if (event.stopped) rows.push({ type: "stopped", seq: event.seq });
	}
	return rows;
}

export default class VnsHarborAi extends UmbElementMixin(LitElement) {
	static properties = { _state: { state: true }, _events: { state: true }, _busy: { state: true }, _ready: { state: true }, _installed: { state: true }, _read: { state: true },
		_lost: { state: true }, _sending: { state: true }, _stopping: { state: true }, _text: { state: true }, _earlier: { state: true }, _menu: { state: true }, _opened: { state: true },
		_refs: { state: true }, _adding: { state: true }, _over: { state: true }, _pick: { state: true }, _shown: { state: true } };

	constructor() {
		super();
		this._state = null;
		this._events = [];
		this._busy = false;
		// Claude is installed and signed in, in Harbor
		this._ready = true;
		this._installed = true;
		this._read = false;
		this._lost = false;
		this._sending = false;
		this._text = "";
		this._earlier = [];
		this._menu = false;
		// The steps folded out, by their first one
		this._opened = new Set();
		this._follow = true;
		// What the message points at: images ({ image, label }) and files ({ path, from, to, excerpt }), as Harbor takes them
		this._refs = [];
		this._adding = 0;
		this._over = false;
		// Add a file: the folder or file shown in the chat's place
		this._pick = null;
		// The image shown full size
		this._shown = null;
		// Which chat is read: an answer for one left behind is not shown in the next
		this._round = 0;
		this.consumeContext(UMB_AUTH_CONTEXT, (auth) => {
			this._auth = auth;
			this.#start();
		});
		this.consumeContext(UMB_NOTIFICATION_CONTEXT, (notifications) => {
			this._notifications = notifications;
		});
		this.consumeContext(UMB_CURRENT_USER_CONTEXT, (current) => {
			this.observe(current?.unique, (user) => {
				if (!user || user === this._user) return;
				this._user = user;
				// Written already, before the user was known: that is the draft now
				const draft = draftOf(user);
				this._refs = this._refs.length ? this._refs : draft.refs;
				this.#write(this._text || draft.text);
			}, "vnsHarborAiUser");
		});
	}

	connectedCallback() {
		super.connectedCallback();
		this._arrived = true;
		document.addEventListener("visibilitychange", this.#seen);
		document.addEventListener("pointerdown", this.#away);
		document.addEventListener("keydown", this.#escaped);
		if (this._auth && this._state) this.#start();
	}

	disconnectedCallback() {
		this._round++;
		document.removeEventListener("visibilitychange", this.#seen);
		document.removeEventListener("pointerdown", this.#away);
		document.removeEventListener("keydown", this.#escaped);
		removeEventListener("pointerup", this.#drawn);
		super.disconnectedCallback();
	}

	// Looked at again: what was said in Harbor's own window meanwhile
	#seen = () => {
		if (document.visibilityState === "visible" && this._state?.available && !this._polling) this.#poll();
	};

	#away = (event) => {
		if (this._menu && !event.composedPath().includes(this.renderRoot.querySelector(".chats"))) this._menu = false;
	};

	#t(key, ...args) {
		return this.localize.term("vnsHarbor_ai_" + key, ...args);
	}

	async #call(path = "", options = {}) {
		try {
			const token = await this._auth.getLatestToken();
			const response = await fetch(API + path, {
				...options,
				headers: { Authorization: "Bearer " + token, "Content-Type": "application/json", ...(options.headers || {}) },
			});
			const body = await response.json().catch(() => ({}));
			return { ok: response.ok, status: response.status, body };
		} catch {
			// The site itself is away: a publish restarts it, also one Claude was asked for
			return { ok: false, status: 0, body: {} };
		}
	}

	// Not answered, as opposed to refused: the site or Harbor restarts, and it is asked again
	#unanswered(status) {
		return status === 0 || status >= 500 || status === 404;
	}

	#wait() {
		return new Promise((resolve) => setTimeout(resolve, RETRY));
	}

	async #start() {
		const round = ++this._round;
		for (;;) {
			const { ok, body } = await this.#call();
			if (round !== this._round) return;
			this._state = ok ? body : { available: false, reachable: false };
			if (this._state.available || this._state.reachable !== false) break;
			await this.#wait();
			if (round !== this._round) return;
		}
		if (!this._state.available) return;
		this.#reset();
		this.#poll();
		this.#loadEarlier();
	}

	#reset() {
		this._round++;
		this._polling = false;
		this._events = [];
		this._opened = new Set();
		this._read = false;
		this._busy = false;
		this._follow = true;
	}

	// Asked until Claude is done: each answer waits in Harbor a while for more
	async #poll() {
		const round = this._round;
		if (this._polling) return;
		this._polling = true;
		for (;;) {
			const { ok, status, body } = await this.#call("/chat?after=" + (this._events.at(-1)?.seq || 0));
			if (round !== this._round) return;
			if (!ok) {
				if (!this.#unanswered(status)) {
					// No longer theirs: the session from Harbor is over, or they were unlinked
					this._polling = false;
					this._state = { available: false };
					return;
				}
				this._lost = true;
				await this.#wait();
				if (round !== this._round) return;
				continue;
			}
			this._lost = false;
			this._installed = body.installed !== false;
			this._ready = Boolean(body.installed && body.signed_in);
			if (body.events?.length) this._events = [...this._events, ...body.events];
			this._busy = Boolean(body.busy);
			this._read = true;
			if (!body.busy) break;
		}
		this._polling = false;
	}

	async #loadEarlier() {
		const { ok, body } = await this.#call("/chats");
		if (ok) this._earlier = body.chats || [];
	}

	#write(text) {
		this._text = text;
		keepDraft(this._user, text, this._refs);
	}

	#point(refs) {
		this._refs = refs;
		keepDraft(this._user, this._text, refs);
	}

	#focus() {
		this.updateComplete.then(() => this.renderRoot.querySelector("textarea")?.focus());
	}

	// Images pasted, dropped or chosen: each kept in Harbor, the message holding only its name
	async #addImages(files) {
		const images = [...files].filter((file) => file.type.startsWith("image/"));
		if (!images.length) return this.#problem(this.#t("notAdded"), { error: this.#t("imagesOnly") });
		for (const file of images) {
			if (this._refs.length >= MAX_REFS) return this.#problem(this.#t("notAdded"), { error: this.#t("tooMany", MAX_REFS) });
			if (file.size > MAX_IMAGE) {
				this.#problem(this.#t("notAdded"), { error: this.#t("tooLarge", file.name) });
				continue;
			}
			this._adding++;
			try {
				const data = await new Promise((resolve, reject) => {
					const reader = new FileReader();
					reader.onload = () => resolve(reader.result);
					reader.onerror = reject;
					reader.readAsDataURL(file);
				});
				const { ok, body } = await this.#call("/image", { method: "POST", body: JSON.stringify({ data }) });
				if (!ok) {
					this.#problem(this.#t("notAdded"), body);
					continue;
				}
				IMAGES.set(body.image, data);
				// A screenshot pasted has no name of its own (image.png)
				const label = file.name && !/^image\.\w+$/.test(file.name) ? file.name : this.#t("pasted");
				if (!this._refs.some((ref) => ref.image === body.image)) this.#point([...this._refs, { image: body.image, label }]);
			} catch {
				this.#problem(this.#t("notAdded"), { error: this.#t("unreadable") });
			} finally {
				this._adding--;
			}
		}
		this.#focus();
	}

	#choose() {
		this.renderRoot.querySelector("input[type=file]")?.click();
	}

	#pasted(event) {
		const files = [...(event.clipboardData?.files || [])].filter((file) => file.type.startsWith("image/"));
		// Text is pasted as it always is
		if (!files.length || !this._state?.images) return;
		event.preventDefault();
		this.#addImages(files);
	}

	#dragged(event) {
		if (!this._state?.images || !this._ready || !event.dataTransfer?.types.includes("Files")) return;
		event.preventDefault();
		event.dataTransfer.dropEffect = "copy";
		this._over = true;
	}

	#left(event) {
		if (!event.currentTarget.contains(event.relatedTarget)) this._over = false;
	}

	#dropped(event) {
		this._over = false;
		if (!this._state?.images || !this._ready || !event.dataTransfer?.files.length) return;
		event.preventDefault();
		this.#addImages(event.dataTransfer.files);
	}

	// An image's address for <img>, asked of Harbor the first time; "" until it is here
	#image(name) {
		if (!IMAGES.has(name)) {
			IMAGES.set(name, "");
			this.#call("/image?image=" + encodeURIComponent(name)).then(({ ok, status, body }) => {
				if (ok) IMAGES.set(name, `data:${body.type};base64,${body.data}`);
				// Not answered: asked again the next time it is shown
				else if (this.#unanswered(status) && status !== 404) IMAGES.delete(name);
				this.requestUpdate();
			});
		}
		return IMAGES.get(name);
	}

	// Add a file: the site's folders in the chat's place, as the chat in Harbor has them
	async #folder(path) {
		const asked = this._pick = { ...this._pick, loading: true };
		const { ok, body } = await this.#call("/files" + (path === undefined ? "" : "?path=" + encodeURIComponent(path)));
		// Left, or another folder opened, meanwhile
		if (this._pick !== asked) return;
		if (!ok) {
			this._pick = asked.items || asked.view ? { ...asked, loading: false } : null;
			return this.#problem(this.#t("failed"), body);
		}
		this._pick = { path: body.path, items: body.items };
	}

	async #file(path) {
		const asked = this._pick = { ...this._pick, loading: true };
		const { ok, body } = await this.#call("/file?path=" + encodeURIComponent(path));
		if (this._pick !== asked) return;
		if (!ok) {
			this._pick = { ...asked, loading: false };
			return this.#problem(this.#t("failed"), body);
		}
		const lines = body.content.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n");
		this._pick = { path, lines, view: this.#lines(lines), from: 0, to: 0 };
	}

	// The file's lines, made once and not with each mark: press on one and draw, or Shift and another
	#lines(lines) {
		const view = document.createElement("div");
		view.className = "lines";
		lines.forEach((text, index) => {
			const row = document.createElement("div");
			row.className = "line";
			row.dataset.line = index + 1;
			const code = document.createElement("code");
			code.textContent = text || " ";
			const number = document.createElement("i");
			number.textContent = index + 1;
			row.append(number, code);
			view.append(row);
		});
		const lineOf = (event) => Number(event.target.closest?.(".line")?.dataset.line || 0);
		view.addEventListener("pointerdown", (event) => {
			const line = lineOf(event);
			if (!line || event.button !== 0) return;
			// A finger scrolls: it marks with a tap (click), never by drawing
			if (event.pointerType === "touch") return;
			event.preventDefault();
			this._drawing = true;
			addEventListener("pointerup", this.#drawn);
			this.#mark(line, event.shiftKey);
		});
		view.addEventListener("pointerover", (event) => {
			if (this._drawing && lineOf(event)) this.#mark(lineOf(event), true);
		});
		// With a finger: a line, then the one it goes to
		view.addEventListener("click", (event) => {
			if (event.pointerType === "touch" && lineOf(event)) this.#mark(lineOf(event), this._pick.from > 0 && this._pick.from === this._pick.to);
		});
		return view;
	}

	#drawn = () => {
		this._drawing = false;
		removeEventListener("pointerup", this.#drawn);
	};

	#mark(line, extend) {
		const anchor = extend && this._pick.anchor ? this._pick.anchor : line;
		const [from, to] = [Math.min(anchor, line), Math.max(anchor, line)];
		for (const row of this._pick.view.children) row.classList.toggle("marked", Number(row.dataset.line) >= from && Number(row.dataset.line) <= to);
		this._pick = { ...this._pick, anchor, from, to };
	}

	#addFile(whole) {
		const { path, lines, from, to } = this._pick;
		if (this._refs.length >= MAX_REFS) return this.#problem(this.#t("notAdded"), { error: this.#t("tooMany", MAX_REFS) });
		this.#point([...this._refs, whole ? { path, from: 0, to: 0 } : { path, from, to, excerpt: lines.slice(from - 1, to).join("\n") }]);
		this.#closePick();
	}

	#closePick() {
		this._pick = null;
		this.#focus();
	}

	// From a file to its folder, from a folder to the chat; Esc does the same
	#back() {
		this._pick.view ? this.#folder(this._pick.path.split("/").slice(0, -1).join("/")) : this.#closePick();
	}

	// Escape, wherever the focus is: the File button that opened the list is off while it is open, and loses it. Not one
	// for the image shown over it, nor for a dialog of Umbraco's
	#escaped = (event) => {
		if (event.key !== "Escape" || !this._pick || this._shown || event.defaultPrevented) return;
		if (event.composedPath().some((each) => /dialog|modal/.test(each.localName || ""))) return;
		event.preventDefault();
		this.#back();
	};

	#show(ref) {
		if (!this.#image(ref.image)) return;
		this._shown = ref;
		this.updateComplete.then(() => this.renderRoot.querySelector("dialog")?.showModal());
	}

	#problem(headline, body) {
		this._notifications?.peek("danger", { data: { headline, message: body?.error || this.#t("noAnswer") } });
	}

	async #send() {
		const text = this._text.trim();
		if (!text || this._busy || this._sending || this._adding || !this._ready) return;
		const refs = this._refs;
		this._sending = true;
		this._follow = true;
		// On its way: not there to be sent again by one who leaves the tab and comes back meanwhile
		keepDraft(this._user, "");
		const { ok, status, body } = await this.#call("/chat", { method: "POST", body: JSON.stringify({ text, refs }) });
		this._sending = false;
		if (!ok) {
			// What was written stays, to be sent again; also in a tab opened anew, unless something else is written there
			const draft = draftOf(this._user);
			if (!draft.text && !draft.refs.length) keepDraft(this._user, this._text, refs);
			if (status === 403) this._state = { available: false };
			return this.#problem(this.#t("notSent"), body);
		}
		this._text = "";
		this._refs = [];
		this._pick = null;
		this._busy = true;
		// Left meanwhile: the tab opened next asks for itself
		if (this.isConnected) this.#poll();
	}

	// The site may be away while Claude publishes it: Stop is asked again until it is back, as the chat is, and only
	// a refusal, or no answer for STOP_PATIENCE, is said. It said Claude was not stopped while the site restarted
	async #stop() {
		if (this._stopping) return;
		this._stopping = true;
		try {
			const until = Date.now() + STOP_PATIENCE;
			for (;;) {
				const { ok, status, body } = await this.#call("/chat?stop=true", { method: "DELETE" });
				if (ok) break;
				if (!this.#unanswered(status) || Date.now() >= until) return this.#problem(this.#t("notStopped"), body);
				await this.#wait();
			}
		} finally {
			this._stopping = false;
		}
		this.#poll();
	}

	// The chat there is kept among the earlier ones
	async #new() {
		const { ok, body } = await this.#call("/chat", { method: "DELETE" });
		if (!ok) return this.#problem(this.#t("failed"), body);
		this.#again();
	}

	#again() {
		this._menu = false;
		this._pick = null;
		this.#reset();
		this.#poll();
		this.#loadEarlier();
		this.#focus();
	}

	async #openEarlier(chat) {
		const { ok, body } = await this.#call("/chats", { method: "POST", body: JSON.stringify({ id: chat.id }) });
		if (!ok) return this.#problem(this.#t("failed"), body);
		this.#again();
	}

	async #sure(headline, content) {
		try {
			await umbConfirmModal(this, { headline, content, confirmLabel: this.#t("delete"), color: "danger" });
			return true;
		} catch {
			return false;
		}
	}

	async #deleteEarlier(chat) {
		if (!await this.#sure(this.#t("deleteTitle"), this.#t("deleteText", chat.title))) return;
		const { ok, body } = await this.#call("/chats/" + encodeURIComponent(chat.id), { method: "DELETE" });
		if (!ok) return this.#problem(this.#t("failed"), body);
		this._earlier = this._earlier.filter((each) => each.id !== chat.id);
	}

	async #deleteThis() {
		this._menu = false;
		if (!await this.#sure(this.#t("deleteTitle"), this.#t("deleteThisText"))) return;
		const { ok, body } = await this.#call("/chat?forget=true", { method: "DELETE" });
		if (!ok) return this.#problem(this.#t("failed"), body);
		this.#again();
	}

	// At its end while it is followed; scrolled up to read, it stays where it is
	#scrolled(event) {
		const list = event.currentTarget;
		this._follow = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
	}

	updated() {
		const list = this.renderRoot.querySelector(".messages");
		if (list && this._follow) list.scrollTop = list.scrollHeight;
		if (this._arrived) this.#arrive();
	}

	// The tab opened: ready to write in at once, after what was being written. Not on a touch screen, where the keyboard
	// would cover the chat, and never out of a field someone went to while it was read
	#arrive() {
		const input = this.renderRoot.querySelector("textarea");
		if (!input || input.disabled) return;
		this._arrived = false;
		let active = document.activeElement;
		while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
		if (matchMedia("(pointer: coarse)").matches || active?.matches("input, textarea, select, [contenteditable]")) return;
		input.focus({ preventScroll: true });
		input.setSelectionRange(input.value.length, input.value.length);
	}

	#key(event) {
		if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
		event.preventDefault();
		this.#send();
	}

	#suggest(text) {
		this.#write(text);
		this.updateComplete.then(() => {
			const input = this.renderRoot.querySelector("textarea");
			input?.focus();
			input?.setSelectionRange(text.length, text.length);
		});
	}

	#fold(seq) {
		const opened = new Set(this._opened);
		if (!opened.delete(seq)) opened.add(seq);
		this._opened = opened;
		this._follow = false;
	}

	#date(seconds) {
		let lang = "en";
		try { lang = Intl.getCanonicalLocales(this.localize.lang?.() || document.documentElement.lang || "en")[0]; } catch { /* English */ }
		return new Date(seconds * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
	}

	#line(text) {
		return piecesOf(text).map((piece) => piece.type === "code" ? html`<code>${piece.text}</code>` : piece.type === "strong" ? html`<strong>${piece.text}</strong>`
			: piece.type === "a" ? html`<a href=${piece.href} target="_blank" rel="noopener noreferrer">${piece.text}</a>` : piece.text);
	}

	// A code block's Copy: its icon a check for a moment once it is copied
	async #copy(button, text) {
		try {
			await navigator.clipboard.writeText(text);
		} catch {
			// Not allowed, or a site without https
			this.#problem(this.#t("notCopied"), { error: this.#t("notCopiedText") });
			return;
		}
		const icon = button.querySelector("uui-icon");
		button.classList.add("copied");
		icon?.setAttribute("name", "icon-check");
		setTimeout(() => { button.classList.remove("copied"); icon?.setAttribute("name", "icon-documents"); }, 1200);
	}

	#words(text) {
		return blocksOf(text).map((block) => {
			if (block.type === "pre") return html`<div class="code ${block.text.includes("\n") ? "" : "one"}"><pre><code>${block.text.split("\n", 1)[0]}<span class="copy-room" aria-hidden="true"></span>${block.text.slice(block.text.split("\n", 1)[0].length)}</code></pre><button type="button" class="copy" title=${this.#t("copy")}
				aria-label=${this.#t("copy")} @click=${(event) => this.#copy(event.currentTarget, block.text)}><uui-icon name="icon-documents"></uui-icon></button></div>`;
			if (block.type === "h") return html`<h4>${this.#line(block.text)}</h4>`;
			if (block.type === "ul") return html`<ul>${block.items.map((item) => html`<li>${this.#line(item)}</li>`)}</ul>`;
			if (block.type === "ol") return html`<ol>${block.items.map((item) => html`<li>${this.#line(item)}</li>`)}</ol>`;
			return html`<p>${block.lines.map((line, at) => html`${at ? html`<br>` : nothing}${this.#line(line)}`)}</p>`;
		});
	}

	// The steps between Claude's words: one line with how many, folded out to each. While Claude works, the one it is at
	#steps(row, working) {
		const open = this._opened.has(row.seq);
		const now = row.steps.at(-1);
		return html`<div class="steps ${open ? "open" : ""}">
			<button type="button" class="steps-line" aria-expanded=${open ? "true" : "false"} @click=${() => this.#fold(row.seq)}>
				${working ? html`<uui-loader-circle></uui-loader-circle>` : html`<uui-icon name="icon-check"></uui-icon>`}
				<span>${this.#t("steps", row.steps.length)}</span>
				${working && now ? html`<span class="step-now">${now.detail || now.name}</span>` : nothing}
				<uui-symbol-expand ?open=${open}></uui-symbol-expand>
			</button>
			${open ? html`<ol>${row.steps.map((step) => html`<li title=${step.problem.trim() || step.detail || step.name}>
				<uui-icon name=${STEP_ICONS[step.name] || "icon-wand"}></uui-icon><span>${step.detail || step.name}</span>
				${step.problem ? html`<small>${this.#t("notDone")}</small>` : nothing}</li>`)}</ol>` : nothing}
		</div>`;
	}

	#row(row, working) {
		if (row.type === "user") return html`<div class="user"><div class="bubble">${row.text}${row.refs.length ? html`<div class="refs">${row.refs.map((ref) => this.#chip(ref))}</div>` : nothing}</div></div>`;
		if (row.type === "text") return html`<div class="claude">${this.#words(row.text)}</div>`;
		if (row.type === "steps") return this.#steps(row, working);
		if (row.type === "error") return html`<p class="error"><uui-icon name="icon-alert"></uui-icon><span>${row.text}</span></p>`;
		return html`<p class="stopped">${this.#t("stopped")}</p>`;
	}

	// What a message points at: an image as a small picture that opens it, a file by its name and lines
	#chip(ref, index = -1) {
		const name = ref.image ? ref.label || this.#t("image") : ref.path.split("/").pop();
		const lines = !ref.from ? "" : this.#t("lines", ref.from, ref.to);
		const remove = index < 0 ? nothing : html`<button type="button" class="leave" title=${this.#t("leaveOut")} aria-label=${`${this.#t("leaveOut")}: ${name}`}
			@click=${() => this.#point(this._refs.filter((_, at) => at !== index))}><uui-icon name="icon-delete"></uui-icon></button>`;
		if (!ref.image) return html`<span class="ref" title=${ref.path + (lines ? " · " + lines : "")}><uui-icon name="icon-document"></uui-icon><span>${name}${lines ? html`<em>${lines}</em>` : nothing}</span>${remove}</span>`;
		const image = this.#image(ref.image);
		return html`<span class="ref picture"><button type="button" class="look" title=${name} @click=${() => this.#show(ref)}>
			${image ? html`<img src=${image} alt="">` : html`<uui-icon name="icon-picture"></uui-icon>`}<span>${name}</span></button>${remove}</span>`;
	}

	#picker() {
		const { path = "", items, view, loading, from, to } = this._pick;
		const parts = path ? path.split("/") : [];
		const crumb = (text, at) => html`<button type="button" ?disabled=${at === parts.length && !view} @click=${() => this.#folder(parts.slice(0, at).join("/"))}>${text}</button>`;
		return html`<div class="picker">
			<div class="picker-head">
				<nav aria-label=${this.#t("addFile")}><uui-icon name="icon-folder"></uui-icon>${crumb(this.#t("siteFolder"), 0)}${parts.map((part, index) => html`<i>/</i>${
					view && index === parts.length - 1 ? html`<strong>${part}</strong>` : crumb(part, index + 1)}`)}</nav>
				${view ? html`<uui-button look=${from ? "outline" : "primary"} class=${from ? "green" : "primary"} label=${this.#t("addWhole")} @click=${() => this.#addFile(true)}><uui-icon name="icon-document"></uui-icon> ${this.#t("addWhole")}</uui-button>
					${from ? html`<uui-button look="primary" class="primary" label=${this.#t("addLines", from, to)} @click=${() => this.#addFile(false)}><uui-icon name="icon-add"></uui-icon> ${this.#t("addLines", from, to)}</uui-button>` : nothing}` : nothing}
				<uui-button look="outline" class="back" label=${this.#t("back")} @click=${() => this.#back()}><uui-icon name="icon-arrow-left"></uui-icon> ${this.#t("back")}</uui-button>
			</div>
			${loading ? html`<div class="center"><uui-loader-circle></uui-loader-circle></div>` : view ? html`<p>${this.#t("markHint")}</p>${view}`
				: html`<div class="files">${items.length ? items.map((item) => html`<button type="button" class=${item.dir ? "dir" : ""}
					@click=${() => item.dir ? this.#folder([...parts, item.name].join("/")) : this.#file([...parts, item.name].join("/"))}>
					<uui-icon name=${item.dir ? "icon-folder" : "icon-document"}></uui-icon><span>${item.name}</span>
					${item.dir ? nothing : html`<small>${item.size < 1024 ? `${item.size} B` : `${Math.round(item.size / 1024)} KB`}</small>`}</button>`) : html`<p>${this.#t("noFiles")}</p>`}</div>`}
		</div>`;
	}

	#empty() {
		return html`<div class="empty"><span class="mark" aria-hidden="true"><uui-icon name="icon-wand"></uui-icon></span>
			<strong>${this.#t("emptyTitle")}</strong><p>${this.#t("emptyText")}</p>
			<div class="suggestions">${[1, 2, 3].map((each) => html`<button type="button" @click=${() => this.#suggest(this.#t("suggest" + each))}>${this.#t("suggest" + each)}</button>`)}</div></div>`;
	}

	#chats() {
		const any = this._events.length > 0;
		if (!any && !this._earlier.length) return nothing;
		return html`<div class="chats">
			<uui-button look="outline" label=${this.#t("chats")} aria-expanded=${this._menu ? "true" : "false"} ?disabled=${this._busy} @click=${() => { this._menu = !this._menu; }}>
				<uui-icon name="icon-time"></uui-icon> ${this.#t("chats")} <uui-symbol-expand ?open=${this._menu}></uui-symbol-expand></uui-button>
			${this._menu ? html`<div class="menu">
				${this._earlier.map((chat) => html`<div class="chat">
					<button type="button" class="open" title=${chat.title} @click=${() => this.#openEarlier(chat)}><span>${chat.title}</span><small>${this.#date(chat.at)}</small></button>
					<button type="button" class="remove" title=${this.#t("delete")} aria-label=${`${this.#t("delete")}: ${chat.title}`} @click=${() => this.#deleteEarlier(chat)}><uui-icon name="icon-trash"></uui-icon></button>
				</div>`)}
				${this._earlier.length ? nothing : html`<p>${this.#t("noEarlier")}</p>`}
				${any ? html`<button type="button" class="remove-this" @click=${() => this.#deleteThis()}><uui-icon name="icon-trash"></uui-icon>${this.#t("deleteThis")}</button>` : nothing}
			</div>` : nothing}
		</div>`;
	}

	// Claude is not installed or signed in on the server: that alone, with where it is done. No field that cannot be written in
	#notReady() {
		const why = this._installed ? "signedOut" : "missing";
		return html`<section class="card notice gate"><div class="empty"><span class="mark" aria-hidden="true"><uui-icon name=${this._installed ? "icon-key" : "icon-wand"}></uui-icon></span>
			<strong>${this.#t(why + "Title")}</strong><p>${this.#t(why + "Text")}</p>
			<uui-button look="outline" class="check" label=${this.#t("checkAgain")} @click=${() => this.#poll()}><uui-icon name="icon-refresh"></uui-icon> ${this.#t("checkAgain")}</uui-button></div></section>`;
	}

	#chat() {
		if (this._read && !this._ready && !this._busy) return this.#notReady();
		const rows = rowsOf(this._events);
		const says = this._lost ? this.#t("lost") : !this._read ? this.#t("opening") : this._busy ? this.#t("working") : this.#t("ready");
		const off = !this._read;
		const full = this._refs.length >= MAX_REFS;
		return html`<section class="card ${this._over ? "over" : ""}" @dragover=${this.#dragged} @dragleave=${this.#left} @drop=${this.#dropped}>
			<div class="bar">
				<span class="status ${this._lost ? "warn" : this._busy ? "busy" : ""}" role="status"><i aria-hidden="true"></i>${says}</span>
				${this._events.length ? html`<uui-button look="outline" class="green" label=${this.#t("new")} title=${this.#t("newHint")} ?disabled=${this._busy} @click=${() => this.#new()}>
					<uui-icon name="icon-add"></uui-icon> ${this.#t("new")}</uui-button>` : nothing}
				${this.#chats()}
			</div>
			${this._pick ? this.#picker() : html`<div class="messages" @scroll=${this.#scrolled}><div class="talk">
				${!this._read ? html`<div class="center"><uui-loader-circle></uui-loader-circle></div>` : rows.length ? rows.map((row, at) => this.#row(row, this._busy && at === rows.length - 1)) : this.#empty()}
				${this._busy && rows.at(-1)?.type !== "steps" ? html`<p class="thinking"><uui-loader-circle></uui-loader-circle>${this.#t("thinking")}</p>` : nothing}
			</div></div>`}
			<div class="compose"><div class="box ${off ? "off" : ""}">
				${this._refs.length || this._adding ? html`<div class="refs">${this._refs.map((ref, index) => this.#chip(ref, index))}
					${this._adding ? html`<span class="ref"><uui-loader-circle></uui-loader-circle><span>${this.#t("adding")}</span></span>` : nothing}</div>` : nothing}
				<textarea rows="3" maxlength="20000" aria-label=${this.#t("placeholder")} placeholder=${this.#t("placeholder")} .value=${this._text} ?disabled=${off || this._sending}
					@input=${(event) => this.#write(event.target.value)} @keydown=${this.#key} @paste=${this.#pasted}></textarea>
				<div class="send">
					${this._state.images ? html`<input type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple hidden @change=${(event) => { this.#addImages(event.target.files); event.target.value = ""; }}>
						<uui-button look="outline" class="green" label=${this.#t("addImage")} title=${this.#t("addImageHint")} ?disabled=${off || full} @click=${() => this.#choose()}><uui-icon name="icon-picture"></uui-icon> ${this.#t("image")}</uui-button>` : nothing}
					${this._state.files ? html`<uui-button look="outline" class="green" label=${this.#t("addFile")} title=${this.#t("addFileHint")} ?disabled=${off || full || Boolean(this._pick)} @click=${() => this.#folder()}><uui-icon name="icon-document"></uui-icon> ${this.#t("file")}</uui-button>` : nothing}
					<small>${this.#t("keys")}</small>
					${this._busy ? html`<uui-button look="outline" class="red" label=${this.#t("stop")} .state=${this._stopping ? "waiting" : undefined} ?disabled=${this._stopping} @click=${() => this.#stop()}><uui-icon name="icon-stop"></uui-icon> ${this.#t("stop")}</uui-button>`
						: html`<uui-button look="primary" class="primary" label=${this.#t("send")} .state=${this._sending ? "waiting" : undefined} ?disabled=${off || this._sending || this._adding > 0 || !this._text.trim()} @click=${() => this.#send()}>
							<uui-icon name="icon-paper-plane"></uui-icon> ${this.#t("send")}</uui-button>`}
				</div></div></div>
			${this._over ? html`<div class="drop"><uui-icon name="icon-picture"></uui-icon><strong>${this.#t("drop")}</strong></div>` : nothing}
			${this._shown ? html`<dialog aria-label=${this._shown.label || this.#t("image")} @close=${() => { this._shown = null; }} @click=${(event) => event.currentTarget.close()}><img src=${this.#image(this._shown.image)} alt=${this._shown.label || ""}></dialog>` : nothing}
		</section>`;
	}

	#notice(icon, title, text) {
		return html`<section class="card notice"><uui-icon name=${icon}></uui-icon><div><strong>${title}</strong><p>${text}</p></div></section>`;
	}

	render() {
		const state = this._state;
		return html`<div class="page">
			<header><h2>Harbor AI</h2><p>${this.#t("intro")}</p></header>
			${!state ? html`<uui-loader-bar></uui-loader-bar>` : state.available ? this.#chat()
				: state.reachable === false ? this.#notice("icon-wifi", this.localize.term("vnsHarbor_unreachableTitle"), this.localize.term("vnsHarbor_unreachableText"))
				: this.#notice("icon-lock", this.#t("overTitle"), this.#t("overText"))}
			<footer class="powered"><a href="https://vns.dk" target="_blank" rel="noopener">
				<img src="/App_Plugins/VNS.Harbor/vns-logo.png" width="30" height="21" alt="VNS - vital new software"><span>Powered by VNS</span></a></footer>
		</div>`;
	}

	static styles = css`
		:host { display: block; padding: var(--uui-size-layout-1); --vns-green: #1f883d; --vns-red: #cf222e; --vns-blue: #0969da; --vns-ai: #7c4ddb; }
		.page { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--uui-size-space-5); }
		header h2 { margin: 0 0 4px; font-size: 1.4rem; }
		header p { margin: 0; color: var(--uui-color-text-alt); }
		.card { background: var(--uui-color-surface); border: 1px solid var(--uui-color-border); border-radius: calc(var(--uui-border-radius) * 2);
			box-shadow: var(--uui-shadow-depth-1); min-width: 0; }
		/* As tall as the window leaves it, so the field to write in is always in view */
		section.card:not(.notice) { display: flex; flex-direction: column; height: max(440px, calc(100dvh - 300px)); }
		.bar { display: flex; align-items: center; gap: 8px; padding: 12px 16px; border-bottom: 1px solid var(--uui-color-border); font-size: 14px; }
		.status { display: flex; align-items: center; gap: 9px; flex: 1; min-width: 0; font-size: 13px; line-height: 18px; color: var(--uui-color-text-alt); }
		.status i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--vns-green); }
		.status.busy i { background: var(--vns-ai); animation: pulse 1.4s ease-in-out infinite; }
		.status.warn i { background: #c98a00; }
		@keyframes pulse { 50% { opacity: .25; } }
		uui-button { font-size: 14px; }
		uui-button uui-icon { margin-right: 4px; }
		uui-button.green { --uui-button-contrast: var(--vns-green); --uui-button-contrast-hover: var(--vns-green); --uui-button-border-color: color-mix(in srgb, var(--vns-green) 45%, transparent); }
		uui-button.back { --uui-button-contrast: var(--uui-color-text-alt); --uui-button-contrast-hover: var(--uui-color-text); --uui-button-border-color: var(--uui-color-border-standalone, var(--uui-color-border)); }
		uui-button[disabled] { opacity: .45; }
		uui-button.red { --uui-button-contrast: var(--vns-red); --uui-button-contrast-hover: var(--vns-red); --uui-button-border-color: color-mix(in srgb, var(--vns-red) 45%, transparent); }
		uui-button.primary { --uui-button-background-color: var(--vns-green); --uui-button-background-color-hover: #1a7f37; --uui-button-contrast: #fff; --uui-button-contrast-hover: #fff;
			--uui-button-background-color-disabled: var(--uui-color-surface-alt); --uui-button-contrast-disabled: var(--uui-color-disabled-contrast); --uui-button-border-color-disabled: var(--uui-color-border); }
		.messages { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; scrollbar-color: #8c8c96 var(--uui-color-surface-alt); }
		/* The words no wider than they are read well, in the middle of the full width */
		.talk { box-sizing: border-box; display: flex; flex-direction: column; gap: 14px; max-width: 900px; min-height: 100%; margin: 0 auto; padding: 22px 20px; font-size: 14px; line-height: 22px; }
		.center, .empty { margin: auto; }
		.empty { display: grid; justify-items: center; gap: 6px; max-width: 560px; text-align: center; }
		.empty .mark { display: grid; place-items: center; width: 48px; height: 48px; margin-bottom: 6px; border-radius: 14px; color: #fff; font-size: 21px;
			background: linear-gradient(135deg, #6c7bff, #8b5cf6 55%, #c084fc); box-shadow: 0 6px 18px rgba(124, 77, 219, .28); }
		section.card.gate { display: grid; padding: 56px 24px; }
		.gate uui-button { margin-top: 14px; }
		uui-button.check { --vns-teal: #0f766e; --uui-button-contrast: var(--vns-teal); --uui-button-contrast-hover: var(--vns-teal); --uui-button-border-color: color-mix(in srgb, var(--vns-teal) 45%, transparent); }
		.empty strong { font-size: 16px; line-height: 24px; }
		.empty p { margin: 0; color: var(--uui-color-text-alt); }
		.suggestions { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 14px; }
		.suggestions button { padding: 7px 13px; border: 1px solid var(--uui-color-border); border-radius: 999px; background: var(--uui-color-surface); color: inherit; font: inherit; font-size: 13px;
			line-height: 18px; cursor: pointer; transition: border-color .15s, background .15s; }
		.suggestions button:hover { border-color: var(--vns-ai); background: color-mix(in srgb, var(--vns-ai) 7%, transparent); }
		.user { display: flex; justify-content: flex-end; }
		.bubble { max-width: 80%; box-sizing: border-box; padding: 9px 14px; border-radius: 14px 14px 4px 14px; background: color-mix(in srgb, var(--vns-ai) 11%, var(--uui-color-surface));
			white-space: pre-wrap; overflow-wrap: anywhere; }
		.refs { display: flex; flex-wrap: wrap; gap: 6px; min-width: 0; }
		.bubble .refs { margin-top: 8px; white-space: normal; }
		.box .refs { padding: 10px 12px 0; }
		.ref { display: inline-flex; align-items: center; gap: 7px; max-width: min(280px, 100%); min-width: 0; height: 36px; box-sizing: border-box; padding: 0 10px; border: 1px solid color-mix(in srgb, var(--vns-blue) 32%, transparent); border-radius: 10px;
			background: color-mix(in srgb, var(--vns-blue) 6%, var(--uui-color-surface)); font-size: 12.5px; line-height: 18px; }
		.ref > uui-icon, .look > uui-icon { flex: none; color: var(--vns-blue); font-size: 13px; }
		.ref span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.ref em { margin-left: 6px; color: var(--uui-color-text-alt); font-style: normal; }
		.ref:has(.leave) { padding-right: 4px; }
		.ref button { border: 0; background: none; color: inherit; font: inherit; cursor: pointer; }
		.picture { padding: 0 4px; }
		.look { display: flex; align-items: center; gap: 8px; min-width: 0; height: 100%; padding: 0 6px 0 0; }
		.look img { flex: none; width: 28px; height: 28px; border-radius: 7px; object-fit: cover; }
		.look > uui-icon { width: 28px; text-align: center; }
		.look:hover span { text-decoration: underline; }
		.leave { flex: none; display: grid; place-items: center; width: 20px; height: 20px; padding: 0; border-radius: 50%; font-size: 10px; }
		.leave:hover { background: color-mix(in srgb, var(--vns-red) 12%, transparent); color: var(--vns-red); }
		section.card.over { position: relative; border-color: var(--vns-ai); }
		.drop { position: absolute; inset: 0; z-index: 6; display: grid; place-content: center; justify-items: center; gap: 8px; border-radius: inherit; pointer-events: none; color: var(--vns-ai);
			background: color-mix(in srgb, var(--uui-color-surface) 88%, transparent); outline: 2px dashed var(--vns-ai); outline-offset: -12px; font-size: 15px; }
		.drop uui-icon { font-size: 30px; }
		dialog { outline: 0; max-width: min(1200px, 92vw); max-height: 90vh; padding: 0; border: 0; border-radius: 12px; background: none; overflow: hidden; box-shadow: 0 20px 60px rgba(0, 0, 0, .4); cursor: zoom-out; }
		dialog::backdrop { background: rgba(15, 15, 25, .65); }
		dialog img { display: block; max-width: 100%; max-height: 90vh; background: #fff; }
		.picker { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; padding: 14px 20px; }
		.picker-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
		.picker nav { display: flex; align-items: center; flex: 1; min-width: 180px; flex-wrap: wrap; font-size: 13.5px; line-height: 20px; }
		.picker nav uui-icon { margin-right: 6px; color: var(--vns-blue); }
		.picker nav i { color: var(--uui-color-text-alt); font-style: normal; }
		.picker nav button { padding: 2px 5px; border: 0; border-radius: 5px; background: none; color: var(--vns-blue); font: inherit; cursor: pointer; }
		.picker nav button:hover:not(:disabled) { background: color-mix(in srgb, var(--vns-blue) 9%, transparent); }
		.picker nav button:disabled { color: inherit; font-weight: 700; cursor: default; }
		.picker nav strong { padding: 2px 5px; overflow-wrap: anywhere; }
		.picker p { margin: 0; color: var(--uui-color-text-alt); font-size: 13px; }
		.files, .lines { flex: 1; min-height: 0; overflow: auto; border: 1px solid var(--uui-color-border); border-radius: 10px; scrollbar-width: thin; }
		.files p { padding: 14px; }
		.files button { display: flex; align-items: center; gap: 10px; width: 100%; padding: 8px 13px; border: 0; border-bottom: 1px solid var(--uui-color-border); background: none; color: inherit; font: inherit; font-size: 14px; line-height: 20px; text-align: left; cursor: pointer; }
		.files button:last-child { border-bottom: 0; }
		.files button:hover { background: var(--uui-color-surface-emphasis); }
		.files button uui-icon { flex: none; color: var(--uui-color-text-alt); }
		.files button.dir uui-icon { color: var(--vns-blue); }
		.files button span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.files button small { flex: none; color: var(--uui-color-text-alt); font-size: 12px; }
		.lines { padding: 6px 0; background: var(--uui-color-surface-alt); cursor: pointer; user-select: none; }
		.line { display: flex; width: max-content; min-width: 100%; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; line-height: 20px; }
		.line:hover { background: color-mix(in srgb, var(--vns-ai) 7%, transparent); }
		.line.marked { background: color-mix(in srgb, var(--vns-ai) 18%, transparent); }
		.line i { flex: none; width: 46px; box-sizing: border-box; padding-right: 10px; color: var(--uui-color-text-alt); font-style: normal; text-align: right; }
		.line code { padding: 0 14px 0 4px; border-radius: 0; background: none; font-size: inherit; white-space: pre; tab-size: 4; }
		.claude { min-width: 0; overflow-wrap: anywhere; }
		.claude > :first-child { margin-top: 0; }
		.claude > :last-child { margin-bottom: 0; }
		.claude p, .claude ul, .claude ol { margin: 0 0 10px; }
		.claude ul, .claude ol { padding-left: 22px; }
		.claude li + li { margin-top: 3px; }
		.claude h4 { margin: 14px 0 6px; font-size: 15px; line-height: 22px; }
		.claude a { color: var(--uui-color-interactive); }
		code { padding: 1px 5px; border-radius: 5px; background: var(--uui-color-surface-alt); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; }
		pre { margin: 0 0 10px; padding: 12px 14px; border: 1px solid var(--uui-color-border); border-radius: 8px; background: var(--uui-color-surface-alt); overflow-x: auto; line-height: 19px; }
		/* A grid: as a plain block, Safari at times left the scrollbar out of its height, and it lay over the words under it */
		.code { position: relative; display: grid; grid-template-columns: minmax(0, 1fr); min-width: 0; margin: 0 0 10px; }
		.code pre { margin: 0; scrollbar-width: thin; }
		/* Room for the button after the first line alone, which it is beside: the other lines have the whole width */
		.copy-room { display: inline-block; width: 34px; }
		.copy { position: absolute; top: 7px; right: 7px; display: grid; place-items: center; width: 28px; height: 26px; padding: 0; border: 1px solid var(--uui-color-border); border-radius: 7px;
			background: var(--uui-color-surface); color: var(--uui-color-text-alt); font-size: 14px; cursor: pointer; transition: color .15s, border-color .15s; }
		/* One line alone: in the middle of its box */
		.code.one .copy { top: 0; bottom: 0; margin-block: auto; }
		.copy:hover { border-color: var(--uui-color-border-emphasis); color: var(--uui-color-text); }
		.copy.copied { border-color: var(--vns-green); color: var(--vns-green); }
		pre code { padding: 0; background: none; white-space: pre; }
		.steps { min-width: 0; color: var(--uui-color-text-alt); font-size: 13px; line-height: 18px; }
		.steps-line { display: inline-flex; align-items: center; gap: 8px; max-width: 100%; box-sizing: border-box; padding: 5px 11px; border: 1px solid var(--uui-color-border); border-radius: 999px;
			background: none; color: inherit; font: inherit; cursor: pointer; transition: background .15s; }
		.steps-line:hover { background: var(--uui-color-surface-emphasis); }
		.steps-line > * { flex: none; }
		.steps-line > uui-icon { color: var(--vns-green); font-size: 12px; }
		.steps-line .step-now { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; opacity: .75; }
		uui-loader-circle { font-size: 14px; color: var(--vns-ai); }
		.steps ol { list-style: none; margin: 8px 0 0; padding: 4px 0 4px 14px; border-left: 2px solid var(--uui-color-border); display: grid; gap: 4px; }
		.steps li { display: flex; align-items: center; gap: 8px; min-width: 0; }
		.steps li uui-icon { flex: none; font-size: 13px; }
		.steps li span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
		.steps li small { flex: none; padding: 0 8px; border-radius: 999px; background: #fff4dc; color: #7a4f00; font-size: 11px; font-weight: 700; }
		.thinking { display: flex; align-items: center; gap: 9px; margin: 0; color: var(--uui-color-text-alt); font-size: 13px; }
		.stopped { margin: 0; color: var(--uui-color-text-alt); font-size: 13px; }
		.error { display: flex; gap: 10px; align-items: flex-start; margin: 0; padding: 10px 14px; border: 1px solid color-mix(in srgb, var(--vns-red) 35%, transparent); border-radius: 8px;
			background: color-mix(in srgb, var(--vns-red) 6%, transparent); color: var(--vns-red); overflow-wrap: anywhere; }
		.error span { min-width: 0; }
		.error uui-icon { flex: none; margin-top: 4px; }
		.compose { padding: 12px 20px 16px; border-top: 1px solid var(--uui-color-border); }
		.box { box-sizing: border-box; max-width: 900px; margin: 0 auto; border: 1px solid var(--uui-color-border-standalone, var(--uui-color-border)); border-radius: 12px; background: var(--uui-color-surface); transition: border-color .15s, box-shadow .15s; }
		.box:focus-within { border-color: var(--vns-ai); box-shadow: 0 0 0 3px color-mix(in srgb, var(--vns-ai) 15%, transparent); }
		.box.off { background: var(--uui-color-surface-alt); }
		textarea { display: block; width: 100%; height: 76px; box-sizing: border-box; padding: 12px 14px 4px; border: 0; outline: 0; background: none; resize: none; color: inherit; font: inherit; font-size: 14px; line-height: 21px; }
		.send { display: flex; align-items: center; gap: 8px; padding: 4px 8px 8px 10px; }
		.send small { flex: 1; min-width: 0; padding-left: 4px; color: var(--uui-color-text-alt); font-size: 12px; line-height: 16px; }
		.chats { position: relative; }
		.menu { position: absolute; z-index: 5; top: calc(100% + 6px); right: 0; width: min(380px, calc(100vw - 48px)); max-height: 360px; overflow-y: auto; box-sizing: border-box; padding: 6px;
			border: 1px solid var(--uui-color-border); border-radius: 10px; background: var(--uui-color-surface); box-shadow: var(--uui-shadow-depth-3); }
		.menu p { margin: 0; padding: 10px; color: var(--uui-color-text-alt); font-size: 13px; }
		.menu button { border: 0; border-radius: 7px; background: none; color: inherit; font: inherit; cursor: pointer; }
		.chat { display: flex; align-items: center; gap: 2px; }
		.chat .open { flex: 1; min-width: 0; display: grid; padding: 7px 10px; text-align: left; font-size: 14px; line-height: 20px; }
		.chat .open span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.chat .open small { color: var(--uui-color-text-alt); font-size: 12px; line-height: 16px; }
		.menu .open:hover { background: var(--uui-color-surface-emphasis); }
		.menu .remove { flex: none; width: 34px; height: 34px; color: var(--uui-color-text-alt); }
		.menu .remove:hover, .menu .remove-this:hover { background: color-mix(in srgb, var(--vns-red) 9%, transparent); color: var(--vns-red); }
		.menu .remove-this { display: flex; align-items: center; gap: 9px; width: 100%; margin-top: 4px; padding: 9px 10px; color: var(--vns-red); font-size: 13px; text-align: left; }
		.notice { display: flex; gap: 14px; align-items: flex-start; padding: var(--uui-size-space-5); font-size: 14px; line-height: 21px; }
		.notice > uui-icon { font-size: 22px; color: var(--uui-color-text-alt); }
		.notice p { margin: 2px 0 0; color: var(--uui-color-text-alt); }
		.powered { display: flex; justify-content: center; }
		.powered a { display: inline-flex; align-items: center; gap: 8px; color: var(--uui-color-text-alt); font-size: 12px; font-weight: 600; text-decoration: none; opacity: .6; transition: opacity .2s; }
		.powered a:hover { opacity: 1; }
		.powered img { display: block; width: 30px; height: auto; filter: brightness(0); opacity: .7; }
		button:focus-visible { outline: 2px solid var(--vns-ai); outline-offset: 2px; }
		@media (max-width: 720px) {
			:host { padding: var(--uui-size-space-4); }
			section.card:not(.notice) { height: max(420px, calc(100dvh - 260px)); }
			.bar { flex-wrap: wrap; padding: 10px 12px; }
			.status { flex-basis: 100%; }
			.talk { padding: 16px 12px; }
			.bubble { max-width: 92%; }
			.compose { padding: 10px 12px 12px; }
			.menu { right: auto; left: 0; }
			.picker { padding: 12px; }
			/* A phone has neither Shift nor room for it */
			.send small { visibility: hidden; height: 0; }
		}
		@media (prefers-reduced-motion: reduce) { .status.busy i { animation: none; } }
	`;
}

if (!customElements.get("vns-harbor-ai")) customElements.define("vns-harbor-ai", VnsHarborAi);
