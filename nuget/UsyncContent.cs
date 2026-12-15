using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using System.Xml;
using System.Xml.Linq;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.DependencyInjection;
using Umbraco.Cms.Core.Cache;
using Umbraco.Cms.Core.Services;
using Umbraco.Cms.Core.Web;
using Umbraco.Extensions;
using uSync.BackOffice;
using uSync.BackOffice.Configuration;
using uSync.BackOffice.Models;
using uSync.BackOffice.SyncHandlers;
using uSync.BackOffice.SyncHandlers.Models;
using uSync.Core;

namespace VNS.Harbor;

/// <summary>
/// The site's content (pages, media, dictionary, library elements) worked on as files by Harbor's AI, while the site runs:
/// uSync exports it as it is now to a folder of its own (never the site's uSync folder, whose content may be old, or kept
/// for a sync), and then imports the files there that were changed or added since, and no other. An item saved in Umbraco
/// after it was exported is not imported, so nobody's work is overwritten.
/// </summary>
/// <remarks>
/// As UsyncImport: uSync's types only inside method bodies, so no async and no lambda that has one of them.
/// </remarks>
public static class UsyncContent {
	/// <summary>Where the files are, in the folder the site runs from; Harbor tells the AI the same</summary>
	public const string Folder = "umbraco/Data/TEMP/VNS.Harbor/content";
	private const string Known = "umbraco/Data/TEMP/VNS.Harbor/content.json";
	// uSync's folders for what an editor makes. Not domains and webhooks: they belong to the environment
	private static readonly string[] Kinds = ["Dictionary", "Element", "Media", "Content"];

	/// <summary>A file as it was last exported or imported, and when</summary>
	public sealed record Kept(string Hash, DateTime When);

	private sealed record Changed(string Name, string Path, string Kind, XElement Node, string Hash) {
		public bool Deletes => Node.Name.LocalName == "Empty";
		public int Level => int.TryParse(Node.Attribute("Level")?.Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var level) ? level : 0;
	}

	private sealed record Request(IServiceScopeFactory Scopes, bool Export);

	public static Task<ImportResult> RunAsync(IServiceScopeFactory scopes, bool export) =>
		Task.Factory.StartNew(Run, new Request(scopes, export), CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default);

	private static ImportResult Run(object? state) {
		var request = (Request)state!;
		using var scope = request.Scopes.CreateScope();
		var provider = scope.ServiceProvider;
		using var context = provider.GetRequiredService<IUmbracoContextFactory>().EnsureUmbracoContext();
		var root = provider.GetRequiredService<IWebHostEnvironment>().ContentRootPath;
		return request.Export ? Export(provider, root) : Import(provider, root);
	}

	private static ImportResult Export(IServiceProvider provider, string root) {
		var folder = Path.Combine(root, Folder);
		if (Directory.Exists(folder)) {
			Directory.Delete(folder, true);
		}
		Directory.CreateDirectory(folder);
		// Before the export: what is saved while it runs counts as saved after it
		var now = DateTime.UtcNow;
		var problems = new List<string>();
		var failed = 0;
		foreach (var pair in provider.GetRequiredService<ISyncHandlerFactory>().GetValidHandlers(Handled(provider))) {
			if (!Kinds.Contains(pair.Handler.DefaultFolder)) {
				continue;
			}
			var actions = pair.Handler.ExportAllAsync([Path.Combine(folder, pair.Handler.DefaultFolder)], pair.Settings, null).GetAwaiter().GetResult();
			foreach (var action in actions) {
				if (!action.Success) {
					failed++;
					Tell(problems, action.Name, action.Message ?? action.Exception?.Message ?? "not exported");
				}
			}
		}
		var known = new Dictionary<string, Kept>();
		foreach (var path in Directory.EnumerateFiles(folder, "*.config", SearchOption.AllDirectories)) {
			known[NameOf(folder, path)] = new Kept(Hash(path), now);
		}
		Keep(root, known);
		return new ImportResult(known.Count, 0, failed, problems, []);
	}

	private static ImportResult Import(IServiceProvider provider, string root) {
		var folder = Path.Combine(root, Folder);
		var known = Read(root);
		if (known is null || !Directory.Exists(folder)) {
			throw new InvalidOperationException("the content was not exported first");
		}
		var problems = new List<string>();
		var items = new List<string>();
		var failed = 0;
		var files = new List<Changed>();
		foreach (var path in Directory.EnumerateFiles(folder, "*.config", SearchOption.AllDirectories)) {
			var name = NameOf(folder, path);
			var hash = Hash(path);
			if (known.TryGetValue(name, out var before) && before.Hash == hash) {
				continue;
			}
			try {
				var node = XElement.Load(path);
				if (!Guid.TryParse(node.Attribute("Key")?.Value, out var key) || key == Guid.Empty) {
					throw new XmlException("it has no Key");
				}
				if (Saved(provider, name.Split('/')[0], key) is { } saved && (before is null || saved > before.When.AddSeconds(1))) {
					throw new XmlException("it was saved in Umbraco after the export: export again, and make the change in the new file");
				}
				files.Add(new Changed(name, path, name.Split('/')[0], node, hash));
			} catch (XmlException exception) {
				failed++;
				Tell(problems, name, exception.Message);
			}
		}
		// Each kind in turn, a page before those under it; what is deleted after all that is made or moved
		files = files.OrderBy(file => file.Deletes).ThenBy(file => Array.IndexOf(Kinds, file.Kind)).ThenBy(file => file.Level).ToList();
		var changed = 0;
		var content = false;
		// Not paused: uSync writes what it saves here to the site's uSync folder, where the site does so for an editor's save
		var options = new uSyncImportOptions { PauseDuringImport = false };
		var handlers = provider.GetRequiredService<ISyncHandlerFactory>().GetValidHandlers(Handled(provider)).ToList();
		var done = new List<Changed>();
		foreach (var file in files) {
			var good = false;
			foreach (var pair in handlers) {
				if (pair.Handler.DefaultFolder != file.Kind) {
					continue;
				}
				good = true;
				foreach (var action in pair.Handler.ImportElementAsync(file.Node, file.Path, pair.Settings, options).GetAwaiter().GetResult()) {
					if (!action.Success) {
						good = false;
						Tell(problems, action.Name, action.Message ?? action.Exception?.Message ?? "not imported");
					// As uSync counts them: Hidden is only a deleted item's file passed over, said again at every import
					} else if (action.Change > ChangeType.NoChange && action.Change < ChangeType.Hidden) {
						changed++;
						content |= file.Kind is "Content" or "Element";
						if (items.Count < 30) {
							items.Add($"{action.Name} ({action.ItemType}, {action.Change})");
						}
					}
				}
			}
			if (good) {
				done.Add(file);
			} else {
				failed++;
			}
		}
		// What points at another item (a page picked on a page made in the same import) is set once all are there
		foreach (var file in done) {
			var good = true;
			foreach (var pair in handlers) {
				if (file.Deletes || pair.Handler.DefaultFolder != file.Kind) {
					continue;
				}
				var first = new uSyncAction { Success = true, Name = file.Name, ItemType = pair.Handler.ItemType, FileName = file.Path };
				foreach (var action in pair.Handler.ImportSecondPassAsync(first, pair.Settings, options).GetAwaiter().GetResult()) {
					if (!action.Success) {
						good = false;
						Tell(problems, action.Name, action.Message ?? action.Exception?.Message ?? "not imported");
					}
				}
			}
			if (good) {
				known[file.Name] = new Kept(file.Hash, DateTime.UtcNow);
			} else {
				failed++;
			}
		}
		Keep(root, known);
		if (content) {
			provider.GetRequiredService<DistributedCache>().RefreshAllPublishedSnapshot();
		}
		return new ImportResult(files.Count, changed, failed, problems, items);
	}
	// Those turned off in the site's uSync too: off says that an editor's save is not written to its files, or that a sync
	// does not take them, and neither happens here
	private static SyncHandlerOptions Handled(IServiceProvider provider) =>
		new(provider.GetRequiredService<ISyncConfigService>().Settings.DefaultSet) { IncludeDisabled = true };

	/// <summary>When a page or a media item was last saved, or null when it is not there (or is another kind)</summary>
	private static DateTime? Saved(IServiceProvider provider, string kind, Guid key) {
		DateTime? saved = kind switch {
			"Content" => provider.GetRequiredService<IContentService>().GetById(key)?.UpdateDate,
			"Media" => provider.GetRequiredService<IMediaService>().GetById(key)?.UpdateDate,
			_ => null,
		};
		return saved is { } when ? when.Kind == DateTimeKind.Local ? when.ToUniversalTime() : DateTime.SpecifyKind(when, DateTimeKind.Utc) : null;
	}

	private static void Tell(List<string> problems, string name, string what) {
		if (problems.Count < 20) {
			problems.Add($"{name}: {what}");
		}
	}

	private static string NameOf(string folder, string path) => Path.GetRelativePath(folder, path).Replace('\\', '/');

	private static string Hash(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));

	private static Dictionary<string, Kept>? Read(string root) {
		try {
			var path = Path.Combine(root, Known);
			return File.Exists(path) ? JsonSerializer.Deserialize<Dictionary<string, Kept>>(File.ReadAllText(path)) : null;
		} catch (JsonException) {
			return null;
		}
	}

	private static void Keep(string root, Dictionary<string, Kept> known) => File.WriteAllText(Path.Combine(root, Known), JsonSerializer.Serialize(known));
}
