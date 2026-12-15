using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Umbraco.Cms.Api.Management.Controllers;
using Umbraco.Cms.Api.Management.Routing;
using Umbraco.Cms.Core.Security;

namespace VNS.Harbor;

/// <summary>
/// The Harbor AI dashboard's way to Harbor: whether it is this user's, the chat, the earlier chats, and the images and
/// files a message points at. Nothing is decided
/// here: Harbor is told who is logged in and answers only a Harbor user linked to them. Claude runs in Harbor, never in
/// the site.
/// </summary>
[VersionedApiBackOfficeRoute("vns-harbor/ai")]
[ApiExplorerSettings(GroupName = "VNS Harbor")]
public sealed class HarborAiController(IWebHostEnvironment host, IBackOfficeSecurityAccessor security, IHttpClientFactory clients): ManagementApiControllerBase {
	private const int MaxText = 20000;
	private const int MaxRefs = 8;
	// An image of 10 MB (Harbor's limit) as base64, and a little over: Harbor says what is wrong with it
	private const int MaxImage = 14_500_000;

	[HttpGet("")]
	public async Task<IActionResult> State() {
		var connection = HarborConnection.Read(host);
		var user = security.BackOfficeSecurity?.CurrentUser;
		if (user is null || connection is null || string.IsNullOrEmpty(connection.Harbor)) {
			return Ok(new { available = false });
		}
		var (status, body) = await HarborApiController.AskHarbor(clients, connection, HttpMethod.Get, "ai", null, HarborAi.Headers(HttpContext, user.Key));
		// Harbor out of reach is told apart from not being theirs: the dashboard then asks again
		return status == 200 && body is not null ? Ok(body) : Ok(new { available = false, reachable = status is not 0 and < 500 });
	}

	[HttpGet("chat")]
	public Task<IActionResult> Read(int after = 0) => Pass(HttpMethod.Get, "ai/chat?after=" + after, null, 30);

	/// <summary>Refs: the images (by the name Harbor gave them) and files it points at, as Harbor takes and checks them</summary>
	public sealed record Message(string Text, JsonElement? Refs = null);

	[HttpPost("chat")]
	public Task<IActionResult> Send([FromBody] Message message) =>
		string.IsNullOrWhiteSpace(message.Text) || message.Text.Length > MaxText || message.Refs is { } refs && (refs.ValueKind != JsonValueKind.Array || refs.GetArrayLength() > MaxRefs)
			? System.Threading.Tasks.Task.FromResult<IActionResult>(BadRequest())
			// The site's files are kept as they are before Claude starts: on a large site that takes a while
			: Pass(HttpMethod.Post, "ai/chat", new { text = message.Text, refs = message.Refs }, 90);

	// New chat keeps the one there among the earlier ones; stop only stops what Claude does; forget deletes the chat
	[HttpDelete("chat")]
	public Task<IActionResult> End(bool stop = false, bool forget = false) => Pass(HttpMethod.Delete, "ai/chat", new { stop, forget }, 30);

	[HttpGet("chats")]
	public Task<IActionResult> Earlier() => Pass(HttpMethod.Get, "ai/chats", null, 15);

	public sealed record Chosen(string Id);

	[HttpPost("chats")]
	public Task<IActionResult> Open([FromBody] Chosen chat) => Pass(HttpMethod.Post, "ai/chats", new { id = chat.Id }, 30);

	// One: without an id Harbor would delete them all
	[HttpDelete("chats/{id}")]
	public Task<IActionResult> Delete(string id) => Pass(HttpMethod.Delete, "ai/chats", new { id }, 30);

	// An image kept in Harbor for a message (its name is the answer), and one shown: Harbor's answers are JSON, its bytes in it
	public sealed record Picture(string Data);

	[HttpPost("image")]
	public Task<IActionResult> AddImage([FromBody] Picture picture) =>
		string.IsNullOrEmpty(picture.Data) || picture.Data.Length > MaxImage
			? System.Threading.Tasks.Task.FromResult<IActionResult>(StatusCode(StatusCodes.Status413PayloadTooLarge))
			: Pass(HttpMethod.Post, "ai/image", new { data = picture.Data }, 60);

	[HttpGet("image")]
	public Task<IActionResult> Image(string image) => Pass(HttpMethod.Get, "ai/image?image=" + Uri.EscapeDataString(image), null, 30);

	// The site's files, to point at one: a folder's (with no path, where the site runs), and one's text
	[HttpGet("files")]
	public Task<IActionResult> Files(string? path = null) => Pass(HttpMethod.Get, "ai/files" + (path is null ? "" : "?path=" + Uri.EscapeDataString(path)), null, 30);

	[HttpGet("file")]
	public Task<IActionResult> Text(string path) => Pass(HttpMethod.Get, "ai/file?path=" + Uri.EscapeDataString(path), null, 30);

	private async Task<IActionResult> Pass(HttpMethod method, string path, object? content, int seconds) {
		var connection = HarborConnection.Read(host);
		var user = security.BackOfficeSecurity?.CurrentUser;
		if (user is null || connection is null || string.IsNullOrEmpty(connection.Harbor)) {
			return Forbid();
		}
		var (status, body) = await HarborApiController.AskHarbor(clients, connection, method, path, content, HarborAi.Headers(HttpContext, user.Key), seconds);
		return StatusCode(status == 0 || body is null ? StatusCodes.Status502BadGateway : status, body);
	}
}
