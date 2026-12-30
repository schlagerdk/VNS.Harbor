// A SQLite file in an editor of its own (lib/sqlite_editor.py): opened from Files, or from a site's Database row, here or
// on the Linux server its environment is on. Its tables at the left; the chosen one's rows, structure, and SQL.
// Built of what the SQL page has: its tabs, its table of rows, its table designer (openTableDesigner in app.js)
const sqliteDialog = $("#dlg-sqlite");
const SQLITE_PAGE = 100;
// What is open: {url, path, name, tables, locked, table, tab, view: {sort, descending, search, offset}, script}
let sqlite = null;

const sqliteCall = (op, data = {}, file = sqlite) => api(file.url, { json: { path: file.path, op, ...data } });
const sqliteNumber = (value) => value !== null && typeof value === "object" && "n" in value;
const sqliteBlob = (value) => value !== null && typeof value === "object" && "b" in value;
// A value as it is read in a cell: NULL, a number, a text (its start when it is long), a blob by its size
function sqliteText(value) {
	if (value === null) return "NULL";
	if (typeof value === "string") return value;
	if ("n" in value) return value.n;
	if ("b" in value) return `BLOB · ${sizeText(value.b)}`;
	return value.s + "…";
}
const sqliteQuote = (name) => '"' + name.replaceAll('"', '""') + '"';
const sqliteCount = (number, word) => `${Number(number).toLocaleString("en-GB")} ${word}${number === 1 ? "" : "s"}`;

// file: {url: the server's sqlite call for it, path, name, about: where it is, note: a line at the foot, changed: called when
// it closes after a change}
async function openSqlite(file) {
	// The server it is on is settled as it opens, whatever is clicked meanwhile
	const opened = { tab: "data", script: "", table: null, view: {}, ...file, url: apiPath(file.url) };
	Object.assign(opened, await sqliteCall("open", {}, opened));
	sqlite = opened;
	$("#sqlite-title").textContent = file.name;
	$("#sqlite-note").textContent = file.note || "";
	$("#sqlite-note").hidden = !file.note;
	sqlite.table = (sqlite.tables.find((table) => table.type === "table" && table.rows) || sqlite.tables[0])?.name || null;
	if (!sqliteDialog.open) sqliteDialog.showModal();
	await drawSqlite();
}
// Open… beside a site's SQLite file on its card
function sqliteOpen(site, env, path) {
	const open = el("button", { type: "button", className: "meta-action db-open desktop-only", title: "See and change its tables, rows and structure",
		onclick: () => run(() => busyClick(open, () => openSiteSqlite(site, env, path))) }, svgIcon("database"), "Open…");
	return open;
}
// Where the server's sqlite call for the folder a site runs from is
const siteSqliteUrl = (site, env) => env.mode === "remote" ? remoteFsBase(remoteRef(site, env)) + "sqlite"
	: "/api/site-fs/" + (env.publish_path || env.path).split("/").map(encodeURIComponent).join("/") + "/sqlite";
// New database… on a site's card: an empty SQLite file of its own, where a publish leaves it alone, open at once for its tables
function sqliteNew(site, env) {
	return el("button", { type: "button", className: "meta-action desktop-only", title: "An empty SQLite database for the site's own code",
		onclick: () => run(async () => {
			const name = await ask({ title: "New database", message: "An empty SQLite database for the site's own code, in its data folder.", placeholder: "Orders.db", ok: "Create",
				filter: (text) => text.replace(/[^A-Za-z0-9._-]/g, ""), valid: (value) => /^[A-Za-z0-9]/.test(value.trim()) });
			if (!name) return;
			const made = await api(siteSqliteUrl(site, env), { json: { path: "", op: "create", name: name.trim() } });
			await openSiteSqlite(site, env, made.path);
			await loadSites();
		}) }, svgIcon("plus"), "New database…");
}
// Copy to SQL Server… beside one of the site's own (an administrator's): into a new database on a server, by Convert's own
// dialog. The file and the site stay as they are; the connection string its code then needs is shown when it is done
function sqliteCopy(site, env, path) {
	const name = path.split("/").pop(), remote = env.mode === "remote";
	const copy = el("button", { type: "button", className: "meta-action db-move desktop-only", title: "Copy it to a new database on Microsoft SQL Server or PostgreSQL",
		onclick: () => run(() => busyClick(copy, async () => {
			const server = site.harbor_server || "";
			const found = await api(viaPath(server, "/api/convert/connections"));
			convertConnectionsOf[server] = found.connections;
			const item = { engine: "sqlite", convertible: true, file: path, unit: name, site: site.name, label: env.environment || env.label, where: remote ? serverNameOf(env.host) || env.host : "" };
			item.copy = async ({ connection, database, login, password }) => {
				// This server's own SQL Server (localhost here) is reached from the environment's server by this server's address
				const own = LOCAL_DATABASE_HOSTS.includes(String(connection.host).toLowerCase());
				const address = remote && own ? (await api(viaPath(server, `/api/convert/address?${new URLSearchParams({ site: site.name, target: envKeyOf(env) })}`))).address : "";
				const t = await openTask({ kind: "sqlite_copy", site: site.name, path, ...(remote ? { target: envKeyOf(env) } : { root: env.publish_path || env.path }), connection: connection.id, database, login, password }, { server });
				if (t) t.afterTask = () => {
					if (t.taskState !== "failed") openConnectionString({ name: database }, { connection: { ...connection, host: address || connection.host }, login, password, python: site.kind === "python",
						note: `Put it in the site's code in place of ${name}, with the driver for ${DATABASE_ENGINES[engineOf(connection)]}. Then Delete… removes the file.` });
				};
			};
			askConvert(item, convertTargets(item, found.connections));
		})) }, svgIcon("copy"), "Copy to SQL Server…");
	return copy;
}
// Delete… (its icon is decorate's, by its label) beside one of the site's own: its name typed first, as with every other database
function sqliteDelete(site, env, path) {
	const name = path.split("/").pop();
	return el("button", { type: "button", className: "meta-action db-delete desktop-only", textContent: "Delete…", title: "Delete the database and all that is in it",
		onclick: () => run(async () => {
			if (!(await ask({ title: `Delete ${name}?`, message: `The database and all that is in it is gone at once, and code that uses it fails. Type ${name} to confirm.`, match: name, danger: true, ok: "Delete" }))) return;
			await api(siteSqliteUrl(site, env), { json: { path, op: "remove" } });
			toast(`${name} deleted`);
			await loadSites();
		}) });
}
// path: in the folder the site runs from: the database it runs on, or one of its own beside it
function openSiteSqlite(site, env, path) {
	const note = path !== env.database_file ? `The site's own database, ${path} in the folder it runs from: a change is there at once.`
		: "The site runs on this database: a change is there at once." + (site.kind === "umbraco" ? " Umbraco keeps some of it in memory, so restart the site to see it there." : "");
	return openSqlite({ url: siteSqliteUrl(site, env), path, name: path.split("/").pop(), about: bindingLabel(env) || site.name, note });
}

const sqliteTable = () => sqlite.tables.find((table) => table.name === sqlite.table) || null;
async function drawSqlite() {
	const count = sqlite.tables.filter((table) => table.type === "table").length;
	$("#sqlite-about").textContent = [sqlite.about, sizeText(sqlite.size), sqliteCount(count, "table")].filter(Boolean).join(" · ");
	$("#sqlite-locked").hidden = !sqlite.locked;
	drawSqliteTables();
	await drawSqliteTab();
}
// Read again after a change, or with Refresh; table: the one to show, when it is another
async function refreshSqlite(table = sqlite.table) {
	const file = sqlite;
	const found = await sqliteCall("open");
	if (sqlite !== file) return;
	Object.assign(sqlite, found);
	if (table !== sqlite.table) sqlite.view = {};
	sqlite.table = sqlite.tables.some((item) => item.name === table) ? table : sqlite.tables[0]?.name || null;
	await drawSqlite();
}

function drawSqliteTables() {
	const list = el("ul", { className: "sqlite-table-list" }, ...sqlite.tables.map((table) => {
		const item = el("li", {}, el("button", { type: "button", className: "sqlite-table", title: table.name, ariaCurrent: String(table.name === sqlite.table), onclick: () => run(async () => {
			if (sqlite.table !== table.name) sqlite.view = {};
			sqlite.table = table.name;
			for (const button of list.querySelectorAll("button")) button.ariaCurrent = String(button.title === table.name);
			// Another table chosen while SQL is written: its rows, the script kept
			if (sqlite.tab === "sql") sqlite.tab = "data";
			await drawSqliteTab();
		}) }, svgIcon(table.type === "view" ? "eye" : "rows"), el("span", { className: "sql-table-name", textContent: table.name }),
		el("span", { className: "sql-table-meta muted", textContent: table.type === "view" ? "view" : table.rows === null ? "" : Number(table.rows).toLocaleString("en-GB") })));
		item.dataset.search = table.name;
		return item;
	}));
	const filter = grantSearch(list, "Filter tables…", "li");
	filter.classList.add("sql-tables-filter");
	$("#sqlite-tables").replaceChildren(filter, ...(sqlite.tables.length ? [list] : [el("p", { className: "muted sqlite-none", textContent: "No tables yet." })]), filter.empty,
		...(sqlite.locked ? [] : [el("button", { type: "button", className: "access-add", onclick: () => run(() => designSqlite()) }, svgIcon("plus"), "New table")]));
	filter.reset(true);
}

async function drawSqliteTab() {
	for (const button of $("#sqlite-tabs").querySelectorAll("button")) {
		button.setAttribute("aria-selected", String(button.dataset.tab === sqlite.tab));
		button.hidden = button.dataset.tab !== "sql" && !sqlite.table;
	}
	if (!sqlite.table && sqlite.tab !== "sql") {
		$("#sqlite-tools").replaceChildren();
		$("#sqlite-content").replaceChildren(el("p", { className: "empty", textContent: sqlite.locked ? "The database has no tables." : "The database has no tables yet. New table makes the first." }));
		return;
	}
	await { data: drawSqliteData, structure: drawSqliteStructure, sql: drawSqliteSql }[sqlite.tab]();
}
// What is read for a tab, dropped when another is shown before it comes
let sqliteReading = 0;
async function sqliteRead(op, data) {
	const reading = ++sqliteReading;
	const timer = setTimeout(() => { if (reading === sqliteReading) $("#sqlite-content").replaceChildren(el("div", { className: "sql-query-reading" }, loadingState("Reading…"))); }, 250);
	try {
		const found = await sqliteCall(op, data);
		return reading === sqliteReading ? found : null;
	} catch (error) {
		if (reading !== sqliteReading) return null;
		$("#sqlite-content").replaceChildren(el("pre", { className: "sqlite-error", textContent: error.message }));
		return null;
	} finally { clearTimeout(timer); }
}

// ---- rows, as the SQL page's query window shows them. rows: {sort(column), edit(index), remove(index)} where they can be used
function sqliteGrid(columns, rows, { view = null, edit = null, remove = null } = {}) {
	const numeric = columns.map((_, index) => rows.some((row) => sqliteNumber(row[index])) && rows.every((row) => row[index] === null || sqliteNumber(row[index])));
	const fits = columns.map((column, index) => sqlColumnFits(column, rows.map((row) => sqliteText(row[index])), numeric[index]));
	if (!fits.includes(false)) fits[fits.length - 1] = false;
	const tool = (icon, tone, title, onclick) => {
		const button = el("button", { type: "button", className: "icon-action sql-row-action", title, ariaLabel: title, onclick }, svgIcon(icon));
		button.dataset.tone = tone;
		return el("td", { className: "sql-row-tools" }, button);
	};
	const heading = (column, index) => {
		const className = [numeric[index] ? "num" : "", fits[index] ? "sql-fit" : "sql-grow"].join(" ").trim();
		if (!view) return el("th", { textContent: column || "(no name)", className });
		const sorted = view.sort === column;
		return el("th", { className: className + (sorted ? " sorted" : ""), ariaSort: !sorted ? "none" : view.descending ? "descending" : "ascending" },
			el("button", { type: "button", className: "sql-sort" + (sorted && view.descending ? " descending" : ""), title: `Sort by ${column}`, onclick: () => run(async () => {
				Object.assign(view, { sort: column, descending: sorted && !view.descending, offset: 0 });
				await drawSqliteRows();
			}) }, el("span", { textContent: column }), svgIcon("chevron")));
	};
	return el("div", { className: "sql-result-scroll" }, el("table", { className: "sql-result-table" + (edit ? " with-row-actions" : "") },
		el("thead", {}, el("tr", {}, ...(edit ? [el("th", { className: "sql-row-tools", ariaLabel: "Edit" })] : []), ...columns.map(heading), ...(remove ? [el("th", { className: "sql-row-tools", ariaLabel: "Delete" })] : []))),
		el("tbody", {}, ...rows.map((row, at) => el("tr", edit ? { ondblclick: () => run(() => edit(at)) } : {},
			...(edit ? [tool("pencil", "amber", "Edit this row", () => run(() => edit(at)))] : []),
			...row.map((value, index) => {
				const text = sqliteText(value);
				return el("td", { textContent: text, title: text.length > 60 ? text : "", className: (value === null || sqliteBlob(value) ? "sql-null " : "") + (numeric[index] ? "num" : "") });
			}),
			...(remove ? [tool("trash", "red", "Delete this row", () => run(() => remove(at)))] : []))))));
}

async function drawSqliteData() {
	const search = el("input", { type: "search", className: "grant-search", placeholder: "Search the rows…", value: sqlite.view.search || "", autocomplete: "off", spellcheck: false, ariaLabel: "Search the rows" });
	let timer = null;
	const find = () => {
		clearTimeout(timer);
		if ((sqlite.view.search || "") === search.value.trim()) return;
		Object.assign(sqlite.view, { search: search.value.trim(), offset: 0 });
		run(drawSqliteRows);
	};
	search.oninput = () => { clearTimeout(timer); timer = setTimeout(() => { if (search.isConnected) find(); }, 300); };
	search.onkeydown = (event) => {
		if (event.key === "Enter") { event.preventDefault(); find(); }
		// Escape empties the search first; only an empty one lets the dialog close
		if (event.key === "Escape" && search.value) { event.preventDefault(); event.stopPropagation(); search.value = ""; find(); }
	};
	const add = tonedButton("Add row", "plus", "green", () => run(() => editSqliteRow(null)));
	add.classList.add("toned-action");
	$("#sqlite-tools").replaceChildren(el("div", { className: "sql-tables-filter sqlite-search" }, svgIcon("search"), search),
		...(sqlite.locked || sqliteTable()?.type === "view" ? [] : [add]));
	await drawSqliteRows();
}
async function drawSqliteRows() {
	const view = sqlite.view;
	const found = await sqliteRead("rows", { table: sqlite.table, limit: SQLITE_PAGE, offset: view.offset || 0, sort: view.sort || null, descending: Boolean(view.descending), search: view.search || "" });
	if (!found) return;
	// The last row of the last page deleted: the page before it
	if (!found.rows.length && found.offset && found.total) {
		view.offset = Math.floor((found.total - 1) / SQLITE_PAGE) * SQLITE_PAGE;
		return drawSqliteRows();
	}
	const editable = found.editable && !sqlite.locked;
	const turn = (icon, title, offset, off) => el("button", { type: "button", className: "icon-action", title, ariaLabel: title, disabled: off, onclick: () => run(async () => { view.offset = offset; await drawSqliteRows(); }) }, svgIcon(icon));
	const last = found.offset + found.rows.length;
	const pages = found.total > SQLITE_PAGE ? [el("span", { className: "sqlite-pages" }, turn("arrow-left", "The rows before", Math.max(0, found.offset - SQLITE_PAGE), !found.offset),
		turn("arrow-right", "The next rows", found.offset + SQLITE_PAGE, last >= found.total))] : [];
	const said = !found.total ? (view.search ? "No row holds that" : "No rows yet") : found.total > SQLITE_PAGE ? `${(found.offset + 1).toLocaleString("en-GB")}–${last.toLocaleString("en-GB")} of ${sqliteCount(found.total, "row")}` : sqliteCount(found.total, "row");
	const values = found.rows.map((row) => row.values);
	$("#sqlite-content").replaceChildren(el("section", { className: "sql-result" }, el("div", { className: "sql-result-count" }, el("span", { textContent: said }), ...pages),
		sqliteGrid(found.columns, values, { view, ...(editable ? { edit: (at) => editSqliteRow(found.rows[at].key), remove: async (at) => {
			const name = `${found.columns[0]} ${sqliteText(values[at][0]).slice(0, 60)}`;
			if (!(await ask({ title: "Delete the row?", message: `The row with ${name} goes from ${sqlite.table}, with the rows in other tables made to go with it.`, input: false, danger: true, ok: "Delete row" }))) return;
			await sqliteCall("delete", { table: sqlite.table, key: found.rows[at].key });
			await sqliteChanged("The row is deleted.");
		} } : {}) })));
}
async function sqliteChanged(text, table) {
	sqlite.wrote = true;
	toast(text, "ok");
	await refreshSqlite(table);
}

// One row in a dialog, a field a column. Only what is changed is sent: a value left alone stays what it is, also one a
// field cannot show as it is (a blob). A new row's fields left alone get the table's defaults
// A default SQLite works out as the row is made: the time, or something random (as the editor shows an expression, in parentheses)
const sqliteStamped = (column) => /^current_(timestamp|date|time)$|^\(.*\b(current_(timestamp|date|time)\b|(datetime|date|time|strftime|unixepoch|julianday|random|randomblob)\s*\().*\)$/is.test(column.default || "");
async function editSqliteRow(key) {
	const table = sqlite.table;
	const [{ columns, sql }, row] = await Promise.all([sqliteCall("table", { table }), key ? sqliteCall("row", { table, key }) : null]);
	// A table's one INTEGER key is its rows' number, given by SQLite: shown, not typed (SQL can still set one)
	const numbered = (column) => column.primary && /^integer$/i.test(column.type) && columns.filter((item) => item.primary).length === 1 && !/WITHOUT\s+ROWID/i.test(sql || "");
	// Shown and not typed: what the database itself gives a row
	const own = (column) => numbered(column) || sqliteStamped(column);
	const fields = columns.map((column, index) => ({ column, value: row ? row.values[index] : undefined })).filter(({ column }) => !column.generated).map(({ column, value }) => {
		const text = value === undefined || value === null ? "" : sqliteBlob(value) ? `BLOB · ${sizeText(value.b)}${value.b ? ` · ${value.x}${value.b > 32 ? "…" : ""}` : ""}` : sqliteText(value);
		const long = text.length > 80 || text.includes("\n");
		const left = numbered(column) ? "Numbered by SQLite" : sqliteStamped(column) ? `Set by SQLite: ${column.default}` : column.default ? `Default: ${column.default}` : column.nullable ? "NULL" : "";
		const input = el(long ? "textarea" : "input", { value: text, spellcheck: false, autocomplete: "off", ariaLabel: column.name, className: long ? "sqlite-long" : "" });
		const empty = el("input", { type: "checkbox", checked: value === null });
		const sync = () => {
			input.disabled = empty.checked || sqliteBlob(value) || own(column);
			input.placeholder = empty.checked ? "NULL" : key ? "" : left;
		};
		let touched = false;
		input.oninput = () => { touched = true; };
		empty.onchange = () => { touched = true; sync(); if (!empty.checked) input.focus(); };
		sync();
		const line = el("div", { className: "sqlite-field" }, el("div", { className: "sqlite-field-head" },
			el("strong", { textContent: column.name }), el("span", { className: "muted", textContent: [column.type.toLowerCase(), column.primary ? "key" : ""].filter(Boolean).join(" · ") }),
			...(column.nullable && !column.primary && !own(column) ? [el("label", { className: "design-chip", title: "No value (NULL)" }, empty, el("span", { textContent: "Null" }))] : [])), input);
		return { line, read: () => {
			if (!touched || (empty.checked && value === null)) return undefined;
			if (empty.checked) return null;
			// A blob let be, or a text as it was
			if (sqliteBlob(value) || (value !== null && value !== undefined && input.value === text)) return undefined;
			return sqliteNumber(value) && sqlNumber.test(input.value) ? { n: input.value } : input.value;
		}, name: column.name };
	});
	openFormDialog({ icon: key ? "pencil" : "plus", title: key ? "Edit row" : "Add row", text: key ? `In ${table}` : `To ${table}: a field left alone gets its default`,
		fields: [el("div", { className: "sqlite-fields" }, ...fields.map((field) => field.line))], ok: key ? "Save" : "Add",
		submit: async () => {
			const values = Object.fromEntries(fields.map((field) => [field.name, field.read()]).filter(([, value]) => value !== undefined));
			if (key && !Object.keys(values).length) return true;
			await sqliteCall(key ? "update" : "insert", { table, values, ...(key ? { key } : {}) });
			await sqliteChanged(key ? "The row is saved." : "The row is added.");
		} });
}

// ---- structure
const sqliteChange = ({ action, table, columns, new_name, run: ran }) => sqliteCall("design", { change: action, table, columns, new_name, run: ran });
async function designSqlite(name = null) {
	const table = name ? await sqliteCall("table", { table: name }) : null;
	await openTableDesigner({ name: sqlite.name }, name ? { name, schema: "" } : null, {
		data: { table, engine: "sqlite", types: sqlite.types, functions: sqlite.functions, length_types: {}, max_types: [], decimal_types: [], scale_types: [], schemas: [] },
		change: sqliteChange,
		changed: async (made) => { sqlite.wrote = true; await refreshSqlite(made); },
	});
}
async function drawSqliteStructure() {
	$("#sqlite-tools").replaceChildren();
	const table = await sqliteRead("table", { table: sqlite.table });
	if (!table) return;
	const view = table.type === "view";
	const button = (...parts) => { const made = tonedButton(...parts); made.classList.add("toned-action"); return made; };
	const design = async (change, data, text) => { await sqliteCall("design", { change, table: table.name, run: true, ...data }); await sqliteChanged(text); };
	if (!sqlite.locked) $("#sqlite-tools").replaceChildren(
		...(table.designed ? [button("Edit columns…", "pencil", "gray", () => run(() => designSqlite(table.name)))] : []),
		button(view ? "Drop view" : "Drop table", "trash", "red", () => run(async () => {
			if (!(await ask({ title: `Drop ${table.name}?`, message: view ? `The view goes from ${sqlite.name}. The rows it shows stay in their tables.` : `The table and every row in it go from ${sqlite.name}. Type ${table.name} to confirm.`,
				...(view ? { input: false } : { match: table.name, input: true }), danger: true, ok: view ? "Drop view" : "Drop table" }))) return;
			await design("drop", { confirmation: table.name }, `${table.name} is dropped.`);
		})));
	const section = (title, ...parts) => el("section", { className: "sqlite-part" }, el("h3", { textContent: title }), ...parts);
	const line = (icon, name, text, ...tools) => el("li", {}, svgIcon(icon), el("strong", { textContent: name }), el("span", { className: "muted", textContent: text }), ...tools);
	const columns = el("div", { className: "sql-result" }, el("table", { className: "sql-result-table" },
		el("thead", {}, el("tr", {}, ...["Column", "Type", "Null", "Default", "Key"].map((text) => el("th", { textContent: text })))),
		el("tbody", {}, ...table.columns.map((column) => el("tr", {}, el("td", { textContent: column.name }), el("td", { textContent: column.type.toLowerCase() || "—" }), el("td", { textContent: column.nullable ? "Yes" : "No" }),
			el("td", { textContent: column.generated ? "Computed" : column.default || "—", title: column.default }), el("td", { textContent: column.identity ? "Key, numbered" : column.primary ? "Key" : "—" }))))));
	const indexes = table.indexes.map((index) => line("sliders", index.own ? index.columns.join(", ") : index.name,
		[index.own ? "" : index.columns.join(", "), index.unique ? "unique" : "", index.partial ? "some rows" : "", index.own ? "the table's own" : ""].filter(Boolean).join(" · "),
		...(index.own || sqlite.locked ? [] : [Object.assign(tonedButton("", "trash", "red", () => run(async () => {
			if (!(await ask({ title: `Drop ${index.name}?`, message: "The index goes; the table's rows stay. Finding rows by its columns can take longer.", input: false, danger: true, ok: "Drop index" }))) return;
			await design("drop_index", { name: index.name }, `${index.name} is dropped.`);
		})), { title: `Drop ${index.name}`, ariaLabel: `Drop ${index.name}`, className: "icon-action" })])));
	const list = (items) => el("ul", { className: "sqlite-lines" }, ...items);
	$("#sqlite-content").replaceChildren(el("div", { className: "sqlite-structure" }, section("Columns", columns),
		...(table.designed && (indexes.length || !sqlite.locked) ? [section("Indexes", ...(indexes.length ? [list(indexes)] : []),
			...(sqlite.locked ? [] : [el("button", { type: "button", className: "access-add", onclick: () => addSqliteIndex(table, design) }, svgIcon("plus"), "New index")]))] : []),
		...(table.foreign_keys.length ? [section("Points at", list(table.foreign_keys.map((key) => line("link", key.columns.join(", "),
			`${key.table}${key.to.length ? ` (${key.to.join(", ")})` : ""}${key.on_delete === "NO ACTION" ? "" : ` · on delete ${key.on_delete.toLowerCase()}`}`))))] : []),
		...(table.triggers.length ? [section("Triggers", ...table.triggers.map((trigger) => el("pre", { className: "design-sql", textContent: trigger.sql })))] : []),
		section("SQL", el("pre", { className: "design-sql", textContent: table.sql }))));
}
function addSqliteIndex(table, design) {
	const name = el("input", { name: "index_name", required: true, spellcheck: false, value: `IX_${table.name}_` });
	const chosen = [];
	const chips = table.columns.map((column) => {
		const box = el("input", { type: "checkbox", onchange: () => {
			// In the order they are chosen, as the index has them; its name follows until it is typed
			const suggested = `IX_${table.name}_${chosen.join("_")}`;
			if (box.checked) chosen.push(column.name); else chosen.splice(chosen.indexOf(column.name), 1);
			if (name.value === suggested) name.value = `IX_${table.name}_${chosen.join("_")}`;
		} });
		return el("label", { className: "design-chip" }, box, el("span", { textContent: column.name }));
	});
	const unique = el("input", { type: "checkbox" });
	openFormDialog({ icon: "sliders", title: "New index", text: `On ${table.name}: rows are found faster by its columns`, ok: "Create",
		fields: [el("div", { className: "design-schema" }, el("span", { className: "design-schema-label", textContent: "Columns, in the order you choose them" }), el("div", { className: "design-schemas" }, ...chips)),
			el("label", {}, "Name", name), el("div", { className: "design-schemas" }, el("label", { className: "design-chip", title: "No two rows may have the same values in them" }, unique, el("span", { textContent: "Unique" })))],
		submit: async () => {
			if (!chosen.length) throw new Error("Choose the index's columns.");
			await design("add_index", { name: name.value.trim(), columns: chosen, unique: unique.checked }, "The index is made.");
		} });
}

// ---- SQL
function drawSqliteSql() {
	++sqliteReading;
	if (!sqlite.script && sqlite.table) sqlite.script = `SELECT *\nFROM ${sqliteQuote(sqlite.table)}\nLIMIT 100;`;
	const area = el("textarea", { className: "sqlite-script", value: sqlite.script, spellcheck: false, placeholder: "SELECT …", ariaLabel: "SQL" });
	const status = el("span", { className: "muted sqlite-status", role: "status" });
	const output = el("div", { className: "sql-query-output" });
	const runButton = el("button", { type: "button", className: "primary toned-action" }, svgIcon("play"), "Run");
	runButton.dataset.tone = "green";
	const file = sqlite;
	const go = async () => {
		if (runButton.disabled) return;
		runButton.disabled = true;
		status.textContent = "Running…";
		output.classList.remove("sql-query-error");
		try {
			const done = await sqliteCall("query", { sql: area.value }, file);
			const parts = [...done.results.map((result) => el("section", { className: "sql-result" }, el("div", { className: "sql-result-count" },
				el("span", { textContent: result.more ? `The first ${sqliteCount(result.rows.length, "row")}` : sqliteCount(result.rows.length, "row") })), sqliteGrid(result.columns, result.rows))),
			...done.messages.map((message) => el("pre", { className: "sql-result-message", textContent: message }))];
			output.replaceChildren(...(parts.length ? parts : [el("p", { className: "muted sql-result-empty", textContent: "The script ran. It returned no rows." })]));
			status.textContent = `Done in ${done.seconds} s`;
			if (/\b(insert|update|delete|replace|create|alter|drop)\b/i.test(area.value) && sqlite === file) {
				file.wrote = true;
				// Its tables as they are after it, beside the result
				Object.assign(file, await sqliteCall("open", {}, file));
				if (!sqliteTable()) { file.table = file.tables[0]?.name || null; file.view = {}; }
				drawSqliteTables();
				for (const button of $("#sqlite-tabs").querySelectorAll("button")) button.hidden = button.dataset.tab !== "sql" && !file.table;
			}
		} catch (error) {
			status.textContent = "Failed";
			output.classList.add("sql-query-error");
			output.replaceChildren(el("pre", { textContent: error.message }));
		} finally { runButton.disabled = false; }
	};
	runButton.onclick = go;
	area.oninput = () => { file.script = area.value; };
	area.onkeydown = (event) => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); go(); } };
	$("#sqlite-tools").replaceChildren(status, runButton);
	$("#sqlite-content").replaceChildren(area, el("p", { className: "hint", textContent: "Ctrl+Enter runs it, in one transaction: a script that fails changes nothing. One that is done cannot be undone." }), output);
	area.focus();
}

for (const button of $("#sqlite-tabs").querySelectorAll("button")) {
	button.prepend(svgIcon(button.dataset.icon));
	button.onclick = () => run(async () => { sqlite.tab = button.dataset.tab; await drawSqliteTab(); });
}
$("#sqlite-locked").append(svgIcon("lock"), "Read only");
applyTone($("#sqlite-refresh"), "blue").prepend(svgIcon("sync"));
$("#sqlite-refresh").classList.add("toned-action");
$("#sqlite-refresh").onclick = () => run(() => refreshSqlite());
$("#sqlite-close").onclick = () => sqliteDialog.close();
sqliteDialog.addEventListener("close", () => {
	const file = sqlite;
	sqlite = null;
	++sqliteReading;
	$("#sqlite-content").replaceChildren();
	$("#sqlite-tables").replaceChildren();
	// Its size and time in Files, as they are now
	if (file?.wrote && file.changed) run(file.changed);
});
