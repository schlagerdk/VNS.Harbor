using Microsoft.Extensions.DependencyInjection;
using Umbraco.Cms.Core.Composing;
using Umbraco.Cms.Core.DependencyInjection;
using Umbraco.Cms.Core.Events;
using Umbraco.Cms.Core.Models.Membership;
using Umbraco.Cms.Core.Notifications;
using Umbraco.Cms.Core.Services;
using Umbraco.Cms.Core.Strings;

namespace VNS.Harbor;

public sealed class HarborComposer: IComposer {
	public void Compose(IUmbracoBuilder builder) {
		builder.Services.AddMemoryCache();
		// A redirect is not followed: Harbor answers the site itself, and an admin site kept to some addresses sends others
		// elsewhere (a page that answers 200), which must be seen as Harbor not reached
		builder.Services.AddHttpClient("VNS.Harbor").ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
		builder.AddNotificationAsyncHandler<UmbracoApplicationStartedNotification, HarborGroup>();
		// A file saved in the backoffice: Harbor told at once, so each save is a version of its own in its Changes
		builder.AddNotificationHandler<TemplateSavedNotification, HarborSaved>();
		builder.AddNotificationHandler<PartialViewSavedNotification, HarborSaved>();
		builder.AddNotificationHandler<ScriptSavedNotification, HarborSaved>();
		builder.AddNotificationHandler<StylesheetSavedNotification, HarborSaved>();
		// Who changed a page, a media item or a setting (a document type, a data type …): What differs shows it
		HarborItems.Register(builder);
		// Logged out: the Harbor AI session that came with a login from Harbor is over
		builder.AddNotificationAsyncHandler<UserLogoutSuccessNotification, HarborAiLogout>();
	}
}

/// <summary>
/// The user group whose members may use the Harbor Sync dashboard. It is made empty: nobody may until an administrator
/// adds them.
/// </summary>
public sealed class HarborGroup(IUserGroupService groups, IShortStringHelper strings): INotificationAsyncHandler<UmbracoApplicationStartedNotification> {
	public const string Alias = "vnsHarbor";
	public const string Name = "Harbor Sync";

	public async Task HandleAsync(UmbracoApplicationStartedNotification notification, CancellationToken cancellationToken) {
		var found = await groups.GetAsync(Alias);
		if (found is not null) {
			// Made as VNS Harbor Sync before 18.3.3: renamed once, a name an administrator gave it is kept
			if (found.Name == "VNS Harbor Sync") {
				found.Name = Name;
				await groups.UpdateAsync(found, Umbraco.Cms.Core.Constants.Security.SuperUserKey);
			}
			return;
		}
		var group = new UserGroup(strings, 0, Alias, Name, "icon-sync");
		await groups.CreateAsync(group, Umbraco.Cms.Core.Constants.Security.SuperUserKey);
	}
}
