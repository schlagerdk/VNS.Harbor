using Microsoft.Extensions.DependencyInjection;
using Umbraco.Cms.Core.Composing;
using Umbraco.Cms.Core.DependencyInjection;
using Umbraco.Cms.Core.Notifications;

namespace VNS.Harbor;

public sealed class HarborComposer: IComposer {
	public void Compose(IUmbracoBuilder builder) {
		builder.Services.AddMemoryCache();
		// A redirect is not followed: Harbor answers the site itself, and an admin site kept to some addresses sends others
		// elsewhere (a page that answers 200), which must be seen as Harbor not reached
		builder.Services.AddHttpClient("VNS.Harbor").ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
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
