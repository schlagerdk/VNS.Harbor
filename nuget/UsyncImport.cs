using Microsoft.Extensions.DependencyInjection;
using Umbraco.Cms.Core.Web;
using uSync.BackOffice;
using uSync.BackOffice.Configuration;
using uSync.BackOffice.SyncHandlers.Models;
using uSync.Core;

namespace VNS.Harbor;

/// <summary>What an import did: how many items it changed, and those it could not import, by name and why</summary>
public sealed record ImportResult(int Changed, int Failed, IReadOnlyList<string> Problems);

/// <summary>
/// uSync's own import of one group (Settings, or Content, which takes content, media and dictionary), from the folders
/// uSync is set up with, as its Import button does: only what differs is imported. The types of uSync are used only
/// here, so a site without uSync loads none of them (Installed tells first).
/// </summary>
/// <remarks>
/// Only inside method bodies, never in a type's shape: Umbraco reads every type of this assembly as the site starts, and
/// a type that holds one of uSync's types (an async method's state machine with its awaiter, a lambda's closure) cannot
/// be loaded where uSync is not, which stopped such a site from starting (18.4.0.2). So no async, no lambdas, here.
/// </remarks>
public static class UsyncImport {
	public static bool Installed {
		get {
			foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies()) {
				if (assembly.GetName().Name == "uSync.BackOffice") {
					return true;
				}
			}
			return false;
		}
	}

	/// <summary>Run after the request that started it has ended: its own scope, from the application's scope factory, as
	/// the request's services are disposed with it</summary>
	public static Task<ImportResult> RunAsync(IServiceScopeFactory scopes, string group) =>
		Task.Factory.StartNew(Run, new Request(scopes, group), CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);

	private sealed record Request(IServiceScopeFactory Scopes, string Group);

	private static ImportResult Run(object? state) {
		var request = (Request)state!;
		using var scope = request.Scopes.CreateScope();
		var provider = scope.ServiceProvider;
		// The import saves through Umbraco's services, which want an Umbraco context on this thread
		using var context = provider.GetRequiredService<IUmbracoContextFactory>().EnsureUmbracoContext();
		var folders = provider.GetRequiredService<ISyncConfigService>().GetFolders();
		var actions = provider.GetRequiredService<ISyncService>().StartupImportAsync(folders, false, new SyncHandlerOptions(request.Group), null).GetAwaiter().GetResult();
		var changed = 0;
		var failed = 0;
		var problems = new List<string>();
		foreach (var action in actions) {
			if (!action.Success) {
				failed++;
				if (problems.Count < 20) {
					problems.Add($"{action.Name}: {action.Message ?? action.Exception?.Message ?? "not imported"}");
				}
			} else if (action.Change > ChangeType.NoChange) {
				changed++;
			}
		}
		return new ImportResult(changed, failed, problems);
	}
}
