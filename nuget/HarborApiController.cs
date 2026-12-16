using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging;
using Umbraco.Cms.Api.Management.Controllers;
using Umbraco.Cms.Api.Management.Routing;
using Umbraco.Cms.Core.Security;

namespace VNS.Harbor;

/// <summary>
/// The dashboard's way to Harbor: what this site may sync to, starting a sync, and its steps. The site asks Harbor with
/// its own token (vns-harbor.json) and names the Umbraco user: what they may do is chosen in Harbor and decided there.
/// </summary>
[VersionedApiBackOfficeRoute("vns-harbor")]
[ApiExplorerSettings(GroupName = "VNS Harbor")]
public sealed class HarborApiController(IWebHostEnvironment host, IBackOfficeSecurityAccessor security, IHttpClientFactory clients, ILogger<HarborApiController> logger): ManagementApiControllerBase {
	/// <summary>Harbor's addresses for a call made for an Umbraco user, where it decides what they may. A Harbor older than
	/// 1.6.18 does not have them, so nobody gets more from it than from a newer one</summary>
	internal const string AsUser = "user/";

	/// <summary>Who a call is for: the Umbraco user by key, or null when nobody is logged in</summary>
	internal static Dictionary<string, string>? For(IBackOfficeSecurityAccessor security) =>
		security.BackOfficeSecurity?.CurrentUser is { } user ? new() { ["X-Harbor-Umbraco-User"] = user.Key.ToString("D") } : null;

	/// <summary>What the user may do with Harbor here, for the tabs and their buttons: nothing when Harbor does not say</summary>
	[HttpGet("access")]
	public async Task<IActionResult> Access() {
		var connection = HarborConnection.Read(host);
		if (For(security) is not { } headers || connection is null || string.IsNullOrEmpty(connection.Harbor)) {
			return Ok(new { });
		}
		var (status, body) = await AskHarbor(clients, connection, HttpMethod.Get, AsUser + "access", null, headers);
		// Harbor out of reach is told apart from having no access: the tab then stays as it was
		return status == 200 && body is not null ? Ok(body) : Ok(new { reachable = status is not 0 and < 500 });
	}

	[HttpGet("status")]
	public async Task<IActionResult> Status() {
		var connection = HarborConnection.Read(host);
		if (For(security) is not { } headers) {
			return Forbid();
		}
		if (connection is null || string.IsNullOrEmpty(connection.Harbor)) {
			return Ok(new { allowed = true, connected = false });
		}
		var (status, body, redirect, signed) = await Ask(clients, connection, HttpMethod.Get, AsUser + "site", null, headers);
		// Reached only when Harbor itself answered (signed): a page from elsewhere (a redirect, a proxy's error) is not
		// its answer. Why goes to the site's log, with Harbor's address, never to the backoffice: it is nothing to its users
		var reachable = status == 200 && body?.ValueKind == JsonValueKind.Object;
		LogUnreachable(connection.Harbor, reachable ? null
			: status == 0 ? "it did not answer over HTTPS"
			: redirect is not null ? $"the request was sent on to {redirect}: when the admin site is kept to some addresses, this server's own address must be one of them"
			: status >= 500 ? $"HTTP {status}: Harbor is restarting or stopped"
			: !signed ? $"HTTP {status}, not signed with this site's key: something else answers there, or a Harbor older than 1.0.134"
			: status == 404 ? "HTTP 404: the site is not there, or Harbor is older than 1.6.18, which this package needs"
			: $"Harbor answered HTTP {status}");
		return Ok(new { allowed = !reachable || MaySync(body!.Value), connected = true, reachable, site = reachable ? body : null });
	}

	// Any of Harbor Sync's rights
	private static bool MaySync(JsonElement site) => site.TryGetProperty("access", out var access) && access.TryGetProperty("sync", out var sync)
		&& sync.EnumerateObject().Any(right => right.Value.ValueKind == JsonValueKind.True);

	// The dashboards ask every half minute: a reason is logged when it is new, not each time
	private static string? unreachable;

	private void LogUnreachable(string harbor, string? reason) {
		if (Interlocked.Exchange(ref unreachable, reason) != reason && reason is not null) {
			logger.LogWarning("VNS Harbor: Harbor at {Harbor} could not be reached: {Reason}", harbor, reason);
		}
	}

	public sealed record SyncRequest(string Destination, string What);

	[HttpPost("sync")]
	public async Task<IActionResult> Sync([FromBody] SyncRequest request) {
		var connection = HarborConnection.Read(host);
		if (For(security) is not { } headers || connection is null) {
			return Forbid();
		}
		// Who asked, for Harbor's sync history: the Umbraco user, by name
		var who = security.BackOfficeSecurity?.CurrentUser?.Name ?? "";
		var (status, body, _, _) = await Ask(clients, connection, HttpMethod.Post, AsUser + "sync", new { destination = request.Destination, what = request.What, who }, headers);
		return StatusCode(status == 0 || body is null ? StatusCodes.Status502BadGateway : status, body);
	}

	[HttpGet("task/{id}")]
	public async Task<IActionResult> Task(string id) {
		var connection = HarborConnection.Read(host);
		if (For(security) is not { } headers || connection is null || !System.Text.RegularExpressions.Regex.IsMatch(id, "^[0-9a-f]{12}$")) {
			return Forbid();
		}
		var (status, body, _, _) = await Ask(clients, connection, HttpMethod.Get, AsUser + "task/" + id, null, headers);
		return StatusCode(status == 0 || body is null ? StatusCodes.Status502BadGateway : status, body);
	}

	/// <summary>What a sync of settings or data from this site would change on one of its environments, file by file
	/// (What differs on its card); with path, that one file as the environment has it and as this site has it</summary>
	[HttpGet("diff")]
	public async Task<IActionResult> Diff(string destination, string what, string? path = null) {
		var connection = HarborConnection.Read(host);
		if (For(security) is not { } headers || connection is null) {
			return Forbid();
		}
		var query = "destination=" + Uri.EscapeDataString(destination ?? "") + "&what=" + Uri.EscapeDataString(what ?? "");
		var (status, body, _, _) = path is null
			? await Ask(clients, connection, HttpMethod.Get, AsUser + "sync-diff?" + query, null, headers)
			: await Ask(clients, connection, HttpMethod.Get, AsUser + "sync-diff/file?" + query + "&path=" + Uri.EscapeDataString(path), null, headers);
		return StatusCode(status == 0 || body is null ? StatusCodes.Status502BadGateway : status, body);
	}

	/// <summary>The files a sync from or to this site changed, by name, for its row in History</summary>
	[HttpGet("synced/{id}")]
	public async Task<IActionResult> Synced(string id) {
		var connection = HarborConnection.Read(host);
		if (For(security) is not { } headers || connection is null || !System.Text.RegularExpressions.Regex.IsMatch(id, "^[0-9a-f]{12}$")) {
			return Forbid();
		}
		var (status, body, _, _) = await Ask(clients, connection, HttpMethod.Get, AsUser + "sync-files?id=" + id, null, headers);
		return StatusCode(status == 0 || body is null ? StatusCodes.Status502BadGateway : status, body);
	}

	/// <summary>Harbor's answer, as Ask gives it: for the Harbor Changes dashboard</summary>
	internal static async Task<(int Status, JsonElement? Body)> AskHarbor(IHttpClientFactory clients, HarborConnection connection, HttpMethod method, string path, object? content,
		IReadOnlyDictionary<string, string>? headers = null, int seconds = 15) {
		var (status, body, _, _) = await Ask(clients, connection, method, path, content, headers, seconds);
		return (status, body);
	}

	/// <summary>Harbor's answer as JSON, or status 0 when it could not be reached. Body is null unless Harbor itself
	/// answered: its X-Harbor-Signature is an HMAC-SHA256 with this site's token over the nonce sent here and the answer's
	/// bytes, so a page from elsewhere (a proxy's error, another server's JSON) or an earlier answer is never taken.
	/// A redirect is not followed: where it pointed is told.</summary>
	private static async Task<(int Status, JsonElement? Body, string? Redirect, bool Signed)> Ask(IHttpClientFactory clients, HarborConnection connection, HttpMethod method, string path, object? content,
		IReadOnlyDictionary<string, string>? headers = null, int seconds = 15) {
		using var message = new HttpRequestMessage(method, connection.Harbor.TrimEnd('/') + "/api/harbor/v1/" + path);
		message.Headers.Authorization = new AuthenticationHeaderValue("Bearer", connection.Token);
		var nonce = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(16));
		message.Headers.Add("X-Harbor-Nonce", nonce);
		foreach (var (name, value) in headers ?? new Dictionary<string, string>()) {
			message.Headers.Add(name, value);
		}
		if (content is not null) {
			message.Content = new StringContent(JsonSerializer.Serialize(content), Encoding.UTF8, "application/json");
		}
		try {
			using var client = clients.CreateClient("VNS.Harbor");
			client.Timeout = TimeSpan.FromSeconds(seconds);
			using var response = await client.SendAsync(message);
			var bytes = await response.Content.ReadAsByteArrayAsync();
			var status = (int)response.StatusCode;
			var redirect = status is >= 300 and < 400 ? response.Headers.Location?.ToString() : null;
			var signed = Signed(connection.Token, nonce, bytes, response.Headers.TryGetValues("X-Harbor-Signature", out var values) ? values.FirstOrDefault() : null);
			JsonElement? body = null;
			if (signed) {
				try {
					body = JsonDocument.Parse(bytes.Length == 0 ? "{}"u8.ToArray() : bytes).RootElement.Clone();
				} catch (JsonException) {
				}
			}
			return (status, body, redirect, signed);
		} catch (Exception exception) when (exception is HttpRequestException or TaskCanceledException) {
			return (0, null, null, false);
		}
	}

	/// <summary>Whether Harbor signed this answer to this request (Ask)</summary>
	internal static bool Signed(string token, string nonce, byte[] body, string? signature) {
		if (string.IsNullOrEmpty(token) || signature is null || signature.Length != 64) {
			return false;
		}
		var signedBytes = new byte[nonce.Length + 1 + body.Length];
		Encoding.ASCII.GetBytes(nonce + "\n").CopyTo(signedBytes, 0);
		body.CopyTo(signedBytes, nonce.Length + 1);
		var expected = HMACSHA256.HashData(Encoding.UTF8.GetBytes(token), signedBytes);
		try {
			return CryptographicOperations.FixedTimeEquals(expected, Convert.FromHexString(signature));
		} catch (FormatException) {
			return false;
		}
	}
}
