import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin"


class EnvironmentOrderTests(unittest.TestCase):
    def sort(self, names):
        source = (APP / "static/app.js").read_text()
        code = source[source.index("const environmentOrder"):source.index("function renderStats")]
        script = code + f"""
const input = {json.dumps(names)}.map((environment) => ({{ environment }}));
console.log(JSON.stringify(sortedEnvironments(input).map((env) => env.environment)));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_order_is_fixed(self):
        self.assertEqual(self.sort(["Production", "Staging", "Test", "Development"]),
                         ["Development", "Test", "Staging", "Production"])

    def test_same_environment_is_sorted_by_binding(self):
        source = (APP / "static/app.js").read_text()
        code = source[source.index("const environmentOrder"):source.index("function renderStats")]
        script = code + """
const input = [["Production", "tømrer.dk"], ["Production", "help.kikayo.dk"], ["Test", "zz.dk"], ["Production", "Liise.dk"], ["Production", "website.dk"]]
    .map(([environment, binding]) => ({ environment, binding }));
console.log(JSON.stringify(sortedEnvironments(input).map((env) => env.binding)));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), ["zz.dk", "help.kikayo.dk", "Liise.dk", "tømrer.dk", "website.dk"])

    def test_case_does_not_matter_and_unknown_comes_last(self):
        self.assertEqual(self.sort(["Unknown", "production", "", "TEST"]), ["TEST", "production", "Unknown", ""])

    def test_detail_page_keeps_the_main_site_first_and_sorts_the_rest(self):
        source = (APP / "static/app.js").read_text()
        render = source[source.index("function renderSite("):source.index("async function updatePackages")]
        self.assertIn('if (!isTarget(env)) envs.append(envPanel(site, env));', render)
        self.assertIn("for (const env of sortedEnvironments(site.environments)) {", render)
        self.assertIn("const panel = envPanel(site, env);", render)
        self.assertIn("targets.append(panel);", render)

    def test_empty_state_and_equal_heights(self):
        page = (APP / "templates/index.html").read_text()
        self.assertIn('id="targets-empty"', page)
        self.assertIn('id="btn-empty-add-environment"', page)
        css = (APP / "static/style.css").read_text()
        self.assertIn(".site-layout.with-packages .package-panel { margin-top: 0; display: flex; flex-direction: column; contain: size; border-top: 3px solid var(--blue); }", css)
        self.assertNotIn("gap: 16px; align-items: start; }\n.site-layout", css)

    def test_environments_have_the_width_of_the_main_site(self):
        css = (APP / "static/style.css").read_text()
        self.assertIn(".site-layout.with-packages { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);", css)
        self.assertIn(".env-targets { grid-template-columns: repeat(2, minmax(0, 1fr)); }", css)

    def test_remove_keeps_an_environment_as_a_site_or_deletes_it(self):
        """Remove… on an environment (1.0.196): kept as a site of its own (Move out, an administrator's) or deleted; only
        removed here where nothing can be deleted there"""
        source = (APP / "static/app.js").read_text()
        self.assertIn('if (hasProd(site) && !site.admin && isTarget(env)) addManage("Remove…", () => removeEnvironment(site, env), "danger");', source)
        self.assertNotIn('addManage("Move out…"', source)
        self.assertNotIn('addManage("Remove environment"', source)
        self.assertIn('const keeps = currentUser.admin && (env.mode === "local" && env.exists !== false || env.mode === "remote");', source)
        self.assertIn('if (env.mode === "remote" && (env.remote_error || isMissingEnv(env))) return deleteSite(site, "prod", env, { onlyHere: true });', source)
        self.assertIn('kind: "release_site"', source)

    def test_move_under_main_site_is_in_the_title(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn('textContent: "Move under main site", className: "small env-head-action"', source)
        self.assertNotIn('add("Move under main site"', source)

    def test_site_actions_are_beside_the_environments_and_delete_is_at_the_bottom(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn('const publishEnvironments = el("button", { textContent: "Publish environments"', source)
        # Sync settings… on the main site has Select all, so there is no separate Sync settings to all
        self.assertNotIn('"Sync settings to all"', source)
        self.assertIn('targetsActions.append(el("button", { textContent: "Sync settings…", title: "Sync settings from the main site", onclick: () => run(() => openSyncDialog(site, mainEnv)) }));', source)
        self.assertIn('danger.append(el("button", { textContent: "Delete everything"', source)
        # An environment on its own card; the main site only when it has none (they are built from its project)
        self.assertIn('if (!hasProd(site) && !site.admin) addManage("Delete site", () => deleteSite(site, "all"), "danger");', source)
        page = (APP / "templates/index.html").read_text()
        self.assertLess(page.index('id="site-targets"'), page.index('id="site-danger"'))

    def test_binding_is_the_heading_and_the_overview_button(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn('if (isTarget(env)) heading.prepend(el("h3", { className: "env-title", textContent: envFolderName(env) || bindingLabel(env) || address.hostname }));', source)
        self.assertIn('const bindingRow = el("dd", { className: "meta-with-action" }, binding,', source)
        self.assertIn('const meta = el("dl", { className: "meta" }, el("dt", { textContent: "Binding" }), bindingRow);', source)
        # Change bindings… stands at the right of the binding it changes
        self.assertIn('bindingRow.append(el("button", { type: "button", className: "meta-action desktop-only", textContent: "Change bindings…"', source)
        self.assertIn(".env-head .publish-status { flex-basis: auto; }", (APP / "static/style.css").read_text())
        row = source[source.index("function compactEnvironmentRow"):source.index("function siteCard(")]
        self.assertIn('openLink("Frontend", address.url', row)
        # A site with more environments of the same kind (subsites) tells them apart by a label with the folder
        self.assertIn("const folder = envFolderLabel(site, env);", row)
        label = source[source.index("function envFolderLabel"):source.index("function publishBadge")]
        # Only in the list, never on a card, and only with more than three environments beside the main site
        self.assertIn('if (siteLayout !== "list" || site.environments.filter(isTarget).length <= 3) return null;', label)
        self.assertNotIn("kinds", label)
        # The Backend button logs straight in when the site has the VNS.Harbor package and a chosen user
        self.assertIn('backendButton(site, env, address.url + "umbraco"', row)

    def test_add_is_on_the_left_and_publish_and_sync_on_the_right(self):
        page = (APP / "templates/index.html").read_text()
        self.assertLess(page.index('id="site-targets-add"'), page.index('id="site-targets-actions"'))
        source = (APP / "static/app.js").read_text()
        self.assertIn('targetsAdd.append(el("button", { textContent: "Add environment"', source)
        # More specific than the rule that resets the margin of .site-targets-head .actions
        self.assertIn(".site-targets-head .actions.site-targets-right { margin-left: auto; }", (APP / "static/style.css").read_text())

    def test_copy_dialog_shows_the_destination(self):
        self.assertIn('id="copy-site-path"', (APP / "templates/index.html").read_text())
        self.assertIn('`${field("move_here").checked ? "Moved" : "Copied"} to /var/www/${field("target").value.trim() || "…"}`', (APP / "static/app.js").read_text())

    def test_site_deleted_on_its_server_is_shown_and_only_publish_and_delete_remain(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn('const isMissingEnv = (env) => env.mode === "remote" && env.exists === false;', source)
        self.assertIn('if (missing && label !== "Publish") continue;', source)
        start = source.index("const isMissingEnv")
        code = source[start:source.index("\n", start)]
        result = subprocess.run(["node", "-e", code + """
console.log(JSON.stringify([isMissingEnv({mode: "remote", exists: false}), isMissingEnv({mode: "remote"}),
    isMissingEnv({mode: "remote", exists: true}), isMissingEnv({mode: "local", exists: false})]));"""], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [True, False, False, False])
        # Its row on the card has no Frontend or Backend: nothing there to open, and the row has no room beside its badge
        row = source[source.index("function compactEnvironmentRow("):source.index("function siteCard(")]
        self.assertLess(row.index('if (isMissingEnv(env) && siteLayout !== "list") return row;'), row.index('openLink("Frontend"'))

    def test_a_cards_row_opens_the_site_at_its_environment(self):
        source = (APP / "static/app.js").read_text()
        card = source[source.index("function siteCard("):]
        # The row's own links keep opening the site; the rest of it goes to the page, where that environment is scrolled to
        self.assertIn('if (event.target.closest("a, button, input, label")) return;', card)
        self.assertIn("siteEnvFocus = { site: site.name, env: envKeyOf(env) };", card)
        self.assertIn("if (!(multiSelecting && canMultiSelect(site)))", card)
        start = source.index("function focusSiteEnvironment(")
        focus = source[start:source.index("\n}\n", start)]
        self.assertIn("item.dataset.env === siteEnvFocus.env", focus)
        self.assertIn("siteEnvFocus = null;", focus)
        # Folded in the list of environments: unfolded
        self.assertIn('panel.querySelector(".env-row-toggle")?.click()', focus)
        render = source[source.index("function renderSite("):source.index("function focusSiteEnvironment(")]
        self.assertIn("focusSiteEnvironment(name);", render)

    def test_title_is_the_binding_of_the_main_site(self):
        source = (APP / "static/app.js").read_text()
        code = source[source.index("const siteLabel ="):source.index("function environmentAddress")]
        code = code[:code.index("};", code.index("const siteTitle")) + 2]
        script = code + """
console.log(JSON.stringify([
    siteTitle({name: "folder.test", environments: [{key: "main", binding: "new.test"}, {key: "prod", binding: "other.test"}]}),
    siteTitle({name: "folder.test", environments: [{key: "main", binding: ""}]}),
    siteTitle({name: "folder.test", display_name: "Folder", environments: []}),
    siteTitle({name: "poda.dk", managed_by: {site: "test.poda.dk"}, environments: [{key: "main", binding: "www.poda.dk"}]}),
]));"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), ["new.test", "folder.test", "Folder", "poda.dk"], "a managed site by its folder")
        self.assertIn('el("h2", { textContent: siteTitle(site) })', source)
        self.assertIn('className: "site-title", textContent: siteTitle(site)', source)

    def test_a_managed_site_has_no_backoffice_login_here(self):
        """Saving it on the server a site runs on connected it to that Harbor: its sync could no longer reach its own"""
        source = (APP / "static/app.js").read_text()
        # Beside the backoffice, in an Umbraco site's details (1.0.92): an administrator's, never on a managed site
        self.assertIn('if (site.kind === "umbraco" && address.url) {', source)
        self.assertIn('if (currentUser.umbraco_access && !site.managed_by && backofficeLoginFits(site)) {', source)
        self.assertIn('textContent: "Umbraco access…"', source)
        # One place for an environment's Umbraco users: the Backend button's login stood beside it as a dialog of its own
        self.assertNotIn("Backoffice login…", source)
        app = (APP / "app.py").read_text()
        start = app.index("def api_backoffice_user")
        body = app[start:app.index("\n\n\n", start)]
        self.assertLess(body.index("managed_by(site)"), body.index("backoffice.connect("), "refused before it connects")
        start = app.index("def api_backoffice_login")
        body = app[start:app.index("\n\n\n", start)]
        self.assertLess(body.index("if managed_by(site):"), body.index("backoffice.login_link("), "no link, which connected it, on a managed site")

    def test_backoffice_login_only_where_the_package_fits(self):
        """The VNS.Harbor package needs Umbraco 18.3.1 or later: dev.kikayo.dk (13.13.0) had the button"""
        source = (APP / "static/app.js").read_text()
        code = source[source.index("const UMBRACO_FOR_PACKAGE"):source.index("function serverCard(")]
        script = code + """
console.log(JSON.stringify(["13.13.0", "18.3.0", "18.3.1", "18.4.2", ""].map((umbraco_version) => backofficeLoginFits({umbraco_version}))
    .concat([backofficeLoginFits({umbraco_version: "13.1.0", harbor_package: true})])));"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [False, False, True, True, False, True])
        self.assertIn('!site.managed_by && backofficeLoginFits(site)) {', source)

    def test_confirmation_names_the_environment_it_acts_on(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn("message: `${confirmText} (${bindingLabel(env) || siteLabel(site)})`", source)
        self.assertIn("creates it again as a new installation", source)
        self.assertNotIn("publish this site to production", source)

    def test_add_environment_adopts_an_existing_site_by_itself(self):
        page = (APP / "templates/index.html").read_text()
        self.assertNotIn('id="prod-existing-toggle"', page)
        self.assertNotIn('value: "existing"', (APP / "static/app.js").read_text())
        script = (ROOT_DIR / "tests/legacy/solutionfiles/csharp/scripts/create_prod.sh").read_text()
        self.assertIn('bash "@APACHE_DIR@/register_env.sh" "${_site}"', script)
        self.assertIn('windows_prod.py" describe', script)

    def test_migrating_is_a_choice_in_copy_except_from_windows(self):
        source = (APP / "static/app.js").read_text()
        self.assertNotIn('addManage("Migrate…"', source)
        self.assertIn('prodForm.dataset.canMigrate = moveEnv && moveEnv.mode !== "windows" ? "1" : "";', source)
        self.assertIn('$("#prod-remove-options").hidden = !moving || !prodForm.dataset.canMigrate;', source)
        self.assertNotIn('add("Move…"', source)

    def test_copy_and_migrate_share_one_dialog(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn('if (currentUser.admin && isTarget(env) && (env.mode === "local" && env.exists !== false || env.mode === "windows" || env.mode === "remote" && !missing)) addManage("Copy site", () => openCreateProdDialog(site, env, true));', source)
        self.assertIn("const copying = !prodForm.elements.remove_here.checked;", source)
        self.assertIn('targetCard("same", "Same server", moveEnv.host || "Another folder there")', source)
        self.assertIn("data.copy = true;", source)
        self.assertNotIn("copy_env", source)
        app = (APP / "app.py").read_text()
        self.assertNotIn("copy_env", app)
        self.assertIn('extra_env["VNS_ENV_COPY"] = "1"', app)
        self.assertFalse((ROOT_DIR / "copy_env.sh").exists())

    def test_environments_header_is_a_bar_with_a_count(self):
        page = (APP / "templates/index.html").read_text()
        self.assertIn('id="site-targets-count"', page)
        self.assertIn("border-radius: 12px; }", (APP / "static/style.css").read_text().split(".site-targets-head {", 1)[1].split("\n", 1)[0])

    def test_checkbox_style_applies_to_every_dialog(self):
        css = (APP / "static/style.css").read_text()
        self.assertIn("dialog.newsite .copy-connection-toggle { flex-direction: row;", css)
        self.assertNotIn("#dlg-copy-site .copy-connection-toggle", css)

    def test_more_row_unfolds_the_card(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn("expandedCards.add(site.name); renderSites();", source)
        self.assertIn("expandedCards.delete(site.name); renderSites();", source)
        self.assertIn('const listed = compact && !expanded ? allEnvironments.slice(0, maxCardEnvironments) : allEnvironments;', source)

    def test_filter_shows_with_more_than_two_environments_and_matches_all_words(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn("search.hidden = targets.childElementCount <= 2;", source)
        # The search's own helpers (searchWords, matchesWords: ! leaves a word out) with it
        code = source[source.index("function searchWords("):source.index("async function run(action)")] \
            + source[source.index("function filterTargets()"):source.index('$("#targets-search").oninput')]
        script = """
const search = {value: ""}, none = {hidden: true};
const panels = [{dataset: {search: "help.kikayo.dk production"}}, {dataset: {search: "tømrer.dk production server.test"}}, {dataset: {search: "dev.test development"}}];
const $ = (selector) => selector === "#targets-search" ? search : selector === "#targets-no-match" ? none : {children: panels};
""" + code + """
search.value = "PRODUCTION kikayo"; filterTargets();
const first = panels.map((panel) => panel.hidden), firstNone = none.hidden;
search.value = "nothing"; filterTargets();
console.log(JSON.stringify([first, firstNone, none.hidden]));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [[False, True, True], True, False])

    def test_windows_environments_can_edit_their_settings_files(self):
        source = (APP / "static/app.js").read_text()
        self.assertIn('[["Edit web.config", "web.config"], ["Edit appsettings.json", "appsettings.json"]]', source)
        app = (APP / "app.py").read_text()
        self.assertEqual(app.count('@app.route("/api/remote-fs/<site>/<action>"'), 1)
        self.assertLess(app.index("def windows_files("), app.index('@app.route("/api/remote-fs/<site>/<action>"'))
        self.assertIn('response = windows_files(site, target, data)', app)
        self.assertIn('addWork("Files", () => openFiles("", remoteRef(site, env)), "desktop-only");', source)
        # data_sync.sh still reads and saves appsettings.json with the narrow helper
        script = (ROOT_DIR / "tests/legacy" / "windows_file.sh").read_text()  # as it was; harbor is compared with it in tests/
        self.assertIn("^(web\\.config|appsettings(\\.[A-Za-z0-9_-]+)?\\.json)$", script)

    def test_start_page_and_sql_query(self):
        source = (APP / "static/app.js").read_text()
        self.assertLess(source.index("let startView"), source.index("async function route()"))
        self.assertIn('} else if (!view && startView === "sql") {', source)
        self.assertIn('actions.append(el("button", { textContent: "Query", className: "desktop-only", onclick: () => openSqlQuery(database) }));', source)
        page = (APP / "templates/index.html").read_text()
        self.assertIn('<meta name="start-view" content="{{ start_view }}">', page)
        # Sites | SQL Server is a switch in the header; start page and keep-alive are Preferences
        self.assertIn('id="switch-sites"', page)
        self.assertIn('id="switch-sql"', page)
        self.assertIn('id="dlg-preferences"', page)
        self.assertIn('id="menu-preferences"', page)
        for gone in ("settings-sql", "settings-web", "settings-start-view", "settings-keep-alive", "dlg-start-view", "settings-update-group"):
            self.assertNotIn(gone, page)
        self.assertNotIn("sql-back-bar", page)
        self.assertIn('const active = button.dataset.view === (["sql", "server", "dns", "mail"].includes(name) ? name : "sites");', source)
        self.assertIn('if (currentView === "site") go("#sites");', source)
        self.assertIn('body[data-view="sql"] .page-header .search-box { display: none; }', (APP / "static/style.css").read_text())
        for label in ("SQL Server", "Preferences…", "Files (/)", "Test config", "Error logs"):
            self.assertIn(f'"{label}": [', source)
        self.assertIn('id="dlg-sql-query"', page)

    def test_query_dialog_starts_empty_for_another_database(self):
        source = (APP / "static/app.js").read_text()
        code = source[source.index("function openSqlQuery("):source.index("async function runSqlQuery(")]
        script = """
const nodes = {};
const $ = (selector) => nodes[selector] ||= {value: "", textContent: "", focus() {}, classList: {remove() {}}, replaceChildren() { this.textContent = ""; }};
nodes["#sql-connection"] = {value: "server-1"};
const sqlQueryDialog = {dataset: {}, open: true, showModal() {}, addEventListener() {}};\nconst loadSnippetColumns = () => {};
""" + code + """
openSqlQuery({name: "one"}); nodes["#sql-query-text"].value = "DELETE FROM x"; nodes["#sql-query-output"].textContent = "done";
openSqlQuery({name: "one"}); const same = nodes["#sql-query-text"].value;
openSqlQuery({name: "two"}); const other = [nodes["#sql-query-text"].value, nodes["#sql-query-output"].textContent];
nodes["#sql-query-text"].value = "SELECT 1"; nodes["#sql-connection"].value = "server-2";
openSqlQuery({name: "two"}); const server = nodes["#sql-query-text"].value;
console.log(JSON.stringify([same, other, server]));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), ["DELETE FROM x", ["", ""], ""])

    def test_only_the_environments_a_task_works_on_show_it(self):
        import ast as _ast
        nodes = [node for node in _ast.parse((APP / "app.py").read_text()).body
                 if isinstance(node, _ast.FunctionDef) and node.name in ("terminal_targets", "terminal_scope")]
        ns = {}
        exec(compile(_ast.Module(body=nodes, type_ignores=[]), "targets", "exec"), ns)
        targets = ns["terminal_targets"]
        self.assertEqual(targets({"kind": "script", "script": "publish_prod.sh", "target": "staging"}), ["staging"])
        self.assertEqual(targets({"kind": "script", "script": "publish_prod.sh"}), ["prod"])
        self.assertEqual(targets({"kind": "sync_env", "source": "main", "destination": ["t2", "prod"]}), ["t2", "prod"])
        self.assertEqual(targets({"kind": "sync_env", "source": "t1", "destination": "all"}), [])
        self.assertEqual(targets({"kind": "publish_both", "environments_only": True}), [])
        self.assertEqual(targets({"kind": "create_prod"}), ["(new)"])
        source = (APP / "static/app.js").read_text()
        self.assertIn("task.targets.includes(badge.dataset.target)", source)

    def test_layout_and_wording(self):
        page = (APP / "templates/index.html").read_text()
        layout = re.search(r'<div id="site-layout".*?</div>\s*<section id="site-targets"', page, re.S).group(0)
        self.assertLess(layout.index('id="envs"'), layout.index('id="site-packages"'))
        for text in (page, (APP / "static/app.js").read_text()):
            self.assertNotIn("Create production site", text)
        self.assertIn("Add environment", page)


    def test_phone_has_no_files_shell_query_or_table_work(self):
        page = (APP / "templates/index.html").read_text()
        source = (APP / "static/app.js").read_text()
        css = (APP / "static/style.css").read_text()
        phone = css[css.index("/* ---- Phone:"):]
        phone = phone[:phone.index("\n}\n")]
        # Web, SQL and Settings in the header; the word Server only at a desk
        self.assertEqual(page.count('<span class="desktop-only"> Server</span>'), 2)
        self.assertIn("#header-files, #btn-dock { display: none !important; }", phone)
        self.assertIn('className: "sql-table-actions desktop-only"', source)
        self.assertIn('className: "access-add sql-add-table desktop-only"', source)
        self.assertIn("button.sql-table-open { pointer-events: none; }", phone)
        # Buttons in a card's head go on a line of their own, so nothing is wider than the screen
        self.assertIn(".tool-head > .tool-actions { flex: 1 1 100%; }", phone)

    def test_a_site_can_be_deleted_from_a_phone(self):
        source = (APP / "static/app.js").read_text()
        # Delete everything, for a site with environments, and Delete site, for one without
        self.assertIn('textContent: "Delete everything", className: "danger", onclick', source)
        kept = source[source.index("// A phone keeps what is used on the go"):]
        kept = kept[:kept.index('node.classList.add("desktop-only")')]
        self.assertRegex(kept, r"/\^\([^)]*\|Delete site\)\$/")

    def test_save_keeps_the_user_window_where_it_was(self):
        source = (APP / "static/app.js").read_text()
        save = source[source.index("function saveUserForm(close) {"):source.index("function saveTemplateForm(close) {")]
        # Where it is scrolled and what is unfolded, taken before anything is saved or drawn again
        self.assertLess(save.index("const view = userView();"), save.index("run(async () => {"))
        self.assertIn("restoreUserView(view);", save)
        self.assertIn("userSitesSearch.reset(!asTemplate, keepUserFilter);", source)
        # Drawn again after Save, the name is not focused: that scrolled the window to the top
        self.assertIn("""	if (!userDialog.open) {
		userDialog.showModal();
		(asTemplate ? userForm.template_name : userForm.elements.handle).focus();
	}""", source)

    def test_nothing_disabled_has_a_hover_effect(self):
        css = re.sub(r"/\*.*?\*/", "", (APP / "static/style.css").read_text(), flags=re.S)
        for rule in re.findall(r"[^{}]+(?=\{)", css):
            # Each :hover is followed by the guard, except in the disabled look itself and on a scrollbar
            if "::" in rule or ":disabled:hover" in rule:
                continue
            self.assertEqual(re.findall(r":hover(?!:not\((?::where\(:disabled, \.disabled, \.off|:disabled\)))", rule), [], rule.strip())


if __name__ == "__main__":
    unittest.main()
