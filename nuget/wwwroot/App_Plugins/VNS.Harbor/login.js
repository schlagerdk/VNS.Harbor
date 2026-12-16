// Harbor's login link, on the way to the backoffice: the tabs already open in it are told that their session is over, as
// Umbraco itself tells them, so the new tab is not given the one of who was logged in before. They go on when the same
// user is signed in again, and ask for another
const to = document.currentScript.dataset.to;
try {
	const channel = new BroadcastChannel("umb:auth");
	channel.postMessage({ type: "sessionCleared" });
	channel.close();
} catch { /* no other tabs to tell */ }
// Not in the history: Back does not return to a link that is used
location.replace(to);
