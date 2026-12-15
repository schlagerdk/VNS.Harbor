using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.Logging;
using Umbraco.Cms.Core.DependencyInjection;
using Umbraco.Cms.Core.Events;
using Umbraco.Cms.Core.Models;
using Umbraco.Cms.Core.Models.Entities;
using Umbraco.Cms.Core.Notifications;
using Umbraco.Cms.Core.Security;

namespace VNS.Harbor;

/// <summary>
/// Who saved, published, moved or deleted an item in the backoffice (a page, a media item, a document type, a data type
/// …), told to the Harbor that manages the site: uSync's files do not say it, and What differs shows it by each. Only
/// what a user did: an import or a scheduled publish is no one's. Told after the change and not waited for, those of one
/// second together (a page with everything under it, sorted or published), so it never holds the backoffice up.
/// </summary>
public sealed partial class HarborItems(IWebHostEnvironment host, IBackOfficeSecurityAccessor security, IHttpClientFactory clients, ILogger<HarborItems> logger):
	INotificationHandler<ContentSavedNotification>, INotificationHandler<ContentPublishedNotification>, INotificationHandler<ContentUnpublishedNotification>,
	INotificationHandler<ContentMovedNotification>, INotificationHandler<ContentSortedNotification>, INotificationHandler<ContentMovedToRecycleBinNotification>,
	INotificationHandler<ContentDeletedNotification>,
	INotificationHandler<MediaSavedNotification>, INotificationHandler<MediaMovedNotification>, INotificationHandler<MediaMovedToRecycleBinNotification>,
	INotificationHandler<MediaDeletedNotification>,
	INotificationHandler<DictionaryItemSavedNotification>, INotificationHandler<DictionaryItemMovedNotification>, INotificationHandler<DictionaryItemDeletedNotification>,
	INotificationHandler<ContentTypeSavedNotification>, INotificationHandler<ContentTypeMovedNotification>, INotificationHandler<ContentTypeDeletedNotification>,
	INotificationHandler<MediaTypeSavedNotification>, INotificationHandler<MediaTypeMovedNotification>, INotificationHandler<MediaTypeDeletedNotification>,
	INotificationHandler<MemberTypeSavedNotification>, INotificationHandler<MemberTypeMovedNotification>, INotificationHandler<MemberTypeDeletedNotification>,
	INotificationHandler<DataTypeSavedNotification>, INotificationHandler<DataTypeMovedNotification>, INotificationHandler<DataTypeDeletedNotification>,
	INotificationHandler<RelationTypeSavedNotification>, INotificationHandler<RelationTypeDeletedNotification>,
	INotificationHandler<LanguageSavedNotification>, INotificationHandler<LanguageDeletedNotification>,
	INotificationHandler<TemplateSavedNotification>, INotificationHandler<TemplateDeletedNotification> {

	// As Harbor has them: what was done, and the kind of sync that takes the item
	private const string Saved = "saved", Published = "published", Unpublished = "unpublished", Moved = "moved", Deleted = "deleted";
	private const string Settings = "settings", Content = "content", Media = "media";
	// The most told in one request
	private const int Most = 500;

	private sealed record Item(string id, string kind, string what, string who, string? file);

	private static readonly Lock Gate = new();
	private static List<Item> waiting = [];

	internal static void Register(IUmbracoBuilder builder) {
		// Each of the notifications above, so one cannot be handled here and not be registered
		foreach (var handled in typeof(HarborItems).GetInterfaces().Where(item => item.IsGenericType && item.GetGenericTypeDefinition() == typeof(INotificationHandler<>))) {
			builder.Services.Add(new(handled, typeof(HarborItems), Microsoft.Extensions.DependencyInjection.ServiceLifetime.Transient));
		}
	}

	public void Handle(ContentSavedNotification notification) => Tell(Content, Saved, notification.SavedEntities);
	public void Handle(ContentPublishedNotification notification) => Tell(Content, Published, notification.PublishedEntities);
	public void Handle(ContentUnpublishedNotification notification) => Tell(Content, Unpublished, notification.UnpublishedEntities);
	public void Handle(ContentMovedNotification notification) => Tell(Content, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(ContentSortedNotification notification) => Tell(Content, Moved, notification.SortedEntities);
	public void Handle(ContentMovedToRecycleBinNotification notification) => Tell(Content, Deleted, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(ContentDeletedNotification notification) => Tell(Content, Deleted, notification.DeletedEntities);
	public void Handle(MediaSavedNotification notification) => Tell(Media, Saved, notification.SavedEntities);
	public void Handle(MediaMovedNotification notification) => Tell(Media, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(MediaMovedToRecycleBinNotification notification) => Tell(Media, Deleted, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(MediaDeletedNotification notification) => Tell(Media, Deleted, notification.DeletedEntities);
	public void Handle(DictionaryItemSavedNotification notification) => Tell(Content, Saved, notification.SavedEntities);
	public void Handle(DictionaryItemMovedNotification notification) => Tell(Content, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(DictionaryItemDeletedNotification notification) => Tell(Content, Deleted, notification.DeletedEntities);
	public void Handle(ContentTypeSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(ContentTypeMovedNotification notification) => Tell(Settings, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(ContentTypeDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);
	public void Handle(MediaTypeSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(MediaTypeMovedNotification notification) => Tell(Settings, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(MediaTypeDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);
	public void Handle(MemberTypeSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(MemberTypeMovedNotification notification) => Tell(Settings, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(MemberTypeDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);
	public void Handle(DataTypeSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(DataTypeMovedNotification notification) => Tell(Settings, Moved, notification.MoveInfoCollection.Select(item => item.Entity));
	public void Handle(DataTypeDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);
	public void Handle(RelationTypeSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(RelationTypeDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);
	public void Handle(LanguageSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(LanguageDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);
	public void Handle(TemplateSavedNotification notification) => Tell(Settings, Saved, notification.SavedEntities);
	public void Handle(TemplateDeletedNotification notification) => Tell(Settings, Deleted, notification.DeletedEntities);

	private void Tell(string kind, string what, IEnumerable<IEntity> entities) {
		// Read now: the backoffice user is not known on the thread that sends it. None: an import, a scheduled publish
		var who = security.BackOfficeSecurity?.CurrentUser?.Name;
		if (string.IsNullOrEmpty(who)) {
			return;
		}
		var connection = HarborConnection.Read(host);
		if (connection is null || string.IsNullOrEmpty(connection.Harbor) || string.IsNullOrEmpty(connection.Token)) {
			return;
		}
		// A language by its code: uSync gives it a key of its own in its file
		var items = entities.Select(entity => new Item(entity is ILanguage language ? "language:" + language.IsoCode : entity.Key.ToString(),
			kind, what, who, entity is IMedia media ? MediaFile(media) : null)).ToList();
		bool first;
		lock (Gate) {
			first = waiting.Count == 0;
			waiting.AddRange(items);
			first = first && waiting.Count > 0;
		}
		if (first) {
			_ = System.Threading.Tasks.Task.Run(() => Send(connection));
		}
	}

	// The file of a media item (/media/abc/logo.png), which a sync sends beside uSync's file of it
	private static string? MediaFile(IMedia media) {
		var value = media.HasProperty(Umbraco.Cms.Core.Constants.Conventions.Media.File) ? media.GetValue(Umbraco.Cms.Core.Constants.Conventions.Media.File)?.ToString() : null;
		if (string.IsNullOrEmpty(value)) {
			return null;
		}
		if (value.StartsWith('{')) {
			try {
				using var json = JsonDocument.Parse(value);
				value = json.RootElement.TryGetProperty("src", out var source) ? source.GetString() : null;
			} catch (JsonException) {
				return null;
			}
		}
		return value is not null && MediaPath().IsMatch(value) ? value : null;
	}

	[GeneratedRegex("^/media/[^\0]+$")]
	private static partial Regex MediaPath();

	private async System.Threading.Tasks.Task Send(HarborConnection connection) {
		// Those of one change come one by one, and Save and publish as two
		await System.Threading.Tasks.Task.Delay(TimeSpan.FromSeconds(1));
		List<Item> items;
		lock (Gate) {
			items = waiting;
			waiting = [];
		}
		try {
			using var client = clients.CreateClient("VNS.Harbor");
			client.Timeout = TimeSpan.FromSeconds(10);
			foreach (var part in items.Chunk(Most)) {
				using var message = new HttpRequestMessage(HttpMethod.Post, connection.Harbor.TrimEnd('/') + "/api/harbor/v1/saved-items");
				message.Headers.Authorization = new AuthenticationHeaderValue("Bearer", connection.Token);
				message.Content = new StringContent(JsonSerializer.Serialize(new { items = part }), Encoding.UTF8, "application/json");
				using var response = await client.SendAsync(message);
			}
		} catch (Exception exception) when (exception is HttpRequestException or TaskCanceledException) {
			// What differs does not say who, then: the change itself is seen in the files
			logger.LogDebug(exception, "Harbor was not told who changed an item in Umbraco");
		}
	}
}
