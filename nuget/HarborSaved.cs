using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.Logging;
using Umbraco.Cms.Core.Events;
using Umbraco.Cms.Core.Notifications;
using Umbraco.Cms.Core.Security;

namespace VNS.Harbor;

/// <summary>
/// A file saved in the backoffice (a template, partial view, script or stylesheet) told to the Harbor that manages the
/// site, by whom: Harbor takes a snapshot of its folder at once, so each save is a version of its own in Changes, said
/// as Saved in Umbraco by that user. Sent after the save and not waited for: a Harbor that does not answer never holds
/// the save up. Without vns-harbor.json (a site Harbor did not publish) nothing is sent.
/// </summary>
public sealed class HarborSaved(IWebHostEnvironment host, IBackOfficeSecurityAccessor security, IHttpClientFactory clients, ILogger<HarborSaved> logger):
	INotificationHandler<TemplateSavedNotification>, INotificationHandler<PartialViewSavedNotification>,
	INotificationHandler<ScriptSavedNotification>, INotificationHandler<StylesheetSavedNotification> {
	public void Handle(TemplateSavedNotification notification) => Tell();
	public void Handle(PartialViewSavedNotification notification) => Tell();
	public void Handle(ScriptSavedNotification notification) => Tell();
	public void Handle(StylesheetSavedNotification notification) => Tell();

	private void Tell() {
		var connection = HarborConnection.Read(host);
		if (connection is null || string.IsNullOrEmpty(connection.Harbor) || string.IsNullOrEmpty(connection.Token)) {
			return;
		}
		// Who saved it, read now: the backoffice user is not known on the thread that sends it
		var who = security.BackOfficeSecurity?.CurrentUser?.Name ?? "";
		_ = System.Threading.Tasks.Task.Run(() => Send(connection, who));
	}

	private async System.Threading.Tasks.Task Send(HarborConnection connection, string who) {
		try {
			using var message = new HttpRequestMessage(HttpMethod.Post, connection.Harbor.TrimEnd('/') + "/api/harbor/v1/saved");
			message.Headers.Authorization = new AuthenticationHeaderValue("Bearer", connection.Token);
			message.Content = new StringContent(JsonSerializer.Serialize(new { who }), Encoding.UTF8, "application/json");
			using var client = clients.CreateClient("VNS.Harbor");
			client.Timeout = TimeSpan.FromSeconds(10);
			using var response = await client.SendAsync(message);
		} catch (Exception exception) when (exception is HttpRequestException or TaskCanceledException) {
			// Harbor takes the change anyway when it next looks at the folder (every half minute), without who saved it
			logger.LogDebug(exception, "Harbor was not told of a file saved in Umbraco");
		}
	}
}
