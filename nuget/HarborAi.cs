using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;
using Umbraco.Cms.Core.Events;
using Umbraco.Cms.Core.Notifications;

namespace VNS.Harbor;

/// <summary>
/// The Harbor AI session of a login that came from Harbor: opened with the login link's ticket, its secret kept only in the
/// browser (a cookie no script reads, sent to the backoffice alone) and never by the site. Harbor decides of every call
/// whose it is; the site only passes on who is logged in and the session.
/// </summary>
public static class HarborAi {
	public const string Cookie = "vns-harbor-ai";

	private static CookieOptions Options(HttpContext context) => new() {
		HttpOnly = true, Secure = context.Request.IsHttps, SameSite = SameSiteMode.Strict, Path = "/umbraco",
	};

	/// <summary>Opens the session, when the login link has a ticket. The login itself never fails for it</summary>
	public static async Task Open(HttpContext context, IHttpClientFactory clients, HarborConnection connection, string ticket, Guid user, string name, ILogger logger) {
		// One from a login before this is not this login's
		context.Response.Cookies.Delete(Cookie, Options(context));
		if (string.IsNullOrEmpty(ticket)) {
			return;
		}
		var (status, body) = await HarborApiController.AskHarbor(clients, connection, HttpMethod.Post, "ai/open", new { ticket, key = user.ToString("D"), name }, seconds: 5);
		if (status == 200 && body?.ValueKind == JsonValueKind.Object && body.Value.TryGetProperty("session", out var session) && session.GetString() is { Length: > 0 } secret) {
			context.Response.Cookies.Append(Cookie, secret, Options(context));
		} else {
			logger.LogWarning("VNS Harbor: Harbor AI was not opened for this login (HTTP {Status})", status);
		}
	}

	/// <summary>Who a call to Harbor AI is for: the Umbraco user by key, and the session their browser has</summary>
	public static Dictionary<string, string> Headers(HttpContext context, Guid user) {
		var headers = new Dictionary<string, string> { ["X-Harbor-Umbraco-User"] = user.ToString("D") };
		// As Harbor makes it, nothing else a browser may send
		if (context.Request.Cookies.TryGetValue(Cookie, out var session) && session is { Length: 64 } && session.All(char.IsAsciiHexDigitLower)) {
			headers["X-Harbor-Umbraco-Session"] = session;
		}
		return headers;
	}

	public static void Forget(HttpContext context) => context.Response.Cookies.Delete(Cookie, Options(context));
}

/// <summary>Logged out of the backoffice: the session is forgotten here and closed in Harbor</summary>
public sealed class HarborAiLogout(IHttpContextAccessor http, IWebHostEnvironment host, IHttpClientFactory clients): INotificationAsyncHandler<UserLogoutSuccessNotification> {
	public async Task HandleAsync(UserLogoutSuccessNotification notification, CancellationToken cancellationToken) {
		var context = http.HttpContext;
		if (context is null || !context.Request.Cookies.ContainsKey(HarborAi.Cookie)) {
			return;
		}
		var headers = HarborAi.Headers(context, Guid.Empty);
		if (!context.Response.HasStarted) {
			HarborAi.Forget(context);
		}
		if (HarborConnection.Read(host) is { Harbor.Length: > 0 } connection) {
			await HarborApiController.AskHarbor(clients, connection, HttpMethod.Post, "ai/close", new { }, headers, 3);
		}
	}
}
