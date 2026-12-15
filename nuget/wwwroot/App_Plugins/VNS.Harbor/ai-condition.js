// The Harbor AI tab: only for the Umbraco user Harbor knows as one of its own (linked by a login from Harbor). It is away
// until Harbor has said so, and for everyone else it never comes, not for a moment: nothing is to hint that it is there.
// Who it was shown to last is kept for this browser tab, so a reload does not make it come and go for them. It is kept by
// the user, as the next one may log in in the same tab.
import { UmbConditionBase } from "@umbraco-cms/backoffice/extension-registry";
import { UMB_AUTH_CONTEXT } from "@umbraco-cms/backoffice/auth";
import { UMB_CURRENT_USER_CONTEXT } from "@umbraco-cms/backoffice/current-user";

const API = "/umbraco/management/api/v1/vns-harbor/ai";
const SHOWN = "vns-harbor-ai-shown";
const shownTo = () => {
	try { return sessionStorage.getItem(SHOWN); } catch { return null; }
};
const keepShownTo = (user) => {
	try { user ? sessionStorage.setItem(SHOWN, user) : sessionStorage.removeItem(SHOWN); } catch { /* not kept: the tab waits for Harbor */ }
};

export class VnsHarborAiCondition extends UmbConditionBase {
	#auth;
	#user;

	constructor(host, args) {
		super(host, args);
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
				this.permitted = Boolean(user) && shownTo() === user;
				this.#ask();
			}, "vnsHarborAiUser");
		});
	}

	async #ask() {
		const user = this.#user;
		if (!this.#auth || !user) return;
		try {
			const token = await this.#auth.getLatestToken();
			const response = await fetch(API, { headers: { Authorization: "Bearer " + token } });
			const state = response.ok ? await response.json() : {};
			// Another user by now; or Harbor out of reach: as it was, the dashboard says so
			if (user !== this.#user || state.reachable === false) return;
			this.permitted = Boolean(state.available);
			keepShownTo(this.permitted ? user : null);
		} catch { /* the site itself did not answer: as it was */ }
	}
}

export { VnsHarborAiCondition as api };
