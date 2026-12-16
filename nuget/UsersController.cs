using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Caching.Memory;
using Microsoft.Extensions.Logging;
using Umbraco.Cms.Core.Models.Membership;
using Umbraco.Cms.Core.Services;

namespace VNS.Harbor;

/// <summary>
/// The backoffice users of this site for Harbor, where an administrator chooses what each may do with Harbor here. Asked
/// for with a one-time command signed with the site's login key, as an import is; nobody else gets an answer.
/// </summary>
[AllowAnonymous]
public sealed class UsersController(IWebHostEnvironment host, IUserService users, IMemoryCache used, ILogger<UsersController> logger): Controller {
	private const int PageSize = 200;
	private const int Most = 2000;

	// Umbraco keeps it in UTC, without saying so; its first day stands for never
	private static string? Utc(DateTime? time) => time is { Year: > 2000 } at
		? (at.Kind == DateTimeKind.Local ? at.ToUniversalTime() : DateTime.SpecifyKind(at, DateTimeKind.Utc)).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", System.Globalization.CultureInfo.InvariantCulture) : null;

	[HttpPost("/umbraco/vns-harbor/users")]
	public IActionResult List() {
		var connection = HarborConnection.Read(host);
		var token = Request.Headers["X-Harbor-Command"].ToString();
		var command = connection is null || string.IsNullOrEmpty(token) ? null : HarborCommand.Verify(token, connection.LoginKey, DateTimeOffset.UtcNow);
		if (connection is null || command is null || command.Action != "users" || command.Site != connection.Site || command.Environment != connection.Environment) {
			logger.LogWarning("VNS Harbor: a request for the site's users was refused");
			return Unauthorized();
		}
		// A command works once
		if (used.TryGetValue("vns-harbor-command:" + command.Nonce, out _)) {
			return Unauthorized();
		}
		used.Set("vns-harbor-command:" + command.Nonce, true, TimeSpan.FromMinutes(10));
		var found = new List<IUser>();
		for (var page = 0L; found.Count < Most; page++) {
			var some = users.GetAll(page, PageSize, out var total).ToList();
			found.AddRange(some);
			if (some.Count == 0 || found.Count >= total) {
				break;
			}
		}
		Response.Headers.CacheControl = "no-store";
		// An API user never opens the backoffice
		return Ok(new {
			users = found.Where(user => user.Kind != UserKind.Api).Select(user => new {
				key = user.Key.ToString("D"), name = user.Name, email = user.Email, login = user.Username, active = user.IsApproved && !user.IsLockedOut,
				state = user.IsLockedOut ? "locked" : user.UserState == UserState.Invited ? "invited" : user.IsApproved ? "active" : "disabled", lastLogin = Utc(user.LastLoginDate),
				groups = user.Groups.Select(group => group.Name).ToArray(), sections = user.AllowedSections.ToArray(),
			}).ToArray(),
		});
	}
}
