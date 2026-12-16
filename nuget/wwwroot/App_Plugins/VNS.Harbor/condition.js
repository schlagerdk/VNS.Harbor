// The Harbor Sync and Harbor Changes tabs: only for an Umbraco user who was given them in Harbor (Umbraco access…), an
// administrator of the site like everyone else. Harbor Sync also stays away when Sync setup lets this site neither send
// to nor receive from any environment; a site that only receives keeps it, as it shows when it last received.
// A tab is away until Harbor has said it is theirs. Who it was shown to last is kept for this browser tab, so a reload
// does not make it come and go for them, and it stays while Harbor is out of reach, so the dashboard can tell why. Kept
// by the user, as the next one may log in in the same tab.
import { UmbConditionBase } from "@umbraco-cms/backoffice/extension-registry";
import { UMB_AUTH_CONTEXT } from "@umbraco-cms/backoffice/auth";
import { UMB_CURRENT_USER_CONTEXT } from "@umbraco-cms/backoffice/current-user";

const API = "/umbraco/management/api/v1/vns-harbor/";
// By the condition's alias: what is asked, whether the tab is theirs by the answer, and what it is kept under
const TABS = {
	"VNS.Harbor.Condition.HasDestinations": { path: "status", kept: "vns-harbor-sync-shown", known: (state) => !state.connected || state.reachable !== false,
		theirs: (state) => Boolean(state.connected && state.allowed && state.site?.syncs) },
	"VNS.Harbor.Condition.Changes": { path: "access", kept: "vns-harbor-changes-shown", known: (state) => state.reachable !== false,
		theirs: (state) => Boolean(state.changes?.see) },
};
const shownTo = (key) => {
	try { return sessionStorage.getItem(key); } catch { return null; }
};
const keepShownTo = (key, user) => {
	try { user ? sessionStorage.setItem(key, user) : sessionStorage.removeItem(key); } catch { /* not kept: the tab waits for Harbor */ }
};

export class VnsHarborCondition extends UmbConditionBase {
	#tab;
	#auth;
	#user;

	constructor(host, args) {
		super(host, args);
		this.#tab = TABS[args.config.alias];
		this.permitted = false;
		this.consumeContext(UMB_AUTH_CONTEXT, (auth) => {
			this.#auth = auth;
			this.#ask();
		});
		this.consumeContext(UMB_CURRENT_USER_CONTEXT, (current) => {
			this.observe(current?.unique, (user) => {
				if (user === this.#user) return;
				this.#user = user;
				// Known to be theirs: there at once. Anyone else waits for Harbor's word
				this.permitted = Boolean(user) && shownTo(this.#tab.kept) === user;
				this.#ask();
			}, "vnsHarborUser");
		});
	}

	async #ask() {
		const user = this.#user;
		if (!this.#auth || !user) return;
		try {
			const token = await this.#auth.getLatestToken();
			const response = await fetch(API + this.#tab.path, { headers: { Authorization: "Bearer " + token } });
			const state = response.ok ? await response.json() : {};
			// Another user by now; or Harbor out of reach: as it was
			if (user !== this.#user || !this.#tab.known(state)) return;
			this.permitted = this.#tab.theirs(state);
			keepShownTo(this.#tab.kept, this.permitted ? user : null);
		} catch { /* the site itself did not answer: as it was */ }
	}
}

export { VnsHarborCondition as api };
