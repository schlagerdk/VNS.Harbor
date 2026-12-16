using System.Text.Encodings.Web;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Caching.Memory;
using Microsoft.Extensions.Logging;
using Umbraco.Cms.Core.Security;
using Umbraco.Cms.Web.Common.Security;

namespace VNS.Harbor;

/// <summary>
/// The Harbor admin's Backend button: a one-time link that signs the Umbraco user chosen for this site in, with
/// Umbraco's own sign-in, and opens the backoffice. Any problem gives the backoffice's own login, never the reason.
/// </summary>
[AllowAnonymous]
public sealed class LoginController(
	IWebHostEnvironment host,
	IBackOfficeUserManager users,
	IBackOfficeSignInManager signIn,
	IMemoryCache used,
	IHttpClientFactory clients,
	ILogger<LoginController> logger): Controller {
	// Where Umbraco keeps the backoffice's tokens, with __Host- before the name over HTTPS
	private static readonly string[] TokenCookies = ["umbAccessToken", "umbRefreshToken"];

	[HttpGet("/umbraco/vns-harbor/login")]
	public async Task<IActionResult> Login(string? token, [FromQuery(Name = "return")] string? returnPath) {
		// Only somewhere in the backoffice
		var target = returnPath is not null && returnPath.StartsWith("/umbraco/", StringComparison.Ordinal) && !returnPath.Contains("//") ? returnPath : "/umbraco";
		var connection = HarborConnection.Read(host);
		var login = connection is null || string.IsNullOrEmpty(token) ? null : LoginToken.Verify(token, connection.LoginKey, DateTimeOffset.UtcNow);
		if (connection is null || login is null || login.Site != connection.Site || login.Environment != connection.Environment) {
			logger.LogWarning("VNS Harbor: a backoffice login link was refused");
			return Redirect("/umbraco");
		}
		// A link works once
		if (used.TryGetValue("vns-harbor-login:" + login.Nonce, out _)) {
			logger.LogWarning("VNS Harbor: a backoffice login link was used again");
			return Redirect("/umbraco");
		}
		used.Set("vns-harbor-login:" + login.Nonce, true, TimeSpan.FromMinutes(10));
		var user = await users.FindByEmailAsync(login.User) ?? await users.FindByNameAsync(login.User);
		if (user is null || !user.IsApproved || user.IsLockedOut) {
			logger.LogWarning("VNS Harbor: the Umbraco user {User} for backoffice logins was not found or may not log in", login.User);
			return Redirect("/umbraco");
		}
		await signIn.SignInAsync(user, isPersistent: false);
		await HarborAi.Open(HttpContext, clients, connection, login.Ai, user.Key, user.Name ?? "", logger);
		logger.LogInformation("VNS Harbor: {User} logged in to the backoffice from Harbor", login.User);
		return ForgetTokens() ? Handover(target) : Redirect(target);
	}

	/// <summary>
	/// Someone logged in already has tokens, which the backoffice goes on with: it opened as them, also after the sign-in
	/// of another. Without them it asks who is signed in. Whether there were any.
	/// </summary>
	private bool ForgetTokens() {
		var found = Request.Cookies.Keys.Where(name => TokenCookies.Contains(name.Replace("__Host-", ""))).ToList();
		foreach (var name in found) {
			Response.Cookies.Delete(name, new CookieOptions { Path = "/", HttpOnly = true, Secure = Request.IsHttps || name.StartsWith("__Host-", StringComparison.Ordinal) });
		}
		return found.Count > 0;
	}

	/// <summary>Another open tab hands its session on to a new one, so they are told it is over on the way (login.js)</summary>
	private ContentResult Handover(string target) {
		Response.Headers.CacheControl = "no-store";
		var to = HtmlEncoder.Default.Encode(target);
		var version = typeof(LoginController).Assembly.ManifestModule.ModuleVersionId.ToString("N");
		return Content($"""
			<!DOCTYPE html>
			<html lang="en">
			<head>
				<meta charset="utf-8">
				<title>Umbraco</title>
				<meta http-equiv="refresh" content="2;url={to}">
				<script src="/App_Plugins/VNS.Harbor/login.js?v={version}" data-to="{to}"></script>
			</head>
			<body></body>
			</html>
			""", "text/html; charset=utf-8");
	}
}
