// Passkeys in the browser, for the sign-in page and Profile: the server's options (JSON as the webauthn package writes
// them, binary values in base64url) made into what navigator.credentials wants, and its answer made JSON again
"use strict";
window.harborPasskey = (() => {
	const bytes = (text) => {
		const base = String(text).replace(/-/g, "+").replace(/_/g, "/");
		const raw = atob(base + "===".slice((base.length + 3) % 4));
		return Uint8Array.from(raw, (char) => char.charCodeAt(0));
	};
	const text = (buffer) => {
		let raw = "";
		for (const byte of new Uint8Array(buffer)) raw += String.fromCharCode(byte);
		return btoa(raw).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
	};
	const descriptors = (list) => (list || []).map((item) => ({ ...item, id: bytes(item.id) }));
	// Whether this browser can use passkeys at all (an old one, or a page not on https, cannot)
	const supported = () => Boolean(window.PublicKeyCredential && navigator.credentials && window.isSecureContext);

	async function create(options) {
		const publicKey = { ...options, challenge: bytes(options.challenge), user: { ...options.user, id: bytes(options.user.id) },
			excludeCredentials: descriptors(options.excludeCredentials) };
		const made = await navigator.credentials.create({ publicKey });
		return { id: made.id, rawId: text(made.rawId), type: made.type, authenticatorAttachment: made.authenticatorAttachment || null,
			response: { clientDataJSON: text(made.response.clientDataJSON), attestationObject: text(made.response.attestationObject),
				transports: made.response.getTransports ? made.response.getTransports() : [] },
			clientExtensionResults: made.getClientExtensionResults ? made.getClientExtensionResults() : {} };
	}

	// conditional: offered in the username field's autofill, not in a window of its own, until one is chosen; signal:
	// to take that offer back when the page asks in a window of its own instead
	async function get(options, conditional = false, signal = undefined) {
		const publicKey = { ...options, challenge: bytes(options.challenge), allowCredentials: descriptors(options.allowCredentials) };
		const found = await navigator.credentials.get({ publicKey, ...(conditional ? { mediation: "conditional" } : {}), ...(signal ? { signal } : {}) });
		return { id: found.id, rawId: text(found.rawId), type: found.type, authenticatorAttachment: found.authenticatorAttachment || null,
			response: { clientDataJSON: text(found.response.clientDataJSON), authenticatorData: text(found.response.authenticatorData),
				signature: text(found.response.signature), userHandle: found.response.userHandle ? text(found.response.userHandle) : null },
			clientExtensionResults: found.getClientExtensionResults ? found.getClientExtensionResults() : {} };
	}

	// A refusal in words: the browser's window closed, or a passkey for the account on this device already
	function said(error) {
		if (error?.name === "NotAllowedError" || error?.name === "AbortError") return "No passkey was given: the request was closed, or it ran out.";
		if (error?.name === "InvalidStateError") return "This device has a passkey for this account already.";
		if (error?.name === "SecurityError") return "Passkeys work only on the admin's own https address.";
		return error?.message || "The passkey did not work.";
	}

	// A name for a new passkey, so the list in Profile says which device it is on
	function deviceName() {
		const agent = navigator.userAgent;
		const system = /iPhone/.test(agent) ? "iPhone" : /iPad/.test(agent) ? "iPad" : /Android/.test(agent) ? "Android"
			: /Mac OS X/.test(agent) ? "Mac" : /Windows/.test(agent) ? "Windows" : /Linux/.test(agent) ? "Linux" : "";
		const browser = /Edg\//.test(agent) ? "Edge" : /Firefox\//.test(agent) ? "Firefox" : /Chrome\//.test(agent) ? "Chrome" : /Safari\//.test(agent) ? "Safari" : "";
		return [system, browser].filter(Boolean).join(", ") || "Passkey";
	}

	// Whether the browser offers passkeys in a field's autofill
	const autofill = async () => supported() && Boolean(await window.PublicKeyCredential.isConditionalMediationAvailable?.().catch(() => false));

	return { supported, autofill, create, get, said, deviceName };
})();
