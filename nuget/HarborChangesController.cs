using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Umbraco.Cms.Api.Management.Controllers;
using Umbraco.Cms.Api.Management.Routing;
using Umbraco.Cms.Core.Security;

namespace VNS.Harbor;

/// <summary>
/// The Harbor Changes dashboard's way to Harbor: what changed in this site's files, a file's versions and one of them,
/// and Accept or Roll back of one file, as in Harbor's Changes. The files are the templates, views, scripts and
/// stylesheets edited in Settings. Harbor is told who is logged in and decides what they may, as chosen there. Turning
/// Changes off and Clear stay in Harbor.
/// </summary>
[VersionedApiBackOfficeRoute("vns-harbor/changes")]
[ApiExplorerSettings(GroupName = "VNS Harbor")]
public sealed class HarborChangesController(IWebHostEnvironment host, IBackOfficeSecurityAccessor security, IHttpClientFactory clients): ManagementApiControllerBase {
	// A file's path in the folder, a snapshot's id: no more than Harbor takes
	private const int MaxPath = 1024;

	[HttpGet("")]
	public async Task<IActionResult> List() {
		var connection = HarborConnection.Read(host);
		if (HarborApiController.For(security) is not { } headers) {
			return Forbid();
		}
		if (connection is null || string.IsNullOrEmpty(connection.Harbor)) {
			return Ok(new { allowed = true, connected = false });
		}
		var (status, body) = await HarborApiController.AskHarbor(clients, connection, HttpMethod.Get, HarborApiController.AsUser + "changes", null, headers);
		return Ok(new { allowed = status != StatusCodes.Status403Forbidden, connected = true, answer = status, changes = status == 200 ? body : null,
			error = status != 200 && body?.ValueKind == JsonValueKind.Object && body.Value.TryGetProperty("error", out var said) ? said.GetString() : null });
	}

	[HttpGet("versions")]
	public Task<IActionResult> Versions(string path) => Pass(HttpMethod.Get, "changes/versions?path=" + Uri.EscapeDataString(path ?? ""), path, null);

	[HttpGet("file")]
	public Task<IActionResult> Compare(string path, string? since = null, string? until = null) =>
		Pass(HttpMethod.Get, "changes/file?path=" + Uri.EscapeDataString(path ?? "") + "&since=" + Uri.EscapeDataString(since ?? "") + "&until=" + Uri.EscapeDataString(until ?? ""), path, null, since, until);

	public sealed record FileRequest(string Path, string? Since);

	[HttpPost("accept")]
	public Task<IActionResult> Accept([FromBody] FileRequest request) =>
		Pass(HttpMethod.Post, "changes/accept", request.Path, new { path = request.Path, who = Who });

	[HttpPost("rollback")]
	public Task<IActionResult> Rollback([FromBody] FileRequest request) =>
		Pass(HttpMethod.Post, "changes/rollback", request.Path, new { path = request.Path, since = request.Since ?? "", who = Who }, request.Since);

	// Who did it, for the history: the Umbraco user, by name
	private string Who => security.BackOfficeSecurity?.CurrentUser?.Name ?? "";

	private async Task<IActionResult> Pass(HttpMethod method, string path, string? file, object? content, params string?[] snapshots) {
		var connection = HarborConnection.Read(host);
		if (HarborApiController.For(security) is not { } headers || connection is null || string.IsNullOrEmpty(connection.Harbor)) {
			return Forbid();
		}
		if (string.IsNullOrWhiteSpace(file) || file.Length > MaxPath || snapshots.Any(snapshot => snapshot is { Length: > 64 })) {
			return BadRequest();
		}
		var (status, body) = await HarborApiController.AskHarbor(clients, connection, method, HarborApiController.AsUser + path, content, headers);
		return StatusCode(status == 0 || body is null ? StatusCodes.Status502BadGateway : status, body);
	}
}
