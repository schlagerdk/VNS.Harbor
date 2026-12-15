# VNS Harbor

VNS Harbor for Umbraco 18. Its versions follow Umbraco's: its first three numbers are the Umbraco version it needs at least, and a fourth number is a fix of the package for that same Umbraco. It links an Umbraco site to VNS Harbor, the server admin that hosts and publishes it.

- **Log in from Harbor:** the Backend button in the Harbor admin opens the site's backoffice already logged in, with no Umbraco password stored or sent.
- **Sync from the backoffice:** the dashboard sends this site's settings and data to its other environments (Development, Test, Staging, Production) through Harbor, and shows each step as it runs. What differs shows, file by file, what a sync would change before it is started.
- **Changes in Settings:** what has changed in the site's templates, partial views, scripts and stylesheets, each file's versions, and a way back for each.
- **Harbor AI:** the site's AI chat from Harbor as a tab in the Content section, for the Harbor user's own Umbraco user alone, when it is turned on.

## Installation

Use the package manager [nuget](https://nuget.org) to install.

```bash
dotnet add package VNS.Harbor
```

A new Umbraco site created in Harbor gets the package already. Nothing else needs to be set up in the site: Harbor writes the connection when it publishes.

## The connection to Harbor

When Harbor publishes the site, it writes `vns-harbor.json` in the folder the site runs from. The file holds:

- the address of the Harbor admin that manages the site
- the site and the environment
- a token for Harbor's API
- a key for backoffice logins

The file is owned by root, and only the site may read it (`root:www-data`, `0640`). It is never placed in `appsettings.json` or in the repository, so it is never synced or committed. The package reads it again when it changes.

Without the file, the package does nothing: the dashboard shows that the site has no connection to Harbor.

## Logging in from Harbor

1. In the Harbor admin, choose which Umbraco user the Backend button logs in as.
2. A click on Backend makes Harbor sign a one-time link to `/umbraco/vns-harbor/login`.
3. The package checks the link and signs that user in with Umbraco's own sign-in. Then it opens `/umbraco`.

A link is accepted only if all of these hold:

- it is signed with the site's login key
- it is for this site and environment
- it is less than 60 seconds old
- it has not been used before

Every other link is refused and sends you to the normal login. Harbor logs each login: who logged in, when, and as which Umbraco user. Only Harbor users with access to the site get the button.

## The dashboard

The **VNS Harbor Sync** dashboard is a tab in the Content section. It is there when Sync setup lets the site send
something to one of its environments or receive something from one. From there an editor can:

- see what Sync setup lets this site itself send and receive. When it receives anything, other environments may
  overwrite it there, and the dashboard says so.
- see the environments this site may sync to
- sync settings to one environment or to all of them. Settings are document types, templates, views, CSS and scripts.
- sync data to one environment or to all of them. Data is merged, so nothing is deleted on the environment.
- sync everything to one environment: settings first, then data
- see on each environment, and in a sync as it runs, which way it goes (such as Production → Staging)
- see **What differs** on an environment before syncing: the files a sync would add, change or delete there, grouped
  by what they are (templates, partial views, document types, data types, content, media …), each opened beside what
  the environment has now, with who last changed it here and when, where Harbor knows. Looking changes nothing,
  and the sync can be started from there.
- confirm every sync before it starts: what it does there and how many files differ
- follow the sync's steps as Harbor runs them, and see the files it sent once it is done
- see, for each environment, when settings, content and media were last synced there, and whether this site has
  changed since (Changes not synced). An environment that already has what a sync would send is up to date, however
  it got there.
- on a site that receives, see the same for the environments that sync to it (Receives from)
- see the newest syncs from and to this site on the **History** tab: when, which way, to which address, what, who started them and whether they worked,
  and each opened to the files it changed there with **Show files**

Data waits for the settings only when the content or media that changed uses settings that have changed since
they were synced there: a page on a new template, or a document type or data type that a changed page uses (also
through compositions and the element types of blocks). The dashboard tells which, such as "Offer uses the template
Campaign". Sync everything sends the settings first.

Whether a site has changed since its last sync, and what differs, is known when its files are on the Harbor server:
the main site and its environments in a folder there. For an environment on another server or on Windows the
dashboard shows when it was synced, but not whether it has changed since.

The rules are the same as in the Harbor admin: which environments may send, which may receive, and what each takes part in. The sync itself runs in Harbor, never in the site. The site runs as `www-data` and has no rights to run anything as root.

### Who may use it

Administrators (the Umbraco group **Administrators**) may always sync. The package also creates the user group **VNS Harbor Sync** (alias `vnsHarbor`), empty at first: add the other users who may sync. Everyone else sees no sync buttons, and the API refuses their requests.

### Access to Harbor

The dashboard first checks that the site can reach Harbor's address over HTTPS.

- **The site is on the same server as Harbor:** the connection is local.
- **The site is on another server:** that server must be able to reach the Harbor admin over HTTPS.

If Harbor cannot be reached, the dashboard says so and tries again by itself. The reason is in the site's log, not in the
backoffice.

## Harbor Changes

**Harbor Changes** is a tab in the Settings section, for users with access to Settings. Harbor keeps a history of the
site's files, whoever changes them (the backoffice, SFTP, Harbor's editor). The tab shows the files Settings edits:

- what has changed since the changes were last accepted, grouped as Settings' tree has them (Templates, Partial Views,
  Scripts, Stylesheets)
- each file's versions, newest first with Now at the top, each opened with what changed in it, and who saved it in
  the backoffice
- **Accept** with Now chosen: the file leaves the list, and its versions are kept. **Accept all** accepts every file
  listed.
- **Roll back** with an older version chosen: the file as it was then is put back, asked first. What it held before
  is kept as a version too.

A sync accepts the files it sent, on this site and on each environment it reached: syncing them was the choice of
what the sites hold. The site's other changes stay listed. Harbor administrators see every file's versions in the
Harbor admin, also those accepted at once.

## Harbor AI

**Harbor AI** is a tab in the Content section, at the right of Harbor Sync: the chat with Claude about this site, the same
as Ask AI in the Harbor admin. Claude runs in Harbor, in the site's folder, for the Harbor user who is logged in. The site
only passes the words on.

Paste a screenshot into the message, drop images in, or choose them with **Image**. **File** adds one of the site's files,
whole or the lines you mark. What is written is kept for the browser tab while you visit another section.

On a site with uSync it makes and changes document types, data types and templates, and also pages, media items and
dictionary texts, while the site runs: uSync imports only what it changed, without a restart. An item someone saved in
Umbraco in the meantime is not overwritten.

It is off until a Harbor administrator turns it on for the environment, in **Backoffice login…** in Harbor:

- **Through Harbor**: only for a login that came from Harbor's Backend button, for up to 12 hours or until logging out.
- **Any login**: also for an ordinary login as the Umbraco user who came from Harbor before. Whoever can log in as that
  user then has that Harbor user's AI on the site, so use a personal user with two-factor login.

No other Umbraco user sees the tab, administrators neither, and Harbor refuses their calls. It is not offered for a
locked site or an environment on another server than Harbor. In Production, what it changes is live at once.

## Requirements

- Umbraco 18.3.1 or newer, .NET 10
- uSync, for the syncs and for Harbor AI's changes to types and content. Without it the rest works.
- A site published by VNS Harbor, so that `vns-harbor.json` is there

## License

MIT, see `LICENSE.md`.
