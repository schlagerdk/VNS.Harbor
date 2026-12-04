// The sign-in page's passkeys (sign in with one, the second step with one, or one made as the way required) and its
// recovery codes (copied or downloaded). Without passkey.js or a browser that has passkeys, their buttons stay hidden
"use strict";
(() => {
	const csrf = document.querySelector("meta[name=csrf]")?.content || "";
	const passkey = window.harborPasskey;
	const ready = Boolean(passkey?.supported());

	async function post(url, body) {
		const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(body || {}) });
		const data = await response.json().catch(() => ({}));
		if (!response.ok) throw new Error(data.error || response.statusText);
		return data;
	}

	// A form is sent once: a password manager that sends it, and Enter or a click as well, sent the code twice, and the
	// second answer (the code used already) took the first one's sign-in away
	for (const form of document.querySelectorAll("form")) {
		form.addEventListener("submit", (event) => {
			if (form.dataset.sent) {
				event.preventDefault();
				return;
			}
			form.dataset.sent = "1";
			for (const button of form.querySelectorAll("button[type=submit]")) button.setAttribute("aria-busy", "true");
		});
	}

	// The first page: this address's passkeys offered in the username's autofill, where the browser can; one chosen
	// signs in alone. Closed or not chosen, nothing is said: the name is typed as before
	const named = document.querySelector('input[autocomplete~="webauthn"]');
	const offer = new AbortController();
	if (named && ready) {
		passkey.autofill().then(async (can) => {
			if (!can) return;
			try {
				const options = await post("/login/passkey/options", { for: "any" });
				const answer = await post("/login/passkey", await passkey.get(options, true, offer.signal));
				location.href = answer.next || "/";
			} catch (error) {
				if (offer.signal.aborted || error?.name === "AbortError" || error?.name === "NotAllowedError") return;
				const shown = document.querySelector("[data-passkey-error]");
				if (shown) {
					shown.textContent = passkey.said(error);
					shown.hidden = false;
				}
			}
		});

		// Continue: the account's passkey asked for in the same click, where it has one. The browser opens its window
		// only for something the user did, and the next page's load is none. No passkey, a browser that will not open
		// it here (Safari, when the answer took too long), or the window closed: the form is sent, on as before
		named.form.addEventListener("submit", async (event) => {
			if (event.defaultPrevented) return;
			event.preventDefault();
			offer.abort();
			try {
				const options = await post("/login/passkey/options", { for: "named", username: named.value.trim() });
				if (options.none) throw new Error("No passkey");
				const answer = await post("/login/passkey", await passkey.get(options));
				location.href = answer.next || "/";
			} catch {
				named.form.submit();
			}
		});
	}

	// The account's passkey asked for, where this browser cannot use one: on to its password at once
	const fallback = document.querySelector("[data-passkey-fallback]");
	if (fallback && !ready) location.replace(fallback.href);

	for (const button of document.querySelectorAll("[data-passkey]")) {
		if (!ready) {
			button.disabled = true;
			continue;
		}
		button.addEventListener("click", async () => {
			const shown = document.querySelector("[data-passkey-error]");
			if (shown) shown.hidden = true;
			button.disabled = true;
			button.setAttribute("aria-busy", "true");
			try {
				const kind = button.dataset.passkey;
				let next;
				if (kind === "setup") {
					const options = await post("/login/setup/passkey/options");
					const credential = await passkey.create(options);
					next = (await post("/login/setup/passkey", { credential, name: passkey.deviceName() })).next;
				} else {
					// After the name: that account's passkeys only; on the first page, any for this address
					const options = await post("/login/passkey/options", { for: kind });
					next = (await post("/login/passkey", await passkey.get(options))).next;
				}
				location.href = next || "/";
			} catch (error) {
				if (shown) {
					shown.textContent = passkey.said(error);
					shown.hidden = false;
				}
				button.disabled = false;
			} finally {
				button.removeAttribute("aria-busy");
			}
		});
	}

	// The recovery codes: copied as lines, or downloaded as a text file named after the server
	const list = document.querySelector("[data-codes]");
	if (list) {
		const codes = list.dataset.codes.split(" ").filter(Boolean);
		const content = `Harbor recovery codes for ${location.hostname}\nEach works once.\n\n${codes.join("\n")}\n`;
		const copy = document.querySelector("[data-codes-copy]");
		copy?.addEventListener("click", async () => {
			try {
				await navigator.clipboard.writeText(content);
				copy.textContent = "Copied";
			} catch {
				copy.textContent = "Select and copy them";
			}
		});
		document.querySelector("[data-codes-download]")?.addEventListener("click", () => {
			const link = document.createElement("a");
			link.href = URL.createObjectURL(new Blob([content], { type: "text/plain" }));
			link.download = `harbor-recovery-codes-${location.hostname}.txt`;
			link.click();
			setTimeout(() => URL.revokeObjectURL(link.href), 1000);
		});
	}

	// The app's key, copied with a click
	const secret = document.querySelector("[data-copy]");
	secret?.addEventListener("click", () => navigator.clipboard?.writeText(secret.dataset.copy).then(() => secret.classList.add("copied")).catch(() => {}));
})();
