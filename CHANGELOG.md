# Changelog

All notable changes to VNS Harbor are listed here, newest first.

## [1.6.75] - 2027-01-01

### Added
- Web Server has two more filters: Down (a site or an environment that is stopped, failed, not answering or expired) and Expiry set (one that has a last day). Both take the Windows servers' listed sites too.

### Changed
- A site or an environment whose visitors see that it has expired is shown as Expired and counted as down, on Linux as on Windows. One whose service runs but does not answer keep-alive is shown as Not answering and counted as down too: it was said to be up.

### Fixed
- A Windows server's listed site whose address shows Harbor's page for an expired site is no longer reported as not answering when its last day was set on another Harbor server.

## [1.6.74] - 2026-12-30

### Added
- ZeroTier, a network the server has joined: Details shows its address, interface, hardware address, type and DNS, and each of its routes, in use or not.
- What the server uses in a network it has joined can be changed there: its own addresses, all its routes, or nothing; where the network has them, public addresses and all traffic through it too. It could only be chosen when joining. A choice that would cut the server off from its own network is refused. Also `harbor server zerotier take`.

### Changed
- ZeroTier and NetBird on a member with neither installed: that the account is on the master is said in the empty page, with its button beside Install, not in a banner under it.
- A route from ZeroTier or NetBird is said to be in use or not, in place of taken or not taken.

## [1.6.73] - 2026-12-30

### Added
- The routes of a network in ZeroTier Central are shown under its members, to add, edit and remove, as those of a network server's own networks are.
- Edit a network in ZeroTier Central as one on a network server: also which addresses are given out, DNS and broadcast. Each member's address is chosen there too, from the start or later. Its range is not changed while routes go through addresses in it.

### Changed
- Set up ZeroTier is one button: whether the server is a client or a network server is chosen in its dialog. Without ZeroTier or NetBird, its page says what it is for, with the button under it.
- Connecting ZeroTier Central is one button while neither is connected: Legacy or New Central is chosen in its dialog. A NetBird account not connected is shown the same way.
- The ZeroTier and NetBird pages open on ZeroTier Central or the NetBird account when it is connected and the server itself has nothing installed.
- A ZeroTier client is changed to a network server only when it is in no network, as a network server is changed to a client only when it runs none. The page says so where the button is not there.

## [1.6.72] - 2026-12-30

### Added
- ZeroTier, a network server's own networks: routes to other networks, through this server or another member, added, edited and removed. For one through this server Harbor sets up the forwarding too, kept after a restart and removed with the last such route.
- Choose each member's address there, from the start or later.
- Edit a network there: its address range (each member keeps its number: .26 stays .26), which addresses are given out, DNS and broadcast. Only its name could be changed.

### Changed
- A network made on a network server has the server itself in it, with the first address (.1). One made before gets it with Add this server.
- A network server's networks are shown on its page at once, and it is no longer offered to join others. Those it has joined already are still shown, to leave.

### Fixed
- A ZeroTier member reached through ZeroTier's relays was shown as offline. It is online, with Relayed as its address, and its version is shown.

## [1.6.71] - 2026-12-30

### Added
- A SQLite editor. Files opens a SQLite database (`.db`, `.sqlite`, `.sqlite3`) in it, and so does Open… on the Database row of a site or an environment that runs on SQLite, here and on other Linux servers. It shows the tables' rows, to search, sort, add, edit and delete; their structure, to change columns and indexes, and to create, rename and drop tables, with the SQL shown before it runs; and it runs SQL of your own. A locked site's database can only be read.
- Custom DB on a site's card: its own SQLite databases, each with Open…: those that lie beside the one it runs on (in its folder, `umbraco/Data`, `App_Data` or `Data`) and that its code opens itself. New database… there makes an empty one, for .NET, Umbraco and Python sites, where a publish leaves it alone, and opens it for its first table; Delete… removes one, its name typed first; Copy to SQL Server… puts its tables and rows in a new database on Microsoft SQL Server or PostgreSQL, with a login of its own if you give one, and shows the connection string for the site's code; the file and the site stay as they are. A publish from your machine to a Python site leaves the databases in its `data` folder alone.
- Convert… on the Database row of an environment on another Linux server too, where Harbor runs there. It was only in Settings, Convert DB.

### Changed
- The table designer is smaller, and its Review SQL step smaller still, for SQL Server and SQLite alike.

## [1.6.70] - 2026-12-30

### Added
- Blocking… on an environment on another Linux server too, where Harbor runs there: beside Stop and Restart on its card, for administrators, with what it blocks as a badge by its name. The rules are the ones that server's own Harbor keeps for it, the same from either place.

## [1.6.69] - 2026-12-29

### Added
- Mail, Status: mailcow's release notes, beside Update mailcow: what every release after the one installed brings, or the installed one's own when it is the newest.

### Changed
- ZeroTier Central and the NetBird account are shown on the server that has them alone, the master. With a member chosen at the top they looked like the member's own, and on the member's own page they were empty, with a Connect… of its own. Both now say that they are on the master, with the way there. Joining a network from a member is as before.

### Fixed
- The top menu stays as it is when another server is chosen in Settings. Web Server went from it on a server without sites, though it is every server's.
- SQL Server's logins show the user who made them again, not "No owner noted".

## [1.6.68] - 2026-12-29

### Fixed
- Leave on a ZeroTier network that is in a ZeroTier Central connected to Harbor removes the server from the network's members there too. It stayed among them until it was removed by hand.
- Remove ZeroTier removes the server from its networks' members in ZeroTier Central too, also when ZeroTier is stopped.
- ZeroTier and NetBird were still shown, as stopped, after Remove: the package's settings were left on the server and taken for the package. It is now removed with them, and one removed before is no longer shown.

## [1.6.67] - 2026-12-29

### Added
- The server's addresses on ZeroTier and NetBird are in the header, behind one icon beside its internal and external address: a click shows them, and a click on one copies it.

### Fixed
- Root login over SSH, With a password or a key: on a server from a cloud image, where passwords are turned off for everyone, sshd still refused root's password, and Add server with it failed. It now lets root's password in, root's alone, and says so when root has no password. Such a server is shown as it is, Key only, until it is chosen again.
- Add server on a server that takes SSH keys only says where its own Harbor can let root's password in.
- An address on ZeroTier or NetBird could be taken for the server's internal one, or for where a site's DNS should point.

## [1.6.66] - 2026-12-29

### Added
- ZeroTier, under Settings, Software, on every server. It is set up as a client, the newest version, or as a network server that runs networks of its own: 1.14.2, kept at that version, the last whose network server a company may use without a paid licence. Networks are joined and left there; a network server's own are made, named and deleted, and their members added, authorized, named and removed. A joined network is given no addresses on the server before it has been let in and its range is seen not to be one the server is on already, and its routes to other networks are taken only when they are asked for.
- ZeroTier Central and ZeroTier Legacy Central connected with an API token: their networks are made, changed (name and address range) and deleted from Harbor, and their members seen, added, authorized, named and removed, each with its address, node ID, hardware address, when it was last seen, version, physical address and system.
- A ZeroTier network's Invite by email: Harbor mails its ID and how to join, through its own mail server. It lets no one in: who has joined is authorized as any other.
- Network shows ZeroTier's and NetBird's networks too, with their members on their addresses. One that is written in as a network already is that one, its members on its addresses.
- NetBird, beside it, for who would rather: the client installed, put in an account at NetBird or on a NetBird server of your own, its settings changed, and out again. With the account connected by an access token, its peers are seen, named, authorized and removed, and a server is put in it without a setup key copied by hand. Its post-quantum keys (ML-KEM, experimental in NetBird) can be off, on, or required of every peer. The server's DNS is left as it is.
- `harbor server zerotier` and `harbor server netbird` do the same from a shell.

### Changed
- Settings on a server without sites and SQL Server shows Software too: ZeroTier and NetBird are for every server.

## [1.6.65] - 2026-12-29

### Changed
- The mail server's Send test is in one place, its dialog, beside Save as in the other notifications' dialogs, and mails the default recipients typed there: the field for an address of its own is gone. On a member that takes the master's mail server, which has no dialog to open, it stays on the card and mails the default recipients at once.
- Network: a network with no free address left has a red badge, and one with few left (a tenth or less) an amber one. It was amber with none left, and green until then.

## [1.6.64] - 2026-12-29

### Fixed
- Deleting a site, or changing its binding, showed "Error revoking." though its certificate was revoked: acme.sh tries the server's Let's Encrypt account first, which is refused where another account got the certificate (the server was moved or set up again), and then does it with the certificate's own key. Harbor says what came of it in one line, and why when it could not be revoked.
- An environment deleted on another server: its certificate was not revoked, as acme.sh there was asked without the folders Harbor keeps its certificates in.
- A binding changed on a site whose old certificate could not be revoked was said to have failed, though it was changed.

## [1.6.63] - 2026-12-29

### Added
- Set up site… for a Python app copied into `/var/www`, as for a C# or Umbraco project or build: a virtual environment made anew (one copied from another machine does not run here) with the packages in its requirements.txt, its service, its Apache config and its certificate. The app is found as Convert to Python finds it (app.py, main.py, wsgi.py, asgi.py, Django's), or said in `harbor.json`. Its data is not changed, and only wwwroot is served by Apache.
- Set up site… ends with a check that the site runs and answers, and shows its log when it does not.
- A folder that cannot be set up as it is says why on its card, and what to do, in place of a button that is not there: a solution with its project in a folder below, more than one project, or Python code with no app Harbor can find.

### Fixed
- A C# project or build copied from a Mac could not be set up: the `._` files macOS puts beside each file were taken for a second project, and built as code. They and `.DS_Store` are deleted as the site is set up.
- A solution with its project in a folder below, or a Python app of another name than app/app.py, was taken for static files: set up, Apache would have served its source code and settings to anyone.
- An Umbraco project copied in with its SQLite database started without its content: the build leaves the database and wwwroot/media out, and the site runs from `_publish`. Both are copied there as the site is set up, never over what is there.
- A C# or Umbraco folder copied in closed to others (its permissions as they were elsewhere) could not start: the site's user could not enter it. The whole folder is given to the site as it is set up, as New site and Fix permissions do.
- A setup that failed at its certificate, packages or build left the site half set up, without Set up site…: its Apache config is taken away again, so it can be tried again.

## [1.6.62] - 2026-12-28

### Added
- DNS: a domain's address records (A and AAAA) are in two parts, External and Internal, each with its count, so it is seen at once which lead to the internet and which to a network of your own. The filter finds them by internal and external too. A domain with no internal addresses looks as before.
- DNS: a domain's aliases (CNAME) are gathered by where they end, each server's name with its address at the head of its own, then names outside the domain, and last those alone with theirs. An alias of an alias (www to the domain itself, and that to a server) is with the server it ends at, and the filter finds it by that. Fewer than six, or all to one place, are a plain list as before.

### Fixed
- Mail, a domain's DNS: an SPF record that names the mail server by its address was said to differ where Harbor's server has the mail server's inside address in `/etc/hosts`, and Copy kept the address beside the shared SPF record that takes its place. The server's address is now asked for in public DNS: the record is right, and what is better (and copied) has the shared record in place of the address, every other sender kept.

## [1.6.61] - 2026-12-27

### Changed
- Usage: each database shows whose it is, as the SQL Server page does (the users it has, else whose the site it runs under is, also a site on another member), and the filter finds it by that.
- Usage: a search sums what it finds. Each card's total, count and stripe are of what it shows, and Total found over the servers adds up all of it, sites and databases, so what a customer uses in all is read at once. A site found by one of its environments counts that one alone.

### Fixed
- Usage: while something was searched for, a server's chevron could still be clicked and turned, though nothing was folded. It is away until the search is cleared, as in the other lists.

## [1.6.60] - 2026-12-27

### Changed
- AI chats and Usage: each site shows whose it is, as the other lists of sites in Settings do, and the filter finds it by that (a name, or user, customer, own and not). On Usage it stands in place of Admin; a user who made the site is still named, and opens their limits.

## [1.6.59] - 2026-12-27

### Changed
- Convert DB, Changes and Umbraco access: each site shows whose it is, as Export Site does, and the filter finds sites by it (a name, or user, customer, own and not).

## [1.6.58] - 2026-12-27

### Changed
- Export Site: each site shows whose it is, with the chip its card has (its users, its domain's customer, Own), and the filter finds sites by it: by name, or by user, customer, own and not (none set), as the search at the top does.

### Fixed
- Files on Harbor Master: a PDF on a member's site opened as an empty window, as the browser refused to show it. It is shown, as on the member's own page.

## [1.6.57] - 2026-12-24

### Fixed
- A Windows site with a last day said it twice on its card (Expires after …), once in the middle of its badges and once last. It is said once, last.

## [1.6.56] - 2026-12-22

### Changed
- The AI window: a phone has Add… with A file… and An image… as a computer has, not Add an image… alone. In a file, a tap marks a line and the next tap marks the lines to it (drawing over them scrolls there).
- The AI window: while Claude works, Stop stands where Send does, in its place. A message is not queued, so Send was shown beside Stop without it being of any use.
- A site's page on a phone: its size, Expiry… and Lock site start from the left on the lines below the title, not pushed right with a gap before them; an environment's blocking badge says it short there (Blocks 7 regions · 2 exceptions, the exceptions named in full on a computer), with its shield by its first line when it still takes two.

### Fixed
- Signing in with a passkey from a sign-in page left open (or one from before a sign-in in another tab) said the sign-in page had expired and asked for it to be reloaded. A passkey needs nothing of the session the page had, so it now signs in, as the page's own form already did.

## [1.6.55] - 2026-12-22

### Changed
- Settings, AI chats: deleting a chat can delete what Claude remembers of the site's folder too (its memory notes), as a choice in the confirmation where there are any; each chat says how many notes Claude keeps. A site with one chat has its own Delete alone, not Delete all beside it. Your own chats say You, not "A user no longer here". A server with no chat says so as the other empty pages do.
- The AI window: Add a file… and Add an image… are one Add… button, with A file… and An image… in its menu (on a phone, where a file is not added, Add an image… alone). In a file, Add the lines and Add the whole file stand at the bottom where Send does, so the path above no longer wraps when they change; Add the lines comes first and is shown once lines are marked, its room kept until then so nothing moves.

## [1.6.54] - 2026-12-22

### Added
- Settings, AI chats (under Sites): every chat kept with Claude on each server, of every user, by its site (Solution AI's together), each with what was first asked, whose it is, how many questions, the room it takes (Harbor's copy, Claude's own transcript and its images) and when it was last used. Delete deletes one, Delete all a site's, as Delete chat does in the window: one still answering is stopped first. Open opens one of your own in its window, to go on with it (an earlier one is put in the window's place, as its Chats does); another user's is opened in the same window read only, with nothing to write in, its images too. On a master every member's are shown, a section each.

### Fixed
- An AI chat opened did not stand at its end: it was scrolled there, then the buttons at its top came (New chat, Chats, Terminal) and its title took two lines, so the list was made lower and the last of it was cut off. It now stays at its end whenever the list is made lower, unless it was scrolled up to read.

## [1.6.53] - 2026-12-22

### Fixed
- Needs attention said a site's environment on another server twice when it did not answer, each time with its own message and time ("timed out" and "The read operation timed out"): it is looked at by two keep-alives, its own server's and the one it is managed from, by its address there. It is now said once, by the latest of them, and Clear clears it for both; it comes again when either finds it again.
- A row in the Needs attention menu took on its hover look from the pointer without the guard every other hover in Harbor has.

## [1.6.52] - 2026-12-22

### Added
- Export Site: Include DNS records. When a site's domains have their DNS where Harbor keeps it (Cloudflare or Simply.com), each domain's records go in the zip as a zone file in dns/, as DNS's own Export makes it, to import at the new provider; the README says how. The card says which domains and where they are, and cannot be chosen when Harbor keeps none of them. It is read on the server with the DNS accounts (the master) for a site on any of its members.

### Changed
- Expiry…: Now beside End of month and End of year, to have a site expire at once: its last day is yesterday, and the message is shown, or it is stopped, the moment it is saved (nobody is mailed of it, as whoever sets it knows). Not for a deletion, which Delete does at once.
- Expiry… on Windows can show the message, not only remind you: past its last day, a .NET site on Windows (a listed Windows server's site, or a site's environment there) gets the page that says it has expired as app_offline.htm in its IIS folder, which IIS shows in place of the app, and it is taken away with the date moved or removed. Only Harbor's own app_offline.htm is taken away, never an update page or one put there by hand, and a publish to it puts the message back when it is done. A site of HTML files alone is still only reminded of, and on Windows nothing is stopped or deleted by its date.
- A lock no longer holds a last day back: once a site, or environment, has one, it works as on an unlocked one (Expiry… on its page and under Needs attention changes it or takes it away, and on the day the message is shown, the site stopped or deleted), while all else of it stays locked and Locked is shown as before. A new last day is not set while it is locked, and Expiry… is not shown on a locked one without a date. Its last day is not faded with the rest of a locked site's page.
- Needs attention is no longer a box above the sites: it is a button in the top bar, on every page, its icon in the colour of the worst of it, with a count of each kind in its own colour (one problem and four coming up are a red 1 and a blue 4), and its tooltip says what they are. Clicked, it opens a menu with the same boxes (Needs attention, Warnings, Coming up), every row in it. The box above the sites came in parts after the page (the members' sites and keep-alive, the Windows servers'), and each pushed the cards down as they were about to be clicked; the button moves nothing on the page.
- In that menu a row has its address and badges then why and since when, with its buttons close together at its end in the middle of its height, Clear last and what changes it (Expiry…, Change limit…) before it, the words stopping short of them. A click on the row opens it, as its chevron at the end says: there is no Open button.

### Fixed
- A task started while the page had not got its terminal (xterm.js) ran on its server without a window, and the dialog said "Can't find variable: Terminal": the terminal is fetched again first, and nothing is started when it cannot be had. Its files have the admin's version in their address, so a new one is never taken from an old cache.
- A server rebooted (also from outside Harbor, as from Proxmox) still said it asked to be rebooted, under Needs attention and on OS updates, for up to an hour: that was kept with the updates, which are read from apt's lists once an hour. It is now looked at every 5 minutes, at each sample, and a reboot asked for after an update in between is said as soon.
- What Needs attention is read of (keep-alive here and on each member, what was cleared, the Windows servers' sites) is asked beside the sites instead of one after another after them, so it comes about a second after the page instead of three or four.

## [1.6.51] - 2026-12-22

### Changed
- Needs attention above the sites is now split into boxes of their own instead of headings in one red box: Needs attention in red for what is wrong now, Warnings in amber for what soon is, and Coming up in blue for last days some time ahead, each with its own count and Clear all.

## [1.6.50] - 2026-12-22

### Changed
- Needs attention is set apart by kind: what is wrong now, what soon is, and what is only coming up, each under its own heading in its colour (red, amber, blue) with the worst first, and each row with a line in its colour. A Windows site's last day stands among the others by its colour, no longer always at the top. The box takes the colour of the worst in it.

## [1.6.49] - 2026-12-21

### Fixed
- Web Server as a list: an environment's own last day (Expiry…) lay over its state (Active). It now stands beside the environment's address, with Publish pending after it; on a card, which has little room, it is a clock in its colour, its words in its tooltip.

## [1.6.48] - 2026-12-21

### Added
- Expiry… on a site's page, and on each of its environments for that one alone: its last day, for a customer who has cancelled but has paid until then, and what happens after it. The site stays up and you are only reminded of it; visitors of the site and its environments see that the website has expired; the site is stopped, without that message; or it is deleted with its environments, and the certificates and databases chosen. Unless it is deleted, moving or removing the date brings the site back. The date stands as a badge on the site's card and page; from 14 days before it says in how many days the site is deleted, stopped or expires, also above the sites: in blue as something coming up, in amber under Needs attention with fewer than 5 days left, and in red from the day before its last day and once it has passed. A locked site is left as it is until it is unlocked. A stopped site starts again when the date is moved or removed.
- Expiry… on sites on a Windows server too, both those listed on Web Server and environments there: Harbor changes nothing on Windows, but shows the date and reminds of it.
- Expiry… takes a note to yourself, such as to send the customer their data or to delete the site from the Windows server. It comes with the mails before the site is taken down, or on its last day, and under Needs attention, and is never shown to visitors or to users who are not administrators.
- Settings, Notifications: Site expiry says who is mailed about a site's last day (the mail server's default recipients, unless others are typed). For a site that is deleted or stopped, a mail comes 7, 14 or 30 days before its last day (or not at all) and the day before, each with the note, and then a report of what was done. For one that is only reminded of, only shows the message, or is on Windows, a mail comes on its last day, with the note. Whatever it is, a mail says when something could not be done. A test can be sent, it can be turned off, and a master's is its members' too.

## [1.6.47] - 2026-12-21

### Changed
- A site can be deleted from a phone: its page now shows Delete site there, and Delete everything for a site with environments, with the same confirmation as on the desktop.

## [1.6.46] - 2026-12-19

### Fixed
- Web Server: scrolled down the list of sites, the page jumped to its top each time the sites were read again (every 15 seconds). It now stays where it is.

## [1.6.45] - 2026-12-18

### Changed
- Mail → Rspamd: an opened message names the rule after a colon (Counted by: …, The first that: …, Refused by: …), so where its name starts is clear.

## [1.6.44] - 2026-12-18

### Fixed
- Mail → Rspamd on a phone: the visitor's address was under its Block IP button. The server, size and a rule's chip now come on one line, and the visitor on a line of its own with Block at its right.
- Mail → Rspamd: the button says Block IP (and Unblock IP) for an IPv6 visitor too, not Block /64; that it blocks the address's /64 is still said in its tooltip and when asked.

## [1.6.43] - 2026-12-18

### Changed
- Mail → Rspamd: the chip of a message one of Harbor's rules counted (1st, 2nd, 3rd) is coloured by how near the rule's count it is: green for the first, through amber, to red from the time the rule refuses, and every one after it (4th, 5th). The bar at its left and what it says when opened have the same colour; the icon still tells whether it was refused, watched or only counted.

## [1.6.42] - 2026-12-18

### Changed
- Mail → Rspamd: the first message of a series one of Harbor's rules counted again has its chip too (1st), as the 2nd and 3rd have. A message sent once is still not marked.

### Fixed
- Mail → Rspamd: the chip of a message a rule only counted (2nd) had an empty space where its icon should be, and the first of a series, opened, said the same came again below it: the newer ones are above.

## [1.6.41] - 2026-12-18

### Fixed
- Settings, Packages: updating, adding or removing a package in sites on several servers opened a window a server, as Multi action did before 1.6.36: it is one window, each server's steps under its name, and the sites and Packages are read again once when all are done.
- A publish of a site with a uSync folder but no uSync (taken out, its folder left behind) warned twice that uSync could not import: a site whose project has no uSync is not asked to import.

## [1.6.40] - 2026-12-18

### Changed
- A site's Changes button is shown only where there is something in it: a changed file, or earlier versions kept (History). Where nothing had changed it opened an empty window. History is still turned off in Settings, Changes.

## [1.6.39] - 2026-12-18

### Changed
- Health: the memory bar shows the page cache after what programs use, in the same colour but faint, so the two together reach as far as Proxmox's figure (it counts the cache as used); the figure stays what programs use.

## [1.6.38] - 2026-12-18

### Fixed
- Mail → Rspamd: Block /64 on a visitor with an IPv6 address said Not an IP address: the admin took only an address, not the visitor's /64 the list sends.

## [1.6.37] - 2026-12-18

### Changed
- Mail → Rspamd: Rules for form mail are two, always there: Same visitor and Same message, each edited or turned off in place, in place of Add rule and Delete. A rule can only watch or block, so a second of the same kind added little but confusion over which came first. A rule not saved yet is off; one saved before keeps what it has counted.
- Mail → Rspamd: a rule of the same message says in the list all it counts by, and so does the head of Rules for form mail: the same sender, recipients, subject and text, not only the recipients.

## [1.6.36] - 2026-12-18

### Changed
- Multi action over several servers is one window: each server's steps under its name with its own state, and the output of the server chosen over it. It stays while any runs, shows the output of one that failed, and closes by itself when all went well. It was a window a server, one after the other.
- Mail → Rspamd: a visitor with an IPv6 address is blocked and counted by its /64, the line a home or an office has, whose own addresses change by themselves within it; one address alone was blocked before. Its chip shows the address shortened (all of it in its title), and each visitor has a Copy button beside its block button, which says what it blocks: Block IP, or Block /64 for an IPv6 line.
- Mail → Rspamd: a newsletter (a message with List-Unsubscribe, as every list mail has it) is neither counted by Harbor's rules nor refused for its visitor: sent by an editor, every one of its messages names the editor. Its visitor is still shown, with a Newsletter chip (module version 6).
- Mail → Rspamd: Harbor's Rspamd module (version 5) says on each message which rule counted it, how far (the 2nd time) and in which series (the same message or visitor again), every one after its count too, and counts the same message also where it names no visitor, from the networks mailcow relays for (not its mailbox users' mail). In the list such a message has a bar at its left (red where a rule refused it, amber where one only watched, grey where one counted it again, and the first of such a series: a message sent once is not marked), the time as a chip (2nd, 3rd) beside its size (only for the rules there are now: one deleted since marks nothing), its counts when opened, and Show on the rule shows only those. Every refused message has the red bar too, by a rule or by what Rspamd weighed.

### Fixed
- Mail → Rspamd: Harbor's module on the mail server has a version, so a Harbor not updated yet says Module installed (newer) of a newer one instead of Module out of date, and never writes its own older one over it.
- Mail → Rspamd: from → to is a line of its own under the subject, all of it, wrapped where it is long; with the Block column beside the list it was cut off after a few letters. The server, size and visitor are under it, the server's column as wide as the longest server shown and the size right after it. The subject has the row's whole width (the arrow at its right, Block on the line of the chips under it), on a phone too, where it takes up to two lines. A click on the visitor's chip copies its whole address, in place of a Copy button that looked as if it copied the whole message. Block IP and Unblock IP ask first.
- A hover rule on Rspamd's messages without :not(:disabled…) failed the tests on GitHub (1.6.35).
- Settings, Packages: a site waiting for a publish was under To publish and again under Installed (or under its version), so every site was there twice with two versions that seemed to differ. It is now only under To publish, as what runs → what its project has, and Installed and each version say how many of theirs wait there.

## [1.6.35] - 2026-12-18

### Added
- Mail → Rspamd: a message a website's form sent shows who filled in the form, from the X-Visitor-IP header the site adds, as a chip beside its addresses, and the list is searched by it. Rspamd keeps no headers in its history, so a module of Harbor's own on the mail server keeps it as a symbol that weighs nothing (VNS_VISITOR_IP), with its section in rspamd.conf.local (Rspamd turns off a module without one). It is installed when a mail server is set up or added under Mail (Use for Mail, and Set up Harbor's mail again), rspamd restarted only where it was not there yet; `harbor servers mail-visitor-ip NAME --on|--off` writes or takes it away by hand. Rspamd checks its configuration first, and the old files are put back without restarting rspamd when the check fails. The header is shown only, never trusted: anyone's mail can carry it.
- Mail → Rspamd: Block beside a message's visitor puts its address in a block list on the mail server, and Rspamd refuses the form mail that names it in X-Visitor-IP (VNS_VISITOR_BLOCKED weighs 50, past mailcow's reject score of 15), so the website is told as it sends. Rspamd reads the list again by itself within 30 s: nothing is restarted. Blocked visitors are listed above the messages with Unblock, a blocked one's chip is red, and `harbor servers mail-visitor-ip NAME --block|--unblock IP` does the same by hand.
- Mail → Rspamd: Rules for form mail, made in Harbor: the same visitor, or the same message (the same sender, recipients, subject and text: the same text to someone else is another message), so many times within so many minutes. A rule watches only, marking in the list the messages it would refuse (Rule would block), or blocks: that message is refused and the visitor blocked for the rule's hours, listed under Blocked visitors with the time left and Unblock. A new rule watches only. Rspamd counts in mailcow's Redis and reads the rules again by itself: saving one restarts nothing. The section also says whether Harbor's module is installed and as Harbor writes it, with Install where it is not and Open to read it; `harbor servers mail-visitor-ip NAME --rules` writes the rules from JSON.
- Mail → Rspamd: the visitor has a column of its own beside the server and size, so from → to keeps its room; a message one of Harbor's rules met opens to say which rule and what it did, and each rule says how many of the latest messages it refused, or would have refused while it watches only. The visitor's chip is red only while the visitor is blocked. The rules, the block list and the messages are read together and the page drawn once, so nothing comes in late to push the list down or change colour. An opened message's line and its Block are one row, and its arrow points down.

### Fixed
- Harbor AI in Umbraco: Stop said "Claude was not stopped. Harbor did not answer" while Claude was publishing the site, which restarts it, and Claude went on until Stop was clicked again. Stop is now asked again until the site is back, its button waiting meanwhile, and only a refusal or two minutes without an answer is said (VNS.Harbor 18.4.0.11).
- Health: CPU is the time the server's CPUs worked, in % of them all, as Proxmox says it, over the minutes since the last sample. It was the load over the CPUs, which counts what waits on a disk and Harbor's own short jobs: a quiet server with 2 CPUs said 9 % where Proxmox said 1.2 %. The load is still said under it, and the chart shows the same %. A server on an older Harbor shows its load as before.
- Health: Memory says the page cache beside the memory used (of 31.3 GB · + 12.7 GB page cache). It is in use but given back whenever a program needs the room, so it is not counted; Proxmox counts it, and said 77 % where Harbor said 38 %.

## [1.6.34] - 2026-12-18

### Fixed
- Tests: the page's code that keeps Needs attention from moving what is under the pointer stands where no test lifts the code around it to run on its own (1.6.33's tests failed on GitHub).

## [1.6.33] - 2026-12-18

### Fixed
- Needs attention no longer moves the page as you aim at a button. It is read after the page is drawn, on Web Server and above every part of Settings (Update, Servers …), and coming in a moment later it pushed down what was under the pointer, so the click hit something else. It now waits while the pointer moves; when it lands above what is in view, the page keeps still; and a click in the first moment after it came is not taken.

## [1.6.32] - 2026-12-18

### Fixed
- Sync: a single destination takes the whole width, its state goes onto a line of its own where it does not fit beside the time (Changes not synced went past the card's edge), and What differs has its count as a pill of its own, spaced from its label.
- Settings, Convert DB, Export Site, Changes and Umbraco access on a phone: Lock site alone stays at the right of the site's name at its own size, not a line across the card, and beside Exclude… or Export… the two are one height. In Changes, a site's size and its On | Off have a line of their own, with its buttons sharing the line under it (Lock site stood alone on a line under the rest). Each environment of a site with several has its address on a line of its own, in full (it was cut to a few letters), its kind under it with its engine or state at the right, and one under the main site has them in line with its address. A site's single environment has Umbraco access… across its width, as in the box of several.
- Health, Sites on a phone: the search and Most memory | Most CPU each on a line of their own (Most CPU went past the card's edge), and the four numbers two by two, so what they mean is read in full.

## [1.6.31] - 2026-12-18

### Fixed
- DNS: a domain Cloudflare has marked moved no longer makes Harbor read every Cloudflare domain again each two minutes, as if it waited for its name servers. They are read every 15 minutes, as when every domain is active.
- DNS: a domain that is not in use names the name servers Cloudflare saw at its registry when it marked it moved, when its registry does not answer.

## [1.6.30] - 2026-12-17

### Changed
- Profile, AI: Claude on the other servers is a line each in one list, not a card each. The mail server, which has the login for its terminal, is in the list too.

### Fixed
- AI: what is deleted takes its chats with it. A deleted user's chats, images and login go from every server they were on, and a deleted site's or environment's chats go for every user. Those left from before go when this version starts.
- AI: the chats of a site or environment that is renamed follow it to its new name.
- AI: the key files left by chats that were running when Harbor restarted are removed. The keys opened nothing any more.

## [1.6.29] - 2026-12-17

### Changed
- Health: while it is read, every server's measures, its VM's row, the charts and the sites stand in their places at their own size, and the values come into them. Nothing moves up or down as each server answers. The sites come at once, not a server at a time.

### Fixed
- Health, Change…: a bigger disk on the mail server is taken in use too. It failed with "/usr/local/bin/harbor: No such file or directory", as a mail server has no Harbor. New hardware and Take in use show on its line as well.

## [1.6.28] - 2026-12-17

### Fixed
- Servers: nothing on a card moves while its server is asked. The dot of its badge turns as a small ring, in place of Asking… beside it.

## [1.6.27] - 2026-12-17

### Fixed
- Servers: the badge of a server another is moved to is short (Standby, Copying, Stopped halfway, Took over) and no longer cut off in the list. Which server it is a copy of stands beside it.

## [1.6.26] - 2026-12-17

### Added
- Set up, Migrate: a mail server can be moved too, also one without Harbor. mailcow with its mailboxes, database, queue and keys is copied while it runs on, Sync copies what changed, and Finish stops it and makes the last copy. It starts on the new server once that has the old one's address. The new server's disk can be smaller than the old one's.

### Fixed
- Migrate: Cancel after a Finish that was run twice starts all it stopped again, and the new server's services no longer start at its next boot.
- The DNS card in a dialog: its heading stands in the middle of the box while the name is checked, and it says Checking… from the start.

## [1.6.25] - 2026-12-16

### Added
- Settings, Convert DB, Export Site, Changes and Umbraco access: the main site has a padlock beside its badge too, where the site has environments. It locks the main site alone, and the environments stay open. Lock site still locks them all.

## [1.6.24] - 2026-12-16

### Changed
- Settings, Packages: a site that stays on an older version than nuget.org's newest says why beside it: it has the newest for its Umbraco or .NET, or the newest is a new major version.
- Settings, Packages: where every site behind is locked, it says to unlock the site to update it, in place of the button that was missing.

### Fixed
- Harbor Master: after a member's own settings had been open, its pages took every member for one that hosts sites, until they were loaded again. Settings, Packages offered Copy to a server with SQL Server only.

## [1.6.23] - 2026-12-16

### Added
- VNS.Harbor, the package for Umbraco, comes with Harbor: each release brings the version that belongs to it, and every server keeps it as a NuGet source of its own (`/var/lib/harbor/nuget`). A new Umbraco site gets it from there, without nuget.org.
- Settings, Packages, under Software: the NuGet packages the sites use, a line each: VNS.Harbor, those from nuget.org and your own. New Umbraco sites, On gives a package to every new Umbraco site, at the newest version that fits its Umbraco and .NET, and the sites that have it are listed. Add package takes one from nuget.org by its name, or a .nupkg of your own, which can be dropped on the list too; one no site uses can be deleted. The list can be filtered by name, site and what is on. On Harbor Master it is one list of every server that hosts sites, what is chosen goes to them all, and a package one of them lacks is copied to it. Software is there also on a master without sites and databases.
- Settings, Packages: VNS.Umbraco and uSync, which every new Umbraco site gets, are there too and can be turned off. The views and document types Harbor puts in a new site (Website, Document, the error page, sitemap and robots) need both: without one of them it starts as an empty Umbraco.
- Settings, Packages: Auto update, off until you turn it on for a package. On, each night the sites that have the package get its newest version that fits them in their project, and wait for a publish: the list says which. Never a new major version, nor a site that lacks the package. Nothing is published or restarted by itself, and locked sites are left out. Also without it, the sites behind the newest that fits them are counted, and Update … sites… updates them at once.
- Settings, Packages: Add to sites… puts any package in the list, also one with both choices off, in the sites that are there already and lack it: those it fits are listed, each with the version it gets, to choose one, several or all. Remove from sites… takes it out of the sites chosen in the same way. They wait for a publish.
- A site's Add package lists the packages in Settings, Packages that the site lacks, each with the version that fits it: choose one or several with a click, filter the list, or name another package under it, and they are added in one go. One with no version for the site is shown as such. VNS.Harbor added by name without a version gets the one that fits too.
- VNS.Harbor is a part of Harbor, and every Umbraco site has it: each update of Harbor puts the one that comes with it in their projects, also where it was missing, and the sites and their environments wait for a publish. Nothing is published or restarted by itself. A locked site is left out, and gets it the night after it is unlocked. It cannot be removed from an Umbraco site, neither in Settings, Packages, with the site's Remove package nor with `dotnet remove package` in a terminal. Taken out of the project file by hand, it is put back each night and before the next publish.

### Changed
- A new Umbraco site gets the VNS.Umbraco and uSync that fit its exact Umbraco version, by what the packages themselves ask for. It got the newest with the same first number, which could be for a newer Umbraco than the site's.
- Check offers the VNS.Harbor that came with this Harbor and fits the site's Umbraco, never a newer one on nuget.org.
- A site migrated or copied to another server takes the VNS.Harbor it is built with along, as Harbor there may have another version.

### Fixed
- New site, Template: the templates are in Harbor's own dropdown, those installed on the server the site is made on first under Umbraco, and a field to find one. The browser's own list showed only a few at a time, so one's own were not found, and Umbraco was not in it.
- New site on Harbor Master: the templates are always those of the server chosen, also when it is changed while the first one's are read.

## [1.6.22] - 2026-12-16

### Added
- Settings, Umbraco access, under Sites: every Umbraco site with its environments in one list, on Harbor Master every server's. Each says how many of its users have Sync, Changes and AI (their names under the pointer) and who the Backend button logs in as, and Umbraco access… opens there and returns to the list. It can be searched by site, user and what they have, and filtered to those with access, nobody yet, no Backend login or locked.
- A locked site's limits can be set on its own page too, from its Disk, as in Settings, Usage. They are Harbor's own and change nothing of the site.

### Changed
- Settings: Usage is under Sites, beside Convert DB, Export Site, Changes and Umbraco access. It was under Monitoring.
- Settings, Convert DB, Export Site, Changes and Umbraco access lock and unlock in the same way: Lock site, or Locked with Unlock under the pointer, last by the site's name, and a padlock beside an environment's badge for that one alone. Some only said it, and some could only unlock. Everywhere else but on the site's own page, Locked is a badge that only says it, also on Usage, where a lock stops nothing.

### Fixed
- Locked: what can still be used is no longer faded, on a site's page and in Settings' lists: its addresses, its Disk with the limit, its name and what unfolds. Only what is merely shown is.
- Settings, Usage, Convert DB, Export Site and Changes: an environment's line no longer lights up under the pointer, as it is not something to click.
- Changes on a phone: its window is as wide as the screen, with a file's name and path in full width and when it was changed under them. In Settings, Changes, each environment's On and Off is there in full; it was cut off at the edge.
- Settings, Changes: a locked site, or an environment locked alone, only shows whether Changes is on, how many files are changed and what its history takes. Its files could be rolled back and its history cleared or turned off from there. Harbor refuses it on the server as well; history is still kept while it is locked, and the users it is given to work on it as before.
- Umbraco access…, Save for All environments: an environment locked alone is left out, and named. It was changed all the same.
- A locked site's packages are only shown: their names are no longer copied with a click, nor do their rows light up.
- A site's packages no longer hold the page's scroll: at the list's end the page scrolls on. It stopped there.
- Settings' lists of sites: the lock button keeps its place when a site is locked or unlocked. It went away for a moment, so the button beside it stood there and a click meant for that hit the lock.
- A button that cannot be used no longer changes under the pointer, as On and Off in a locked site's Changes did.
- Export…: the environments that go all look alike: the same icon, what each is and the server it runs on, in that server's colour. One on another server had an icon, a colour and a line more than the rest.
- Export…: Windows and Linux say what they are in one line each, so the two are equally tall.

## [1.6.21] - 2026-12-16

### Fixed
- Umbraco access…: the Disabled button under the users has its whole border; its bottom was cut off at the list's edge.
- Umbraco access…, Select: AI and Save for are dashed too where only some of the users chosen have them, as Sync and Changes are. Neither choice was marked.
- Umbraco access…: Backend login has a colour of its own, so it is told from All environments beside it.
- Umbraco access…, Select: what can be given is there at once, to look at until a user is chosen, so the dialog grows once and not again with the first user.

## [1.6.20] - 2026-12-16

### Added
- Umbraco access…: Select chooses several users, or all in sight, and gives them Sync, Changes, AI and Save for at once. What only some of them have is dashed, and a click gives it to the rest. It counts when the dialog is saved, as for one user.
- Umbraco access…: a user with All environments says so under their name, and the Backend button's user says Backend login there, in place of the key alone.
- Umbraco access…: the search finds users by what they have: ai, sync, history, settings, data, changes, accept, login (the Backend button's user) or access (anything at all). With ! before it, those who do not have it.

### Fixed
- Umbraco access…: Changes can only be given where it is turned on. Where it is off in Settings, Changes, its row says so, with a link for administrators to that site there, and what a user had of it is kept for when it is turned on again. On a main site where it is off but on for an environment, it can still be given for All environments.
- Umbraco access…: the line of what a user has says all of it: See sync history, which was left out beside Sync settings & data, and See & accept changes, where it said Accept changes.

## [1.6.19] - 2026-12-16

### Fixed
- A server on 1.6.17 or older can be given the new Harbor from another one again (Copy Harbor, Use Harbor). 1.6.18 stopped with No module named 'working', and the server stayed on the version it had.
- SQL Server: the Logins tab has its icon, as Databases and Backups beside it. It was empty, and an error in the browser's console at every load.

## [1.6.18] - 2026-12-16

### Added
- Settings, Changes: Clear all history… on a site clears its main site's history and every environment's at once, also those on other Linux servers with Harbor. It is there when two or more of them have a history; an environment whose server does not answer is named, and keeps its history.
- Umbraco access… on an Umbraco site and each of its environments: lists its Umbraco users, and gives each what they may do with Harbor there: Sync (see sync, with what differs but no way to start one, see history, sync settings, sync data; only what Sync setup lets the site sync, and a site with nothing to sync says what it takes), Changes (see changes, accept and roll back) and AI (as one of the Harbor users who has AI on the site). Nobody has anything until it is given, Umbraco administrators neither, and what is given on Test is nothing on Production. Harbor checks every call. It needs the VNS.Harbor package after 18.4.0.9; a site with an older one goes on as before. The user the Backend button logs in as is chosen there too, one of the listed, in place of Backoffice login…. Each user says whether they are active, inactive (never logged in), disabled, locked out or invited, and when they last logged in to Umbraco, the list can be searched, and those disabled are folded away at its end. AI is each user's own: Any login, chosen before, is in the list, and Through Harbor ends when the dialog is saved.
- Umbraco access… on the main site: Save for All environments gives a user the same on the site's other environments they are a user of, found by their email, and the Backend button's login with it. It is there only when they are a user of another, and says which. It is remembered, until they are given something else on one of the environments, also another login for the Backend button: the main site then says This environment again.
- Users: Umbraco access, under Web Server, gives a user Umbraco access… and the Backend button's login on their Umbraco sites. They give the site's Umbraco users what they may do themselves (Sync, Changes and their own AI), never more.
- AI: a code block in Claude's answers has a Copy button at its top right (in the middle of a single line), in Harbor and in Harbor AI in Umbraco (the latter with VNS.Harbor 18.4.0.9).

### Changed
- VNS.Harbor, the version after 18.4.0.9: who may use Harbor Sync and Harbor Changes in Umbraco is chosen in Harbor alone (Umbraco access…). Umbraco's administrators, the user group Harbor Sync and users with Settings no longer have it by themselves, so give your users access after the update. The group is no longer made, and one there can be deleted.
- New site, Umbraco: VNS.Umbraco, uSync and VNS.Harbor are a step each.
- Settings, Changes: the filters On and Off are both there as soon as anything differs, also within one site: a site with Changes on and an environment turned off is found under both. They were only there when whole sites differed.
- Health as a list: Updates waiting and Reboot needed are buttons, which open where the updates are installed and the server is rebooted: the server's Updates, or Mail's Status for the mail server. Updates and Mail on Health's cards open at the same place.

### Fixed
- A new Umbraco site is connected to Harbor as it is created. Harbor Sync and Harbor Changes said Not connected to Harbor until it was published again.
- A new Umbraco site gets the newest uSync and VNS.Umbraco made for its own major version. It got the newest of all, so an Umbraco 18 site was given uSync 19, which needs .NET 11, and could not be created.
- VNS.Harbor, the version after 18.4.0.9: the Backend button logs in as the user chosen, also when another is logged in to that Umbraco in the browser. It went on as the one before until they logged out.
- Esc closes a dialog also when its search field has the focus (Umbraco access… and the others with one). With text in the field, Esc clears it first.
- Site problems: no mail any more about a site that does not answer because it is being published, restarted, moved and the like, or was until a few minutes ago. Keep-alive looks at what Harbor is doing with a site before it says that it does not answer; one that still does not answer 5 minutes after is reported as before. This also goes for environments on other servers.

## [1.6.17] - 2026-12-15

### Added
- Web Server: under the Umbraco filter, beside the versions, Settings to sync and Data to sync list the sites with changes since they were last synced, as the Sync dialog says it, also the members' on Harbor Master. They come a moment after the sites, and are only there while a site has something waiting. A site never synced, one on Windows, and an environment on another server as the sender are not counted.

### Fixed
- uSync's import (VNS.Harbor 18.4.0.8): a deleted data type or template whose file is still in the uSync folder is no longer counted as changed at every import ("2 items changed"). Changes are counted as uSync counts them.

## [1.6.16] - 2026-12-15

### Changed
- A C# or Umbraco site, and an environment of one on Linux, is woken as soon as it is published, as every site is when its server starts: it is asked until it answers, so the slow first request is not a visitor's. It slept until someone visited it or keep-alive came round. The publish does not wait for it, and nothing is woken where keep-alive is turned off. An environment on another server needs this version of Harbor there too.
- Start, Restart and Clear logs wake the site in the same way, also an environment on another Linux server. On Windows, Clear logs does.

### Fixed
- Health: a disk that was almost full and is made bigger is fine at once. Its size was right, but it stayed red with its alert beside it until the next sample, up to 5 minutes later. The alert beside a server's name is short and no longer cut off; its numbers are under the pointer.

## [1.6.15] - 2026-12-15

### Fixed
- A standalone Umbraco site (a build with no project on the server) has Clear logs on its card, as other Umbraco sites have. It only came with a project.

## [1.6.14] - 2026-12-15

### Fixed
- New Umbraco sites (18 and newer) keep their data protection keys in the site's own `umbraco/Data/DataProtection-Keys`, under the project's name, which ends errors and warnings in Umbraco about them. Sites there already are not changed.
- Harbor Sync in Umbraco: Receives from no longer says Changes not synced where the site already has the same files, while the sending site's own card says Up to date. Both compare the files now.

## [1.6.13] - 2026-12-15

### Added
- Proxmox: New template… on its card makes one more template from Ubuntu's newest cloud image. It could only be made where Proxmox had none. It can be given a name of its own; without one it is named after Ubuntu's version, numbered where that name is taken. New VM lists them all.

### Changed
- Proxmox, New VM: the same low window in parts as New template's, with shorter texts.
- Making a template: the root password its VMs get on Proxmox's console is called that in the window (it was "Root's console login"), apart from Proxmox's own login. The window is in parts under headings (the template, its node, network, storage and Proxmox's login), with nodes and bridges side by side, so it is lower and easier to read.

### Fixed
- Proxmox: a template Harbor makes has the CPU type host. Harbor asked for none, and Proxmox then gave it kvm64, which hides AES, SSE4 and AVX from the VMs made from it. New VM gives host too where its template has kvm64 or no type; another type chosen is kept. VMs there already are not changed.

## [1.6.12] - 2026-12-15

### Fixed
- Backoffice login… saved from a Harbor Master no longer disconnects the site's Umbraco from Harbor: the site was given the address the master asks the server's Harbor at (127.0.0.1), and an environment on another server then said Harbor cannot be reached in Harbor Sync. It is given Harbor's own address now, and a site that has the wrong one gets the right one when its Backend button is used or its Backoffice login… is saved.
- Settings, Export on a member, from a Harbor Master: the download link to send names the member's own address, not 127.0.0.1.

## [1.6.11] - 2026-12-15

### Added
- Harbor AI in Umbraco for environments on other Linux servers that run Harbor: turned on in Backoffice login… as for one here, off until then. The chat, its earlier chats, images and files go through this Harbor to the one on the environment's server, as AI on it does in Harbor, so it is for administrators alone there. No new VNS.Harbor package is needed. Not on Windows, which has no Harbor.

### Fixed
- Harbor AI in Umbraco where Claude is not signed in, or not on the server: a card of its own says which and where it is set up, with Check again. It was the chat with suggestions and a message field that could not be used, and it said not signed in also where Claude was missing. Needs the next VNS.Harbor package.
- Harbor AI in Umbraco: Escape leaves the files of Add a file wherever the focus is: first from a file to its folder, then back to the chat. It only did with the focus in the list, which it did not have when it was opened. Needs the next VNS.Harbor package.
- Backoffice login…: less air above Harbor AI in Umbraco, and where it cannot be turned on that is said in a box of its own, with why.
- Migrate of a whole server takes along what runs there beside Harbor: a program of its own in `/opt` was left behind though its service was copied, and that service then failed on the new server. Everything no package put in `/opt`, `/srv`, `/usr/local`, the cron folders and folders of its own in `/` is now copied, with `/root`, every user's crontab and the files its services name, and once more at Finish, when the services are stopped.
- Migrate says what it does not copy: other disks, and services from packages Harbor does not know (their settings and data). Finish stops nothing on the old server while a service there would lack its program, folder or settings on the new one, and says which.

## [1.6.10] - 2026-12-15

### Fixed
- Changes: a site has a history only once a file Changes lists was changed. Until then what else is written (a publish's builds, packages' files, the schemas a build writes, what Exclude… leaves out) makes none: it took room though nothing was listed, and a history just cleared was back after the next publish. Those that have only such snapshots from before are cleaned up the next night. Also for a publish from a machine (and its rollback) and one from the command line, whose files were listed as changed on the site. A history with changes made on the site is kept as it is.
- Changes: a project's own files are listed whoever changed them, also while a publish or a package update runs: the project file after a package update, or a file AI wrote meanwhile, was taken for the publish's and not listed.
- Changes follows every file that can be edited, wherever it lies: files in `scripts/` in a site's root were left out (now only Harbor's own there are), and HTML and Python sites left out folders only a C# or Umbraco site has (`bin/`, `obj/`, `refs/`, `media/`, `uSync/`, `App_Data/`). Programs, databases, logs, caches, packages and Umbraco's own folders are still left out. The histories there are go on as they were, and the files taken in are listed from their next change; a history no longer starts again when Harbor changes what it leaves out.

## [1.6.9] - 2026-12-15

### Fixed
- Change… on a VM: a bigger disk is in use when Save is done, also on a server that is no member. It was taken in use by a task after it, while Health still asked for Take in use. That is now only for what was changed in Proxmox itself.
- Web Server on a Harbor Master no longer shows "Your first site starts here" for a moment when the page is loaded: not before every member and Windows server has answered.
- AI and Solution AI where Claude is not signed in: a small window of its own says so and how to sign in, with Sign in… as its one action. It was the chat, with a message field that could not be written in. Signed in, the chat (and Profile, where it was started there) now opens again by itself, as it should have.

## [1.6.8] - 2026-12-15

### Fixed
- A server move takes rclone along, with the few system settings Harbor makes: without it the new server did not reach its Windows servers ("rclone is not installed"). On a server moved before this, `harbor server init` installs it.
- Servers: the error of a server that does not answer is shown in full on its card; it was cut to one line.

## [1.6.7] - 2026-12-15

### Changed
- New VM has no smallest disk of its own (it was 8 GB): only the template's, which its card now shows, as a clone's disk is its template's and only grows. A smaller one is said under the field as it is typed; it was made with the template's size without a word.
- The disk fields in New VM and Change… say that they are the total size, and Change… shows how to add to it ("type 25 for 5 GB more").
- A template Harbor makes has a 4 GB disk (it was 8), so a VM can be that small: Ubuntu's own image is 3.5 GB and cannot be made smaller. What apt fetched is cleared from it.

## [1.6.6] - 2026-12-15

### Added
- Switch over… also for the server Harbor itself runs on: Harbor gives the new VM its address and name in Proxmox and checks that the VM has them, then has itself shut down; the VM waits until it is gone and restarts in its place. The new VM needs no way to Proxmox of its own (a firewall may know the old address only). The page waits and goes on when the new one answers. Where a step before the shutdown fails, what was changed is put back.

### Fixed
- Servers: what is next for a server that has taken over from another, and what went wrong with one, is shown in full; it was cut to one line. The rows of such a card stand in line with each other.
- A server move takes the program that keeps sites to their Blocking rules (`/usr/local/sbin/harbor-gate`) along: Apache did not start on the new server without it. Finish and Switch over also ask Apache on the new server whether it takes its configs, before anything is stopped.
- After Switch over, Harbor finds the new server in Proxmox, not the old one that is shut down with the same address (Proxmox…, Reboot, Change…).
- No "Load failed" in the corner while the page waits for a server that restarts, is updated or is switched over: that it does not answer then is expected.

## [1.6.5] - 2026-12-15

### Fixed
- Multi action over the sites of several servers: its window stays until every server's task is done. It is a task a server and one window, which closed when the one shown went well, with the others still running. It now goes on to the next, says which server it shows and how many more run, and Processes names the server too. Run in background hides them all.

## [1.6.4] - 2026-12-15

### Fixed
- New site on the overview stands at the right edge, in line with each server's choice of layout and the cards below it: it had room to its right.

## [1.6.3] - 2026-12-15

### Changed
- Harbor AI in Umbraco is ready to write in when its tab is opened: the message field has the focus, after what was being written before (not on a touch screen, where the keyboard would cover the chat). Needs the next VNS.Harbor package.

## [1.6.2] - 2026-12-15

### Changed
- Harbor AI in Umbraco can be turned on for an environment that runs as Production too: it was left out, also on a site whose main site is Production. Backoffice login… says that what it changes there is live at once, and where Harbor AI cannot be turned on (a locked site, an environment on another server) it says why instead of leaving the choice out.

### Fixed
- Escape hid the window of a task that still ran, as if it had stopped (an Escape meant for a screenshot tool was enough). It stays until the task is done or Run in background is clicked; Escape still closes a finished one.

## [1.6.1] - 2026-12-15

### Fixed
- The test that compares an environment's status on another server with the script Harbor's replaced knows the count of files with earlier versions, new in 1.6.0. Only the tests failed on it: nothing changes on a server.

## [1.6.0] - 2026-12-15

### Added
- Harbor AI in Umbraco: the site's AI chat as a tab of its own in the Content section, always at the right of Harbor Sync. It is the same chat as Ask AI in Harbor, on your own Claude, in the same sandbox: ask, stop, start a new chat, and open or delete the earlier ones. The steps Claude takes are gathered to one line that folds out. A message being written is still there after a visit to another section or a reload, until it is sent or the browser tab is closed. Images are added to a message as in Harbor (a screenshot pasted, images dropped in or chosen with Image), and so are the site's files, whole or the lines marked (File). Needs the next VNS.Harbor package.
- It is off until it is turned on, for each environment, in Backoffice login…: Through Harbor (only when you opened Umbraco with the Backend button, for up to 12 hours or until you log out) or Any login (also when you log in to Umbraco itself, once you have come from Harbor). Not offered for an environment that runs as Production, on a locked site, or for an environment on another server.
- Only the Harbor user's own Umbraco user sees the tab: other Umbraco users do not, administrators neither. Harbor checks every message: the choice, the login, and that the Harbor user still has AI on the site. Backoffice login… lists who is linked, each with Unlink, which closes it at once.
- Ask AI and Solution AI have Add an image… beside Add a file…: images chosen from your computer or phone, as well as pasted or dropped in. It is there on a phone too.
- AI on an Umbraco site makes document types, data types and templates ready to use in one go: it changes uSync's files and has uSync import them while the site runs, with Harbor's own import (harbor-ai import-settings, and a tool of its own, shown in Processes as Import settings). It told you to import in the backoffice, and, asked to do it, turned the import on in appsettings.json and restarted the site, which logged everyone out. It also allows a new type where its like is allowed and gives a property another alias than its type's. An import is refused where Umbraco does not write what is saved to uSync's files, as it could undo what was saved.
- AI on an Umbraco site makes and changes content while the site runs too: pages, media items and dictionary texts. uSync exports the content as it is now to a folder of its own, the AI changes or adds files there, and only those are imported (harbor-ai export-content and import-content, and a tool of their own, shown in Processes as Export content and Import content). What someone saved in Umbraco in the meantime is not overwritten. It restarted the site to import a page, or ran code from a template, which it is now told never to do. Needs the next VNS.Harbor package.
- What differs says who last changed each file at the source, and when, in Harbor and in the dashboard in Umbraco. Templates, partial views, scripts and stylesheets as the site's Changes has them (saved in Umbraco by whom, with a publish, synced), for a source on this server. Pages, dictionary items, media and settings (document types, data types, languages …) as the site's Umbraco tells it, from the next VNS.Harbor package on and for what is changed from then on. A sync takes the names along.
- What differs for all environments at once in Umbraco, beside Sync settings to all and Sync data to all, where they all differ in the same files and hold the same of them. It can be synced to all from there. Needs the next VNS.Harbor package.
- A sync in Harbor Sync's History in Umbraco opens to the files it changed there, grouped by what they are, each with its name, who had changed it and when, and whether it was new, changed or deleted (not what it held). Show files and Hide files on its row do it, always in sight, and Hide files is under a long list too. Harbor keeps them with each sync from now on. Needs the next VNS.Harbor package.
- The Sync dialog has Sync history in place of its list of recent syncs: every sync kept of that kind (the last 50), each folding out to the files it changed, with who had changed each. Clear history… there (an administrator's) empties the list, in Umbraco too; each destination still says when it was last synced.
- A site's History has Exclude… beside Clear history…, the same list as in Settings, Changes.

### Changed
- Backoffice login… names the environment it is for, and its field has a label.
- Harbor Sync in Umbraco says in a line that Harbor cannot be reached and that it tries again by itself, as Harbor Changes does. Harbor's address and the reason are no longer shown to Umbraco's users: they are in the site's log. Needs the next VNS.Harbor package.
- Changes: the files with earlier versions, under what changed, are folded away under a line with Show history and their count: open, they looked like more changes. With nothing changed they are the list itself, as before.
- The Harbor Sync tab in Umbraco is there at once with the others, with a spinner until Harbor has answered, instead of coming a moment later. On a site without a sync it stays away, as the browser remembers it. Needs the next VNS.Harbor package.
- Harbor Sync and Harbor Changes in Umbraco use the full width, as its other pages do. Harbor Sync has two tabs: Sync, and History with the newest 50 syncs (10 before), each with the address it went to, as two environments can have one name. Needs the next VNS.Harbor package.
- Harbor Changes in Umbraco no longer says when the history started; since when its files are listed is said only after an Accept of them all. A file's first version there is called Original file, not History started · New. Needs the next VNS.Harbor package.
- A sync that went well in Umbraco counts down in a ring and closes by itself, with Keep open and Close beside each other: the link said Cancel, which read as if it undid the sync. Needs the next VNS.Harbor package.

### Fixed
- Settings synced to a site, or brought by a publish, are imported every time: the VNS.Harbor package had uSync import them once, and from the second time until the site restarted it answered 0 items changed and did nothing. Needs the next VNS.Harbor package; with an older one, Harbor now says so when nothing changed.
- An import of settings takes settings alone, by what is turned on in the site's uSync: it also imported content and media that lay in the site's uSync folder, also where they were turned off, which could put older content back. Needs the next VNS.Harbor package.
- A file left out with Exclude… and taken in again had a version Left out by the site · deleted in Changes, in Harbor and in Umbraco, and Roll back… to it removed the file from the site. Being left out is no longer a version, and a file is never removed for having been left out: what it is now is compared with the version before. A file that is left out cannot be rolled back, as what it is now would not be kept.
- A site's Changes button said Changes each time its card was drawn, and turned into History a moment later: it says what it said last from the start. One of an environment on another server says History too, where only earlier versions are kept.
- Back from a file in What differs (Harbor's and Umbraco's) and in Harbor's Changes went to the top of the list: it is where it was left. Umbraco's needs the next VNS.Harbor package.
- The Sync dialog, for settings and data, showed nothing while it asked each destination's status, so What differs came into the card a moment later without a word. Each destination has a spinner there meanwhile (Checking what differs…), and says so if it could not be checked.
- A file opened in What differs said destination → source, as if it was synced that way: it says Sync source → destination.
- The scrollbar beside a file's lines in Umbraco (What differs and Harbor Changes) could not be seen, only an empty strip. Needs the next VNS.Harbor package.
- A new or deleted file's lines in Umbraco had an empty column of line numbers at their left: only the numbers there are have one. Needs the next VNS.Harbor package.
- The Sync dialog closed and opened for another site at once could show the first site's status, when that answer came last.

## [1.5.2] - 2026-12-14

### Fixed
- Mail's DNS said a domain's SPF, DMARC and DKIM records were missing while they were there: Simply.com's list still said its own name servers for a domain moved to Cloudflare, so the records were looked for in its empty zone at Simply.com. With a zone in Cloudflare too, the registry's name servers decide where the records are.

## [1.5.1] - 2026-12-14

### Fixed
- Settings, Changes showed History on a site with nothing to show (its snapshots held only what a publish changed), and its button turned back into Changes once it was opened. It goes by the files History lists now, as Harbor counts them, and keeps its name.
- An environment on another server had no History button in Settings, Changes when nothing had changed there: its server says how many files have earlier versions, and the button is History while there are any. Needs Harbor 1.5.1 on that server.
- What differs' count on a destination (the Sync dialog and Umbraco's dashboard) could say more files than What differs then listed: it was kept 5 minutes for what the source had, though the destination had changed since. It follows what the destination has now too, and opening What differs counts it anew.

## [1.5.0] - 2026-12-14

### Added
- What differs in the Sync dialog, for settings and data: on each destination that is not up to date, with how many files on its button, what a sync would change there, file by file, compared with its files as they are now (rsync's own dry run of the sync: settings mirrored, so added, changed and deleted; data merged, so only added and changed, the media files by size and time as the sync sends them). A uSync file is named by what it is (Richtext editor, Data type; a page by its path, /Home/About), never by uSync's folders and key, and uSync's own usync.config is not listed. A text whose lines are the same (only its line endings, a BOM or its last line break differ) is not listed either. They are grouped by what they are, in Umbraco's order (Templates, Partial views, Scripts, Stylesheets, Document types, Element types, Data types … Content, Dictionary, Media), and a uSync item deleted there is named as it is there. Each file opens beside what the destination has, as Changes shows a file's versions. Nothing is changed by looking. Not for a site on Windows.
- What differs in the dashboard in Umbraco too (VNS.Harbor package): its button on each environment's card, with how many files, opening a dialog with the files grouped by what they are, each kind with Umbraco's icon and its name in the user's language, each shown as Harbor Changes shows a change (Back or Esc in a file goes back to the list; Close and Sync are there with the list, not with a file, where Sync would read as syncing that file alone). A sync started there shows its steps in a dialog of the same kind over the cards, not under them. Every sync there is confirmed first, as Umbraco confirms what cannot be undone, saying what it does there and how many files differ: settings in red (what the destination has that this site has not is deleted), data in green (merged). Needs the next VNS.Harbor package.
- A sync accepts what it sent in Changes, on the site it went from and on each site it reached (on their servers): syncing it was the choice of what they hold. The site's other changed files stay listed, and the accepted ones keep their versions, to compare with and roll back. Needs Harbor of this version on the destinations' servers; one with an older Harbor keeps listing them.
- History: with nothing changed but earlier versions kept, a site's Changes button says History. It lists every file with earlier versions, also those accepted at once (in Umbraco, say), grouped as the changes are (Templates, Partial views, Scripts …), each opening its versions to roll back to. Clear history… stays where it was. When something has changed, the same files are listed under Earlier versions, below the changes.
- Exclude… on a file's versions in Changes: that file left out of the site's Changes from then on (a project file no one edits on the site, say), asked first, by its path where the site runs, so its project's copy too. Added as a line to the site's Exclude… in Settings, Changes, where it is taken out again. An administrator's.
- A sync in Umbraco lists what it sent once it went well, as What differs listed it (asked just before it started): under each kind's name (Templates, Partial views …), each file a line with its check, its folder beside it, listed one after the other as each is checked. It no longer says uSync imports at start: the package imports while the site runs. Needs the next VNS.Harbor package.
- Accept all in Harbor Changes in Umbraco: every file listed accepted at once, asked first, as Harbor's Accept all changes is. Needs the next VNS.Harbor package.
- Sync from What differs: once seen, it is synced from there. In Harbor, Sync to <destination> chooses that destination alone in the Sync dialog and sends it. In Umbraco, Sync settings or Sync <data> is confirmed, as a card's Sync is.

### Changed
- The README and the VNS.Harbor package's README tell of What differs, the confirmed syncs and what they sent, and Harbor Changes in Umbraco.
- Clear history… and Turn off in a site's Changes are small buttons in its header, out of the way of Accept all changes at its foot.
- Changes no longer has Exclude… at its foot: a site's list is in Settings, Changes, and one file is left out from its versions.
- A file's versions in Changes have one action at their foot, for the version chosen: Accept with Now (while the file is listed), Roll back… with an older version, in the same place, purple in Harbor and in Umbraco. Accept is no longer there while an older version is looked at, nor Roll back at the top.
- Accept all changes closes Changes: its button then says History while earlier versions are kept.
- Harbor Changes in Umbraco opens a file in a dialog over the list, as What differs does: Esc or Close goes back to the list. Now is always at the top of its versions, as in Harbor (unchanged since the newest version: that one's time and why under it). Needs the next VNS.Harbor package.
- Changes in Harbor lists a project's files by their paths where the site runs, without _publish/, as Umbraco does. An Umbraco site's files are grouped as its Settings has them: Templates (by their names), Partial views, Scripts, Stylesheets, then Other files.
- Harbor Changes in Umbraco is tidier: fixed text sizes (the backoffice's rem made its names large), each file's path under its name, and its state, time and arrow on one line in columns of their own. Needs the next VNS.Harbor package.

### Fixed
- Content or settings saved on a site showed as waiting for a sync only up to a minute later: what a site has was kept 30 seconds between asks. A few seconds now (reading it takes a hundredth of a second), in the Sync dialog and in the dashboard in Umbraco.
- Changes not synced on settings or data whose destination already has what a sync would send: the status compared the source with what it was at its last sync, so a change that reached the destination another way (a publish, an Umbraco upgrade on both) said it waited for a sync. Where the destination has the same, it is up to date, in the Sync dialog and in the dashboard in Umbraco (no new NuGet package needed).

## [1.0.313] - 2026-12-14

### Changed
- Changes opened from Settings, Changes no longer has Clear history… and Turn off: the row it was opened from has them beside its Changes button. A site's card's Changes keeps them.
- Harbor Changes in Umbraco no longer says since when it is listed (Listed from: History started, …) when nothing has changed: only No changes. Done by Harbor, so it needs no new NuGet package.

## [1.0.312] - 2026-12-14

### Added
- Exclude… in Changes: folders and files a site's history leaves out besides Harbor's own list, such as uploads people send it (wwwroot/uploads/, *.js), one a line or by commas, at any depth of each of its folders. What it held of them is left out from then on, and neither Changes nor Clear history… lists them; its history does not start again. On each site in Settings, Changes (sent to its environments on other servers too), and in a site's Changes, where the folders of the files listed are offered a click each. An environment on another server follows once its Harbor has this version. And one list for every site, in Settings, Changes history (Exclude…, the same on every server), with what Harbor always leaves out shown under it, folded: its folders (uSync/, umbraco/Data/, bin/, media …), its files (*.dll, *.log …) and the files no one edits, by kind.
- Files no one edits are left out of every site's history by default: pictures, PDFs and office documents, sound, video, fonts and archives, in any case (.JPG too), such as the uploads people send a site. A history that held them goes on: they are taken out from its next look on (opening its Changes, or the night), as a snapshot of its own, and its earlier snapshots keep them.

## [1.0.311] - 2026-12-14

### Fixed
- Clear history…'s files are close rows, each on one line (its whole path on hover), and a long list scrolls up and down alone: it had a sideways scrollbar and wide gaps.
- Clear history… lists only files changed on the site, as Changes does: not those only a publish changed (a build's appsettings-schema.json), which are still kept and cleared with all.

## [1.0.310] - 2026-12-14

### Fixed
- Settings, Changes: With history still showed a site after the history of its environment on another server was cleared (drawn first as that server said last, it kept the mark once it answered none), and one server's part of Harbor Master's list, drawn again, was shown unfiltered until every server had answered.
- Clear history… with a single file chooses it at once, so its button is there.

## [1.0.309] - 2026-12-14

### Added
- Clear history… can clear chosen files alone: it lists the files the history holds versions of (with how many), and the files chosen are cleared from every snapshot, as they are now, while the other files keep their versions. Select all chooses them all at once, and all of them clears the whole history, as before; with none chosen it has no button. Also for an environment on another server, once its Harbor has this version (an older one is asked to clear all).

### Fixed
- Clear history… showed nothing while it cleared: once asked, its button has a spinner until it is done (Settings, Changes and a site's Changes).

## [1.0.308] - 2026-12-14

### Fixed
- The VNS.Harbor package (18.4.0.2) stopped an Umbraco site without uSync from starting: Umbraco reads every type of the package as the site starts, and the uSync import's types held uSync's own, which are not there. The import now uses uSync only inside its method, so every type loads without it (checked against the package as built).
- Settings, Changes: Clear history… or On | Off far down the list sometimes sent the page back to the top; it is drawn again where it was looked at.
- The VNS.Harbor package's tabs (Harbor Sync in Content, Harbor Changes in Settings) stand last, after those of Umbraco and other packages.
- A package Harbor adds to a project goes with the project's own, in the first ItemGroup with packages: VNS.Harbor went into the ItemGroup of Umbraco's ICU package further down.
- Add on a NuGet package took the newest version even when it is for a newer .NET than the site's (Umbraco.Forms 19.0.0 for .NET 11 on a site on .NET 10); it takes the newest stable one that runs on the project's target framework (18.3.2), and says so when none does.

## [1.0.307] - 2026-12-14

### Fixed
- Changes lists only what was changed on the site, not what a publish put there: a folder being published is marked in its history on its own server (also an environment's on another server, told by the Harbor that publishes it), what changes while it runs is a version said as During a publish, and the files only a publish changed are not listed. Packages' files (App_Plugins) and the site's program are never listed as changed.
- Harbor Changes in Umbraco shows only what its Settings edits: templates, partial views, scripts and stylesheets. Other files (App_Plugins, the site's program, appsettings) are neither listed there nor looked at or rolled back from there.

## [1.0.306] - 2026-12-14

### Fixed
- Changes: a publish no longer empties the list of changes: it is a version of each file it changed, and the list goes on from the history's start or the last Accept (what was changed on the site stayed changed, but was no longer listed).
- Changes: the files of the VNS.Harbor package in a site (App_Plugins/VNS.Harbor) are never listed as changed: they are Harbor's own, changed by its updates.
- Settings, Changes: Clear history… on an environment on another server left its Changes button with the count it had; the button follows what that server answers now, and its count on the card is read anew.
- Harbor Changes in Umbraco (VNS.Harbor package) no longer says the changes are listed since the last publish: only since the last Accept.

## [1.0.305] - 2026-12-14

### Added
- Harbor Changes in Umbraco's Settings section (VNS.Harbor package): what has changed in the files of the site as it runs (by their paths there: a main site's _publish, not the project it is built from) since its last publish or Accept, grouped and named as Settings' tree has them (Templates, Partial Views, Scripts, Stylesheets, in the user's language) and other files after them, each file's versions and what changed in each, and Accept or Roll back of one file, said in its history as by that Umbraco user. Only users with access to Settings see it and may use it; turning Changes off and Clear stay in Harbor. Also on environments on another server, through its Harbor.

### Fixed
- Changes: a version's lines are counted as its diff shows them. Two lines deleted from the end of a file with Windows line endings said −3 +1 beside two red lines (the line left last lost its CRLF, which is not shown); a change of line endings alone says line endings only.
- Changes: each of a file's versions shows its own change, the version before it beside it (Now: beside the file as it is), as its +/− says. Now showed the file alone, and then the same diff as the version under it; the first version is shown as it was. A file opens on Now (it opened on the version before it).
- Changes: Now says its lines added and removed also when the file changed after the newest snapshot (it said none).
- Changes: the files changed are listed newest first (they were by name, so the one just saved could be far down).
- Changes: each site's folders are looked at every half minute, not every ten, so saves minutes apart are versions of their own (three saves in ten minutes were one).
- Changes: a template, partial view, script or stylesheet saved in Umbraco's backoffice is a version of its own at once, said as Saved in Umbraco by its user, here or on the server where the environment runs (VNS.Harbor package, which tells Harbor; it does not hold the save up).
- Changes: a version's lines added and removed stand at the right of its time, added green and removed red, and why it was taken (Saved in Umbraco by whom, Before an AI message …) on a line of its own under them, in full, with new or deleted when the file was made or deleted then.
- An Umbraco or C# site with no project here (published from elsewhere, or copied as it runs) says Standalone beside its kind: it runs as it is, and is not built here.

## [1.0.304] - 2026-12-14

### Fixed
- Changes: what is accepted, rolled back, cleared or turned off in its window is seen at once in Settings, Changes (drawn again when the window closes) and on every Changes button of it, its card's and Settings', with its count (it took a reload).
- Settings' Convert, Export and Changes: a site's rows light up under the pointer only where they can (as every hover in the admin).
- A filter chosen is kept over a reload, in every list that has one: the sites' (and Umbraco's version), Convert's, Changes' and a Windows server's sites to import. A filter not there for now (the sites still read) shows All, and the one chosen again once it is.

## [1.0.303] - 2026-12-14

### Fixed
- Settings, Changes: a site's total takes its environments' histories on other servers too (it said only what was kept here, and nothing when all was there).
- Settings' Convert, Export and Changes: an environment's name opens its site's page at it, as Usage's do (only the main site's name did).
- Settings' Convert, Export and Changes frame each site as Usage does: a stripe and its icon in its kind's colour, its name larger, and its environments together in a well under it, each lit under the pointer; a site without environments has no well and its name once (each was a box of its own, the icon purple whatever the site was). All four have the same air in a site and between two.
- Settings' Changes and Convert: a chip chosen (With changes, With history, an engine) unfolds the servers it finds sites on, as typing does (they stayed folded).

## [1.0.302] - 2026-12-14

### Fixes

- Changes on a member's environment on another server go through the member, and a file's Now says when it was changed (1.0.301)

## [1.0.301] - 2026-12-14

### Fixed
- Changes on an environment on another server, of a site on a member, opened from Harbor Master: it said Unknown site, as it was asked of the master, which has no such site. It goes through the member now, as Ask AI on it does, and Settings, Changes on the master lists such an environment with its Changes and On | Off (it said On its server). Clear history… and Turn off in its Changes window are taken there too.
- A file's versions in Changes say Now with the time the file was changed, as the list of files does, not when Harbor's snapshot of it was taken (minutes later, or the next night).

## [1.0.300] - 2026-12-13

### Fixed
- Profile, AI calls the master's card by the master's name also while the page is on a site of a member (it was called by the member's, and the member stood twice), and the token's line tells the members, which have a card, from servers without Harbor (a mail server), which have it for their terminal only.
- A site's AI chat stays at its end while Claude works: opened, or a message sent, it showed Claude is working… only just at the bottom edge. Scrolled up to read, it stays where it is.

## [1.0.299] - 2026-12-13

### Fixed
- A command Claude Code's own safety check refused in a site's AI chat (one it could not read for sure, also without any rm in it) shows in amber as not run, not in red with Claude Code's words about `rm -rf /` as if something had failed: nobody can approve such a command in Harbor's chat, and Claude goes on another way. Its full words are under the pointer.
- Profile, AI shows Claude's use (the session's and the week's) again once its login has not been used for a while: the token had run out (it lasts 8 hours), and Harbor now lets Claude Code renew it before asking. A server given the token with Use on every server says its use is the one shown on the server where the login is. Profile, AI lists every server also when the page is on a site of a member, not that member alone.

## [1.0.298] - 2026-12-13

### Fixed
- An internal address that more than one forward comes to (two services on one machine) has a line each in Network, as the public address they come from has, not their names and addresses side by side on one.

## [1.0.297] - 2026-12-13

### Added
- A public network in Network has a router, MikroTik or UniFi (chosen in Add network and Edit, for a public network only). A forward on a UniFi network shows the fields of a Port Forwarding rule to type into UniFi Network, each with Copy, in place of the MikroTik script; Harbor changes nothing on the router.

### Fixed
- Network's MikroTik script makes VLAN loopback only from the server's own network (VLAN-3 for a server in VLAN-3, the DMZ for the mail server), not from every network Harbor's servers are on: another network reaches it through the router without one, and the mail server sees the VLANs' own addresses, which it relays for.
- Network's MikroTik script names a public address's list by its network (ADEODC-8 -> LINUX-01 for the 9th address of AdeoDC), not WAN-8 for every public network: a /24 and a /28 each had a WAN-3, and a server with an address on both got one list and one forward for both. A list the address is in already, the router's old WAN-8 -> LINUX-01 too, is kept.
- A changed file's versions no longer jump up and down when Now and an older version are chosen in turn: Roll back… keeps its place, unseen while Now is chosen.
- One public address can be added as a network of its own (203.0.113.15/32) with the provider's gateway outside it, as a home connection has: the gateway was refused as not in the network, and the error now says a single address is a /32.

## [1.0.296] - 2026-12-13

### Fixed
- DNS's list no longer flashes "not in use" on many domains while it opens: a domain is marked only once its registry has answered where it is delegated, not guessed first from Simply.com's list of name servers, which can be behind.

## [1.0.295] - 2026-12-13

### Added
- Network shows a public address's forward as a MikroTik script (the terminal button on its row) to paste into the router's terminal in safe mode: its address lists named as the router's others are (VLAN-3 -> NAME, WAN-7 -> NAME, or the WAN list it is in already), a 1:1 src-nat when the address is the server's own, VLAN loopback from the networks Harbor's servers are on, and dst-nat of its ports. Each step is skipped where it is there already, so it can be pasted again; Harbor changes nothing on the router itself.

## [1.0.294] - 2026-12-13

### Added
- Every .NET and Python site, and each environment of one on this server (in its site's folder, or one of a site on another server), is woken as soon as the server has started (harbor-wake.service, installed and turned on by the update), not when the keep-alive job comes round: each is asked every 3 seconds until its app answers (a redirect or a login counts, a 5xx does not yet), a few side by side, for at most 10 minutes. It does not hold up the boot, reports nothing (keep-alive does that, as always), and does nothing while keep-alive is turned off. `keep_alive.py --wake` does the same by hand.

### Fixed
- Reboot… (Health, and a server's on Servers) does not reboot a server Proxmox has locked, a backup above all: it says what Proxmox is doing and to reboot when that is done. A container stopped during its backup cannot start again until the backup is over, and stayed down for its length. The admin no longer falls back to a reboot inside the server then.
- A user's shell (Terminal, as their own Linux user) says No access to what is not theirs: an administrator's command (reboot, shutdown and the rest of sbin), sudo, su, and systemctl's changes to the server (reboot, restart, enable and the like; status and the logs still answer). A command that is not there is said as bash says it, without Ubuntu's command-not-found, which could not read apt in the shell's sandbox and printed its warnings. rm of the whole system (rm -rf / and --no-preserve-root), a folder right under it, /var/www or a site's own folder says No access too; files in their sites are still theirs to remove. These are messages, not the guard: the shell's sandbox is (the system read-only, only their own sites and home theirs). An administrator's shell and root's on the server are left as they are.
- The admin site's card no longer has Changes: its files are Harbor's own state (its settings, logins, usage), written all the time, and their history is not kept; it is refused there too.
- Changes has Clear history… and Turn off for an administrator, beside Accept changes: the folder's history cleared, or its Changes turned off (its card's button goes; what its history holds is kept), as Settings, Changes does it, without going there. Clear history… is shown only when there is something to clear (more than its start, or files changed), so it is gone once cleared.
- A user's shell and their AI no longer reach the server's shared /run/lock and /run/screen: a user could make Harbor's lock file there first and hold it, and Harbor would have waited for it before changing Apache.
- A changed file in Changes has no Roll back… on its row, which only opened its diff as a click on the row does: Roll back… is in the diff, beside the version it brings back.
- A file's diff in Changes says its path as the list does, from the site's folder (/Views/Website.cshtml, not Views/Website.cshtml).
- Accept in a file's diff in Changes accepts that file alone, not every changed file at once before the others were seen: it leaves the list, kept in the history, until it changes again. The list's is Accept all changes, and asks with how many it takes. A file rolled back is accepted too: the version gone back to was chosen, so it leaves the list. A file accepted alone is compared with what it held then, so a change back to what the start had is listed too.
- In a file's diff in Changes, Close goes back to the list, as Esc does, and the Back button beside Roll back… is gone.
- The Made by chip beside a site's name is as tall as the badges beside it, so their tops and bottoms line up.

## [1.0.293] - 2026-12-13

### Changed
- A new site's or environment's service gets its own process space (PrivatePIDs): it is PID 1 there and cannot see or signal other sites' processes, which also run as www-data. The update gives every site's service made before it too, as a drop-in (vns-pids.conf) that counts from its next start: no site is restarted by the update, and deleting the file takes it off. A server whose systemd is older than 257 is left as it is.

### Fixed
- A domain in Cloudflare whose name servers point elsewhere at its registry (moved back to Simply.com, say) is said to be not in use in DNS's list as soon as it is read (every domain's registry asked beside, side by side) and on its page, before Cloudflare notices and marks it moved: its registry is asked, not a resolver that may keep the old name servers for a day. Its page says in red that what is changed there would make no difference, and shows only that and Remove… by its name: none of its tabs, records or Add to mail…; Move to Cloudflare… for one registered at Simply.com (else the name servers to give its registrar, on one line). DNS's list marks it not in use (one Cloudflare has marked moved, moved), and the welcome counts them apart from the active ones; a moved domain is no longer shown as waiting for its name servers.
- Mail DNS for a domain whose DNS Simply.com keeps is made there, also when a zone of it is still active in Cloudflare, where it made no difference.

## [1.0.292] - 2026-12-12

### Fixed
- Convert on the SQL Server and PostgreSQL pages opens at once with a spinner while it reads the server (a member answers through Harbor Master, which takes a moment), instead of after.
- Convert on Harbor Master no longer says a member's tools are missing when the member runs a Harbor before 1.0.291, which does not tell its tools: it says that server runs an older Harbor, to be updated before it converts.

## [1.0.291] - 2026-12-12

### Added
- Convert in a database's More menu on the SQL Server and PostgreSQL pages (administrators): the database as it is, with no site, to SQLite in a zip listed under the database it was made from, with Download and Delete (kept until it is deleted), or to the other kind of server as a new database, with a login of its own if chosen (as Create database). The database itself is not changed. It reaches the databases of sites on Windows, which Convert DB does not; an Umbraco database is not put on PostgreSQL. The tools it needs on the server that converts it are said in the dialog, with Install, before Convert can be pressed. On Harbor Master a member's database can go to any database server the master reaches (its own, each member's): the master's task has each side done by that server's own Harbor, with its own tools and connections (read to SQLite where it is, the file carried over SSH, loaded where the new one is made), so the master needs neither.
- Copy in a database's More menu has the copy icon, apart from Convert's arrows; Delete and Convert there have no ….
- The line over Delete in a card's More menu has room on both sides.
- Changes' history card on Harbor Master stands as far from the first server as the servers stand from each other.
- The line over System databases on the SQL Server and PostgreSQL pages sits right under the last database, without a gap under its row.

### Changed
- Usage on Harbor Master says how many databases a server with databases alone (as sql-02) holds, by its name, where the others count their sites.

### Fixed
- A server in Convert DB or Changes folds away while a chip is chosen (the chip held every server open); while words are typed in the filter they stay open, as the overview's search has them.

## [1.0.290] - 2026-12-12

### Changed
- Usage on Harbor Master counts each server's sites and environments by its name, with how many are up, as Convert DB, Export Site and Changes do (a server with databases alone, as sql-02, has no count of sites).
- Convert DB's and Changes' chips have room under them, apart from the first server.

## [1.0.289] - 2026-12-12

### Changed
- On Harbor Master, Settings' Convert DB, Export Site, Changes and Usage list each server as the overview does: a small ring by its name while it is read (not a large one in its place), its sites folded away under its name (kept in the browser, shown while filtering), and its sites and environments counted with how many are up. A server is shown once it has something there, not shown and then taken away; one that had something last time is there at once.
- Settings' Templates has grid or list (a line each, as Users has it) and a filter once there are more than four, as Users.
- Users and Templates as a list: a click anywhere on a line opens its editor, as Edit… does.
- Changes has chips as the overview has: how many sites have changes, a history kept, Changes on or off; one chosen shows those sites alone.
- Convert DB has a chip a database engine (SQLite, Microsoft SQL Server, PostgreSQL) where the sites run on more than one: one chosen shows those sites alone.
- Changes' history card is there at once, as last read (or waiting for it, as tall as it will be), not put in over the sites when every server has answered.
- Convert DB: a whole site locked has one Locked by its name, not one on each of its environments; an environment locked alone has it on its own row.

### Fixed
- A server's name that has no colour of its own (one only Network, Mail or Cloudflare knows) gets one no server here has, by its name: the same on every page, never a server's own (old-prod-01 had linux-01's blue).
- Mail's senders are coloured as Network's names are: a server of this Harbor's in its colour, one known only by name (old-prod-01 on a Harbor without it in Servers) grey, as Network shows it.
- Network: an address written in by a server's host (mailserver.vns.dk for the one Servers calls mail) is that server, said once: it said both names.
- Rspamd's latest messages name a sender's address by what Network says it is (written there with a name, or forwarded to one server it knows) where none of Harbor's servers names it: 185.150.199.37 was shown, not old-prod-01.
- Usage's Measure now is there from the start, with when it was measured under it: it no longer moves the filter as it comes.
- Mail's list of domains: a domain with no owner set says No owner in gray where its owner would be, its relay at the right as on every row.
- Health, Usage and Templates give their filter the focus when opened, as Users, Convert DB, Export Site and Changes do.
- Usage on Harbor Master shows the master's own sites and databases too, first, as Convert DB, Export Site and Changes do: only its members' were there.
- On Harbor Master, Convert DB, Export Site and Changes left out a member's environment of a main site on another server only once the overview had read every member: a member with nothing else (linux-02) came and went. The site's own answer says whose it is now.

## [1.0.288] - 2026-12-12

### Fixed
- Settings' Software with a member chosen at the top follows its Web Server and SQL Server as Harbor Master's own does: SQL Server is not shown where it hosts no databases, .NET and Node.js not where it hosts no sites, unless something of it is left installed there. Every member's card in Servers has SQL Server… and its SQL Server row, also one with none installed (prod-01 had neither).

## [1.0.287] - 2026-12-11

### Added
- SQL Server… has Hosts no databases, as Web Server… has Hosts no sites: none is converted, moved or copied there. On Harbor Master its Software follows each part by itself: .NET and Node.js while it hosts sites, SQL Server while it hosts databases. A master that keeps or takes databases, and hosts no sites, had no SQL Server to manage.

### Fixed
- A user on a master that keeps its sites has no May create sites there, as on a member so set, and no Web Server part where it has no site.

## [1.0.286] - 2026-12-11

### Fixed
- Settings with a member chosen at the top has no Changes, as it has no Convert DB or Export Site: they show every server at once, from the master. It stood under Monitoring, and could not be opened. Nor Mail, the master's mailcow: it opened General. Nor Servers: servers are added on the master, and each member's card there has Roll back….
- Settings, Changes lists an environment in a folder of its own under its site alone, as Convert DB and Export Site do: each of kikayo's was listed again as a site.

## [1.0.285] - 2026-12-11

### Fixed
- Settings, Changes' search finds the sites with a history to clear (Clear history… shown) by "history", here and on another server.
- The test of Delete user lifts the function that now deletes, and checks that the members are told once the config's lock is let go (CI failed on 1.0.283 and 1.0.284).

## [1.0.284] - 2026-12-11

### Fixed
- Delete user shows a spinner over the user's window while the user is deleted and the members are told: it showed nothing, and was clicked again as if it hung.
- Settings, Changes counts what changed as its Changes does: a history left from before an update that leaves out more starts again when it is listed too (it said 3 changed, and its Changes nothing).
- Settings, Changes' search finds the sites with something changed by "changes". Changes and Export Site search as Convert DB does: no empty card or server is shown while searching, and "Nothing matches the filter." is said when nothing does.

## [1.0.283] - 2026-12-11

### Added
- Settings has Changes under Sites: every site, on a master every member's in a section each, with On | Off for the whole site and for each of its environments here, what each folder's history takes and the site's together. Its environments are listed as its card has them: each badge and address, and one on another server where Harbor runs asked there, with its own On | Off and size (through its own SSH, its site there alone), one on Windows said so, and Changes on each where something changed opens it, with how many files, as its card's does. Clear history… on each takes its snapshots away and starts it again from its files as they are now. A history with its start alone (just started or cleared) is said to have nothing changed yet, counts nothing in the site's size, and has no Clear history…. Off, no snapshot is taken and Changes goes from its card; turning it off keeps its history (turned on again, it starts from the files as they are then) unless Also delete its history is chosen (offered only where there is one), all of it gone then. How long histories are kept, and Clean up now…, moved there from General, at the top: on a master one card for every server, set and cleaned up on each at once, with what they take together.
- Harbor Master's own card in Servers has Web Server… and SQL Server…, as its members' have: a master that should host no sites (and give no user a Web Server on itself) is set so there. Settings' Changes, Convert DB and Export Site show the master's own sites first when it hosts sites itself.

### Fixed
- Delete user on Harbor Master hung for good: it told the members with the config's lock held, and their colours took it again. The user was deleted, but its window stayed open, the members were never told, and every page that read the config waited with it (the master seemed to forget it was one).
- Solution AI is told where it made a site (the member, when it is made on one) and how to reach its files there (Harbor's Files through that server): it looked for the site on the master, whose Files said "Invalid site file root".
- The Changes window scrolls: its list was cut off at the window's bottom.
- Changes turned off and on again with nothing changed is no history: a second start made it look like one (39 KB and Clear history…). Nor are files changed while it is off: nothing is taken of them. Turned off with its start alone, its history goes (nothing to keep), and Changes history's total counts only histories with more than their start: with every site off and its history deleted it said 2.0 MB for 15 folders.
- A site's Changes turned off or on in Settings is its environments' on other servers too, as its own folders': one stayed on, with its own On | Off. The whole site On turns each of them on (each turned off by itself stayed off), and the last of them turned off turns the site off: it stood On with all of them off. The site is On while any of them is, also one on another server turned on in that server's Settings, and one turned on while the site is off is on alone.
- Users on Harbor Master with a member chosen at the top shows the master's users as its own, with Edit…: it said "Users are made on Harbor Master, this server is its member", with a link to itself.
- Settings, General shows Fix permissions only when its last nightly run fixed something or could not: with nothing to set, it stood there to say nothing was fixed.
- A site's history starts again when Harbor's list of what it leaves out changes (an update), so its earlier snapshots no longer keep, and take room for, files it leaves out now: an environment showed 16.7 MB with nothing changed in it.
- Changes leaves out secrets (`*.key`, `*.pem`, `.env`), Python's bytecode (`__pycache__`) and virtual environments.
- AI makes everything it builds for the web premium, however small: a finished, deliberate design that works on a phone, never plain default controls.
- AI answers briefly: what was done or found in a few plain lines, without long explanations or lists of options, so a chat costs fewer tokens.

## [1.0.282] - 2026-12-11

### Fixed
- Changes leaves out uSync's files: they are Umbraco's own record of what changed in its backoffice, not the site's work. Those a history kept already are no longer followed.
- A user may convert a site they made themselves (Convert to Python…, C#… or HTML…), as an administrator does: an HTML site of theirs that came to hold a Python app had no Convert button for them. A site given to them, even with every right, is still converted by an administrator.

## [1.0.281] - 2026-12-11

### Fixed
- Solution AI makes a new site where the one chatting may make sites, as New site does: a user who may make them only on a member was refused, as it was made on the master. harbor-ai sites lists a user's members' sites too.
- Users shows a green dot by one who has signed in: it was gray, as for one who never had.

## [1.0.280] - 2026-12-11

### Fixed
- Changes shows what is changed in Umbraco's backoffice (views, templates, uSync): the main site's `_publish`, where Umbraco runs, was left out of its history. Logs, databases, media and binaries there are still left out, and a history kept before starts again from what it takes in now, so those files are not listed as changed.
- A site's page reloaded on Harbor Master stays on the site when it is a member's: it went to All sites before the member's sites had come.

## [1.0.279] - 2026-12-11

### Fixed
- Profile, AI lists Claude on every member, also one closed to new sites (it keeps its own) and one without a Web Server (a SQL Server's).

## [1.0.278] - 2026-12-11

### Added
- AI on a site (an administrator's, first steps of phase 18): AI beside Shell on the main site and each environment here
  opens a chat with Claude in Harbor's own window. Claude Code works in the site's folder on the server the site is on,
  told what the site is, where its environments run and how Harbor publishes them; its words, and each command and file
  it uses, are shown as they come, with Stop while it works. The chat is kept on the server and goes on where it was
  when it is opened again, also after a restart, until New chat. Open in terminal opens Claude Code's own window there.
  AI stands last among an environment's tools, set apart and lit in violet. While Claude works on a site, the site says AI working
  (on its card and its page), also with the window closed and to the other administrators
- Profile has AI: Claude on each server with sites (each its own login), signed in as whom and until when, with
  Sign in… (Claude's own sign-in in the terminal, once) and Sign out. The login is the administrator's own, kept in
  `/var/lib/harbor/ai/<user>`. Claude Code is installed on the server the first time it is used. It shows how much of the
  plan's limits is used, the session's (5 hours) and the week's, and when each resets, as Claude Code's /usage does
- Use on every server… in Profile's AI: Claude makes a token that lasts a year (`claude setup-token`, signed in once in
  the terminal; Harbor takes it from there itself), and writes it as your login on every Linux server in Servers (members, SQL and mail servers
  too), so AI there needs no sign-in of its own. Their Profile says where it came from; Send to every server sends it
  again to those added since, and Sign out here takes it off them all
- Solution AI: AI in the header opens a chat over every site, on this server and on a master its members'. It is
  given, not had by a role (Solution AI under Role in the user's window): to an administrator over every site, and
  to a user over the sites they have AI on, as them; the owner has it always. It may do all the one using it may: Claude acts through Harbor's own actions
  and API, so they are checked, locked and shown in Processes as the buttons' are, and asks before it publishes
- Harbor's tools in Claude (an MCP server of Harbor's own, `ai_mcp.py`): a site's AI has its site's tasks and service;
  Solution AI every site's, New site, any task, and all of Harbor's API (`harbor_api_routes` lists each route and what
  it does, from the new `/api/routes`; `harbor_api` calls it), so it makes a Scheduled job, a user or a DNS record as
  Harbor does. Claude Code's own scheduled prompts and cloud triggers are off: they lived only in the chat. Solution
  AI works in every site's folder on its server with its own tools, as a site's AI does in its own (not the admin
  site, nor the sites' scripts and publish settings), so it can make a site and build it
- Changes and Ask AI on an environment on another Linux server, where Harbor (this version or later) runs too: its
  Work row has them as an environment here has, and they open on that server's Harbor, asked through this one over
  the environment's own SSH as its Shell is (an administrator's), only for the environment's own site there. Claude
  is signed in on that server's own Harbor once (Profile, AI), or from here with Use on every server…. Changes shows
  how many files changed there, as its status says it
- AI can be given to a user site by site, as a site action beside Terminal: it gives Terminal and Files too, as it works
  in the folder. A site they create has AI on it, as it has everything. A user's AI runs as their own Linux user in the
  sandbox their Terminal has, with the folders they have AI on alone (scripts and publish settings unseen); they sign
  in to Claude in Profile, AI the same way, or are given Harbor's Claude
- Add a file… in the chat: the site's folders as Files has them; a file opens by its lines, and the lines to talk about
  are marked with the pointer (or the whole file is taken). They go with the message as chips, and Claude is given the
  file's path and the marked lines
- New chat keeps the chat before: Earlier chats at the top of the window opens one again, and Claude goes on where it
  was. Terminal (Claude Code's own window) sits there too, out of the way
- Claude works on after its window is closed: when it is done, a notice says so with the start of its answer, and Open
  goes to the site and opens its AI there (Solution AI's opens where you are). The header's AI shows a spinner while
  Solution AI works. A chat cut off by a restart of Harbor says so
- Claude has a memory: its CLAUDE.md, written when the login is made and kept up to date, says how Harbor works, where
  it runs and that publishing, restarting and clearing logs go through harbor-ai (`harbor-ai publish`, `restart`,
  `clear-logs`, …), never around Harbor. What Claude or the user add beside Harbor's part is kept
- Images in the chat: pasted (a screenshot) or dropped on the window, shown as a small picture with the message. Each
  is kept once on the server, by its content's hash, and the chat holds only its name, never the image; Claude is given
  its path and looks at it, and a click shows it in the preview window, with Full screen. The images are root's and
  read-only to Claude; deleting a chat deletes the images only it held, and one never sent goes after a day
- Chats can be deleted: Chats at the top of the window lists the earlier ones, each with a bin beside it, and has Delete
  this chat… and Clear earlier chats…; Claude's own copy goes with them, so they take no room
- Solution AI can make a site (`harbor-ai create-site <name> --type html|python|csharp|umbraco [--no-https]`), as New
  site does; a site's AI cannot
- Changes on every site (phase 19): Harbor keeps a history of each site's folder and each environment's of its own,
  without commits or messages. Changes in an environment's new Work row (with how many files changed) lists what
  changed since the start (the history's start, the last publish or Accept), whoever changed it (a publish, Claude,
  Umbraco, a share), with its full path and when it changed. A file opens on its versions, one for each time it
  changed, each compared with now, and goes back to the version chosen (its name typed to confirm; what it was is kept
  as a version first). Accept changes makes now the new start. A snapshot is taken every ten minutes when something
  changed, before Claude works on a site and after a publish or a package update; logs, builds, media, caches,
  databases, binaries and large files are left out
- Settings > General has Changes history: how long the snapshots are kept (1, 3, 6, 9 or 12 months, 12 at first, or
  all), what the histories take, and the last cleanup. Older snapshots go on every site and environment each night at
  03:00, or at once with Clean up now…; the version each file had at the limit is kept as the first, and nothing newer
  changes
- Shell, Files, Changes and Ask AI (the site's AI, named so it reads as what it does) have a row of their own on an
  environment's card, Work, under Site

- Changes is a site action of its own for a user: it shows what changed and Accept; Roll back changes the file, so it needs Files, which gives Changes as well.
- A Harbor master that hosts sites and SQL of its own is a server as any other there: a user's Web Server and SQL Server on it are given in the user window, New site offers it beside its members, and software, imports and SQL tools are installed on it. One with its Web Server off hosts nothing, as before.
- Ask AI and Changes on a site's card, and Solution AI in the header, on a phone too; AI and Changes take the whole screen there.
- Harbor's Claude: an administrator or a user can be given AI on the token sent with Use on every server (the user window, beside Solution AI), so they need no Claude login of their own. Claude in their chat sends its requests to Harbor, which passes them on to Anthropic with the token: the token never enters the sandbox, and they cannot read it, sign in or out, or open Claude's own terminal.

### Security
- AI never runs as root: Claude runs as www-data in a systemd sandbox, as a user's Terminal does. A site's AI sees only
  that site's folder (not its scripts or publish settings), cannot reach other sites, Harbor or the server, cannot
  become root, and the files it writes stay www-data's. A user's runs as their own Linux user instead, so it can do no
  more than their Terminal. The logins' folder is root's
  alone, so the sites, which run as www-data too, cannot reach it
- Claude acts in Harbor (harbor-ai) as the user who chats, with their rights: what they may not do in Harbor is refused
  to it too. A site's AI has a key for that site alone: publish, restart, stop, start, clear logs and packages, nothing
  of another site and not the list of sites

### Fixed
- A user whose Web Server is turned off no longer keeps May create sites: New site is gone and no site is made for them, also for one saved that way before.
- On a phone: Change bindings… and Rename… are not shown on a site's card, Uses stands over its meters, and the limit dialog no longer scrolls sideways.
- Show log in a service's status scrolls the window down to the log.
- Claude is done shows no notice while that chat's window is open: the answer is seen there.
- A server's head in the sites list wraps on a phone: its name and count on a line each, not broken in two.
- A user whose Web Server was turned off kept the sites given before, unseen: turned on again, they came back ticked as
  if just chosen. Without Web Server no site is kept
- A copy of a site that was a build from a machine, which has its project now, can be published again: it had no Publish
  (and Publish all said Unknown script), as it had recorded none of a project's tools

## [1.0.277] - 2026-12-11

### Fixed
- Health is read again when Take in use on New hardware is done: the disk grown showed as it was until the page was
  reloaded
- Overview: a server's static (HTML) sites are said as static beside its count (4 up · 15 static), not counted as up,
  and as down when Apache does not run. A server with an older Harbor says them static by their kind
- New site: a member that does not answer now (restarting) is shown, not chosen, under Where does it run?
- The page's code indented as before 1.0.276, which moved much of it one step in by mistake (the tests failed on it)

## [1.0.276] - 2026-12-11

### Fixed
- Servers shows every server at once, each as last read with a small Asking… by its state, and draws each card as its
  server answers: one restarting held the whole page on Asking the servers… while the others were asked one by one
- A static site counts as up while Apache is, which serves it: prod-01 said 19 sites, 4 up, with all of them answering

## [1.0.275] - 2026-12-11

### Fixed
- When a server does not answer (test-01 restarting), its sites' environments on other servers (prod-01) are shown
  where they are, as sites of their own, in the list, Usage and everywhere else, instead of hidden under main sites that
  only show what they last said. They go back under them when it answers again

## [1.0.274] - 2026-12-11

### Fixed
- Overview: a server whose sites are still read shows a small ring and Reading its sites… on the line of its name, after
  its count, not a large block under it
- Health: Reading its health… has its ring on the line of the measures' icons and Asking about its hardware…, not at the
  edge of their cards

## [1.0.273] - 2026-12-11

### Fixed
- Each server has the same colour on every server's page: a member showed its own colours, itself first (test-01 blue on
  its own page, another colour on Harbor Master's). The master sends its colours with its users, and again when a server
  is added; and a server once given a colour keeps it, also while Servers cannot be read for a moment

## [1.0.272] - 2026-12-11

### Changed
- Each server's count of sites in the list says it in words, their other environments with them (1 site & 8
  environments, not 1 + 8); a Windows server's too (7 sites)

## [1.0.271] - 2026-12-11

### Changed
- Each server's count of sites in the list says their other environments after a plus (1 + 8: a site with 8 more), as
  up and down beside it count them all: 1 and 9 up looked wrong

## [1.0.270] - 2026-12-11

### Fixed
- The up and down beside each server's group of sites counts their environments, each as its dot in the list says it:
  a site with 9 environments running said 1 up
- A member that hosts no sites (Web Server: Hosts no sites, as sql-02) is not asked for sites, and not shown in the
  list as not answering while it restarts
- A server with environments on another that restarts (test-01's on prod-01) answers at once: their status is asked in
  the background, what they said before given meanwhile (never read: 3 seconds, then not known yet). It waited 20
  seconds an environment, so Harbor Master said test-01 did not answer while prod-01 restarted

## [1.0.269] - 2026-12-11

### Changed
- Harbor Master shows its sites at once and each member's as it answers: a member's group spins while it is read, says
  when it does not answer (it may be restarting), and fills in when it does. Usage, Convert DB and Export Site show every
  member's section at once, each with its own ring (said to be waited for after 8 seconds), not one ring until all
  have answered; Notifications and a user's access wait 8 seconds at most on a member
- Each server's group of sites says how many are up and how many down beside its count (5 up · 2 down), Windows
  servers' by keep-alive

### Fixed
- The test of the list while members are read again knows how each member is waited for (CI failed on 1.0.268)

## [1.0.268] - 2026-12-11

### Fixed
- Harbor Master's page no longer stands on Loading… while a member restarts: each member is waited for 8 seconds at
  most, one that does not answer is said in a message, and its sites are shown when it answers again (read again every
  20 seconds until it does)

## [1.0.267] - 2026-12-11

### Changed
- No hotplug of CPUs and memory: it did not work well. Memory was not given back while a VM ran, a VM booted with ~1 GB
  so the kernel allowed too few threads for its sites, and Proxmox would not start some sizes (64 GB). Change… on Health
  sets a VM's CPUs and memory in Proxmox for its reboot, and offers it; disks still grow at once (Take in use). Where a
  VM still has hotplug of CPUs or memory, Change… turns it off with its new size; New VM turns it off on its clone, and a
  template Harbor makes has none. Turn on hotplug… is gone

### Fixed
- Reboot… of the mail server says that its mail waits, not that its sites and SQL Server go away, and Safari offers no
  e-mail addresses in a field a name is typed in (it took the text by it, Type mail to confirm, for an e-mail field)

## [1.0.266] - 2026-12-11

### Added
- Health on Harbor Master shows the mail server under Mail, beneath the servers as on Servers: its memory, swap, CPU and
  disks now (measured over SSH, as Mail measures them), what is past the limits, and its VM in Proxmox with Change…
- Servers: Add a member (Add a Linux server) chooses between an existing server and a new VM in Proxmox, where Proxmox
  is connected: New VM there, as on Proxmox's card further down

### Fixed
- Turn on hotplug: a VM's memory is raised to a size Proxmox starts it with under memory hotplug (64 GB to 65), and
  said. Proxmox gives such a VM 1 GB and then DIMMs of 512 MB, 1 GB, 2 GB …, 32 of each, so above 49 GB only odd GB
  start; prod-01 with 64 GB did not start after its reboot ("memory size (65536) must be aligned to 2048")
- Change… and New VM: memory hotplug's sizes only. 64 GB is refused as it is typed, with the two beside it (63 or 65)
- Servers: a server without Harbor says so once, in its state (No Harbor), not again in a Harbor: Not installed row;
  a mail server's state is Mail server
- Sites on a VM with memory hotplug start after a reboot: the kernel worked out its threads from the ~1 GB such a VM
  boots with (~1800 in all, ~900 for every site together), so the last sites to start said "Out of memory" and many
  answered 503. Update and server init now fix the limits (threads-max 262144, systemd's tasks and processes) where
  they were that low; other servers are left as they are
- Start and Restart of a site's service also turn it on at boot: one that had been turned off stayed down after each
  reboot (test.koegefestuge.dk)
- Each server keeps its colour once given: adding or removing a server no longer changes the colours of those after it
  by name

## [1.0.265] - 2026-12-11

### Fixed
- Set up Harbor's mail took the other names off the mail server's line in /etc/hosts (mailserver.example.com mailserver
  mail became mailserver.example.com alone): a mail server added by its short name was then looked up in DNS and not
  reached any more. They are kept with it now
- Servers: Set up Harbor's mail is offered only where it is not set up yet: never, or for a member that came since
- Servers: a mail server that does not answer stays under Mail, as it was known before, not among the Linux servers

## [1.0.264] - 2026-12-11

### Changed
- Servers: the mail server (mailcow there) under a heading of its own, Mail, after the Linux servers, not among Harbor's

## [1.0.263] - 2026-12-11

### Fixed
- Remove server: Keep Harbor's key there is offered only where Harbor stays. With Uninstall Harbor there on it was
  offered too, and Harbor's key could stay on a server Harbor had gone from (a server that takes SSH keys only keeps it
  all the same, or it could never be added again)

## [1.0.262] - 2026-12-11

### Changed
- Health: its parts apart under headings, as Servers' groups are: the servers now, over time, and their sites

## [1.0.261] - 2026-12-11

### Added
- Health: Grid or List, the choice kept. List is a line a server in one card: its name and how it is, then each measure
  in a small box (its value in its level's colour, a bar, what it is of), its size in Proxmox a quiet line under them
  and what asks for something (a reboot, hotplug) in a box of its own. On one server too
- Health on Harbor Master: a filter of the servers by name and by what their section says (reboot, hotplug, a VM's
  number, does not answer)
- Servers: Grid or List, the choice kept. List is a server a line: its name and state, what its card says in short,
  and its buttons at the end

### Fixed
- Servers: Order… and Names… stood far apart (the group's gap and their own margin between them)
- Servers: Add a Linux server and Add a Windows server are a card as a server's in the grid, in the place after its last
  server, and a low line in the list. They took the whole row, as tall as a server's card

## [1.0.260] - 2026-12-11

### Fixed
- Health is read again when a reboot started from it is done: Hotplug after a reboot stayed until the page was opened
  again
- Change… on a VM with hotplug: more CPUs than its room failed with Proxmox's "hotplug problem", though Proxmox had kept
  them for its reboot. What Proxmox keeps for the reboot now waits for it, and Health offers the reboot
- Change… on a VM with hotplug takes less memory while it runs, as Proxmox does: Proxmox empties it out of the VM in
  the background, and the dialog does not wait for it. Meanwhile Health says Proxmox is giving memory back (read again
  every half minute), and the memory cannot be changed again. It was refused

## [1.0.259] - 2026-12-11

### Fixed
- Health: a server's hardware rows (its VM in Proxmox, hotplug, new hardware) show a small spinner while they are asked,
  and are read once while Health is open. They came in a moment after the rest, out of nowhere, and were asked again
  each time a server answered
- Reboot… on a member's hardware row on the master's Health failed with "No server …": it ran on the member itself,
  not on the server whose page it is

## [1.0.258] - 2026-12-11

### Fixed
- Health: a VM row's buttons (Reboot…, Change…, Turn on hotplug…) stand together at its end, with air above them where
  they go under the text, in their full colour. Each was pushed right on its own, and two stood apart on two lines
- Health: Hotplug is off says the VM's reboot, as the rest does, not its restart

## [1.0.257] - 2026-12-11

### Added
- Health: Reboot… on a VM's row when something waits for a reboot (Waits for a reboot, Hotplug after a reboot), so the
  change is taken in from there, through Proxmox, without going to Servers

### Changed
- Restart of a server is called Reboot everywhere (Servers, Updates, the mail server, Health, its task and alerts)

### Fixed
- Servers: a card kept its old state after a change (Web Server said Hosts sites after Hosts no sites was saved): two
  reads at once, and the older answered last. Only the newest read is drawn now
- Health in a container: its CPU over the minutes since the last sample, not over the second Health reads it. That
  second held Health's own reading, and on a master the members' read at the same time: a quiet container showed 91 %
  where Proxmox said 0.02 %
- Tests: Servers' reboot action is known now, so the test that refused it as unknown refuses another (CI failed on it)

## [1.0.256] - 2026-12-11

### Added
- Servers: Restart… on a server, whenever it is wanted (not only when an update asks), its name typed first. Another
  server is restarted as a task that waits until it answers again
- A restart from Harbor (Servers, and Updates when an update asks) goes through Proxmox where it is connected and has
  the server, as its Reboot: what waits in its config for a restart (CPUs, sockets, hotplug) is taken in. A restart
  inside it kept its VM running and took none of it. Without Proxmox, it restarts inside as before

### Changed
- Health in a container: CPU is the CPUs it keeps busy itself, read from its own cgroup over a second. Its load is its
  node's, so a quiet container on a busy node showed CPU 126 % where Proxmox said 0.01 %
- Restart… on Updates, when an update asks, also asks for the server's name to be typed

### Fixed
- Health on a master: each server drawn as it answers, the others reading meanwhile. One restarting held the whole page
  (Loading…) until it answered; it is said not to answer after 15 seconds

## [1.0.255] - 2026-12-11

### Added
- Change… on a container: its swap too, beside its memory (0 for none)
- Change… on a VM with hotplug: more CPUs than its room are taken, not refused: room is made for them in Proxmox (laid
  out as its node's), in use at its restart, said in the dialog as it is typed and by Health's Waits for a restart

### Changed
- A container's CPUs as Proxmox gives them: those it sees, else its CPU limit ("limited to 24 CPUs", not "all CPUs" and
  its node's 128 offered). Changed as it has them: its CPU limit alone while its cores are unlimited (kept so), else its
  cores with its limit. Health is read again a moment after, when the container shows them
- Disks said as disks ("disk 40 GB", or Disk 1, Disk 2 when it has more), not by Proxmox's keys such as rootfs or scsi0

## [1.0.254] - 2026-12-11

### Added
- Health, on the master: a server's VM or container in Proxmox shown with its CPUs, memory and disks, and Change… to
  give it others from Harbor. Hotplug takes CPUs and memory while it runs (within the room chosen), else they wait for
  its restart; disks only grow, at once. A VM then takes them in use (Take in use); what Proxmox would refuse is said
  by its field as it is typed
- Servers, Proxmox…: Change… there too, for every server Proxmox has, members or not (Health has it for this server and
  the members only)

### Changed
- Turn on hotplug and New VM lay a VM's room for CPUs out as its node's: in one socket while it fits in one of the
  node's, else over the node's sockets (room for 128 on a node of 2 × 64: 2 sockets of 64), so NUMA keeps its memory
  by the CPUs that use it. It was the VM's sockets as they were
- Health, Now: CPU first (Load renamed CPU, in % of what its CPUs can do as the other tiles, the load itself under it),
  then memory, then the disks with
  /boot before / and the rest; each tile with the icon of what it measures (CPU, memory, disk)
- The server page's side menu, beside a part more than 100 px longer than it (Usage, Health), stays in view under the
  top bar, never taller than what the window shows of it, and scrolls on its own only then: its last items are reached
  without scrolling to the end of the part. Beside a shorter part, the page scrolls as before
- Servers: Shell is no longer in a server's More menu; Terminal's server picker opens a shell on any server

### Fixed
- Number fields for whole numbers (CPUs, memory and disks in GB, ports, counts) take only digits: , . e + - were let in
  and refused only after. Fields that take decimals (a size limit) are as before

## [1.0.253] - 2026-12-11

### Fixes

- Turn on hotplug says a wrong number of CPUs as it is typed, and its button is off until it is right (1.0.252)

## [1.0.252] - 2026-12-11

### Changed
- Servers, Set up, New: chosen Internal or Public first. An internal server (a SQL Server, a backup) is asked only for
  the address its admin is reached by on the local network, over HTTP, with no public address or DNS check; a public
  one for its public address, and HTTPS once its address points to it
- Health, Turn on hotplug: how many CPUs the VM may get while it runs is chosen there (twice those in use to start),
  and changed with Change… until its restart. It was all its node's CPUs, so a VM with 4 got room for 128. A number past its node's
  CPUs, or below those in use, is said under the field as it is typed, and the button is off until it is right
- New VM from a template with hotplug: room for twice the CPUs chosen, not all its node's

### Fixed
- Health, Waits for a restart: CPUs said as those in use and the room for more, not as Proxmox's "vCPUs null → 4 · cores
  4 → 128"

## [1.0.251] - 2026-12-11

### Added
- New VM: the address is asked about as it is typed, and said free or taken, and by what: Settings, Network (a server
  Harbor knows, an address written in, a range set aside, the gateway), a VM or container in Proxmox, or anything that
  answers at it (ping, or a port that is open or refuses). Make VM is refused on a taken address too
- New VM: the VLAN and gateway are filled in from the address's network (as Settings, Network keeps it, else as the
  other VMs and containers in it have them), never over what was typed; a bridge chosen suggests its network's first
  free address

## [1.0.250] - 2026-12-11

### Added
- `dev/affected_tests.py [--run]`: the test modules a change touches (a function, class or element id changed, a
  module imported, a test changed), so a push does not fail on GitHub

### Fixed
- Files and Terminal: the servers to choose among are in Servers' order (the members as ordered there, the other Linux
  servers by name, then Windows), not by name
- Proxmox: New VM failed with "Permission check failed (VM.Config.HWType)": a new VM's hotplug is its template's again
  (one that adds CPUs while it runs gives it room for more vCPUs), never set by New VM. A template Harbor makes has
  hotplug of CPUs and memory; turned off on a template, its new VMs have it off too. Harbor's role in Proxmox gets
  VM.Config.HWType (for Turn on hotplug…) when it is set up again with root's login, and Turn on hotplug… says so
- Tests: the shell's new name (1.0.249) failed a test on GitHub

## [1.0.249] - 2026-12-11

### Added
- Files and Terminal in the header: the server is chosen at the top of the window. Files open on this server, a
  member, or any other server in Servers (a Linux server's from / over SSH, a Windows server's share over SMB); a new
  shell opens on this server, a member or another Linux server in Servers
- `harbor servers files NAME`: one file operation on a server in Servers' own files, JSON on stdin and stdout
- Health: hardware given in Proxmox while a server runs (a bigger disk, more CPUs or memory) is shown under Now with
  Take in use, which grows the partition (or LVM volume) and its file system and sets new CPUs and memory online,
  without a restart (`harbor server hardware [--apply]`)
- Health on Harbor Master with Proxmox: a change to a VM that waits for its restart is said, and Turn on hotplug… gets
  a VM ready for CPUs and memory added while it runs (hotplug, NUMA, room for more vCPUs; in effect after its next
  restart). New VMs from Harbor have it from the start

### Changed
- Terminal: the shell on this server is named by the server (Shell: harbor), not Shell: server

### Fixed
- Terminal: a shell on another server in Servers closes when it is left (exit), as a shell on this server does
- Servers: Ubuntu's apache2 package no longer makes /var/www/html again on each of its updates (a dpkg rule, put there
  by init and update), and an empty one is removed: it was shown as a site

## [1.0.248] - 2026-12-10

### Fixed
- Sites: a new Umbraco 19 site targets .NET 11 (and installs it when it is not there); its project was made for .NET
  10, and the site could not be created
- Sites: a new Umbraco site gets the newest VNS.Harbor made for its Umbraco version, and none (with a warning) when
  there is none yet; Umbraco 19 got the one for 18, whose restore failed, and the site could not be built

## [1.0.247] - 2026-12-09

### Fixed
- Sites: New script…, shown while an environment has no scripts yet, stands at the right of the Deploy row, as Run
  custom script does when there are some

## [1.0.246] - 2026-12-09

### Changed
- Servers: a member's Roll back… offers every release kept there to choose from, as this server's own Roll back… does,
  not only the one before

## [1.0.245] - 2026-12-09

### Fixed
- Servers, Roll back: a test build kept beside the release it was made from is said with -dev (v1.0.243-dev), so the
  two are no longer both v1.0.243
- Servers: a member's Roll back is "Roll back…", as on this server's card, the release it goes to said when it asks

## [1.0.244] - 2026-12-09

### Changed
- Users: the DNS badge says where their domains are, Cloudflare, Simply.com or both, when both accounts are set up

### Fixed
- Users: "What they may in each" under Mail, and "May use in Cloudflare" and "at Simply.com" under DNS, no longer
  sit right on what they head

## [1.0.243] - 2026-12-09

### Fixed
- Users, Access on a member: Mail is no longer shown there (it is the master's own, as DNS), nor SQL Server on a member
  with no SQL connections, unless the user already has it there

## [1.0.242] - 2026-12-09

### Changed
- Settings, Network: between two lines, the free addresses there are shown in a slim line of their own, with an arrow
  up and down, how many and which (2 free .35–.36), so a gap is seen where it is; Find finds them too
- Settings, Network: a name Harbor does not know as a server also gets the server icon, grey, so every name has one

## [1.0.241] - 2026-12-09

### Fixed
- Settings, Network: a server kept in Servers by its name (prod-01, kikayo) is found on its address, looked up in DNS:
  only one kept by its address was, so the others had no icon or colour

## [1.0.240] - 2026-12-09

### Changed
- Settings, Network: each network is a table across the page, its columns said once over them and the same in every
  network: the address, what uses it, where it forwards (→ to an internal address, ← from a public one), the network
  that one is in, its ports, its note, and its buttons; the network and each port as a tag, each network in its own
  colour, on its icon and its tags, so no two look alike (VLAN2, VLAN3 and the DMZ were all purple); an internal address
  no public one forwards to is tagged Internal only. Each port in the colour of its kind (web, mail, SSH, remote
  desktop, databases, files, DNS), what it is said under the pointer. A server Harbor knows is named in its own colour,
  as on Sites, Health and Usage. A network folds away to its head by its chevron or a click on its head, kept in this
  browser; Find opens one while it finds something in it. Its note stands beside its name, not on a line of its own. An
  internal address a public one forwards to shows that one's note, as its name and ports (also in Export). One line an
  address; every name in the same type, a server Harbor knows with its icon; Edit is a small pencil. On a phone an
  address is a few lines, its name beside it
- Settings, Network: the table lists only the addresses used and the ranges set aside; what is free is counted in the
  network's state and added with Add address… (the first free one filled in), and the network address, gateway and
  broadcast are said in its head instead of three lines of their own. Find on a free address shows its network. The
  gateway is counted neither used nor free: every network has one
- Settings, Network: a public address forwards to several internal ones, a line each with its own ports (80,443 to
  harbor, 8110 to a Proxmox node), its lines one block, a grey arrow down from the address and across as wide as it to
  each line after the first (on a phone the address, dimmed), another added with + on its last line; two on the same
  ports are refused
- Settings, Network: no WAN any more (in the dialog, the table and Export): one kept before is left as it is
- Settings, Network: Used by need not be typed where Harbor finds it: a server it knows on the address, or on the
  internal address a public one forwards to, names it (the dialog says the name it found); a name is still needed for
  anything else, and for a range set aside

### Fixed
- Settings, Network: a server behind NAT is not said to be on the public address it is only seen from outside at, when
  that address forwards to another (sql-02 beside harbor on the address that forwards to harbor)

## [1.0.239] - 2026-12-09

### Changed
- Settings on a master: Software shows .NET, Node.js and SQL Server again while something of it is still installed from
  before the server became a master, each with only Remove (nothing is added or updated there); once all of a part is
  removed, it leaves the menu

## [1.0.238] - 2026-12-09

### Added
- Settings, Network: the networks this Harbor keeps track of, each with its name, VLAN, range, netmask and gateway (a
  DMZ, a LAN, VLAN3, and as many public ranges as there are, side by side), and in each what every address is used by
  and what is free, every address in its place, the free ones in a row as one line with Add on it (its first written
  in). A network with no gateway offers its first address as it: Write in…, Save, and it is the gateway. Harbor's own
  servers are found by themselves, this one also at the public address it is reached at; an address can be written in
  with a name, a note, its ports, and for a public one its WAN and the internal address it forwards to. A range can be
  set aside the same way (172.23.3.100-199 used by DHCP): one line, not free, not offered. Find rings what holds a name,
  an address (a free one too), a note or a port as it is typed; Enter scrolls to it, lit up, and on to the next. Export…
  gives it all as Markdown, the public networks first. On a standalone Harbor and on a master; a member's network is its
  master's

### Changed
- Settings, Updates: Roll back is a button on Harbor's card, said in a line of its text, not a card of its own; Harbor's
  card and the OS updates' stand side by side, each with its buttons under its chips, Check now (as both say it now) at
  the left of them
- Settings, Updates and Servers: Roll back… chooses which earlier release to go back to, among those kept here (the
  newest three), not only the one before this one (harbor self rollback <release> too)
- Sites: the admin site's card no longer shows what it uses (memory, CPU, disk): Health has the server's
- Blocking and Access: the regions' tiles are wide enough for their names and lines, so North America and "52 of 53 kept
  out" are whole, not cut or wrapped

## [1.0.237] - 2026-12-09

### Changed
- Sites: a Windows site's card no longer opens its files when it is clicked anywhere (Files does), and no longer lights
  up under the pointer

### Fixed
- Sites: a folded server's head is lit under the pointer only where nothing is disabled, as every hover is (the test of
  that failed on GitHub for 1.0.235 and 1.0.236)

## [1.0.236] - 2026-12-09

### Added
- Sites: a Windows server's sites are shown as a grid or a list, chosen on its head as on the other servers' (each kept
  in the browser); in a list each is one row, its binding, links, Files and Edit…

## [1.0.235] - 2026-12-09

### Fixed
- Sites: a Windows server's head folds by its name, not by the empty room after its share, which filled the row. Its
  share is no longer on its head, where no other server has its address: it shows on its name, under the pointer
- Sites: a folded server's head lights up only with the pointer on what folds it, not on the empty room beside it; a
  folded Windows server hides Read again, as the others hide their grid-or-list choice

## [1.0.234] - 2026-12-09

### Fixed
- Sites: a server's head no longer jumps up and down as it is folded and opened: its grid-or-list choice keeps its room

## [1.0.233] - 2026-12-09

### Fixed
- Sites: a server's head folds its sites by its name, icon and count, not by the empty room beside them, which looked
  clickable and was

## [1.0.232] - 2026-12-09

### Fixed
- Proxmox: New VM… opens its dialog at once, with a spinner while Proxmox is asked for its templates and nodes, in place
  of a long wait in which the click seemed not to be taken

## [1.0.231] - 2026-12-09

### Added
- OS updates (Health and Updates): Restart… where the server asks to be restarted after an update, as the mail server
  had: it restarts a few seconds later, and the page waits until it is back (a member chosen at the top too)

### Fixed
- Mail: Restart… on the mail server waits until mailcow answers, not only the server: Mail read again at once got a
  502 while mailcow's containers were still starting

## [1.0.230] - 2026-12-09

### Fixed
- Servers: a Windows server added installs rclone first when the server has none, so the master's Windows servers reach
  every member, not only the ones set up with it (kikayo, test-01 and prod-01 had none and did not get them)

## [1.0.229] - 2026-12-09

### Fixed
- SQL Server: while it restarts or is updated, its refusals ("Login failed … Server is in script upgrade mode",
  databases still being recovered, a shutdown in progress) are said in plain words, that it is starting up or shutting
  down and to try again in a minute, in place of sqlcmd's message; a check of a connection no longer takes them for a
  wrong password

## [1.0.228] - 2026-12-08

### Changed
- Mail: the list of domains is lined up: whose a domain is at the left under its name, its relay at the right and its
  count on the name's line, so neither moves from row to row with the length of the name before it

## [1.0.227] - 2026-12-08

### Changed
- DNS: a record's name and the names and addresses it points to (CNAME, MX, NS, SRV and PTR's target, an IPv6 address)
  are in lower case as they are typed, as DNS reads them in any case; TXT and CAA's value keep theirs, where case can
  matter (a DKIM key, a verification token)
- DNS: choosing a type in New record puts the caret in its Name, and the dialog opens with it there
- Mail: a relay domain's kind is said under its name in the list of domains, beside whose it is, in its card's icon and
  colour (Relay Non-Local amber, Relay purple, Relay All teal), not as a blue badge beside a name it left cut short;
  the chosen domain's colour no longer takes the icons on that line

## [1.0.226] - 2026-12-08

### Fixed
- Mail: New alias domain… offers to make its DNS records only where the alias domain is kept, in Cloudflare or at
  Simply.com (as New mail domain does), not for every domain whatever its DNS
- An admin behind Cloudflare's proxy said "The admin site is starting" when mailcow, Cloudflare or another server
  refused something (an alias domain that is a domain in mailcow already): Cloudflare put its own page in place of the
  error, which is now sent as 424 and shown as it was said

## [1.0.225] - 2026-12-07

### Added
- Mail: Edit… on an alias changes its address and the addresses it goes to, in the dialog it was made in

### Changed
- Every field of an email address is in lower case as it is typed or pasted (recipients, senders, logins, the chips of
  an alias's Goes to), as mailcow keeps them
- Mail: an alias's addresses are shown as the chips it was made with, not as a line of text
- Mail: Rspamd's latest messages name where each came from by what Harbor knows of it: one of its servers in its
  colour, mailcow itself (SOGo's notices) as mailcow, a server elsewhere by its domain (google.com) and never in a
  server's colour, else its address. A subject is shown as sent, not with its quotes escaped

## [1.0.224] - 2026-12-07

### Added
- Mail: Import mail…'s IMAP server typed in gets a name of its own in mailcow's sync sources (its server's name where
  none is given). Microsoft 365 typed in takes no password for IMAP, only OAuth: no job is made then, and Open
  mailcow makes its source there; a source in mailcow that logs in by OAuth is chosen without a password

## [1.0.223] - 2026-12-07

### Added
- Mail: Sync jobs under a domain whose mail is kept here: Import mail… fetches a mailbox's mail from another IMAP
  server (one of mailcow's sync sources, or one typed in) by mailcow's imapsync, always a dry run first that logs in
  and counts what it would copy, and copies nothing; its log, then Start sync, Run now, Edit (its login, password, the
  folders it leaves out and how often it runs), Turn off and Delete. The folders left out are shown on it, and a
  running one shows about how far it is (the mailbox's messages gained against what the dry run found to copy). The
  password goes to mailcow only
- Servers: Remove keeps Harbor's key on a server that takes SSH keys only (password logins off, as a cloud image
  leaves it), so it is added again by the key alone; on any other it may be kept too (`harbor servers remove --keep-key`)

### Fixed
- Mail: Split delivery is read on the mail server (a mark in extra.cf, or extra.cf naming the loop rules), so a Harbor
  that added the server again, or one beside the Harbor that turned it on, shows it On as it is there

## [1.0.222] - 2026-12-07

### Added

- Mail: Split delivery, a setting of the mail server on its Relay page (off by default): on and off on the server itself
  (`harbor servers mail-loop --split`), extra.cf naming custom_loop.pcre or not, its rules kept. On, a Relay Non-Local
  or Relay domain shows its loop protection for an administrator, read on the mail server: the way its mail goes,
  whether extra.cf and Postfix use custom_loop.pcre, and the domain's own rule. Add loop rule asks for the domain's
  other mail server (mx.google.com for Google Workspace), the code (a choice of the usual ones, each with its text)
  and what the sender is told, and shows the line it makes; Edit… on the rule writes it again with other ones. A
  domain without a rule shows only Add loop rule. Every change keeps both files first, restarts postfix and puts the
  files back when it does not run with them
- Mail: Split guide… in the head of the Relay page's Split delivery section, loop protection on or not: one window
  with Google Workspace (the route to the mail server and its routing rule) or Microsoft 365 (the domain made Internal
  relay, a connector to the mail server as its smart host) chosen at its top, the mail server filled in, to copy and
  send on

### Fixed
- Mail: Relay shows mailcow's own networks (Always) first, over the list that may send without a login
- Mail: a domain's mailboxes share their columns, so each one's bar, chips and buttons stand under the one above's
- Mail: a mailbox's Setup… on a Relay Non-Local or Relay domain says it is set up by hand, as its automatic setup is
  the other mail server's, not Not automatic yet
- Mail: the loop card names a Microsoft 365 server (outlook.com) as Microsoft 365, and says the rule's own code and
  message where the loop is stopped, not always 5.1.1
- Mail: the name of a new mailbox or alias is lower case as it is typed
- Mail: the list of domains is found by what a domain's badge says too (relay all, non-local)
- Copy buttons are purple, as moving or copying data is; Copy link stays gray
- The steps window breaks a long word (an SSH key) in a step's text, which ran past its edge
- A task that stops shows the step it stopped on as failed, with why under it in red: it was ticked, and why was a
  warning step of its own after it (Add server, with Harbor's key refused)
- Servers: Add server asks a server how it takes logins first, and does not try the password typed where it takes SSH
  keys only: it said to add it again without one
- Servers: Add server says where Harbor's key goes for the login it is added with: root's own authorized_keys, since
  Proxmox's Cloud-Init puts it on the VM's own user, not on root

- DNS: each type's records are in order, the domain itself (@) first, then its names A to Z and a wildcard last; mail
  servers by priority

## [1.0.221] - 2026-12-07

### Changed

- Web Server: an administrator always has a site's disk in its head, its environments' folders together, and sets a
  limit on the whole site from there where there is none; a site of one environment (a static one) has it on its card
  alone

## [1.0.220] - 2026-12-07

### Changed

- Web Server: an administrator always has an environment's Disk chip, with its limit set from it, also where its folder
  is not measured yet (within the first hour, or on a member with an older Harbor)

## [1.0.219] - 2026-12-07

### Changed

- Web Server: a user is shown Uses only where a limit is set, and then its disk against it alone; the server's memory and
  CPU are the administrators'
- Web Server: an environment with no limit of its own, of a site with several, shows the site's limit on its Disk meter:
  the bar is all of the site's environments together, with Set its own… for its own share (Needs attention says the
  site once from 90 %)
- Web Server: a site's head shows the limit on its whole solution at the right: its environments' folders together
  against it, coloured as the meters (an administrator changes it from there)
- Web Server: an environment on another server shows its Service to whoever sees it, as one here does
- Web Server: an environment's Uses are small chips, as the site's limit in its head (its value, a share and a short
  bar), so they take a line
- Web Server: a locked site keeps its Disk chip and the limit in its head, dimmed and not to be clicked (the lock took them
  away with the other buttons)
- Web Server: an environment's facts, its Uses and its buttons begin on the same line, and Uses stands beside its chips'
  middle

## [1.0.218] - 2026-12-07

### Changed

- Web Server: an environment's Uses is under the rest of its details, set apart by a line with as much room under it
  as above; an environment on another server shows its Service, and what it uses there (asked with its status, where
  Harbor runs there too)
- Web Server: Uses is a meter each for memory (of the server's), CPU (of one CPU) and disk, coloured green, amber or red
  by how it is, with a bar as in Usage. The disk is the environment's folder, measured once an hour by Server health
  (du at the lowest priority), of the limit Usage sets on it where there is one
- Web Server: an administrator sets, changes or removes an environment's limit from its Disk meter, in Usage's dialog
  (the site's limit where the site is that folder alone, else the environment's share of it); a meter turns orange in the
  last third before too much (from 95 % of a limit)
- Web Server: Needs attention says an environment whose folder is near its limit (from 90 %), with Change limit… for an
  administrator, before the hourly check finds it past it
- Web Server: a static site (Apache serves it, no service of its own) shows its Uses too: its Disk meter alone
- Web Server: an environment's Server is said alike here and on another server (an administrator's): by its name, the
  login and address on hover (alone where Servers has no name for it), so the two read alike side by side
- Web Server: Publish status unknown is a small mark beside an environment's other badges, said on hover: in words it
  took a line of its own in the card's head, so the cards in the grid did not line up

### Fixed

- Web Server: Needs attention's buttons line up at the right with Clear all also on a row without a since; Publish
  status unknown is said in words in the list of environments, where there is room
- Usage: a limit's Save sometimes had to be pressed twice: Save's words were made anew as the size field lost the
  focus to it, and the press was lost
- Health and Web Server: an environment in its site's folder (test-shop.dk, run from /var/www/shop.dk/_test) is read
  too, told by its service's WorkingDirectory; its folder on disk is its own, taken out of its site's

## [1.0.217] - 2026-12-07

### Added

- Health: a locked site in Sites says Locked beside its name, as on Web Server (the site, or the environment alone)

## [1.0.216] - 2026-12-07

### Fixed

- Health: a site managed from another server (on production, managed from a test server) opens too, at its
  environment of that server's site as Web Server lists it; only the sites of their own could be clicked

## [1.0.215] - 2026-12-07

### Added

- Health: a site in Sites opens it on Web Server with a click, at the environment it is, on whichever server it runs

## [1.0.214] - 2026-12-07

### Added

- Mail settings: the shared SPF record each domain's SPF includes can be chosen (Shared SPF record); empty, Harbor
  finds _spf beside the mail server's name as before. The mailcow card says which is used

### Changed

- Mail DNS: an SPF that is right by the mail server's own name or address shows the record as it had better be, by the
  shared SPF record; where Harbor does not keep the domain's DNS, Copy gives it to send on

## [1.0.213] - 2026-12-07

### Fixed

- Mail DNS: an SPF that lets the mail server send through another's include (by its outside address) is Right on a
  server whose /etc/hosts gives the mail server its inside address; it said Differs

## [1.0.212] - 2026-12-07

### Changed

- Mail DNS: an SPF record that lets the mail server send by its name (a:mailserver.example.com) or its address is put
  by the shared SPF record instead (include:_spf.example.com) with Use shared SPF, every other sender kept

## [1.0.211] - 2026-12-07

### Changed

- Usage: the server an environment runs on is in that server's own colour, as on Health and Servers; every one was the
  same green
- Mail: the server a message was sent from, and a domain's server on Mail DNS, are in that server's own colour; a
  site's environment on another server shows that server's colour and name too

## [1.0.210] - 2026-12-07

### Changed

- Health, Sites: the search and the order stand at the right of the title, on its line (they took two rows under it,
  with much room around them); its CPU by the hour is 24 slots from 24 hours ago to now, each the most of its hour (an
  hour not sampled an empty slot), in place of a few bars at the right
- Each server's colour: amber beside orange (test-01 and prod-01) and two light blues were too close to tell apart;
  the eight colours are spread round the wheel (yellow and lime in their place)
- Usage on Harbor Master: an environment on the member its site is on is named by that member (test-01), not Local,
  which is the master; another server in a site's parts is named by its name in Servers (prod-01), not its address
- Usage: a locked site's Locked badge is in full amber, as everywhere else; its text took the head's muted grey

## [1.0.209] - 2026-12-07

### Added

- Health, Sites: a search beside the order finds a site by its name (and on Harbor Master by its server's too); the
  words stay when it is sorted again

## [1.0.208] - 2026-12-07

### Features

- Health on Harbor Master lists every server's sites, and mail domains include the shared SPF record (1.0.207)

## [1.0.207] - 2026-12-07

### Changed

- Health on Harbor Master: Sites lists the sites of every server in one list, each with its server's name, the most
  memory or the most CPU first across them all; it followed the server chosen for the charts, one at a time. A server
  on an older Harbor is named under it, to be updated
- Mail, a domain's DNS: where a shared SPF record stands beside the mail server (_spf.example.com for
  mail.example.com) and lets it send, the SPF each domain is given includes it (v=spf1 include:_spf.example.com -all),
  so a new address of the server is changed there alone; a record there keeps its other senders when it is fixed

## [1.0.206] - 2026-12-07

### Added

- Web Server, sites grouped by server: each server (also a Windows server's list) folds away under its name with the
  chevron before it, or a click on its head; the head and its count stay, and the choice is kept in the browser. A
  search shows what it finds on a folded server too

- Health, Sites: what each site uses, from its service (sampled with the server every 5 minutes, kept 7 days): its own
  memory now, apart from the files it read in the page cache (Linux gives that back whenever a program needs the room),
  its CPU over the last 5 minutes (as top tells it: 100 % is one CPU in full), the most of each in 24 hours, and its CPU hour by hour; the
  most memory or the most CPU first. On Harbor Master, the chosen server's
- Each environment that runs here says what it uses on its card (Uses: its memory and CPU), the cache on hover

### Fixed

- Harbor Master: its Windows servers are made known to its members, as the other members are (share, login and
  password, in each member's Servers), so Add environment on a member's site offers them and Copy from Windows reaches
  them there. Done when one is added on the master, when a server joins, and at the master's update for one added
  before; a member that knows one already (by name or share) keeps its own. Before, a Windows server added on the
  master was its own only, and the member's Add environment said "Add one in Servers first"
- Mail, a domain's mailboxes and aliases: Setup… and Edit… stand at the right of each row again, in a column of their
  own; the rule for the mail server's messages had made every mail row a row of its parts one after another
- Mail, a mailbox's last login counts webmail (SOGo) too: one used only there said Never logged in
- Mail, the mail server's Queue and Quarantine: on a phone the sender stands on its own line and the recipients under
  it, each whole, in place of one line cut short; on a wider screen each is shortened on its own, the whole on hover

## [1.0.205] - 2026-12-06

### Changed

- Install updates: what it restarts says "No service is restarted: the sites keep running while it installs" (mail,
  on the mail server), in place of "Nothing the sites need is restarted"

## [1.0.204] - 2026-12-06

### Changed

- Mail, Status: the mail server's OS updates are installed from there (Install updates…, the security ones or all, as
  Updates does on a Harbor server, over SSH in the step window), and it is restarted there when it asks (Restart…); it
  said Updates waiting with nowhere to install them

## [1.0.203] - 2026-12-06

### Changed

- Convert to environment… and Convert to main site… ask in a dialog as wide as the other confirmations, not a wide one

## [1.0.202] - 2026-12-06

### Changed

- Every badge can be cleared: a part of Settings with a badge lists what waits there above its cards, each with Clear
  and Clear all (a member's on the master's Health and Usage cleared on the member), and Needs attention on the sites
  has Clear on each problem. One cleared stays away while it says the same, and comes back when something new happens
  (another release, a job that fails again, a site that goes down again)
- Health: a measure's tile (and a Proxmox guest's row) is coloured by how it is, not by what it measures: green with
  room to spare, amber from 85 % of its limit, red at it (load by its share of the CPUs); the pink disk looked like a
  warning when nothing was wrong

## [1.0.201] - 2026-12-06

### Fixed

- General: Site keep-alive's Email report said "mailed to" with no one when the report uses the mail server's default
  recipients; it names them now
- Notifications: the mail server card has Send test, also on a member that takes the master's, so each server's own way
  to the mail server can be tried; the test in its dialog is sent from the server chosen too, not from the master
- Mail: Rspamd's messages name Harbor's own mail by the server its subject starts with ([sql-02] …), so one sent
  through a NAT many servers share is no longer shown as another server's or as the router's address; this server's
  own public address is no longer taken as another server's alone

## [1.0.200] - 2026-12-06

### Changed

- The members' names: Other names, servers that are not members (such as the mail server) at their internal address,
  are kept in the same block of every member's /etc/hosts, so mail to the mail server's public name goes straight to it
  from the member's own address instead of through the router's NAT
- A mail server in Harbor (Set up… as a mail server, Use for Mail, and Set up Harbor's mail on its card) is made ready for
  every server: its name at its internal address among the members' names (written on the master too), the servers'
  addresses added to its relay where they are missing, and Harbor's mail (Notifications) sent through it where no mail
  server is set up yet, the members told so
- Notifications: the mail server takes default recipients, mailed by Site problems, Usage, Job and Server health alerts
  when they name no one of their own
- Keep backups: until rules are set, the backup history keeps only the newest copy (Last 1) on SQL Server and PostgreSQL,
  in place of Proxmox's values; a server without rules of its own thins its history to that at its next backup

## [1.0.199] - 2026-12-06

### Changed

- Keep backups: saving the rules deletes the copies in the backup history they no longer keep at once, for every
  database, instead of waiting for the next backup; the toast says how many were deleted

## [1.0.198] - 2026-12-05

### Other

- Test: the site page test knows the site's layout changes (Convert to environment…), so CI passes again

## [1.0.197] - 2026-12-05

### Changes

- Convert to environment… and Convert to main site… ask for the site's name to be typed before they change it, as
  the other confirmations do, so neither is done by a slip.

## [1.0.196] - 2026-12-05

### Changes

- New site says a folder name is taken while it is typed, and whose it is (a site, or an environment whose service
  has that name), so Create site is not tried with it.
- Scheduled jobs: Clear errors in a job's log lets its alert go (no mail) and marks the lines that look like errors as
  seen, so the Failing chip and the Settings badge go and those lines are no longer red. A run that fails after it
  opens the alert anew, and only new error lines are shown.
- SQL backups: an older backup (under Older) has a Delete of its own that deletes only that file. Delete on a
  database's latest backup deletes every backup of it, its copies in the history too (SQL Server and PostgreSQL).
- Convert to environment… on a main site's card: its publish folder (_publish) becomes its folder, as an environment
  on a server has it, its service and Apache config run and serve from there, and its project, source and Harbor's
  settings for it are kept in /var/lib/harbor/converted/<site>/. The site runs while it is copied and stops only about
  as long as a publish. A main site on another server (a copy of it) can then add it as an environment, which adopts it
  as it is. Convert to main site… undoes it: the project back, what the site runs now in its publish folder.
- Add environment with a folder here that is already a site running the dll this site builds adopts it as it is, as a
  folder on another server is (Move under main site), as the environment chosen in the dialog from its next start.
  Any other folder that exists is still refused.
- Copy site on an environment in a folder of its own, with Remove it here, can move it into a subfolder of its main
  site (/var/www/<site>/_production): its service and Apache config keep their name and run and serve from there, and
  the main site's project leaves the folder out of its build.
- Remove… on an environment, in place of Delete site, Move out… and Remove environment: one in a folder of its own
  here, or on another server Harbor reaches, is kept as a site of its own (its files, service and Apache config
  untouched) or deleted; one on Windows, gone, or out of reach is only removed here, as before; one in a folder of the
  main site's (_staging) is moved to /var/www/<its name> first, its service, config and binding as they are. Its first
  environment can be kept as a site of its own too.
- Remove… on an environment can also make it a main site of its own: as kept, then with its main site's project
  in its folder as an export of that one environment takes it (no builds, environments' folders, scripts or version
  control, and no blocks leaving the main site's environments out of its build), what it runs now in _publish, and its
  own appsettings the project's. On another server the project is sent there, as an export fetches one, and that
  server's Harbor makes it one; a Harbor there too old for it is told before anything changes.

## [1.0.195] - 2026-12-04

### Changes

- DNS Export shows the zone file in a window, as Import does: Copy puts it on the clipboard, Download (with a download icon) saves it as a file.
  Both windows are of the usual width, not wide.
- DNS Import has Fix domain above the zone file when it is another domain's (an export of one site pasted into another):
  it changes that domain and every name under it to the open domain.
- A filled blue button (Download) is a deeper blue without the light rim.
- What an import makes and leaves out is shown in a dialog of the usual width, why a line is left out under it; Nothing
  to import has no empty band.
- Import shows the records the domain has already, faded with a green There, not only how many.
- DNS Export leaves out the domain's own name servers: they are its DNS host's, and an import left them out anyway.
  Name servers of a name under it stay.

## [1.0.194] - 2026-12-04

### Changes

- A locked site says Locked wherever sites are listed, as its card does: Convert, Export, Usage, the sites given to a
  user, the sites that use a tool under Tools, Needs attention, the members' sites on a master, Remove server's list and
  Adopt's main sites. An environment locked alone says it beside its badge. A badge only says it, with who locked it and
  when on hover; it is said once (a locked site's environments do not say their own locks as well). Convert's, Export's
  and Users' filters find locked.
- A lock is undone by a button: amber Locked, green Unlock under the pointer, its name typed as before, on the server
  the site is on. By the site's title, among a locked environment's actions on its page, and in Convert.
- The site's padlock button says Lock site, and the main site's card no longer has a Lock of its own (Lock site locks it):
  the main site is never locked alone. Each environment keeps its own Lock site, at the right before Delete site, set
  off from it by a thin line. The packages' Check below Lock site is teal, as Check service, not amber as the lock nor
  blue as the versions it lists.
- The admin site, Harbor itself, has no Lock site and is not locked (one locked before can still be unlocked).
- Convert: a locked site or environment is not offered Convert… or Roll back…; Locked stands in Convert…'s place, a button
  as large as it, and not by the site's name as well. A locked row is faded as a locked site's card is, all but Locked.
- A locked site can be exported, so a customer moving away is given theirs: Export… is offered as before, without
  deleting the site from Harbor, which waits until it is unlocked.
- A button's colour says what kind of action it is, the same everywhere: green creates or starts (Publish, Add, Save,
  Set up, Issue certificate), red removes or stops (Delete, Stop, Clear logs), orange interrupts what runs a moment
  (Restart, Switch over), amber locks, teal checks and tests (Check, Test run, Send test), purple moves or copies data
  (Sync settings, Copy site, Import, Export, Convert, Restore, Backup), blue opens something to look at or work in
  (Shell, Files, Logs, Open, Download), gray is secondary (Back, Copy link) and changes settings (Edit service, Change
  bindings, Rename, Sync setup). Its label decides it through one map in the admin.
- Toned buttons are outlined everywhere alike, their colour in text and border, as the environment's actions were; only
  a section's one main action is filled. Check by the packages was tinted and Check service outlined.
- A confirmation's button has the colour of what it does, as the button that opened it: Clear logs asks with a red
  Clear logs, not a green one; a filled button takes its kind of action's colour (Restart orange, Lock amber, Convert purple).
- The links beside an environment's facts (Change bindings…, Backoffice login…, Convert…, Rename…) have one colour,
  the page's link blue and plain weight, as the links among the facts.
- The Database row of an environment's page has Convert… at its right, with its icon, as Rename… beside the folder: it
  opens Convert DB's dialog for that database at once (an administrator's, not on a locked site), its icon a spinner
  while the databases are read, and the page is drawn again when it is done.
- Rename… always asks whether the binding becomes the new name too, whatever the binding is now (before only when it was
  the site's name); it is off until chosen.
- Blocking's "Those kept out get" cards have one short line each under their title, icon and text centred in the card.
- Blocking asks what those kept out get last, once someone is kept out (a region, a country, an address, or these
  addresses only), and nothing is chosen beforehand; Save without it brings it into view and says it. These addresses
  only's list is under an Addresses heading as Everywhere's, and the address lists are three lines high, so the whole
  window fits.
- Blocking no longer says which address you are at above it: Add mine beside Always allowed still adds it.
- Blocking's Save is off until something is changed that keeps someone out, or lets in those kept out before: an
  address always allowed alone saves nothing.
- Blocking has Reset beside Save on a site with rules saved: the form emptied (Everywhere, nothing kept out, no address),
  saved by Save.
- Blocking's Add mine is green, as every Add, so it does not blend into the page.
- Blocking: a country ticked on its own stays where it was clicked, not moved to Kept out under the pointer; a region,
  and a country let in from a chosen region, still moves its countries to their group.
- Every field the browser finds not valid when a form is sent (one left empty that must be filled in, a pattern, an
  address) has a red border, as a field the server refuses, until it is valid.
- A chosen choice card has no focus ring on top of its border, as the dialog opens on it.
- Blocking's list of countries is a lower box, about three rows, so the window fits without scrolling and only the list
  scrolls, never one scroll caught in the other.

## [1.0.193] - 2026-12-04

### Fixes

- While sites are chosen for a multi action, the Umbraco filter shows its version chips also when every site there is on
  one version, so it is plain which version is acted on.

## [1.0.192] - 2026-12-04

### Fixes

- An Umbraco version chosen (v18) stays chosen and shown when Multi action is clicked, also when the sites that can be
  chosen are all on that version.

## [1.0.191] - 2026-12-04

### Fixes

- While sites are chosen for a multi action, only sites that can be chosen are listed: a Windows server's sites and the
  members' sites are left out then, and the chips do not count them.

## [1.0.190] - 2026-12-04

### Fixes

- On a master, the sites of a Windows server listed under a filter (v7) no longer have the empty page's Make room for
  your next idea below them: Harbor counts them as sites shown.

## [1.0.189] - 2026-12-04

### Changes

- Older backups again, ones that can be restored: each database's primary backup (<name>.bak, PostgreSQL's <name>.dump) is still replaced by each backup and is always the newest, and each backup, scheduled or made in the admin, now also leaves a copy in the backup folder's history (history/<name>/<time>.bak). The copies are thinned as Proxmox thins its backups: the last few, and the newest of each hour, day, week, month and year, as many of each as kept, Proxmox's own values to begin with (last 3, hourly 0, daily 7, weekly 4, monthly 6, yearly 2). Keep… on the Backups tab sets them per server; Older lists the copies, each restored and deleted as a backup is. A copy the disk has no room for is not made, and said.
- A site can be locked: the padlock at the right of its title (an administrator's, with the site's name typed to lock
  and to unlock it). A locked site and its environments are closed, also their Logs, Files, Shell and Check service: Harbor
  refuses every change to them, multi actions pass them over. The nightly Fix permissions still fixes them, as it fixes every site.
  The site list shows it faded and grey, its padlock and Locked beside its name in amber.
  Its button says what it does: Lock in amber, Unlock in green, by the site's title and on each environment.
  A locked site, or one whose main site is locked, does not offer Add environment.
  Searching for locked lists the locked sites, and those with an environment locked; Multi action is offered only
  where two or more of the sites in view can be chosen.
- A lock is the administrators': those a site is given to work on it as before and never see it. A site a user makes,
  and one given to a user as they are made or changed, is locked for the administrators from the start, as it is
  handed over; an administrator unlocks it to work on it, and locking it again does not lock it for the user. A locked
  site's page is faded as its card is, all but its padlock.
- One environment (or the main site alone) can be locked with the Unlocked button on its card, its binding typed: Harbor changes
  nothing of it, Publish all, Sync settings to all and the multi actions pass it over, and the rest of the site is
  not locked. Its card and the site's card say Locked.
- The DNS record dialog has no more space under a field than between the others.
- Rename… on a site's card (harbor site rename OLD NEW), for a name that was a mistake: its folder, service, Apache
  config, the root its service runs in, its certificate's folder (acme.sh renews it there), Harbor's records of it, its
  Blocking rules and who it is given to follow the new name; its binding, aliases, port and data stay. A site with
  environments (a C# solution) takes them along: they keep their names, one on this server in its folder has its
  service and Apache config pointed at the new folder, one on another server is noted there as the new name's, and
  the VNS.Harbor package of each is told the site's new name (vns-harbor.json), also on a site without environments.
  If a step fails, it runs as before under its old name. An environment on this server has Rename… beside its service:
  its service, Apache config and certificate's folder get the new name, its binding and folder stay. One on another
  Linux server has it beside its folder: there its folder, service, Apache config, root, certificate's folder and the
  note that it is managed from here get the new name, over SSH, and a step that fails puts it all back there. A certificate
  acme.sh keeps in its folder itself is left there, so it is still renewed.
  A C# site's project can follow: Rename… asks when it has the site's name, and has a field of its own when it has
  another (then shown as Project on the site), also to rename the project alone. Its file, the solution and the
  scripts that name it take the new name, its namespace stays; each publish then runs the new dll, on the main site
  and on every environment (its service here and on Linux servers, web.config on Windows). A binding that is the old
  name can follow too, as a step of the rename that Change bindings' own command takes (its certificate issued for it
  with HTTPS, its aliases kept); a binding that cannot change leaves the rename done and says why. Change bindings…
  is a link at the right of the binding, no longer a button among the site's settings. A name it cannot have (one taken here
  by a site or what one leaves) is said under the field as it is typed, and Rename stays off until another is typed.
- Convert to HTML…: a Python or C# site whose folder holds HTML pages (an index.html) and no app any more (no Python app,
  C# project or build), with no environments, is made an HTML site again (harbor site convert-kind SITE --to html): its service stopped and removed (and the root it ran in), the folder
  its document root, its bindings, aliases, certificate and Blocking kept. What its app left in the folder (app/,
  venv/, harbor.json, its data) is moved to /var/lib/harbor/converted/<site>/, which Apache does not serve, or
  deleted, as chosen; folders of static files stay.
- Convert to Python and a published Python site install their packages without pip's warning that /var/www/.cache/pip
  cannot be written: the site's user has no cache of its own, so pip keeps none.
- The VNS.Harbor package's manifest (umbraco-package.json) follows the version in its project by itself, at each build
  and pack: Umbraco listed it with an older version when only the project's was changed.
- Update Python packages works on a site converted with its app in its folder: it used app/requirements.txt, which
  such a site does not have (python.linux-01.vns.dk), and now uses the site's own requirements.txt.

## [1.0.188] - 2026-12-04

### Fixes

- A record in a zone with æ, ø or å could not be changed, not even proxied turned on or off: its name, as Cloudflare gives it (tømrer.dk), was refused as "The name may have letters, digits, - _ . and *". A name is now checked as DNS has it (punycode).

## [1.0.187] - 2026-12-04

### Changes

- Sign-in: Continue after the name opens the account's passkey at once, where it has one, instead of a page with Use your passkey to click. A browser that will not open it there, or the window closed, gets that page as before.
- Mail, DNS and Web Server's search find a domain or site by whose kind it is too, as own already listed our own: user lists those given to a user, customer every customer's, and not those whose owner is not set.

### Fixes

- Several sites made at once took Apache down on a server (acme.sh --apache writes apache2.conf back while another site's reload read it: "No MPM loaded", and Apache stayed stopped). Everything that changes or reloads Apache now waits for any other change to it on the server: Harbor's own commands, the scripts sent to another server, a config applied in the admin. A site's config and certificate are changed whole under the lock, and the one waiting is told why. After a reload Apache runs: one that stopped is started again and said so (one stopped on purpose is left). And systemd starts Apache again by itself if it stops with an error (harbor server install-apache-restart, run by the update).
- The header's Files and Terminal on the SQL page (or a site's on another server) opened on the server the SQL connection or site is on: they are always Harbor Master's, or the server chosen in Settings. A terminal is closed on the server it runs on, wherever the page is.
- Settings: the OS's security updates and a restart have their badge on Updates, where they are installed, not on Health (not shown for a member chosen in Settings, so the badge was nowhere). Security updates unattended-upgrades installs by itself get it only when they have waited two days, as Server health's mail does. Settings in the top menu still counts a member's.
- A confirmation with choices (Delete everything and the like) has its choices close under its text, not with a wide gap.

## [1.0.186] - 2026-12-03

### Fixes

- Blocking…: one keeping countries or regions out before the server had its country database kept themselves out once it was fetched (their country not known yet, their address was not let in with the rules); now it is.
- Blocking… on the admin site: an address always allowed shown as written (203.0.113.7, not 203.0.113.7/32), so Add mine no longer offers one's own address listed already.
- A card's Blocking badge says what is let in all the same (Blocks 7 regions except 1 country · 1 address), and a site reached from some addresses only says Allows only 2 addresses.
- Server health: security updates the server installs by itself (unattended-upgrades) are mailed only when they have waited two days, not each time one comes and again as fine hours later.
- Server health and Job alerts: an alert not sent says why as the mail server said it (mhs@example.com: 554 5.7.1 … Access denied), and Send a test beside it mails the addresses saved at once: sent, the error is gone; not, it says why.
- A site deleted while someone had its Files grant no longer stays listed in /var/lib/harbor/site-sticky.json (the sites whose sticky bit Harbor took off and sets again).

## [1.0.185] - 2026-12-03

### Changes

- Mail, Queue: each mail's subject (read from the mail itself, the newest 50); found by its subject, an address, a queue id or a word of why it waits; why it waits under the whole row; the count says how many are in the queue.
- Blocking… on every site, its environments on the same server and the admin site (for administrators, and those given the new site right Blocking): reached from everywhere or from some addresses only; from everywhere, countries and regions kept out (chosen as tiles and chips, the countries found by typing; a region chosen ticks its countries, and one taken off again is let in, so one country let in from everywhere is every region and one country unticked), addresses blocked with a reason, and addresses always let in. Those kept out get a No access page (in Danish or English, as their browser is), 403, 404, or are sent to another address. Rules that would keep out the one setting them let in their own address with them. The admin site's replaces Who can reach it… and Settings, Blocking, and Harbor keeps it itself; a site's is kept by Apache, which asks Harbor about each request (a RewriteMap program run as www-data, in a server-wide macro each site uses in one line, `harbor site gate`), believing Cloudflare's CF-Connecting-IP only from Cloudflare and X-Forwarded-For only from this server. A site without rules is not changed; the Allowed IPs snippet for an Apache config protects chosen paths only (the whole site is Blocking…); Let's Encrypt's checks are never kept out; a card shows what its site blocks. Countries are looked up on the server itself, in DB-IP's free country database (IP Geolocation by DB-IP), fetched when a country is first kept out and each month after (`harbor server geoip`).
- Users: the addresses blocked after failed sign-ins listed under the users, with the names each tried, until opened again.
- The search on the sites finds their badges too: Umbraco, v7.15.11, .NET 8, .NET Framework 4.5.2, Windows.
- DNS: Export and Import… beside New record, for a domain in Cloudflare and one whose DNS Simply.com keeps. Export downloads its records as a zone file (BIND, proxied ones marked as Cloudflare marks them); Import… takes a zone file pasted or chosen, shows the records it would make (what the domain has already, and what is left out, such as the SOA and its own name servers, said), and makes them when confirmed. Nothing is changed or deleted.

- Servers, Make member: a server with users of its own asks what becomes of them: imported to the master (their login, two-step sign-in but passkeys, and their access on the member; one of the same name there is given that access) and deleted on the member, so they sign in on the master; or locked, or deleted there (its name typed). Each user is listed with a choice of its own, and For all sets the same one on every user without a conflict; one with a name a user on the master has, or one locked on the member, is chosen for on its own (merge or import, leave as it is, or delete), and an administrator on the member who is a user on the master is made an administrator there or kept a user, given nothing on the member yet. `harbor servers join NAME --own-users import|lock|delete --own-user ID=ACTION`.
- Settings, Users: two-step sign-in is required of each user as chosen in their Edit… (Require two-step sign-in, beside Locked), and always of an administrator, not of everyone at once; the card above the users is gone. Where it was required of everyone, every user has it required. Root's is its own choice.

### Fixes

- Mail, Queue: whom each mail goes to and why it waits shown again (mailcow gives each as one text).
- Users: environments added later can be given on their own, or with only some of those there now, not only with every one of them.
- Security: a user who may publish could run a script of their own as root. A script whose name began with publish (or clear_logs) needed only that right: now only Harbor's own scripts are given by the right they stand for, and any other is Run custom scripts. The scripts a publish from a machine sends are made root's (and so run) only when an administrator publishes; a user's wait, not run, until an administrator has checked them and chosen Make them root's. A publish no longer makes the site's own scripts folder root's, which the site itself can write to.
- Security: pip of a Python site ran as root (Update Python packages' check, and Convert to Python): the site can change its venv, so a site could have become root. It runs as the site's user (www-data).
- Security: an address that fails to sign in ten times within 15 minutes, or five times when it tries more than one name, is blocked: it is shown only a page that says so and to contact an administrator. Settings, Blocked IPs (under Users) lists the blocked addresses, each with the names it tried (how often, when last, and whether a user here has the name), and Open again, and Block an address… with a reason of your own; `harbor admin unblock [ADDRESS]` over SSH. No longer a limit on failed sign-ins for everyone together, which anyone could use to keep every user out.
- Servers, Make member: an administrator on the server is chosen for on their own (Import admin, Import user, Lock or Delete): imported as the rest are, they are a user given nothing there yet, never an administrator of every server.
- An export's link stops working at the end of its time also when the cleanup has not run yet; a Python site's outdated packages are read only for a user who has the site.
- Mail: Open mailcow opens mailcow's admin (/admin).
- Settings, Users: a username, name, email, password or template name that is wrong is said under its field, which turns red, not in a line at the foot of the window.
- Web Server: no Grid or List to choose between when there are no sites to show.
- Settings, Users: an administrator no longer sees their own user among the users (what they may change of it is under Profile), and can neither delete, lock, demote it nor reset its two-step sign-in from there.
- Sign-in: setting up two-step sign-in, its ways' texts wrap inside their cards instead of running out of them, and it says why it is asked for (an administrator's, or required of the user).
- DNS: a proxied record is no longer locked for users because it is proxied: only an administrator's lock locks a record.
- Mail: every mail Harbor sends has a text part made from its HTML, with the same words, so the spam filter no longer scores the two as different (R_PARTS_DIFFER); the health, job and usage alerts' text parts said less than their HTML.
- DNS and Mail: removing the Cloudflare or Simply.com account, or the mailcow server, leaves nothing of them behind: the records' locks, the accounts new domains may go in, the DNS Harbor made for mail and the DKIM keys made ready, and, for every domain no connection has any more, the users' and templates' DNS and mail domains (a part left with none turned off) and whose it is (Own, a customer). A domain removed from Cloudflare forgets its locks.

## [1.0.184] - 2026-12-02

### Changes

- Servers, Proxmox: New VM… where Proxmox has no template makes one, with root's login once: Ubuntu's newest cloud image fetched by the node chosen (its storage let hold images to import), a VM made from it (the image deleted at once, also when it fails), started once at a passing address and made ready as New VM makes a clone (time zone, keyboard, no network in its initrd, updates, guest agent), cleared for its clones (cloud-init, machine-id, host keys, keys), shut down and made a template, with the standard display and, where given, root's console password for it and its clones (harbor servers proxmox-template, its steps in a window).

### Fixes

- DNS: a proxied record an administrator makes is locked for users only as chosen in its dialog; it was locked because it was proxied.
- Servers, Proxmox: New VM has the node and the bridge chosen where there is only one, as the template is. The bridge chosen fills in its network's gateway and suggests an address on it, as its node has the bridge set.

## [1.0.183] - 2026-12-02

### Changes

- Settings, DNS: the Simply.com card has Open, as Cloudflare's has, to its domains under DNS.
- Settings, Mail: mailcow is one card, its version, containers and storage with what is done with it (Open, as the DNS cards have it).
- Servers, Proxmox: Connect with root's login, given once and not kept: Harbor makes its own user (harbor@pve), the role Harbor with what it does (VM.Migrate too) over the datacenter, the pool harbor its new VMs go in, and an API token for the server itself, and keeps only the token; Remove… (the host typed to confirm) takes that token out of Proxmox again with root's login once more (a token may not take itself out; Leave it in Proxmox forgets it here alone), and as the last Harbor server the user, the role and the pool while empty too; refused while the user has another token, which is named and may be chosen to go too (one made by hand stays in Proxmox when its server lets the cluster go). What another server cleaned up already is passed by, and a token Proxmox refuses (gone there) is forgotten here without root's login. An API token made by hand can still be given, and is left in Proxmox on Remove….
- Settings, Top menu: Cloudflare is DNS, there with Simply.com alone too. Settings, SQL Server: the sa and postgres passwords are a line of their server's card, changed from there.

### Fixes

- The page never scrolls sideways, and a dialog holds it still without moving it: with a password manager's menu open under a field, the page and the dialog were shown shifted.
- A password in a dialog filled in by a password manager (autofill) is shown as dots and taken: it was shown as it is, and left out.
- Servers: Proxmox… on a server added by its name (not its address) finds its VM by the address its name has here; it said "Give the server's address".

## [1.0.182] - 2026-12-02

### Changes

- DNS: with both Cloudflare and Simply.com set up, a domain whose DNS is still at Simply.com says Simply.com in small on its row, found by searching for it (as pending is), to be moved; with Simply.com alone nothing is said.

### Fixes

- Settings, DNS: Simply.com can be connected without a Cloudflare account, as an alternative to it.
- DNS: a domain at Simply.com whose name servers are not Simply.com's says so over its records (its registry's name servers), and its records there are shown, not made or changed: they are not used. Its NS records are its registry's, those that answer, and it has no DNSSEC tab and no filter: nothing of it is done at Simply.com.

## [1.0.181] - 2026-12-02

### Fixes

- DNS: while a domain waits for its name servers, Cloudflare's domains are read again after 2 minutes (not 15), so one that has turned active is seen so without Check now.

## [1.0.180] - 2026-12-02

### Fixes

- DNS: a pending domain's Copy both is shown with the steps by hand only, not while Simply.com is asked or when Harbor has set its name servers.
- DNS: a domain opened by its link (a reload) has its waiting panel and actions as it does from the list, Add to mail… once and only when it is active in Cloudflare.
- DNS: Cloudflare's domains kept by a server are read again after 15 minutes, and at once where Simply.com's registry has a domain's name servers at Cloudflare and the server knows no zone of it: one another Harbor (a master) moved shows as Cloudflare's, not as Simply.com's alone.

## [1.0.179] - 2026-12-02

### Fixes

- DNS: the Simply.com | Cloudflare choice under a domain's NS records has its place with them at once, a spinner until Simply.com's registry has said where they are, never a guess first.

## [1.0.178] - 2026-12-02

### Changes

- Cloudflare: a domain waiting for its name servers shows what to do at its registrar as Cloudflare's own page says it, in numbered steps: Cloudflare's name servers to put in (each with its own Copy), the ones it has now to take out, and DNSSEC to turn off; Copy both and Check now beside the title.
- Simply.com, where Danish domains are bought, as an alternative to Cloudflare (its API key under Settings, DNS): one, the other or both. DNS in the top menu (was Cloudflare) lists every domain of both. A domain kept at Simply.com has its records shown and changed as Cloudflare's (the same list and dialog, an administrator locking one for users), and its mail records are made there (Add to mail…, New mail domain and a mail domain's Add find where its DNS is kept). A domain registered at Simply.com shows its registry's name servers and DNSSEC, also on a Simply.com tab when its DNS is in Cloudflare: choosing Cloudflare or Simply.com moves its name servers (its name typed to confirm; a task, harbor dns move, its steps shown in a window), every record made on the other side first (never moved while one is missing), and DNSSEC is turned on with Cloudflare's key put at the registry, or off. A pending domain whose DNS is at Simply.com offers the move too.
- DNSSEC is a tab of its own, in Cloudflare and at Simply.com alike (and a part users can be given in both): Off | On, with the DS record and its parts to copy for the registrar, or put at the registry by Harbor where the domain is registered at Simply.com. A domain registered there chooses under its NS records whether its name servers are Simply.com's or Cloudflare's, and one at Simply.com alone has its DNS and DNSSEC as tabs, as Cloudflare's. A domain's own name servers are listed with its records, kept by Cloudflare (or Simply.com) and not changed.
- Cloudflare's Analytics has the domain's DNS queries under its traffic, over the same period: a bar a day (and how many came from Cloudflare's cache), the names most asked for, the record types and the answers (NOERROR, NXDOMAIN, …).
- Users: Cloudflare is DNS, its domains those of both accounts (each saying where it is), with what they may use in Cloudflare and at Simply.com (DNS; moving it to Cloudflare and back; DNSSEC).
- Settings, DNS: the Cloudflare card's Open (was Open Cloudflare) and Refresh domains in a colour of its own, so its buttons stand on one line.

### Fixes

- A database's tables toggle no longer lights up on its row's hover when it is disabled.
- A user's DNS parts in Cloudflare or at Simply.com, all unticked, are saved as none (DNS came back ticked).
- Add domain… stays under DNS's domains after a reload (opened by a domain's link, it was hidden).

## [1.0.177] - 2026-12-02

### Changes

- SQL Server's databases: Backup, Copy and Delete are in a More menu (Delete last and apart), Connect… is not shown on a phone (where Backup stands beside More, at the card's right edge), and the Recovery column is gone, so the name and its badges have the room.

### Fixes

- A card's More menu stays on the screen on a narrow phone, the filter over a database's tables has room under the line above it, and a database's row has room around its content and one hover, rounded as its card on a phone (not its chevron's as well); its tables are listed without the line beside them.

## [1.0.176] - 2026-12-02

### Fixes

- A site's and a database's kind badges (Umbraco, HTML, C# and the rest) are a little smaller, and a database's green chip for the site that uses it is the size of its owner's chip, with only the site's name: it took the table's larger text.

## [1.0.175] - 2026-12-02

### Fixes

- A task that goes well while its window is closed (sent to the background, or another shown) does what it does after at once, the page drawn again: it waited for a window to be closed that was not there, and Update all left its button and Settings' badge until the page was reloaded.

## [1.0.174] - 2026-12-02

### Fixes

- After Update all (or one server's update) under Servers, the servers and what waits on each are read anew: Update all and the members' badges go, not after the five minutes the master kept the members' badges, and again half a minute later for a member whose admin was still starting.
- Rspamd's latest messages are found by the server they came from as its tag names it (old-prod-01), and by who logged in to send them, as by their address: !old-prod-01 found nothing to leave out.

## [1.0.173] - 2026-12-02

### Features

- Every search field leaves out what a word with ! before it matches: !anden.dk shows everything but anden.dk, and nomeco !test nomeco's without the test ones. The same in each: the sites at the top, Cloudflare's and Mail's domains, records, SQL, users, logs, Usage, Convert, Export and the dropdowns that can be searched. Those that matched what was typed as one phrase (the logs, the audit log, the Windows lists, the package picker) take it word by word now, as the others.

## [1.0.172] - 2026-12-02

### Fixes

- Fix permissions looks at a Python site's whole folder, not only the folder it runs from: its wwwroot, and what it keeps beside its app (dl.502.dk runs from app/, and a folder of root's in its upload/ was never looked at, so the button did not show). Its venv, .git and .env are left out as before.

## [1.0.171] - 2026-12-02

### Fixes

- Convert to Python… and Convert to C#… run in the window with their steps, as every other action does, not as a terminal with every line pip writes.
- A new Python site's wwwroot is www-data's, and a converted one's too: it was root's, and Fix permissions showed on a site just made (mintest.linux-01.vns.dk).

## [1.0.170] - 2026-12-02

### Fixes

- A site's state dot stands at its card's top right on a phone too, level with the name.

## [1.0.169] - 2026-12-02

### Fixes

- Update all under Servers asks with the plain button, as every other update does: it was red, as for what takes something away.

## [1.0.168] - 2026-12-02

### Fixes

- A site card's state dot stands at its top right, level with the name, not in the middle of the card's head beside the badges.

## [1.0.167] - 2026-12-02

### Fixes

- A site's long name stays whole on its card: whose it is goes under it rather than squeeze it (test.bonuspoints.etuforsikring.dk broke as …d k, Nomeco was cut to Nom…).
- A Windows server's sites on Web Server say whose they are as the other sites do, from their binding's domain, and are found by it in the search.
- Fix permissions shows only where there is something to fix: an HTML site holding an app it is not converted to yet (an app/ folder, no service) is checked as the HTML site it is, its whole folder its content (dl.502.dk could not be told, and showed it with nothing to fix); and a site the check says it would refuse (the admin site's own) shows no button. One on a server not reached still shows it.

## [1.0.166] - 2026-12-02

### Features

- A site's card on the overview says whose it is beside its name, with the chip Cloudflare and Mail show whose a domain is with: the users it is given to, else whose its domain is (its binding's or name's, the nearest domain up) as noted in Cloudflare or Mail, so it need not be noted again. Its page says the same beside its name, smaller and quieter there. An administrator's, not who made it. The search at the top finds a site by it too: typing a user's or a customer's name.
- A database on the SQL Server page says whose it is with one chip as a site's: the users it is given to by name and the user who made it, else whose the site it runs under is (its users, its customer, Own, from its domain); who made it in its title. Found by it in the search. It is not noted on the database: it follows its grant or its site. One given every database on a connection (*) is not each one's.
- The owner chips say names alone, their icon saying what they are: no Users: or Customer: before them. A user's chip has the same green icon everywhere (a site's users and its maker as owner, a domain's users, a database's or login's owner), our own purple and a customer blue.
- Mail says whose each domain is as Cloudflare does, from the same register: noted once, shown in both. On a line under its name in the list, found by it, and beside its name in its head, where a click notes it. A domain given to a user by its DNS or its mail is theirs there and in Cloudflare alike; tømrerentreprisen.dk in Cloudflare and its punycode in mailcow are one. What Cloudflare noted before is moved in.

### Fixes

- A domain given to a user is theirs: its owner beside its name is only shown, and noting another is refused. What was noted before shows again once it is not given to anyone.
- Whose a domain is is changed from its chip beside its name alone: the Owner… button beside Remove… did the same, and is gone.
- No filter by owner above the lists of domains any more: a search finds a domain by whose it is.

## [1.0.165] - 2026-12-02

### Features

- Cloudflare's list of domains is filtered by whose they are, above it, two by two: All, Own, Customers (given to a user or noted as a customer's) and Not noted, each with how many. A group with no domain is not shown, and with one group alone there is no filter; a search looks through every domain, the filter back on All.
- A domain's head says whose it is beside its name, as the list does, in a quiet chip centred on the name (its kind's colour on its icon only); a click on it opens Owner….

### Fixes

- Whose a domain is stands on a line under its name in Cloudflare's list of domains, in its tone and whole, not as a pill beside it that pushed the row past the list and cut the names; the list never scrolls sideways.
- The test of a dialog's button runs the dialog's own lines, the choice to make with them: it looked for the line as it was before 1.0.164, and failed on GitHub.
- Purge these with no address typed marks its field red, with the focus in it, until something is typed: not an error message away from it.

## [1.0.164] - 2026-12-02

### Features

- Cloudflare's domains say whose each is, at the right of its row and found by it: the users it is given to, else what an administrator noted with Owner… on the domain (our own, or a customer by name until it is given to a user). Forgotten with the domain when it is removed.

### Fixes

- Converting a site: the files in its folder's root are shown by name, and what becomes of them is chosen from options one under another across the dialog, as Harbor's other dialogs have them; three narrow cards wrapped their words.
- A dialog with a choice to make keeps its button off until one is chosen (Convert's files in the folder's root, a domain's owner), as a confirmation keeps it off until the name is typed.
- A test of Publish from your machine took "pip" anywhere in a command as an install: a temporary folder's random name held it once on GitHub.

## [1.0.163] - 2026-12-02

### Fixes

- A site waiting to be converted is the HTML site it was until Convert has run: its badge, buttons and lists say HTML, not Python or C# because of what lies in its folder.

## [1.0.162] - 2026-12-02

### Features

- An HTML site whose folder now holds an app is converted from its card, never by itself: Convert to Python… or Convert to C#…, its bindings, aliases and certificate kept (harbor site convert-kind). Python: an app in the folder or in app/ (app.py, main.py, wsgi.py or asgi.py, or Django's), a virtual environment with its requirements.txt, and gunicorn (its gunicorn.conf.py read), with uvicorn's worker for an ASGI app such as FastAPI. C#: a project, built, or a build, as Set up site sets one up, without a new certificate. The static files the HTML site served from its folder's root (an index.html) are moved to wwwroot, deleted or kept, as chosen in the dialog.
- What Convert does may be said in harbor.json in the site's folder, each key optional: kind (python or csharp), app (its file and object, such as app/app.py:app), asgi, requirements and wwwroot. A wrong one is said when Convert runs.
- A Python site's wwwroot is served by Apache: its assets, robots.txt and a folder with an index.html; everything else, its front page always, goes to the app. For new and converted Python sites; those there keep their config.

## [1.0.161] - 2026-12-02

### Fixes

- Every site shows who made it: once on each server, the sites Harbor was not told of (made before it kept it in 1.0.82, imported from Windows, set up from a folder or migrated here) become its own administrator's, who set it up, as all of them were. A site set up from a folder or imported from Windows is noted as it is made, as New site and Copy site were already.

## [1.0.160] - 2026-12-02

### Fixes

- A redirect's example takes a * right after http as the s of https, also where the pattern has no colon after it (http*//): it showed httpshop//www…, as if the * were a name before the domain. A * for the name before the domain is www there too, as it mostly is: in http*//*.example.com/* it showed blog.

## [1.0.159] - 2026-12-02

### Features

- A part of Settings opened from its badge shows what the badge is about, with the blue ring a site's environment gets when it is opened from the overview, and scrolls to it: Harbor's version on Updates, the servers with an older Harbor, the server's Now on Health (each server's on the master), the failing jobs, what is over its limit, and the alerts that could not be mailed.

### Fixes

- No Harbor on a server's card is blue, not amber as Update available beside it: an empty server waits to be set up, it is not behind.

## [1.0.158] - 2026-12-02

### Fixes

- With a member chosen, the server picker and Settings show the master's own badge, the master is named Harbor Master, and the badges stand in one column (1.0.157)

## [1.0.157] - 2026-12-02

### Fixes

- The server picker's badges stand at the right edge, in one column down the list, the check of the server chosen just before its badge; they stood in the middle of the row beside an empty space.
- With a member chosen in the server picker, Harbor Master's badge, and Settings' in the top menu, are the master's own again: they showed the member's.
- The server picker names the master Harbor Master, with Master under it as Member is under each member, not This server: it is Harbor Master that is reached, also from a member.

## [1.0.156] - 2026-12-02

### Features

- Editing a DNS record puts the cursor at the end of its value (the target, address, text or value), not in its name: what is changed is mostly where it points. A new record still starts in its name.
- On Harbor Master, the server picker in Settings marks each server with what waits on it (red when something is wrong), as Settings' menu marks each part: the master's own apart from its members', so it is seen which server it is.
- Every site's permissions are fixed each night, on every server: one of Harbor's own jobs (/etc/cron.d/vns-fix-permissions), put in place by init and by every update, not one a user changes. Each site is checked as its Fix permissions button checks it, and fixed where it needs it; Settings, General says when it runs, what the last run fixed and what it could not. The button on each site stays, for what comes up in between.

### Fixes

- The DNS record and redirect rule dialogs show their option cards (Proxied, Locked for users, Keep the query string, On) one under another, as Harbor's other dialogs do, not side by side with uneven heights.
- Root never runs dotnet on a site's project any more: adding, removing and updating NuGet packages (Update packages, Multi action's Update outdated, harbor site outdated) change the .csproj, or Directory.Packages.props, as text, and the restore runs as the build user. dotnet add, dotnet remove and dotnet outdated read the project with MSBuild, which can run code: as root, anyone who could change a file in the project could take the server.
- Fix permissions also gives a C# site's project (its .cs and .csproj files, its wwwroot) to www-data, so it can be changed over a Samba share as www-data, in the browser or by SFTP; obj and bin stay the build user's, scripts and .git as they are. A build no longer takes the project folder back to root. Fix permissions shows on a C# site whose project is still root's.
- A new C# site's project is www-data's, as Fix permissions leaves it, not root's alone.
- The redirect rule dialog has room between the example above its option cards and the cards.
- A new HTML site's folder is owned by www-data, as Fix permissions leaves it, also one made from Harbor Master on a member. It was root's, and only root could change its files.

## [1.0.155] - 2026-12-01

### Features

- Mail's Status shows how the mail server is, as Health does a Harbor server: its memory, swap, disks and load (past Health's limits marked), how long it has run, the OS updates waiting and whether it asks to be restarted. Measured over SSH when Status opens, with Health's own helper; nothing is installed on the server.

## [1.0.154] - 2026-12-01

### Fixes

- Rspamd's latest messages on a phone: when each came at the right of what Rspamd did with it, its size beside its server, and from → to in full on a line of its own, closer together. The time was hidden there, and the addresses cut off after a few letters.
- The server a message came from in Rspamd's latest messages is a neutral tag: as a pill in the server's colour it looked like a state beside No action, in the same green.

## [1.0.153] - 2026-12-01

### Fixes

- Remove server on the mail server Mail uses has Remove Mail's connection too, beside Uninstall Harbor there: on, Mail forgets mailcow, its address and API key; off, Mail keeps it by its API, all but Relay and Update mailcow, which need the server. It says what is lost either way.
- Use for Mail on a server that runs mailcow sets Mail up by itself when it is not yet: mailcow's name from its mailcow.conf, and its read and write API key (Harbor's addresses added to where it may be used from), or a key of Harbor's own when it has none. It stopped and asked for the address and API key under Mail first.
- Mail server stands at the top of Mail's list, level with the tabs it opens: at the bottom, each click there meant moving up the page to its tabs.
- Rspamd's latest messages name no server for an address several servers have (a NAT many go out through), unless one is the mail server: Harbor Master's mail was said to come from sql-02, the first in Servers with that address.

## [1.0.152] - 2026-12-01

### Fixes

- Keep-alive judges a site on another server, or on Windows, by the page a visitor lands on: a redirect, or a page that only sends on with a meta refresh, is followed. A site whose address sent on to an IIS name that answered 404 was counted as answering, and nothing was said.

## [1.0.151] - 2026-12-01

### Fixes

- Keep-alive's mail names and links each site by the address it answers at: an environment on another server was written as site/environment (test.example.com/production-2) and linked as if that were an address. Which site and environment it is stands beside the address.
- A field in a dialog opens the keyboard on a phone when it is tapped: it was read only until it had the focus (to keep Safari's saved logins off it), and a phone opens no keyboard for such a field.
- On a phone, Mail and Cloudflare bring the page to the top when a domain, Mail server or a tab is chosen: the list stands over the page there, and each choice meant scrolling down to it and up again.

## [1.0.150] - 2026-12-01

### Features

- Shell on a Linux server's card in Servers (under More): a terminal on it, over SSH with Harbor's own key, an administrator's.

### Fixes

- A mail server Harbor set up (or Use for Mail) is reached before DNS points its name there: at its own address, by the certificate Harbor read on it over SSH, nothing sent before that is the one shown; by its name, as always, once it has another (a real one). It failed with a certificate for another name.
- Harbor's mail has the links of its HTML part in its text part too: the spam filter scored an odd number of links (URI_COUNT_ODD, +1) on every keep-alive alert.
- Set up stays open until Harbor takes the task: what it refuses is said in it, to be put right. It closed first, and a refusal was a note in a corner with all that was typed gone.
- Your own address is added with a click to who may send without a login (Relay, and a new mail server's set-up), as in Who can reach the admin site; In the list when a network there has it already.
- Set up checks the admin's address against the new server's own public address, given beside it: it was checked against the address the server goes out through, which behind a NAT many servers share (a server in a DMZ was said to be reached at that address). Unknown, the DNS card shows where the name points and judges nothing.
- The caret shows at once in a dialog's field: Safari drew none until a key was typed.
- The text cursor in every field is Harbor's blue: in the text's own colour it was hard to see on the dark fields.
- Set up an empty server: the admin's address is checked in DNS as it is typed, as a site's binding is, and Set up with HTTPS is shown as New site shows it: once the address points to the server, off until chosen, in place of HTTPS or HTTP to choose blind. The three ways (New, Migrate, Mail server) stand centred in a row with short words, New says it makes a member on a master, Migrate asks for the server to move, and a mail server's time zone is chosen from a list.
- New VM's address needs no prefix: an address alone is a /24, and its gateway is filled in from it as before; another prefix is typed with it.
- A card's More (Servers and the other cards) is neutral grey: it was the same blue as Open admin beside it.
- A few short choices (New VM's Proxmox nodes) stand in one row, not two to a row, and New VM's size (sockets, cores, memory, disk) too: the dialog fits without scrolling.
- A mail server added on a master says it is one (choose Use for Mail on its card), not that it is empty and to be set up.
- Relay under Mail server is a tab only while the server mailcow runs on is in Servers, as it edits that server's files; and Update mailcow under Status likewise. A server removed from Servers is forgotten by Mail too: Relay failed with "No server mailcow".

## [1.0.149] - 2026-12-01

### Features

- Sign in a step at a time: the username first, then what the account signs in with (its passkey on this address, or the password), then its second step. A name not known is asked for a password as any other, so the page does not tell which names exist. Where the browser can, the address's passkeys are offered in the username's autofill, and one chosen signs in alone.
- Two-step sign-in. Under Profile, Sign-in, each user adds passkeys (Touch ID, Face ID, Windows Hello or a security key), an authenticator app (with a QR code) or email codes, and gets ten recovery codes. A passkey signs in alone, from Sign in with a passkey on the sign-in page; with the password, one of the others is asked next. Under Users an administrator can require it of everyone (one without sets it up at their next sign-in) and reset it for one who lost their phone and codes. A master's administrators have their app, email and recovery codes asked on its members too; a passkey stays with the address it was made on. Needs the webauthn and segno packages, installed by the update.
- Rspamd's latest messages say which server sent each, by Harbor's name for it (from Servers: its addresses, a Windows server's share, or <name>.<the admin's domain>; else its reverse DNS name), else its address, and its size (in KB under a megabyte) in the list; an opened message shows only what weighed most.
- A mail server in Servers. Set up on an empty server, Mail server installs mailcow (Docker, its name and time zone, its admin's password), writes who may send through it without a login (Harbor's servers, by their addresses, to start with), gives Harbor an API key of its own (read and write, from Harbor's addresses only, described as Harbor) and makes Mail use it. A server with mailcow added to Servers is shown as a mail server, with Use for Mail.
- Mail server under Mail: one button, its parts as tabs (Rspamd first, always): Queue (what waits to go out and why; sent now, held, let go or deleted, or all sent now), Quarantine (released, taught as not spam, or deleted), Logs (Postfix, Dovecot, SOGo, Netfilter, rate limited, ACME, Watchdog and API, found by typing), Spam filter (the scores, and each domain's senders always or never taken), Bans (who is banned, let in again; networks never and always banned; how it bans), Rate limits (per domain and mailbox), Relay, and Status (version, containers, disk, and mailcow's own update run from Harbor). mailcow's own UI is needed only now and then.
- Mail servers are never offered for a site, an environment or a move.
- Relay under Mail: who may send through the mail server without a login, as named networks Harbor writes the same in Postfix's extra.cf and Rspamd's options.inc, and the two files themselves under Advanced. Each save keeps the old files, restarts postfix and rspamd, and puts them back if postfix will not run with the new. Never everyone (an open relay).
- Each server has a colour of its own, the same wherever it is named: its sites and SQL connections, Health, Usage, Servers, a user's access, Convert and Export, and Rspamd's senders.

### Fixes

- Add server on a VM that takes no password over SSH (a cloud-init template's) puts Harbor's key there through Proxmox, through the VM's QEMU guest agent, where a cluster is connected: it failed, with the key to put there by hand. Where Proxmox's token may not do it, the error says which privilege it needs.
- Clear on Rspamd sets What it did and its counts to nought too: they were left as they were. What Rspamd has learned stays.
- Check of NuGet packages on several sites at once (Multi action) failed with "Could not find file …http-cache…dat-new": each check cleared NuGet's shared cache under the others. Each check now has a fresh cache of its own, so it still asks nuget.org as it is now.
- Harbor's mail hides nothing: its hidden preview text was scored MANY_INVISIBLE_PARTS by the spam filter.

## [1.0.148] - 2026-12-01

### Features

- Clear on Mail, Rspamd empties its list of the latest messages, so what comes in after a change is seen alone. It takes the password of Rspamd's own UI, asked for the first time and kept with the mailcow server; What it did and the counts stay.

### Fixes

- Multi action on a master works on each site where it is: every chosen site was sent to the master, which said "Unknown site" for a member's. Now each server gets a task with its own sites.

## [1.0.147] - 2026-12-01

### Fixes

- Harbor's mail (keep-alive, Health, usage and job alerts, logins) has a Date and a Message-ID: without them the mail server's spam filter scored every mail 3.5 up (MISSING_DATE, MISSING_MID).

## [1.0.146] - 2026-12-01

### Fixes

- Switch over warns only of what can be wrong on the new server: a unit that failed, or one that ran on the old server (its sites, SQL Server, cron, the admin) and does not run there. It named every enabled service that was not running, two dozen on a VM that only run at boot or on hardware it has not (dmesg, snapd, open-vm-tools), and hid what mattered.
- Finish drops the old server's open Health alerts on the new one (its swap, where the new one has none): the new server's own first sample says what is wrong there. Its Health history is kept.

## [1.0.145] - 2026-12-01

### Fixes

- New VM no longer warns that the VM was not updated, or that its QEMU guest agent is not running, when it was updated and the agent runs: the update's last command asked whether a restart was needed, and that it was not was taken for a failed update.

## [1.0.144] - 2026-12-01

### Fixes

- New VM says a VM ID that Proxmox has, a name in Servers or in Proxmox, or an address another server or guest has, as it is typed (the ID and name) or when Make VM is pressed (the address): the field is marked, and the dialog stays open with all that was typed, where the clone failed after it had closed. `harbor servers new-vm` checks them before anything is made.
- New VM's update installs the QEMU guest agent only where the template has it not, and no longer has a step of its own; the network is taken out of the initrd only where it is not already.
- The servers to migrate from no longer show an address on some: they are chosen by name.

## [1.0.143] - 2026-12-01

### Fixes

- New VM takes the network out of the new VM's initrd (dracut), where Ubuntu 26.04's took the network card with DHCP at each boot: cloud-init could not give it its address (the rename was "busy") until another restart, also when Switch over gave it the old server's address. Switch over does the same on the VM it gives the address to.
- New VM installs the QEMU guest agent: it is in universe, whose package lists the cloud image has not, and it was never installed.
- New VM updates the new VM fully, and restarts it where the update asks for it (a new kernel).
- New VM sets the console's keyboard to the one Proxmox is set to (Datacenter, Options), where the cloud image's is US.
- New VM needs a disk of 8 GB or more.
- New VM restarts a VM that is not at its address after its first boot after about a minute, where it waited two and a half (a VM from a template made before this).

## [1.0.142] - 2026-12-01

### Fixes

- Migrate takes the server's time zone along: a VM from Ubuntu's cloud image is in UTC, so cron ran the jobs an hour off on the new server, and Job alerts said they did not run.
- New VM gives the server this server's time zone (Europe/Copenhagen here), where Ubuntu's cloud image is in UTC.

## [1.0.141] - 2026-12-01

### Features

- Keep-alive asks the sites a Windows server in Servers lists on Web Server too, each at the binding noted for it (a folder left out, or one without a binding, is not asked), as it asks the environments on other servers: one that does not answer, or whose certificate is wrong or near its end, is in its report. Each one's dot on Web Server says how it answered (green, red, with why), where it said its state is not read.

### Fixes

- The servers to move or copy a database to stand in the same order every time (the members as ordered, then by name), where test-01 and sql-02 changed places.
- Two servers can be moved at once (Migrate, Sync, Finish, Switch over on each): where they wrote their state side by side, one could write over the other's.
- A server to migrate from counts all the sites it runs (prod-01's 26, where it said 9): the environments it runs for another server's sites were left out, though the move takes them along.
- Switch over, Proxmox… and Migrate to another node find a server that Servers has by its name (kikayo) and not its address: Proxmox was asked for the name, and said no VM or container has it.
- The test of a site's Datasource row gives it the servers' names, which it uses since 1.0.140 (GitHub failed on it).

## [1.0.140] - 2026-12-01

### Fixes

- Move on the SQL Server page of a database whose site is on another member no longer says there is no other server when the dialog was opened as Copy and turned into Move: that member's servers are read when it opens, whichever it opens as.
- A database's server is named as Servers names it (sql-02), where the site's connection string has its address (172.23.3.22,1433, as Move writes it): in Convert DB and in a site's Datasource, its address in their tooltips; the filter finds it by either.
- A backup Move takes along is SQL Server's on the new server (mssql, 0640) as its other backups are: it was root's, so the server's own backup job could not write over it.
- The SQL Server page's backups no longer list as Older the backups a file once held and that were written over: where SQL Server keeps the file's media set when Harbor's backup writes over it, each earlier one stood at the same set and position, fourteen of them for each database on sql-01, none there any more. Backups appended to one file are all still listed.

## [1.0.139] - 2026-12-01

### Fixes

- Convert DB and Export Site give their filter the focus when they are opened from the menu, as Users does, where there are sites enough for one.
- Move to a server another server lends (sql-02's own connection) no longer says to choose the server: the move finds it as Convert's list does, in Convert DB and on the SQL Server page. Move's note says the backups are copied first when they are taken along.
- On Harbor Master, Move of a database on the SQL Server page whose site is on another member (its database on sql-01, the site test-01's) is done by that member's Harbor, as its Convert DB would: its login, the servers to choose and the move are that member's, where it said to choose a site.

## [1.0.138] - 2026-12-01

### Features

- Move (Convert DB, and Move on the SQL Server page) can take a database's earlier backups along: with Take its backups along chosen, its .bak files on the old server are copied to the new server's backup folder, by their names, before the old one is deleted, and are listed and restored there as any other (one there already is left as it is). Not chosen, they are deleted with it, as before. Microsoft SQL Server's only for now.
- Harbor Master keeps the members' names in each member's /etc/hosts when it is turned on (Servers, Names…): every member by its name and its name without dashes, at the address the master reaches it by, so the members reach one another inside the network where DNS gives a public address. Only Harbor's block (BEGIN SERVERS … END SERVERS) is written, in /etc/hosts and in cloud-init's template of it; it is written again when a member joins, leaves, is renamed or moves (`harbor master hosts on|off|sync|show`). Off until it is turned on.

### Fixes

- The rows of a server's Proxmox dialog have no hover effect where they are off (the tests' rule for every hover).
- Move's dialog says where a database is now as it says where it goes: the connection's name and address (SQL-01 · 172.23.3.21:1433), not only the name in the site's connection string.

## [1.0.137] - 2026-11-30

### Features

- Servers: a card with more than three actions keeps its main ones as buttons (Open admin, Update, Set up, Trust new key) and the rest in More, a menu as the custom scripts' with each action's icon in its colour and Remove last, apart. Roll back is gray everywhere, Make member pink, so no two of a card's actions share a colour, and the Proxmox dialog is compact.
- Proxmox… on each Linux server's card (this server's too) while the cluster is connected: its VM or container, found by its address, with its state, uptime, CPU and memory now and as a line over the last hour, its disk (a container's) and its node's load; and Migrate to another node online, live for a VM (it does not stop), with a short restart for a container (`harbor servers proxmox-migrate`). The token's role needs VM.Migrate for it.
- Switch over… after a server move's Finish, through Proxmox: the old server (a VM or a container) is shut down and kept from starting with its node, the new VM is given its address and name, its cloud-init drive made again and restarted, Harbor waits until it answers at that address as the same machine, says which enabled services do not run there, and takes the new server's own name out of Servers. The old one stays in Proxmox, shut down, as the way back (`harbor servers move NAME switch`).
- Servers: Proxmox. Connect the cluster with an API token of Harbor's own (Connect…: host, token, pool), tried before it is kept; Proxmox's own certificate is trusted by its fingerprint as it is seen then, and every call checks it. New VM… makes a server from a cloud-init template: the template and node chosen as cards (none chosen for you), its ID (the next free one) and name, sockets, cores per socket, memory and disk, and its network: the bridge as chips (read from the nodes), the VLAN (or none), address and gateway; Harbor clones it, gives it its address, size and the template's SSH keys with its own, grows its disk, starts it, waits for its first boot installs the QEMU guest agent (which Ubuntu's cloud image has not), and adds it under Servers as an empty server, ready for Set up (`harbor servers new-vm`).
- The window of a task shows how far a long copy has come under its step: the GB copied, the percent and the speed, with a bar (Migrate and Sync of a server move).
- A server whose SSH host key changed (set up again, or new keys from cloud-init) has Trust new key… on its card, which trusts the key it shows now, also on the server a move copies from (`harbor servers trust-key`). A server Harbor makes or moves to keeps its host keys when its Cloud-Init settings change, so this does not happen in the middle of a move.

### Fixes

- Convert DB's filter finds a site by the server its database is on too (sql-01 finds every site with a database there), and leaves out a card and, on Harbor Master, a server with nothing found, saying when nothing matches, as Usage's filter does.
- Set up's New no longer says Apache's ServerName, TLS policy and configs could not be set: Harbor is installed there without being brought up to it, since the server has no Apache yet, and the server's own setup then sets them.
- Move to another server works with a connection another server in Servers lends (its own SQL Server, as sql-01's): the backup is carried to that server's backup folder over SSH as Harbor reaches it, with its own key and known hosts, where it said there was no access to its backup files. A connection cannot name another key for it.
- Open admin on a server's card opens the admin where Apache serves it, by its name there and over HTTP or HTTPS as it is set up, not by its folder's name: an admin in admin.sql01 that answers as http://sql-01 was opened as https://admin.sql01.
- A server move takes the old server's own names in /etc/hosts with it (the other servers' addresses, where DNS does not have them), into the new server's /etc/hosts and cloud-init's template of it: the new one reached sql-01 and the others by their public addresses, so a database there was no longer matched to its connection (Add connection… on the Convert page).
- New VM restarts a new VM once when it does not answer at its address after its first boot: Ubuntu 26.04's cloud image brings its network card up with DHCP before cloud-init can name it (the rename is "busy"), at its first boot only, so it came up at an address of DHCP's and New VM gave up. It also makes the cloud-init drive again before the first start.
- A server move no longer runs when the server it comes from is the new one itself (the new one given the old one's address before Finish was done): Migrate, Sync and Finish compare the two machines and stop before anything is stopped or copied. Finish there before took the new server's standby for the old one's, and left most of its sites and cron turned off.
- A Finish that stops halfway, after the old server's sites, SQL Server and jobs were stopped, is said on the new server's card (Finish stopped halfway), with Finish again and Cancel move, which starts them again.
- Add server on a server that takes SSH keys only (password logins off, as on a VM from a cloud-init template) and does not have Harbor's key yet now says so, instead of "Permission denied (publickey)": no password can help there, and it shows Harbor's public key to put there (the VM's Cloud-Init, SSH public key, or ~/.ssh/authorized_keys).
- Set up no longer shows New underlined as if it were chosen when the dialog opens, and has no empty room under its two cards until one is chosen. A dialog whose only text field is in a part not shown yet gives the focus to nothing, not to its first card.

## [1.0.136] - 2026-11-30

### Fixes

- Add server with a password no longer fails on a server that takes SSH keys only (a VM from a cloud-init template, say) when Harbor's key is there already: the password is then not tried, and the server is added with the key.

## [1.0.135] - 2026-11-30

### Fixes

- Set up on an empty server: New and Migrate, and HTTPS or HTTP, are option cards as elsewhere (an icon in its colour, a tick once chosen), side by side, with room between the dialog's parts; each server Migrate offers says what it is (its sites, or SQL Server), with its address only where it is not its name.

## [1.0.134] - 2026-11-30

### Features

- Servers: an empty server (no Harbor, admin or sites, such as a new VM from a cloud-init template with only an internal address and Harbor's key) is no longer set up when it is added to a master: its card says Empty and has Set up…, with two choices. New installs Harbor there, makes it ready for sites, adds its admin (its address, HTTPS or HTTP, the first user and password) and on a master makes it a member. Migrate moves another Harbor server there: its sites, Harbor, settings, secrets, certificates, Apache, .NET, users, jobs and the packages it has (the database engines at the same version) are copied straight from it while it runs on, and the empty server is kept in standby, with nothing of it running so no job runs twice. Sync copies what changed since, as often as wanted. Finish (the server's name typed) stops its sites, SQL Server and jobs, makes the last copy with the databases, gives the new server its SSH host keys and turns its services on for its next boot; then the old one is shut down, the new one given its address and name and restarted, and it is that server, with Harbor and every other server knowing it as before. Cancel move starts what Finish stopped. The new server's own name is then removed from Servers without anything done there (`harbor servers setup`, `harbor servers move NAME start|sync|finish|cancel`).

### Fixes

- Harbor Sync in Umbraco no longer disappears when the admin site is kept to some addresses and the site's own server is not one of them: the package took the page others are redirected to as Harbor's answer, with nothing to sync. Harbor now signs each answer to a site (X-Harbor-Signature, with the site's own token over a nonce the package sends and the answer), and the package takes only an answer Harbor signed, follows no redirect, and shows Harbor cannot be reached with what came instead: where it was sent on to, an answer not signed by Harbor, or the status (VNS.Harbor, the next version after 18.3.3.1; it needs Harbor 1.0.134).

## [1.0.133] - 2026-11-30

### Fixes

- Rspamd: an action with none of its messages among those Rspamd keeps (its last 1000) is no longer a filter that shows nothing when clicked: it is said, dashed, its tooltip telling they are older. The ones that are filters say in their tooltip how many there are to show.

## [1.0.132] - 2026-11-30

### Features

- Rspamd: each action in What it did (Add header, Greylist, No action, Reject, …) is a filter: clicked, every message it did so of all Rspamd keeps (its last 1000, not only the latest 100 shown) is listed, with the words typed too; clicked again, the latest. With none among those, it says that the ones since Rspamd started are older, and the field to search the messages is left out while there are none.

### Fixes

- A domain deleted in mailcow or taken out of Cloudflare, a site deleted and a database dropped are taken out of every user's and template's access at once, so a user's card no longer shows it until the user is saved again.
- The databases a user or template is given (Every database, Only their own, Chosen ones) stand across the card, no longer a short row at its left.
- How a mail domain takes mail in order from the most kept here to the least: Mailboxes here and Relay Non-Local, then Relay and Relay All.
- A Relay domain keeps no mail here: its quotas are no longer asked (new or in its settings), nor a new mailbox's, and its mailboxes show as the addresses passed on, with no usage or quota.

## [1.0.131] - 2026-11-30

### Fixes

- Install updates says in colour what it restarts, and Use vns and Make vns swap colours (1.0.130)

## [1.0.130] - 2026-11-30

### Fixes

- Use vns (done here at once, in Cloudflare) is teal and Make vns (a key made ready for whoever keeps the DNS to put in) pink: the colours the other way round, the easy one the calm colour.
- Install updates' What it restarts says it in colour: green when nothing the sites need is restarted, amber for a service away a moment (Apache, SQL Server, .NET, SSH), red when the server itself must be restarted (a new kernel).

## [1.0.129] - 2026-11-30

### Features

- Use name… on a mail domain's SPF that is right by the server's own address (ip4:185.150.199.46) where Harbor keeps its DNS: the address taken out and the server by its name put in its place (a:mailserver… for a relay domain, mx for one with mailboxes), every other sender and its all kept, so a new address of the server needs no change. One that has it only in a range or through an include is left; so is one whose DNS is kept elsewhere.

### Fixes

- Health's badge counted one security update twice (2): its alert, Updates waiting, and the update itself. What an open alert says (Updates waiting, Restart needed) is counted once.
- A message (copied, saved, …) goes sooner: a short one in under a second, a long one in two at most, no longer three and a half for all; kept while the pointer is on it. An error stays until closed, as before. A message coming in no longer brings up a scrollbar for a moment.
- Cloudflare's records: the TTL stands first on every row, an MX's priority after it, so it is in the same place on all.
- With every record of a mail domain's DNS right and nothing to do, its card has no empty column of buttons: the values take all the room there is, a DKIM key shown whole. A text record longer than three lines (a DKIM key) scrolls in its box, its whole value there to read, no longer cut with part of a fourth line showing.

## [1.0.128] - 2026-11-30

### Fixes

- A mail domain's DNS record that is right shows its value as it is in its DNS (an SPF with other senders whole), not what mailcow wants, so nothing looks missing; text records (Cloudflare's and Mail's) are shown on up to three lines, not cut after one.
- Cloudflare: a domain opened gives the focus to its records' filter, to type in at once (not on a phone).
- Make vns (a new key made ready, to send on) is teal, no longer pink as Use vns (switched at once in Cloudflare): each its own colour.
- A mail domain's DNS row with two buttons (Copy and Make vns) laid them over its state: the column of buttons is wider in every row of that card, the states still in one line.

## [1.0.127] - 2026-11-30

### Fixes

- Use vns asks Switch its DKIM key to vns?, its button Switch to vns (it said Make anew).
- The badges in Settings stayed until the next minute after an update: they are read again as soon as a task ends and as Servers has read its servers, so Servers' badge goes once they are updated.
- A confirmation's button (Change, Refresh, …) has its check before its word, as the dialogs' own button has; one that deletes stays the plain red one.

## [1.0.126] - 2026-11-30

### Fixes

- A domain with æ, ø or å (tømrerentreprisen.dk): Cloudflare names its zone and records as they read, mailcow in punycode, and Harbor compared them as they were. Its mail domain did not find its zone (its DNS was checked in public DNS, with Copy in place of Add), its records showed as missing, and DNS offered Add to mail… for a domain in mailcow already. Names are compared as DNS does, in punycode, there, in Use vns and as a new mail domain is typed.
- Names with æ, ø or å are in order as they read (Danish: tømrerentreprisen.dk under t, not last as its punycode would be; æ, ø and å after z): Mail's domains, DNS's domains, the search's sites and a user's sites and domains. Mail's domain search finds them as they read too.
- On Harbor Master, Health and Usage show every member, but their badges were the master's own: a security update waiting on a member had none. The members' Health and Usage now count on the master's badges (and on Settings in the top menu), each said with its server, read at most every five minutes and anew as Health or Usage is opened.

## [1.0.125] - 2026-11-30

### Fixes

- A dialog that works a while (New mail domain and every other): its body is covered with a spinner and what is done in its middle, in place of a spinner in its button.

## [1.0.124] - 2026-11-30

### Features

- Servers in Settings' menu has a badge while other servers have an older Harbor than this one (as Update all counts them), their names in its tooltip. Read from the servers as Servers last read them, and again behind the page every half hour, so the badge never waits on SSH.
- Usage has a filter beside Measure now: a site, each of its environments, or a database kept where it has every word typed (its name, its owner, its kind, its server). An environment is kept with its site's own words, so production keeps a site's production environment, not its test and staging, and a site's name keeps all of it. On Harbor Master it looks through every member at once, so a customer's use is found across all servers; a server with nothing that matches is left out, and its name keeps all of it.

## [1.0.123] - 2026-11-30

### Fixes

- The header could grow wider than the window (Cloudflare, Mail and Settings' badge beside the search, addresses and tools), and the whole page scrolled sideways. It now fits itself: where there is no room, a step at a time, Files and Terminal are icons, the search narrower, the server's name left out, the menu icons only (each its name as its tooltip), then the addresses, only as many steps as it takes.
- Update available is no longer a label in the header: the badge on Settings tells it (its Updates part). That badge comes as soon as an update is found, without a reload.

## [1.0.122] - 2026-11-30

### Fixes

- A mail that could not be sent before the mail server was set up or put right ("No mail server is set up") kept a badge on Notifications and Settings, and its line under the card, until that part next had something to mail. Such an error is left out once the mail server has been saved since; Usage alerts keep when theirs failed.

## [1.0.121] - 2026-11-30

### Features

- A new mail domain's DKIM key has Harbor's own selector, `vns._domainkey`, not mailcow's `dkim._domainkey`, which a relay domain's own mail server may sign with in the same DNS.
- Use vns on a mail domain's DKIM record (an administrator's, where its DNS is in Cloudflare): a new key is made, `vns._domainkey` made with it, the key put in the old one's place in mailcow, and then the old key's record taken out. Another server's DKIM record by the old name is left. Should mailcow refuse the key, the new record is taken out again and nothing has changed.
- Make vns on a mail domain's DKIM record where its DNS is kept elsewhere: a new key is made ready (kept as a secret) and its record, `vns._domainkey`, listed beside the old one with Copy, to send to whoever keeps the DNS. mailcow goes on signing with the old key. Once the new record is seen in public DNS, Switch to vns puts the key in mailcow, and the old record can then be taken out. Discard forgets the new key.
- Add to mail… on a Cloudflare domain that is not in mailcow (an administrator's, with mailcow set up): New mail domain with its name filled in, right on the DNS page, which then shows its new records. One domain after another can be gone through.
- Alias domains on a mail domain with mailboxes here: New alias domain… makes another name of it in mailcow (mail to info@ the alias to info@ the domain) with its own DKIM key (vns), and its DNS in Cloudflare where it is in the account. Each shows its own DNS under it; Delete… takes it out with its key and the records Harbor made. mailcow has none for a relay domain. Add to mail… on DNS leaves out a domain that is an alias domain.
- New mailbox: its address is called Email, and Mail them their login is a card ticked with a click, as the dialogs' other choices (in Users too, no longer a switch). Ticked, the password fields give way to the address to send to, and a strong password is made for its user and sent in that mail alone.
- Removing a domain from Cloudflare that is in mailcow too asks whether to delete it there as well (off unless chosen; its mailboxes are named). Chosen, it goes from mailcow first, then from Cloudflare.
- A confirmation's choice (delete in mailcow too, pause the site on Windows, delete its SQL logins) is an option card as the dialogs' others, with its icon and what it means, no longer a bare checkbox.

### Fixes

- SQL Server's repository could no longer be read (`NO_PUBKEY EB3E94ADBE1229CF` in Install updates): Microsoft's own package had written its keyring anew with its newer key alone. SQL Server's repository is signed by Harbor's own keyring with both keys (`harbor-microsoft.gpg`), and Install updates puts a server that has the old list right before it reads the package lists.
- Health's Updates waiting (and its badge) stayed after the updates were installed, until the next sample: Install updates and Check now read the alerts again at once.
- Settings in the top menu has a badge when something in Settings waits: how many in all, red when any of it is wrong.
- New mail domain: Make its DNS records stands apart from the quota fields above it.
- A mail domain's DNS kept elsewhere: Check again shows only while a record is not right yet.
- Every filter field has the (X) that empties it: the DNS page's domains and records, Mail's domains and Rspamd's history had none. Rspamd's filter also gets its magnifier.
- A dialog's button (New mail domain's Make domain and every other) showed nothing while it worked: it shows a spinner (a whole ring, in the icon's place, the button keeping its colour) until it is done.
- A mail domain's DNS kept elsewhere: Check again and Copy all stand together at the right, Copy all last.
- New alias: Goes to takes its addresses as chips, each made at Enter, a comma or a space (a pasted list split, the domain's mailboxes offered as it is typed, one that is not an address shown red), with a line saying so; its address is called Email.
- Cloudflare's Rules: how many cache and configuration rules a domain may have is read from Cloudflare (its entitlements), as the redirects' are, no longer told by its plan.
- Settings, Top menu: Mail in the menu or not, as Cloudflare (an administrator's; a user given a domain keeps it), and the menu's summary names Mail. Its settings stand in two columns, each with its icon, their chips on one line and what they mean under them. What is in the menu is one row of chips, as Header shows: Automatic, Web Server, SQL Server, and Cloudflare and Mail once they are set up, in place of the four cards (one of Web Server and SQL Server always stays).
- Settings, Top menu: changing Web Server or SQL Server lost Cloudflare's and Mail's choices in the page, so a Mail taken out showed as in the menu until Cloudflare was changed, as if it went with it. They are kept.
- Usage: the Sites card is left out where there are no sites (a server with databases only), no longer an empty card.
- Names with æ, ø and å are shown as they read everywhere on the page (tømrerentreprisen.dk, not xn--tmrerentreprisen-lxb.dk), their punycode in the tooltip; fields and what is typed are left as they are.
- A user's window scrolls as one: its lists of databases and of DNS and mail domains no longer scroll within it.
- A mail domain's Settings… button is teal, no longer purple as Copy is; its Settings toggle in a user's window is teal too.

## [1.0.120] - 2026-11-28

### Fixes

- The filters above the sites (All, Umbraco, its versions, C# / .NET) left out the Windows servers' sites: they now count them, and the Windows cards follow the filter chosen (a version only on Windows, such as v7, gets its own chip). Filters of what is not read on Windows (Running, With environments, …) leave them out.

## [1.0.119] - 2026-11-28

### Features

- Settings' menu shows a badge on a part with something waiting: Updates when a new Harbor is out or the automatic update failed, Health for its open alerts, OS security updates and a restart needed, Jobs for failing jobs, Usage for what is over its limit, and Notifications when an alert could not be mailed. Red for what is wrong, amber for what should be done; its tooltip says what. A member's Settings show the member's.

### Fixes

- A relayed mail domain's first step (`*@example.com`) took two lines in a box of its own: its text is shorter, on one line as the others.

## [1.0.118] - 2026-11-28

### Fixes

- A relayed mail domain's way showed `anything@example.com`, easily read as that one address: it now shows `*@example.com`, every address of the domain.

## [1.0.117] - 2026-11-28

### Fixes

- On a phone the avatar fell to a line of its own under the top menu, and a Windows server's sites ran off the right edge of the screen (Read again, Backend and Edit… cut off). The menu now shares the line with the logo and avatar (its icons alone on the narrowest phones), and the Windows cards stay within the screen, a long binding shortened.

## [1.0.116] - 2026-11-28

### Fixes

- A master's user with the Web Server on a member saw it come into the top menu last on a reload, after Cloudflare and Mail: the page has from the start what they have on the members too.

## [1.0.115] - 2026-11-28

### Fixes

- A reload showed Web Server and SQL Server in the top menu for a moment to a user who has neither (Mail or Cloudflare only), before the page knew them: the menu is in the page as they have it from the start.

## [1.0.114] - 2026-11-28

### Features

- A mailbox's Setup… shows how its user sets it up: webmail, the automatic setup by address alone (Outlook, Apple Mail, Thunderbird and phones, where the domain's DNS has its autodiscover and autoconfig records; said so where it has not), and the servers and ports to type by hand. Copy gives it as text; Send… mails it to another address of its user (the new one is not set up yet) through Harbor's mail server, without its password. New mailbox can send it at once, with the password just typed.
- A mailbox is On, No login (its mail still comes in, nobody logs in: mailcow's own) or Off, chosen as cards in its window and shown in its list in green, amber and red.
- Users and Mail: Settings on a domain's row in the user window lets them change the domain's settings too (how it takes mail, its limits), and then the domain's own number of mailboxes holds, not one of theirs; deleting a domain stays an administrator's. A Relay All domain has no number of mailboxes to give; made one that takes mailboxes, the users given it with none may have 5. A user who keeps a mail domain's zone in Cloudflare sees its DNS under Mail and puts right what is missing (a record an administrator locked is left).
- A mail domain's quotas, and a mailbox's, are typed as sizes in MB or GB, as the usage limits are.
- New domain under Mail offers to make its DNS records in Cloudflare only where the domain is in the account; elsewhere it says they are listed under it.
- A Relay All domain's page shows the way its mail goes: any of its addresses, through this server (which signs it with DKIM), to its own mail server.
- Users' list says what each chip is: Web, SQL, DNS, Mail and each member, with what they have in full on hover.
- The IIS snippets say they need URL Rewrite on the server (Compression: Dynamic Content Compression): without it the site answers 500.19.
- The README's screenshots are of this version, with Mail and Cloudflare added.

### Fixes

- A user with Mail but neither Web Server nor SQL Server could not open Mail from the menu: they were sent to Cloudflare.
- A web.config without <system.webServer> (a classic ASP.NET site's often has only <system.web>) gets one when a rule is put in from Snippets, or carried to a Windows environment: it said it had no place for the rule.
- A dialog that is not taken (a mailcow key refused, a domain Cloudflare would not add, a value that is wrong) says why in the dialog itself, which stays open to be put right, not in a toast away from it.

## [1.0.113] - 2026-11-28

### Features

- Mail, from mailcow (phase 15): Settings, Mail connects the mailcow server (its host and an API key with read and write access, tried before it is kept, the key for root only) and shows its state: its version, its containers and the mail storage's disk. Mail in the top menu lists its domains: for each its mailboxes (with their use of their quota and last login), its aliases, and for an administrator its DNS checked against what mailcow wants (MX, autodiscover and autoconfig, the autodiscover SRV record, SPF, DMARC and DKIM), with the missing records made in Cloudflare with a click and one that differs fixed (an SPF record keeps its other senders, mx added). New domain makes the domain with its limits and DKIM key, and its DNS records in Cloudflare where it is in the account; Delete takes its mailboxes, its DKIM key and the records Harbor made with it (its name typed). Mailboxes are made, changed (name, quota, password, on or off) and deleted; aliases made and deleted.
- A mail domain can be a relay, as mailcow's Relay, Relay All and Relay Non-Local: chosen as cards with a new domain and under its Settings…, and shown beside its name. A relay domain's MX stays with its own mail server: its DNS check wants SPF, DKIM and DMARC only. New domain offers to make its DNS records in Cloudflare only where a Cloudflare account is connected.
- Cloudflare: Add domain… adds a domain to the account (the account chosen where the login reaches more than one), its records read from its DNS now so nothing stops working, and shows the name servers to set at its registrar, with Copy and Check now while it waits for them. Remove… takes a domain out of the account with all its records (its name typed). An administrator's. Settings, DNS, Accounts… chooses which of the accounts the login reaches domains may be added to: with one, Add domain asks for none; with more, the one used last is chosen.
- Rspamd on the Mail page, for an administrator: what it has scanned (spam and ham) and done (one bar in parts: no action, greylist, add header, reject), and the latest messages it scanned, found by typing, each opening to the symbols that weighed most; Open Rspamd for its own UI. A Relay All domain is shown as all its mail relayed, without mailboxes or aliases (its limits the least mailcow takes, not asked).
- A mail domain's DNS in Cloudflare is left as Harbor found it: deleting the domain takes out the records Harbor made and puts back those it changed, all but its SPF (a site may still send its mail through the server); made a relay, its MX, autodiscover and autoconfig records go the same way.
- A mail domain whose DNS is kept elsewhere (not in the Cloudflare account) is checked in public DNS as it answers now, with Check again.
- Users: Mail in the user window, with the domains given and how many mailboxes each may have there. A user sees only their domains under Mail and keeps their mailboxes and aliases there, up to the number given (the server refuses one more).
- A Windows server's sites show what they are, as the other sites do: Umbraco and its version (classic Umbraco from web.config, a newer one from its build), .NET or .NET Framework.

### Fixes

- No text area can be resized any more (one in the SFTP part of the user window could): each has the height its place needs.
- Settings' Cloudflare is called DNS, as Mail is (its provider, Cloudflare, a card in it): where other providers can be added later.
- A binding saved on a Windows site could be drawn over by a reading of the list asked for before it was saved: it showed only after Read again.
- New site could stay hidden for a while (until the sites were read again, on a master from every member) after the user's rights were read with a member's.
- The servers to choose from (Add environment, copy and move) are in the order chosen for the members, not by name.
- A member's card in Servers shows SQL Server and SQL Server… only where it has a SQL Server of its own.

## [1.0.112] - 2026-11-28

### Features

- A member's SQL Server can keep its databases: SQL Server… on its card in the master's Servers chooses between Takes new databases and Keeps its databases. Kept, no database is converted, moved or copied to it (Convert, Move and Copy leave it out, and the server refuses it), so a database never ends up on a server it does not belong on; its databases are still read from, and Create database on its SQL Server page is still there. harbor servers sql NAME on|closed; harbor server sql on|closed on the server itself.
- A Windows site's Edit… suggests the folder's name as its binding, and /umbraco on it as its backend where the folder has an umbraco folder.

### Fixes

- A Windows server's sites on Web Server were drawn squeezed, their names a letter a line: their cards shared a class with Import from Windows' rows. Their files and Edit… are now a row of the card, as an environment's links are.
- Export Site: a long site name ran out of its card and under the check; it is cut with … on one line (all of it on hover).

## [1.0.111] - 2026-11-28

### Features

- A Windows server's sites listed on Web Server, where they are: a Windows server in Servers (on a master too) gets List sites…, which lists the folders in its share as sites, with the folders chosen to be left out. Each is a card in a group of its own on Web Server: a click opens its files (Files over SMB, as a Windows environment's: edit, upload, download, rename, delete), and Edit… notes its binding and backend address, shown as Frontend and Backend. The note is Harbor's only: IIS and the site are not changed. An administrator's alone. harbor servers windows-sites NAME on|off --exclude FOLDER; harbor windows sites --server NAME; harbor windows site-files --server NAME FOLDER.
- A member can keep its sites and take no new one: Web Server… on its card in the master's Servers chooses between Hosts sites, Keeps its sites and Hosts no sites. Kept, its sites stay listed and run as now, its users keep them, and no new site, environment, copy or import lands there (New site and Add environment leave it out, and the server refuses one). harbor servers web NAME on|closed|off; harbor server web on|closed|off on the server itself.
- Convert uses the database server's own connection: a site whose database is on a server in Servers (a SQL Server's member, say) is converted with the connection that server's admin has to its own SQL Server or PostgreSQL, so no second connection to it is made on the SQL Server page. Those servers' own connections are offered as servers to convert to as well (harbor sql own-connections, read over SSH).

### Fixes

- On the master, Export Site said No database for every site when it was drawn while the list of sites was read again (every few seconds): the members' sites were missing from the list until they had all answered. The list is now replaced only once it is read in full.

## [1.0.110] - 2026-11-28

### Fixes

- The overview's buttons beside New site are one size, each with an icon and a colour of its own: Select all blue, Cancel selection amber, New site's plus an icon as theirs are.

## [1.0.109] - 2026-11-28

### Features

- A member can host no sites (a SQL Server's): Host no sites… on its card in the master's Servers. It makes no site then, no other member makes an environment there (it is left out where a server is chosen), New site does not offer it, and no user has a Web Server there: the user window shows its SQL Server alone, and what was given on its Web Server is taken off. Its own menu has no Web Server on auto. Host sites… turns it back (harbor servers web NAME on|off; harbor server web on|off on the server itself).

## [1.0.108] - 2026-11-28

### Fixes

- Profile is the one dialog the browser may help with passwords in: its fields are its username, current and new password again, so a saved one is filled in and a new one offered to be kept (Harbor's other dialogs keep it out).

## [1.0.107] - 2026-11-28

### Fixes

- In the user window the sites and SQL connections given come first, then the rest.
- A member updated from the master's Servers (Update, Update all) is sent the master's users again, so it keeps them by its own new rules: one before 1.0.107 gave Delete with Files and kept it, though the master's user did not have it.
- Files no longer gives Delete on a site: deleting takes the site itself away (its service, Apache site and environments), more than its files. A grant saved with it keeps it until it is taken off. And a user's site offers only what applies to its kind: uSync (Sync data, settings and setup) on Umbraco, appsettings.json and the NuGet packages on .NET, Add environments on .NET and Umbraco, Start, stop and restart and Change environment where there is a service (not a static HTML site).

## [1.0.106] - 2026-11-28

### Fixes

- An environment's appsettings.json on another server saved in Windows-1252 (æ ø å a byte each) no longer stops Harbor's update there: it is fetched and sent back as bytes, read as Windows-1252 where it is not UTF-8, and written as UTF-8 when it changes, which is what .NET reads.
- A part of Settings opened from its menu opens at the top, not where the part before was scrolled to.

## [1.0.105] - 2026-11-28

### Features

- Servers has Update all where two or more servers run an older Harbor than this one: each is updated after the other, and one that fails is said while the rest are still updated (harbor servers install takes more than one server).
- A master's members in an order of the administrator's choosing (Servers, Order…: dragged or moved with arrows), shown so everywhere: the server choice, Web Server, SQL Server, Health, Usage and Servers; a new member comes after them.
- On a master's SQL Server, a member's databases say which sites on any member run on them (Used by), not only that member's own: each member is asked which of its sites' connection strings name that server, by the address the master reaches it at. An environment managed from a site on another member is said once, as its site's.
- On a master, each server's sites on Web Server as cards or a list, its own choice beside its name, kept in the browser.

### Fixes

- Needs attention on a master tells a stopped environment on another member as its site's (test.example.com's Production on prod-01), not not at all; one started since keep-alive last looked is not said as stopped; and a site's card says which environment is stopped or failed. Each line names the environment by its own address (account.example.com), its site on hover. An environment stopped is said at once, as the list of sites reads it, not first at keep-alive's next run.
- On a phone, Settings' server choice is above its row of tabs, on a line of its own (in the row it scrolled away with them), and Health's tiles are two by two on every server.
- The top menu says Settings in words on a phone, as Web, SQL and Cloudflare are (the gear alone on the narrowest).
- A domain opened from Cloudflare's start opens on DNS, not on the part seen last (from one domain to another the part is kept).
- The logo on Cloudflare goes to its start, the account's domains with none chosen: it opened the domain chosen again.
- SQL Server's connection choice has no group a server when each server's one connection is named as the server: the name says it.
- On a member chosen in Settings, the other members in its Servers (made known there by Harbor Master, so its sites publish to their environments and copy and move to them) say so and have no Update, Roll back, Edit, Remove or Open admin: the master does that.
- A server's System row has its state dot as Member and Harbor have theirs: lit where it can run Harbor.

## [1.0.104] - 2026-11-28

### Other

- Test: the publish script's test has the page's host as the page has it

## [1.0.103] - 2026-11-28

### Fixes

- A server added, removed, made a member or leaving changes the server picker, the menu and the lists of sites and SQL Server at once: the page kept the members it was loaded with until it was reloaded.

## [1.0.102] - 2026-11-28

### Features

- Harbor Master works on its members as if on them: a server picker beside Harbor's name (Harbor Master, then each member), and the whole page, sites, SQL Server, Usage, Export, Convert, Settings, files, terminals and tasks, works on the member chosen, with no login there. A member's site on the master's Web Server opens there. The master sends each call on over SSH (harbor master call), uploads and downloads as they are, and a task's or terminal's lines through a bridge (harbor master ws); its SSH connection to a member is kept open a while, so a page of calls is quick. Users, the profile and Cloudflare stay the master's: a member is told whose member it is when it joins, and its own admin then makes no users or templates (only the master does, through it), saying where they are made, and on a member its Settings say its name, show its own Sites group (Convert DB, Export Site) and leave out the master's own (Cloudflare, Top menu, Users, Templates), and its top menu is its own (SQL Server there though the master hides its own). The master's SQL Server page lists each member's own SQL Server (Microsoft SQL Server, PostgreSQL or both) with its databases (not their own system databases, never a password), each opened on its member, New database opening its dialog there at once, and each member's head has Open <server>; and does not ask for SQL tools of its own while its members have SQL; while the members are asked, Web Server and SQL Server say so, not that there is nothing yet; a server is chosen without the page reloading, a ring saying it is opened while it is read (none of the pages' empty states on the way), and the page stays where it stood (a Settings tab, SQL Server, the sites); New site is never shown before the sites say so; and on auto, a master's top menu has Web Server and SQL Server, for its members'.
- Users as cards or as a list (a line each: who, role, access, last login, Linux user, Edit), the choice kept, with a filter once there are more than four.
- A user's access on the master itself is Cloudflare's alone: no Web Server or SQL Server there (it hosts nothing), in the window nor kept when saved.
- Users on the master get access on its members: the user window has Access on (This server, then each member), each with that server's own sites and SQL connections, read from it. The master sends each member its users that have something there (an administrator everywhere, with the master's password, should the master be down), and the member makes their Linux users; a user logs in on the master and sees one Harbor: no servers to choose or names of them, their sites on every server in one Web Server list and their SQL connections in one SQL Server list, each worked on where it is, as themselves (what they may there decides), never by logging in on a member. A member's name on Web Server and SQL Server is the link to it. The members are made known to each other when one joins (harbor master introduce): each has the others in its own Servers at the address the master reaches them at, so a site is copied or moved between them with no server to add or password to give; and a name's DNS for a site on a member is checked there, its CNAME to that member, not the master.
- Harbor Master is one Harbor for an administrator too: Web Server lists the sites of this server and every member, a group a server, and SQL Server their connections, grouped by server in the choice; each site and connection is worked on where it is, with no server to choose. The server at the top is for Settings only (Health, Usage, Apache …, one server's each). A master hosts nothing itself: its own Settings have no software to install (.NET, Node.js, Microsoft SQL Server, PostgreSQL and their tools), and it refuses to install them; a member's, chosen at the top, has them. Only a server that is no one's member makes members, and so is a master: a member keeps servers in Servers for its connections and copies but never makes them its members (no Make member there, and it refuses), and a master is made no one's member; a master's own Servers have no Windows servers (a member imports from them). A Linux server added on a master is its member at once: Harbor installed there as the master's, joined and made known to the other members. Its last .NET can be removed (on any other server the only version stays). New site on a master asks first which member it is made on, its templates read from there.
- Harbor Master's own Usage, Convert DB and Export Site have every member's: a section a server, each worked on there (limits, conversions, exports, measuring again), with no server to choose. An environment of a site on another member is listed under its site, not again on its own server's (Web Server too).
- Harbor Master's own Health has every server's: This server's and each member's Now (memory, disks, load, what needs someone) a section each, and the charts of the one chosen beside the time shown; Updates on a member's opens that member's.
- A master's notifications are its members' too: its mail server, the site report, the usage, health and job alerts are sent to every member when changed there and to a server when it joins (Notifications on the master says so). On a member each says From the master, with Override here to keep it the server's own (the master's changes then do not reach it), and Use the master's to take the master's again at once. The jobs a member watches are its own (its crontab's) whoever's the alerts are: Jobs to watch… chooses them there without overriding the alerts. On the master too: its Edit… is who is mailed (its members' too), and Jobs to watch… its own jobs.
- A member chosen in Settings has only what is its own and what it may override: Health, Usage, Convert DB and Export Site are the master's, of every member at once, and are not in its menu (from one of them, the member opens on General).
- Needs attention on the master's Web Server has every member's: what keep-alive finds wrong there and what is past its size limit, each on its own server's site (Change limit… made there); the master's Usage alerts list what is over on every member, by server.
- A template on a master has Access on, as the user window: This server and each member, with what a user made from it has there (Web Server, May create sites, May create environments, SQL Server, SFTP, limits); a user started from it gets that on each.
- The connection Harbor adds when Microsoft SQL Server or PostgreSQL is installed is named by the server (linux-01), not Local: on a master's SQL Server page it says whose it is. One still called Local is named so when it is installed again.
- Users as a list is tighter: what each may as chips (sites, SQL, Cloudflare domains, the members they have access on), the filter and grid/list on one line, and Add a user a low line.

### Fixes

- Settings' Admin site on a member chosen there shows that member's admin site, and Settings stay the member's: it showed the master's.
- Where a user's environments go is its own access, a member at a time (May create environments, beside May create sites; the main site must let them add environments too, switched on as the window is gone through, and kept when the user is saved only if a site of theirs on any server does, else turned off and said; May create sites is another thing): their main sites on linux-01 and every environment on linux-02, say. Add environment offers just those servers (this one only where it hosts them) and never a Windows server, nor Add server (an administrator's alone), and the member refuses any other. With one place for it, no server is shown: it is made there. Its folder on the server is Harbor's (a subfolder of the site's), not a user's to type, nor New site's local publish folder (it follows the environment: _development, _test, …); an administrator's still is, and the server takes only a subfolder of the site's own or a new folder directly in /var/www. With one other Linux server, its card is that server, beside This server, with no list of one under it. It offered every kind, with no server in them.
- A user who may make sites on a member has New site on the master, the site made there without a server named to them; one who may on two or more sees their sites and SQL connections grouped by server, as an administrator does, and chooses where a new site runs.
- The user window's username and password are not taken by Safari for a login (it offered the admin's own): their words carry an invisible joiner, the fields are named for nothing it knows, the password is never a password field, and they are read only until clicked.
- On a member from the master, names suggested for another server (Copy, Add environment: staging-shop.linux-01.example.com to linux-02) and the publish commands are that member's again: they took the master's address for this server's.
- A user given SQL Server on a member only sees its connections, not that they have no access to SQL Server (the master's own refusal stopped the page).
- A name's DNS help in a dialog (New site, Copy) stays inside its card: Cloudflare's DNS list's rows, of the same class, pushed it out.
- A rule's example gives each * what fits where it stands: s in http*:// (https), www before the domain, words such as blog in the path; not blog in the scheme.
- A rule's pattern with no path (http*://old.example.com) is every page of it (/* added): Cloudflare's address always has a path, so it matched nothing; a redirect says On as a page rule does; and ?from= on Harbor's own address goes on to its sign-in page, for the note to those coming from an address it took over. The admin site's own aliases, and a name under Harbor's own domain sent on to it with ?from= (account.example.com to harbor.example.com), count as addresses Harbor took over by themselves, beside those given in Settings, so the note is shown for them without setting them up.
- The fields of Harbor's dialogs (Addresses Harbor took over and the rest) are not offered the browser's saved logins.
- A member's General has no Sign-in card: its users sign in on the master, where Forgot password and the addresses it took over are.
- An admin site behind Cloudflare's proxy sees the visitor's own address (CF-Connecting-IP, taken from Cloudflare's addresses only): Your address now, who may reach it and the sign-in's limits were Cloudflare's address, so keeping it to one's own address locked one out. Set on the admin site's config when Harbor is updated; a customer's site is not changed. A member worked on from the master is told where the one on its page is (it saw only 127.0.0.1, the master's call), so its Your address now is theirs.
- The server chosen in Settings is Settings' alone: leaving them for Web Server, SQL Server or a site goes back to the master's own page (its addresses, Files and Terminal in the header too), and Settings open on This server again. Its admin site and files, opened from its Settings, stay that server's.
- A member chosen in Settings from Users, Templates, Cloudflare or Top menu (the master's alone) opens on General.
- Removing PostgreSQL takes its backup job out of root's crontab (with its label and what of it was watched): it stayed, failing every four hours and mailed where watched. Taking one job out says which, not that no backups run; and the job alerts' note in root's crontab is kept once, not again beside its older wording.
- Changing server in Settings reads its software (.NET, Node.js, SQL Server, PostgreSQL) again: the master's own showed the member's left before (PostgreSQL running where none is); and the master's own, which hosts nothing, opens on General from them.
- SQL Server's filter shows once a connection has more than three databases of its own (system databases not counted).
- Web Server, SQL Server, Cloudflare and Settings in the top menu open at the top, not where the page before was scrolled to.
- The master's Convert DB, Export Site and Usage show one ring while the members are asked, and their parts once all have answered: a head and a ring a member came and went as each answered.
- A user's Web Server on a member with nothing there (no site, nor sites or environments to make) is no access there, nor SQL Server with no connection: turned off when saved, and the member's dot in Access on lit only for what they have there.
- SQL Server's backups list only the backup still in each file: a file written WITH INIT (Harbor's backups, every four hours) holds its newest alone, but msdb remembered each, so a line every four hours was listed, none of them there to restore. The backup job also clears msdb's history older than two weeks.
- A member of Harbor Master keeps root's SSH login: the master reaches it as root with a key, so Not at all is not offered there, and the member refuses it.
- A member that leaves its master, or is removed, is cleaned up on both sides: the master's users go from it with their Linux users (its administrators stay, as its own, only where it has none of its own), what the master set of its notifications goes, and the master's users and templates lose their access there. Remove makes it leave first, while it can be asked: it told the member nothing before.
- DNS keeps its filter when a record is changed or deleted (the list drawn again), and lets it go only when nothing it finds is left, or for another domain.
- A member's site on the master's Web Server lights up on hover as Harbor's other lines do (the test of hovers on things that are off failed).

## [1.0.101] - 2026-11-27

### Features

- Harbor Master, the first step: a server in Servers that runs this release can be made a member (Make member; harbor servers join), and the master's Web Server lists every member's sites under its own, a group a server, each opened in that server's own admin. The master asks a member over SSH, and the member's admin answers it with a token only root there can read (harbor master call).
- A user card's rows stand in a line, Linux user with its dot as the rows above.
- A user card shows their Cloudflare access: their domains by name (or how many), not None yet.
- A new user's Linux user is named from the whole of their login (info@anden.dk is info_anden-dk), so two with the same name before the @ are not info and info-2. Those made before keep their names.
- The master's Web Server lists a member only where it has sites: one may be a SQL server only.

## [1.0.100] - 2026-11-27

### Features

- Usage with no sites or databases yet shows the empty state the other pages have, with Create the first site where the user may make sites.
- Job alerts is a dialog of normal width, each job's command in full on hover.
- The server named Harbor says Harbor Master in the browser's tab too, not HARBOR · Harbor.
- A user's password can be made at random with a click (the key beside the eye), and Mail them their login sends a new user (or one given a new password) their username, password and where to log in, where there is an email and a mail server; a user changed later (an email added or changed) gets a link to choose their password, good for 7 days, as their password is not known. Safari's AutoFill key no longer covers the eye in a dialog's password field. Name and Email say (optional) and (for Forgot password) on the same line.
- A user's card says when they last signed in (such as 2 h ago, the time itself on hover), or Never.

## [1.0.99] - 2026-11-27

### Features

- Cloudflare in place of DNS: the top menu's Cloudflare opens with no domain chosen, on a welcome with the account's domains at a glance, what the user may do with them, and those opened last as cards; while the domains are read it says so, and when Cloudflare does not answer it says why with Try again (Find a domain on the left), and a domain's parts are tabs: DNS (its records, as before), Cache (purge everything or the addresses given, development mode, caching level, browser cache, Always Online), SSL/TLS (encryption mode, Always use HTTPS, minimum TLS, automatic HTTPS rewrites, TLS 1.3), Rules (redirects from a host and a path to another address, 301 to 308, keeping the query string or not, on or off) and Security (security level with Under attack asked first, browser integrity check, challenge passage); and Analytics (requests, visitors, from the cache, data and threats as tiles, and a bar a day, today, 7 or 30 days) and Speed (Brotli, Early Hints, HTTP/3, 0-RTT, Rocket Loader). Rules also lists the page rules, Cloudflare's older rules: one that forwards is made and changed there, any turned on or off. Each setting a card with its choices as segments, changed at once and in the audit log.
- A user given Cloudflare chooses which parts they may use (May use: DNS, Analytics, Cache, Speed, SSL/TLS, Rules, Security) beside their domains; one given DNS before keeps DNS only. A template keeps the parts too.
- Proxied and a redirect's options are option cards, as the rest of Harbor's dialogs have them.
- Templates lay out as Users: three across, the dashed card the same size.
- A domain with æ, ø or å (such as ledernøn.dk) can be given to a user: it was dropped as it was saved.
- A domain with no redirects or records yet has the dashed Add your first … card, as Users and Templates have, in place of a line of text.
- A DNS record can be locked for users or opened to them by an administrator, a lock beside its Edit (and Locked for users in its dialog), whether it is proxied or not; until it is chosen, a proxied record is locked, as before. A user changes the records open to them, proxied too, and one they make stays open to them.
- Cloudflare on a phone: the top menu on one line (its parts without icons, Settings as its gear), the domain's tabs a row that scrolls on its own, and a record's chips side by side.
- A user with only Cloudflare opens on it, not on No sites for you yet; Search sites is not shown there.
- Cloudflare: a record's Proxied is turned on and off with one click in the list, as its lock, by an administrator and by a user the record is open to (it stays open to them when they proxy it), each showing a spinner until Cloudflare has answered; a record changed opens in a dialog of normal width with its type in the head.
- Cloudflare Analytics shows what the traffic was made of: countries (with their threats), the answers by kind and by code with what each means, content by kind of file, browsers, HTTP and TLS versions, and how much came over HTTPS; where the plan or token does not give it, the days are still shown and it says why.
- Cloudflare Rules: redirects and page rules are built the same way, each with how many of the domain's are used (such as 1 of 3, from Cloudflare), a low card that adds the first when there are none, and New only while there is room; and Managed Transforms, the headers Cloudflare adds to or takes from requests and answers, are turned on and off there, one that cannot be on with another saying so.
- Cloudflare's tabs in the order DNS, Analytics, Cache, Speed, Rules, SSL/TLS and Security; a user's Cloudflare parts are listed in the same order.
- Cloudflare's redirect and page rule dialogs are of normal width, and fields side by side start at the same line when one has a hint under it.
- A Cloudflare domain opens with its name and tabs at once and one spinner in the tab it opens on, its records and that tab read together and shown when both are there; no DNS filter while it is read, and a domain opened meanwhile is not overwritten by the one before. A domain's link opens it at once, with the name it had last, while the list of domains is read beside it. On a phone Analytics' period is one row under its heading, and a tapped tab no longer stays lit as if chosen. Analytics' cards stand one under another in a narrower window.
- A Cloudflare domain's count of records and proxied ones stands beside DNS's filter (under it on a phone), so the domain's head is the same on every tab and nothing moves when a tab is changed.
- Cloudflare's list of domains is kept by Harbor until refreshed, as it seldom changes: no call to Cloudflare for it each time a page, tab or record is opened. Settings, Cloudflare says how many there are and when they were read, with Refresh domains; a domain added in Cloudflare and opened by its link is read at once, and another account reads them again.
- Forgot password on the sign-in page: a link mailed to the user's email (or their username, when it is one), good once within 30 minutes, to set a new password that signs them out everywhere else. The answer is the same whether the account exists or not, it is limited per address and per user, only a hash of the link is kept, and root's password is never set this way. Users have an optional email for it, beside their name.
- The sign-in page tells one who comes from an address Harbor took over (bound to Harbor, or redirected to /login?from=<address>) that the old password does not work here, and to use Forgot password; the addresses are kept under Settings, General, Sign-in.
- The server named Harbor says Harbor Master in the top bar, not its name twice.
- Cloudflare redirects as Cloudflare's own: a rule matches a wildcard pattern of the whole address, every request, or Cloudflare's own expression, and goes to a target with ${1}, ${2} for what each * took, as 301, 302, 307 or 308. A redirect with a target expression made in Cloudflare keeps it.
- Cloudflare page rules do all Cloudflare's page rules can: one or more settings each (cache level, edge and browser cache TTL, SSL, security level, Rocket Loader and the rest) with their values, or Forwarding URL or Always Use HTTPS alone. Every page rule can be edited, and settings Harbor does not know are kept.
- A rule's pattern shows, as it is typed, how * and $1 or ${1} work: an address it matches with each * a part of its own colour, and where it goes with the same parts.
- A page rule's settings are cards, each with an icon in its colour, an empty rule offering the most used as cards with the rest in a list, and the rule's On is a switch in a low row.
- Cloudflare's Cache Rules and Configuration Rules in Rules, made and changed as the page rules' settings are (cache everything or bypass, edge and browser TTL, SSL, security level, Rocket Loader and the rest), matching a wildcard pattern of the whole address, every request or Cloudflare's own expression, with what Harbor does not know of a rule kept.
- Page rules are no longer made: those there are shown, and each converted with Convert… as Cloudflare's own guide does it (Forwarding URL and Always Use HTTPS a redirect, $1 as ${2} after http*://, the cache settings a cache rule, the rest a configuration rule; an address without * at its end still that address alone, with or without a query string), shown first, and the page rule turned off, not deleted, then marked Converted with Delete… as all it has. One with a setting that has no newer rule (Cache Level by query string, IP Geolocation) stays as it is.

## [1.0.98] - 2026-11-27

### Features

- DNS, from Cloudflare (as account.vns.dk did it): under Settings, DNS, the Cloudflare account (an API token limited to DNS, recommended, or the auth email with the Global API Key), tried before it is kept for root only and never shown again. With it, DNS in the top menu: the domains on the left (Find a domain focused as the page opens, the list scrolling on its own), the chosen one's records on the right, grouped by type in frames as the sites' parts on Usage, each a line with its name, what it points to, and its TTL and proxy as chips, made, changed and deleted in a dialog where each type shows its own fields (A, AAAA, CNAME, MX with its priority, TXT, NS, SRV with priority, weight, port and target, CAA with its tag, PTR; @ for the domain itself, TTL Auto to 1 day). Proxied and Purge cache are an administrator's; a proxied record is locked for a user. In the user dialog, DNS beside Web Server and SQL Server: on, and the domains they may keep; a template has DNS on or off. Each change is in the audit log. Settings, Top menu has DNS beside Web Server and SQL Server: in the menu while the account is set up, or out of it for the administrators.
- Usage: an environment in a folder of its own here is a part of its site's solution only, no longer listed as a site of its own (and counted twice); parts of the same kind are named by their address.

## [1.0.97] - 2026-11-27

### Features

- Harbor can update itself: under Settings, Updates, Turn on automatic updates… installs the newest release each day at the time chosen (01:00 to 06:00, 22:00 or 23:00, server time), or as soon as it is out (looked for each hour), as Update does; off by default. The Server health recipients are mailed when it updates or cannot (when those alerts are on), the card shows how its last run ended, and it never runs while another update of Harbor does (`harbor self auto-update on|off|run|status`).
- Usage tells its sites apart more clearly: each site's head has its icon in its kind's colour and a larger name, with more room and a clearer frame around each site and its environments.
- A site's limit is the limit of its solution: the site itself and every environment of it, wherever it runs (also on another server, measured there). The site itself is a part as its environments are (its folder without them), each part can be given a share of the limit, and the shares together are never more than it: the dialog says how much is left, and the server holds to it. Usage shows the solution's bar in parts (one on another server striped) up to its limit, the site itself first among its parts, and a share set above the site's limit before as such. A user's size of a site means its solution too.
- Usage no longer lists the admin site: it is Harbor itself.
- A check that finds a shared limit gone past or under again (an environment on another server, or a site here that is one of a site there) tells the other server, which checks at once too, so both show it without waiting for their own hour; a check asked for that way does not tell back.
- An environment or site deleted goes from Usage at once (the sizes kept are not shown for it, and the rest is measured again behind it), and its limit goes with it, also at the hourly check, so a share of it does not stay in its site's limit.
- A site or environment that cannot be measured at a check (its server not reached now) is taken as not known, not as fine: what was over stays in Needs attention, and no mail says it is under again.
- What is past its limit shows in Needs attention also when its mail cannot be sent (no mail server, a refusal): it is mailed at the next check. Measure now under Usage checks the limits at once too, so Needs attention follows what Usage shows without waiting for the hourly check. The page reads what is past its limit again each minute and just after a limit is saved, so a check that ran since (also behind a limit sent from another server) shows without a reload.
- Share out… beside a site's limit gives each part of the site a share of it, evenly (one using more than an even share gets what it uses) or by what each uses now, shown before it is saved: the shares add up to the limit and none is less than its part uses. Shares set before are replaced. Clear all shares in it takes them all away. Each part's size has its percent under it: of its share, or of the whole site.
- Usage's limit buttons are found at a glance: Set limit… as a blue button, a limit set in the limits' amber, red when it is above the site's.
- Usage says where each part of a site runs in short: Local, or on another server its name (as under Settings, Servers, else its address) in a colour of its own with its OS logo; the folder and limit on hover.
- Usage's limit dialog follows what is typed: what a share takes of the site's limit and what that leaves, or, red with Save off, why it cannot be saved; and a limit that would be past at once is not set: a site's is at least what its parts were given and what the rest uses now, a part's at least what it uses and at most what leaves the rest room (from the sizes measured last, the part itself measured again when its limit is set, as the check does; the server holds to it too). A bound is shown as it can be typed (an upper one rounded down, 2105 MB as 2.05 GB), with Use … to put it in. Use recommended: … puts in a size to grow in: a share's part of what the site's limit leaves after the other shares, by what it and the parts with no share use now; without a site limit, what it uses and half again. A share more than the site's limit has room for raises the site's limit by what is missing (said in the dialog, Save and raise); with no fair room, what it uses and half again is recommended. In Needs attention, a part past its share is shown without its site, and Change limit… there knows the room and offers the same, also on the server the part runs on, which has the site's limit raised on the server that holds it. A site past its limit has the limit marked on its bar, with how much it is over. A size from 1 GB is shown in GB (1229 MB as 1.2 GB), not in MB when it is not whole GB. Remove limit in the dialog takes a limit away at once; on a site whose parts have shares, it asks whether those go too. The percent under a size says what it is of: its limit when it has one, else all the sites (or databases).
- A limit set under Usage on an environment on another server is sent to that server too (it needs 1.0.97 there): its admin shows it on the site's folder as Limit … · from <server>, in Needs attention when past it, mailed once: from the server it was set on while its usage alerts are on, else from the server it runs on (told again when the alerts are turned on or off). Saving the usage alerts no longer forgets which limits came from another server. It can be changed on either: a change on the server it runs on is sent back over SSH when that server knows the one it was set on (Settings, Servers); else its Limit button offers Add <server>…, with its name and address put in. The server it runs on remembers whose environment it is after the limit is taken away, so a limit set there later is shared as well. Its limit dialog there asks the server that holds the site's limit for the least and most it may be, before it is typed; a share that does not fit is refused there, and said in the dialog with Use …. The server it runs on checks it at once when it comes, so its admin warns (Needs attention) without waiting for the hour.

## [1.0.96] - 2026-11-27

### Features

- Usage opens at once: the sizes measured last are shown (with when, and Measure now), and measured again behind them when they are older than ten minutes or a site or connection has come or gone; limits and who has what are always as they are now. Each site is framed with its environments, a stripe in its kind's colour at its left and its environments in a darker well, so one is told from the next. On a phone each line wraps inside its card: the name on its own line, its chips under it.

## [1.0.95] - 2026-11-27

### Features

- Settings' menu is grouped by what each part is for: Harbor (General, Top menu, Updates, Admin site), Monitoring (Health, Usage, Notifications), Users (Users, Templates, each a part of its own), Sites, This server, Software and Servers. The arrow keys follow the menu as it is shown.
- A site or environment past its size limit shows in Needs attention on Web Server for an administrator, with how much it uses of what it may and Change limit… (the server's limit in its dialog, a user's in their window); a database past its limit in the banner on the SQL page. An administrator was not told in the admin at all.
- Usage shows every environment under its site, how big it is where it runs (this server, another server; not IIS) and its limit; a limit can be set on an environment too, and on a new site or environment as it is made (Size limit in the dialog).
- What a site's limit holds is told where it is set: a site's size is its folder here, with the environments in it. Usage marks each environment In the site's size, Own folder or its server; Add environment on a site with a limit says whether the new one counts in it, by where it is put (no limit field for Windows, which cannot be measured); New site and the user's Size of this site say so too.
- Usage: an administrator can set a limit of the server's own on any site or database, whoever's it is (Limit… beside it): past it, it shows in Usage, is mailed with the usage alerts (Notifications), and each user with access to it is warned in the admin as for their own limits.
- A site given to a user, not only one they made, can have a size limit of its own (the user's window, Size of this site): set, it is theirs in Usage, warned and mailed past it, until it is taken from them, and an administrator's site again. Empty, it has no limit: the size every site of theirs gets holds only for those they made.
- The admin site's page has no New script… (nor custom scripts): Harbor itself runs there.

## [1.0.94] - 2026-11-27

### Features

- Web Server has no Check for updates button: Multi action's Packages, Check does it for the sites chosen.
- Multi action no longer offers Sync (settings, content and media, everything) or Clear Umbraco logs: what is left is Publish and Packages.
- Automatic security updates can be turned off again under Updates (OS updates): unattended-upgrades stays installed, and the updates wait for Install updates.

## [1.0.93] - 2026-11-27

### Fixes

- Harbor Sync in Umbraco asks again whether there is something to sync when its tab is looked at again, and every half minute while it is: a document type changed in another section showed as up to date until the page was reloaded (VNS.Harbor, the next version after 18.3.3.1).

## [1.0.92] - 2026-11-27

### Features

- Fix permissions is shown only where it has something to fix: a file not owned by www-data, or one it cannot read, found as the site's page opens (its group and a file's mode alone are not counted, as builds and publishes leave those); it goes once the fix is done.
- Test the config (Apache) shows its result in a window of its own, fine, fine with warnings, or the error with its file and line, not in a terminal.
- Backoffice login… stands beside the backoffice in an environment's details, at the right, as a link with its icon and colour, not as a button in Manage.
- Web Server shows Needs attention above the sites: what keep-alive finds wrong now (not answering, a certificate, a failed service), a service that failed and an environment gone from its server, each with its site and environment and a way straight to it; and a Needs attention filter.
- Settings and data synced to an environment are imported by uSync there at once, while the site runs: the VNS.Harbor package imports them as uSync's Import button does (Settings, then Content for content, media and dictionary), and the sync window and the dashboard tell how many items changed and what could not be imported. Nothing is restarted, a data sync included. Publishing the main site has uSync import the settings it brought the same way. For a site with the package Import at startup is gone from Sync setup, and the update turns uSync's ImportAtStartup off on it and its environments, without a restart (harbor env import-at-startup-off; an environment not reached is done with the next update). A site without the package, such as Umbraco 13, keeps Import at startup in Sync setup and is restarted after a sync to import, as before. A destination whose package is older is told plainly that what it got is not imported yet (it was left unimported without a word) (VNS.Harbor 18.3.3).
- The admin and its mail say Harbor, not VNS Harbor: the header, the tab's title, sign-in, Update Harbor, Export, the mails' head and foot, and who started a sync; Powered by VNS stays. The repository, the commands and the NuGet package keep VNS Harbor.
- In Umbraco the dashboard is Harbor Sync, its user group too (one made as VNS Harbor Sync is renamed once, a name given by hand is kept), and Powered by VNS stands under its latest syncs, as in the Harbor admin (VNS.Harbor 18.3.3).
- Keep-alive's mails (a change, the daily report and the test) and the usage alerts are HTML beside their text: the server and what happened on top in red, amber or green, each site as a card with its problem, since when and for how long, linked to the site; a solved problem says how long it lasted, and the subject starts with a red or green mark. They read on a phone and in a mail program's dark mode. The mail server's test from Settings is one too.
- Settings has Notifications: the mail Harbor sends in one place, each with who gets it, on or off, and a test: the mail server (from General), Site problems (keep-alive's email report, from General), Usage alerts (from Usage) and Job alerts. General keeps keep-alive itself, with its log; Usage what the sites and databases take.
- Settings has Health: the server now (memory, swap, each disk and load, a tile each with its limit) and charts of the last 24 hours or 7 days with the time and value under the pointer, sampled every 5 minutes (/etc/cron.d/vns-health, installed with the update). Updates has the OS updates beside Harbor's: how many wait, how many are security updates, whether they install by themselves (Turn on automatic security updates installs unattended-upgrades), and a restart asked for. Install updates… installs the security updates or all of them in the task window (none removed, a changed config file kept, apt's lock waited for), and says first what it restarts: Apache, SQL Server, PostgreSQL or a new kernel. An update stopped halfway is finished first, Microsoft's packages (msodbcsql18, mssql-tools18) are updated with their licence accepted, and Harbor's mssql-release.list goes when Microsoft's own microsoft-prod.list names the same repository (apt warned of it twice).
- Server health (Settings, Notifications): a mail when a disk, memory (twice in a row) or swap is past its limit, security updates (or any) wait, or the server asks to be restarted, and when it is fine again; the limits are chosen, and Send test mails how the server is now.
- Scheduled jobs can keep the logs small: each job's log file rotated weekly, the last 8 kept compressed (logrotate), also those of jobs added later; a file another logrotate config has already is left to it.
- Job alerts (Settings, Notifications): choose the scheduled jobs to watch and, for each, what is a failure (an exit code other than 0, lines like errors in its output or its log, not run when its schedule says, or run longer than the minutes given). A watched job that fails is mailed once, with the end of its output, and once when it works again; Send test mails how each watched job is now. While they are on, root's crontab runs each job through harbor-cron-shell (its SHELL), which runs it as before and notes how it ended: each job shows how its last run ended, and its Log the exit codes of its last runs. Turn off puts root's crontab back as it was.
- Usage alerts has Send test, as keep-alive's report has Test run: everything measured now, and the alert's mail, with what is over its limit now, sent to the addresses typed and shown, nothing saved.

### Fixes

- Notifications has each card the whole width: at a medium width a card's title, state and buttons ran into each other.
- uSync's import after a sync failed now and then with Cannot access a disposed object (IServiceProvider): it ran on after the request that started it had ended, with that request's services; it has a scope of its own (VNS.Harbor 18.3.3.1).
- Fix permissions leaves vns-harbor.json as Harbor writes it (root:www-data), so the site can read its key and not change it; it made it www-data's.
- Check and Update on a site's NuGet packages show their steps with their marks, as other tasks do (a step for each package updated, the restore, then the check); Check is named Check the NuGet packages of the site, not Multi action: check, and dotnet's own output is shown only when it fails.
- Check sees a NuGet version just published: NuGet kept nuget.org's answer up to 30 minutes, so VNS.Harbor 18.3.3 was not offered until then.
- Check offers the release to a package on a development version (18.3.3.1-dev.… from dev/nuget-dev.sh): dotnet skipped it unless prereleases were asked for; a package on a stable version is still only offered a stable one.
- On a phone, Export Site's sites keep inside their card: the name and kind on the first line, Exports and Export… on one of their own below, and the card's text wraps.
- On a phone, SQL Server's databases and backups have their name as the card's head, whole, with its badges and chips under it, no longer squeezed to a letter a line; the three tabs stay on one row, and a login's name and what it may use wrap instead of being cut.

### Documentation

- The README's screenshots are as the admin is now (Harbor, Notifications, Health, the site's page with its NuGet packages), two of them new.

## [1.0.91] - 2026-11-26

### Fixes

- An exported project leaves its environments' folders, the databases and the scripts out of its build altogether (MSBuild's DefaultItemExcludes, beside its Remove blocks): publish.ps1 on Windows failed with duplicate definitions once a site had run, as it compiled the models Umbraco generates in umbraco/Data/TEMP/InMemoryAuto of the environment's folder.

## [1.0.90] - 2026-11-26

### Fixes

- An export's zip is made about three times as fast: deflate at its fastest level, and media, fonts and archives, compressed already, stored as they are (a little larger zip).

## [1.0.89] - 2026-11-26

### Fixes

- Export of a site managed from another server shows the steps taken there (copy the project, build, export, zip) as they come, not one step for all of it.
- An export kept on another server is named by the environment it is of (account.example.com), not by the site it was made under there.
- A Windows export has its web.config, to be put on IIS as it is, also of a project that turns it off (IsTransformWebConfigDisabled, as one that runs on Linux may): the build makes it, the exported project makes it again with publish.ps1, and one is written when a build still has none.

## [1.0.88] - 2026-11-26

### Fixes

- Export… of a site managed from another server: the card that says where it is built is teal, not the blue of a chosen card such as Windows.

## [1.0.87] - 2026-11-26

### Fixes

- Export… of a site managed from another server: the card that says where it is built has a build icon and a light tint, so it is not taken for a choice.

## [1.0.86] - 2026-11-26

### Features

- Export Site on the server a site is managed from lists the exports kept on its environments' servers in Servers too (such as one made there before 1.0.85), under the site, each named as it is there and marked with its server, with Download, Copy link and Delete working on it.

## [1.0.85] - 2026-11-26

### Features

- Export Site on a server where a site is an environment managed from another server: the Harbor there exports it, as it has the project. It builds it for the OS chosen (on Windows with its web.config, to be put on IIS as it is) with that environment's own files from here, and keeps the export there, under its site, where it is listed too. Here it is listed under the environment, marked as on that server, with Download, Copy link (that server's) and Delete working on it. It needs that server under Servers (without it, Export… says so and leads there), and it is deleted from that server, never with its export from here.

### Fixes

- Convert DB, Move and the SQL Server page's Used by find the connection to a database server named in a site's connection string by its name (sql-01) when the connection is saved with its address (172.23.3.21), or the other way round: the name is looked up, so Add connection is no longer asked for one that is there.
- Settings: Convert DB and Export Site are not shown on a server without sites (Export Site is while it keeps exports, as one of a site deleted with its export is restored from there).

## [1.0.84] - 2026-11-26

### Features

- A site's card: a click on an environment's row opens the site's page at that environment, unfolded in the list of environments, scrolled to and lit up a moment (Frontend and Backend still open the site itself).
- Settings, Export Site (each site with its kind, as its card has it, and each environment in Convert DB's columns: its folder, its environment, the database it runs on and its name): a site and its environments (all at first; one environment on a server it is managed from elsewhere) exported for a customer, for Windows or Linux (a .NET site; an HTML or Python site runs on either and goes as it is, without its virtual environment), without anything of VNS Harbor (its package, NuGet source, files and folders). The zip is laid out as the site is on its server, to be put on another and built there: the project in its root, each environment in its folder (_publish, _test, ...; one from another server _<environment>, or _<environment>_external when a folder has that name) with a fresh framework-dependent build for the OS chosen (Debug for Development and Test, Release for Staging and Production, as Harbor builds them; on Windows its environment in its web.config) and that environment's own settings, Umbraco data, uSync, Views, App_Data and media, each of them left out of the project's build in its .csproj (which also keeps the packages' languages to English and Danish, as Harbor builds it), databases/ (a copy-only backup or a dump of each environment's database on a server this one has a connection to), and scripts/publish.sh or publish.ps1, which builds the project for the environment chosen (Debug or Release as above) and publishes it there, keeping its own files (on Windows with app_offline.htm and robocopy, which merges the build into the folder file by file and retries a file IIS still holds, and its environment set in its web.config), and tidies the project after it (bin and the JSON schema files; obj, the packages' restore and the build's state, stays), as Harbor does after its builds. With it in scripts/: clear-logs (an environment's logs), sync-settings and sync-data (as Harbor's syncs: uSync's settings, Views, css and scripts mirrored; content, dictionary and media merged; only when more than one environment is exported), check-packages, add-package and remove-package, each asking for the environment when there are several, and on Windows waiting for Enter before its window closes when started from Explorer (Run with PowerShell), also after an error; on Windows the page visitors see while publish.ps1 updates a site (app_offline.htm), inside publish.ps1 rather than a file of its own, with the VNS logo and Powered by VNS in it (IIS sends only that file). And README.txt, in Danish and English: what is in it, which folder each environment's site points to, how an environment is set up on IIS or Linux (the connection strings' server and password and the mail server to fill in, its database to restore), and what each script does. A nuget.config left with nuget.org alone once Harbor's local feed is out is left out, as is one in a build. The environments' settings have the database server and password in their connection strings blanked, and the mail server and sender (Umbraco's Smtp and Notifications) as placeholders (example.com), where they are: Umbraco does not start with an empty sender, and the customer fills in theirs. Umbraco's UseHttps is turned off and its UmbracoApplicationUrl set to http, for a server without a certificate for it yet. It is downloaded from the admin, or sent as a link that works without a login, and deleted the time chosen after its link was first used (3, 6, 12, 24 or 72 hours, 7 days, or never; an administrator's Download and a link only previewed do not count). The site can be deleted from Harbor with its export, here and on its environments' servers, also the environments not in the zip, and the databases chosen (backed up first, each with its login): Restore under Export Site's Exports puts the whole site back as it was, its databases too, until the zip is deleted
- Settings, Convert (now Convert DB in the menu, beside Export Site) shows a site's environments on other Linux servers too, beside the server they run on: Harbor there converts them (harbor site convert-remote, over SSH, the connections and the password on its standard input). A site here that is an environment of a main site on another server is shown as well, with that server's name. Each conversion is kept where the site runs, so Roll back and Delete work from either Harbor, each with its own connection to the database's server (matched by host and port). This server's own SQL Server (a localhost connection) can be used for a site on another server: it is given this server's address there. When that server has not the tools for the database server (sqlcmd, psql) and this one has, this Harbor does the database's part: there the site is stopped and its SQLite file made whole, here the new database is made and loaded from a copy of it, there the connection string is changed and the site started; a rollback's and a delete's databases are deleted from here. The same to SQLite: the database is read here into a SQLite file sent there, which the site is started on. A conversion checks for the tools before it makes anything
- Settings, Convert DB moves a site's database on Microsoft SQL Server or PostgreSQL to another server of its kind (Move to another server, beside Convert to SQLite): the site is stopped, its database copied by the server's own backup (Microsoft SQL Server: a copy-only BACKUP and RESTORE, the file carried between the servers' backup folders, here or over SSH; PostgreSQL: pg_dump and pg_restore from here), in files of its own that are deleted again: none of the backups is overwritten or added to, its connection string changed and it started. Its login goes along by its name and password when only this database has it, else it gets a new one. Once the site runs on the new one, the old database is deleted from its server with its backups there and the logins only it had (to go back, move it back), and the site's conversions name it where it is now: nothing is left behind or kept. If a step fails before that, the site runs on the old one as before. For a site on another server, its database is moved by this Harbor and the site switched there (harbor site convert-move). A Microsoft SQL Server whose backup files are not reached (not this server's own, and no SSH in its connection) is marked in the dialog, and Move waits for it with Edit connection… there
- Copy on the SQL Server page left a backup behind, and overwrote one taken of the database before: it makes a copy-only backup of its own (Microsoft SQL Server) or a dump outside the backups (PostgreSQL), and deletes it again
- The SQL Server page copies a database to another server of its kind too (Copy: this one or another), and moves it (Move beside Copy in its dialog, an administrator's): by the server's own backup as Settings, Convert DB's Move, with a login of its own there. One a site runs on is moved with its site in the same dialog, its connection string following (as Settings, Convert DB's Move, its login kept when only it has it); one no site runs on is copied there and deleted here once it is; one several sites share is not moved from here
- The SQL Server page shows which databases a site runs on (an administrator's view): Used by and the site, by the sites' connection strings here and the environments' on other servers, the site's page a click away. Such a database is not deleted: Delete says which site uses it, and the admin refuses it too
- Opening a table's rows no longer shows the rows of the table opened before while they are read: a spinner does
- Closing a query no longer reads the database's tables again after a script that only reads (as opening a table's rows does): only after one that can change them
- A database's tables on the SQL Server page have a filter beside their count, once there are more than six: a table found by its name
- Delete site decides everything in one dialog: what is deleted, the name typed to confirm, and as option cards the certificates and each database. It asks whether the databases the site and its environments being deleted run on (Microsoft SQL Server or PostgreSQL, here or on another server) go with it, with the logins only they have; one left unticked is kept. One another site here uses too is kept, and said so. Without a connection here to a database's server it cannot be ticked: its card says so, with Add connection (its host and port filled in). The databases are deleted last, once nothing runs on them
- Copy and migrate to another server suggest the folder and bindings for that server, as Add environment does: mhs.linux-01.vns.dk on linux-02 becomes mhs.linux-02.vns.dk (under the server's wildcard domain when it has one). What was typed stays

### Fixes

- Settings: Convert DB and Export Site are under a group of their own, Sites, rather than This server.
- A site's card: an environment gone from its server has no Frontend and Backend on its row, which no longer runs out of the card (the list, with room for them, still shows them).
- A database kept after a conversion whose site is gone says which site (and server) it came from, so it is known whether it is safe to delete
- An environment on another server whose site there is gone (Not found on server) has Remove environment, as one Harbor cannot reach, rather than Delete site: there is nothing left to delete there
- The environment's folder beside its badge shows only in the list of sites, never on a card, and only on a site with more than three environments beside its main site, whatever their kinds.
- Kept after conversions, under an environment's row, no longer says which site each came from: only one whose site is gone does
- The environments listed in rows stay in line when one is on another server: its server's icon and logo beside the lock no longer push that row's name and badges to the right
- Settings, Convert DB said "on ." for a database on the server's own SQL Server: it says this server
- A deleted site's conversions are forgotten with it (also one deleted from its main site's server, on another server or by hand), and so is one whose kept SQLite file is gone: a site made again in the same folder no longer shows the old one's, so nothing is kept for a site that is gone. A database it kept on a server stays there, on the SQL Server page
- Settings, Convert DB: a site without a connection to convert with has Add connection… (of the kind it can use: Microsoft SQL Server for Umbraco), which opens Add connection of that kind over the page one is on (as do Move, Kept and Delete site where a connection is missing), and takes it up there once it is saved, or says to install its tools in Settings, SQL Server first, rather than a cut-off note. A note why a site cannot be converted is read in full

## [1.0.83] - 2026-11-25

### Features

- Settings, Convert: each site's database here (the main site and its environments in a folder here), and Convert… on it. A SQLite database goes to a new database of its own on Microsoft SQL Server or PostgreSQL (Umbraco: Microsoft SQL Server only), with a login of its own; a database on one of them goes to a new SQLite file in the site. Harbor stops the site, converts the tables, keys, indexes and rows, counts the rows on both sides, changes the connection string in appsettings*.json (the rest of the file as it was) and starts the site on the new database. If a step fails, the site runs on the old one again. The old database is kept, folded under its environment's row (Kept), until it is deleted there: a SQLite file renamed with the time of the conversion and .bak, so a conversion back can take its name and each round keeps its own; Roll back puts the site on it again with the connection string it had, and deletes the new one (each with its name typed). Only an AUTOINCREMENT column becomes an identity column: Umbraco gives the rest their ids itself. From the command line: harbor site convert, convert-rollback and convert-delete
- Copy site checks the new binding's DNS as Create site does: here against this server, to another server against that one (the site's and its environments' names). To another server, Set up with HTTPS is offered only when every name points there

- Copy site chooses the environments that go with it. To another server: each one chosen goes (one here copied, with another binding there when it is given; one on another server or Windows kept as it is); one not chosen is left out, and a migration asks whether those here are deleted or kept here as sites of their own (moved out of the site's folder when they are in it). Here: the environments here chosen are copied as the copy's own, each with a binding of its own, running the build and data they had
- Copy site here has Set up with HTTPS, offered when DNS points here as in Create site; a copy without it answers on HTTP, also of a site with HTTPS
- Run custom script is New script… on a site without scripts, rather than an empty menu
- Sync setup is shown only on a site with environments: without one there is nothing to sync to

### Fixes

- A copied Umbraco site's VNS Harbor dashboard showed the original's environments: its connection to Harbor came with its files. A copy, here or on another server, is connected to the Harbor where it runs, by its own name
- The lock on a SQL login shows how it is, as its state beside it: closed when it is locked
- An environment on another Linux server that Harbor cannot reach (its login refused, the server gone) has Remove environment instead of Delete site, as one on Windows: it is removed here, and its site on the server is not touched

## [1.0.82] - 2026-11-25

### Features

- A Microsoft SQL Server database that is an Umbraco site's (it has Umbraco's own tables) has Umbraco's badge beside its name on the SQL Server page
- A filter beside the SQL Server page's tabs (an administrator's) finds databases, backups and logins by name or by whose they are (their owner; a login also by its databases), on all three tabs at once
- An administrator sees who owns each database and login (made it), and by a site's name who made it and the users it is given to. The SQL Server page's connection is chosen in the page's own dropdown, the connections users added apart under their own heading with who added each; the databases users made stand apart under Users' databases, folded as System databases. Kept for what anyone makes from now on (an administrator too); for before, what users made
- PostgreSQL beside Microsoft SQL Server, for C# and Python sites (Umbraco does not run on it). Settings, SQL Server installs it from Ubuntu's own packages (in UTF-8, reached with a password, its databases and backups in /var/opt/postgresql as Microsoft SQL Server's are in /var/opt/mssql), keeps its postgres password, and updates and removes it; its tools (psql, pg_dump) alone reach one elsewhere. The SQL Server page does with it what it does with Microsoft SQL Server: databases with a login of their own, tables and the table designer, queries, backups (pg_dump files on this server), restore and copy, logins (own, read, write), and the users' access, limits and usage. A user's query runs as a role that reaches only that database, and a script is never read by psql itself (its \! would run a shell). With both here, the page has a tab for each (a user only those of the connections they were given), and Add connection makes one of the one chosen. Installing either adds a connection to it
- Each connection says whether it is Microsoft SQL Server or PostgreSQL, on the SQL Server page, in the user window and in Usage; the menu, the page and Settings still say SQL Server
- Connect… on a database: its connection string for .NET or Python, with its logins, to copy
- In the query window on a table, a column's heading sorts its rows: ORDER BY it, ascending and then descending, put in the query and run again. Add row over them, a pencil at the left of each row and a trash can at its right put an INSERT, an UPDATE with the row's values, or a DELETE by its key in the window, ready to run. Insert, Update and Delete snippets are written for it: its columns that must be given (not those numbered by the server or with a default), values that fit their types, and its key in the WHERE
- Backups as scheduled jobs of their own for each: Microsoft SQL Server backup and log shrink, and PostgreSQL backup, each suggested while its server is here; PostgreSQL's log as Microsoft SQL Server's, a table of the databases with their size, time and speed
- A copied or moved site's PostgreSQL connection string (Npgsql) is changed in its own words, and a site's datasource says PostgreSQL

- The file browser sorts by any column (name, size, modified, rights, owner): click a heading, click again to turn the order round. The choice is kept
- On a phone the header is one line: Web, SQL and Settings (without the word Server), and no Files or Shell. Query and the tables' buttons (open, design, drop, new table) are left out there too: a phone shows the databases and their tables, it does not work with them

- A user's site access has Change bindings, Issue certificate and Change environment as three choices, in place of one Bindings and certificates. Users and templates that had it keep all three
- NuGet packages on a user's site access are two choices: See NuGet packages (the list on the main site's page) and Change NuGet packages (Check, Update, Add, Remove), which gives See as well. Files gives Change NuGet packages, Edit appsettings.json and Delete, as it can change or delete anything in the folder anyway. Without See the server does not send the packages. Users who saw a main site keep seeing its packages
- Delete user (and Delete template) is no longer beside Save at the foot of the user editor: it stands at the bottom of the dialog, in a red box that says what it does

### Bug fixes

- A user was told the login, backup folder and SSH of the SQL connections they were given: only an administrator, and the user who added the connection, are. Connect… gives a user the address their connection string needs. The line of where a connection goes under it is gone, for all: Edit connection and Connect… say it
- A Microsoft SQL Server table's rows were counted once per storage part it has (in-row, text, overflow): a table of 5 rows with text said 15. In the query window a column of NULLs alone stands at the left, as text does, and a wide table's pencil and trash can stay in sight as it scrolls sideways
- A user who made a database or login of a name already there (one not theirs) was told so, and learned it was there: they are now told only that the name cannot be used, whatever the reason; an administrator is told why
- A user who may add SQL connections, not an administrator, was given Harbor's own sa (or postgres) password when they added a connection to the server here as sa or postgres without typing one, and with it the whole server. Harbor's password is an administrator's alone: a user types the password of the login they use. A user who adds a server there is a connection to already is told an administrator can give it to them
- A user given only environments of a site, not its main site, no longer sees an empty NuGet panel (a blue line at the top right): the packages are the main site's. With one environment it has no Environments heading over it, and Publish environments shows only for more than one environment, as one has its own Publish
- Save in the user window keeps it where it was: scrolled as far down, with the sites filter and the sites and connections unfolded as they were
- A user given only some environments of a site, with Files or Terminal, reached the whole site's folder on the server (its main site and every environment in it): each folder now has a group of its own. The main site's group no longer reaches the environments' folders in it, an environment's group reaches only its own and passes through the site's folder, and SFTP mounts only the folders they were given. Groups given before are put right at the next sync. A user's shell holds only those folders too: with an environment alone, the site's folder in it holds only that environment's, so ls works there and shows nothing else, and a main site's shell hides the environments in it they were not given
- Delete everything shows a user only when they have the main site and every environment of it
- Settings, SQL Server: the sa password shows only while Microsoft SQL Server is here, the tools are called Microsoft SQL Server tools, and removing a server asks for DELETE as the other confirmations do. Remove connection stands at the bottom of its window, away from Save
- Usage leaves out a connection with no databases of its own
- A database's tables, folded out, show their rows and size as they are after a script ran in the query window, once it is closed (they did only after the page was loaded again)
- May add SQL connections says to which SQL Servers: Microsoft SQL Server, PostgreSQL or both, for a user and a template. The server refuses a connection to another, and the SQL Server page shows a user only the SQL Servers of their connections and those they may add to. Users given it before keep both
- A part a user has nothing in is not theirs: SQL Server with no connection and none they may add, or the Web Server with no site and none they may make, is turned off as the user is saved (the window says so), is not in their menu, and they do not start on it
- A job Harbor adds to Scheduled jobs (a backup, the log shrink) no longer says cron should have run it two weeks before it was added
- The file browser no longer hides a folder that holds only pictures or PDFs (an uploads folder) until Show all files is on, nor the pictures and PDFs in it: they can be shown, so they count
- On a phone nothing is wider than the screen any more: a card with buttons in its head (Usage alerts and others) puts them on a line of their own, a SQL login its buttons below its name and state, and the user editor's site list stays inside its frame
- A user, not an administrator, is never shown where a SQL backup lies on the server, whatever else they may: the Backups tab has no Server path for them, the server does not send it, and a backup's output does not name it
- Publish from your machine, for a user: Your computer and its two buttons on one line, without an empty half beside them

## [1.0.81] - 2026-11-24

### Bug fixes

- In Run custom script's menu a script's file stands under its name, never on top of it beside the pencil and the trash can

## [1.0.80] - 2026-11-24

### Features

- A custom script that ends with exit 10 keeps its window open with what it printed, shown as done: a script no longer has to fail to be read. exit 0 closes it by itself as before, and New script… says so at the top of a new script
- Snippets for a custom script in the editor: Keep the window open (exit 10 at the end, in place of an exit there), Stop at the first error (under the first line, once), a folder checked before it is used, list a folder, its size, delete empty folders, delete old files, and a heading in the output

### Bug fixes

- Run custom script's menu no longer jumps as the page scrolls: it moves with its button, and which way it opens (to the left when there is no room to the right, up when there is none below) is chosen once as it opens. A column that cut it off lets it show

## [1.0.79] - 2026-11-24

### Features

- Files shows pictures (JPG, PNG, GIF, WebP, AVIF, BMP, ICO) and PDFs in a window of their own, with Download, also on another server and on Windows. They are sent as they are and nothing of them runs; SVG and HTML, which could, are only downloaded

### Bug fixes

- Publish from your machine never offers a user SSH as root, which they never have: they publish with their publish token, and the dialog shows only their computer to choose
- Run custom script's menu stays inside the window: placed from its button, it was cut off at the right of a card or a column

## [1.0.78] - 2026-11-24

### Bug fixes

- An administrator saves a custom script also where its scripts folder is not root's yet: the script is root's, and the folder and the other scripts are left as they are until Make them root's… (saving refused before)
- The tests follow 1.0.77: the frozen remote status, and the helpers the admin tests lift

## [1.0.77] - 2026-11-24

### Features

- A user's access has a filter above the sites when there are many, and above the databases when Chosen ones lists many: it hides what does not match each word typed
- Change Sync setup is a permission of its own on a site: only a user given it sees Sync setup… and may save it (before, Sync data or Sync settings gave it). Users who should keep it must be given it
- A user never sees an environment's port or its server (login and address, also in the server icon's tip and the Files title), and sees its folder only with Files on it
- A user never reaches Harbor's own files where a site runs: vns-harbor.json (the site's token and login key for Harbor) and .harbor-published are not shown in Files and cannot be read, changed, made, renamed to or uploaded. Through SFTP and Terminal the site's group no longer reads vns-harbor.json: its ACL is taken off when it is written and at every users sync
- User templates are rules, not a copy of a user: what a new user may do on each site and SQL connection they are given (the actions, environments added later, which databases and how many they make), the parts, SFTP and the limits, never which sites or connections. They are made and changed under Settings, Users, Templates, in the user window; a new user starts from one, and each site or connection ticked for them gives what its rules say. Templates saved before keep what their sites and connections gave as rules
- The user window has Save, which keeps it open, and Save and close
- Custom scripts on environments: each environment has its own, in the scripts folder of its site folder (here, or on its Linux server), and Run custom script on its card runs them there as root, in its folder. An administrator makes one with New script… in that menu, changes it with the pencil beside it, in the editor (where Rename… gives it another name), and deletes it with the trash can (its name typed to confirm); it is saved as root's, where only root may write. A script whose folder someone other than root can change is not run: the menu says so to an administrator, who checks the scripts and makes them root's with Make them root's…. A user with Run custom scripts on the environment runs them
- Temporary addresses: Settings, General lists domains whose every name points to this server (a wildcard DNS record, checked when one is added). New site shows a chip for each under the binding: one click gives the site a name under it, made from the folder name (shop-example-com.example.net), so a site can be made, also with HTTPS, before its own domain points here. Change bindings moves it to its own domain later. Change bindings offers a temporary address too, for the site and its environments on this server (made from the site's name, and the environment's)
- What a user may do stands in groups: running and logs, publishing and syncing, files and what runs in them, setup; and on SQL Server, working in a database before making and removing them

### Bug fixes

- Set up with HTTPS is shown only when the binding points here (New site, Set up site), instead of greyed out, and Use a temporary address only when the binding is checked and does not point here: the DNS card says that the site runs on HTTP until then, and Issue certificate gives it one later
- A user is asked for a binding when they make a site or change its binding: an empty one (a site for any name) is the server's, an administrator's to give, and a user is never told of another site that has it
- The filters above the sites (All, With environments, Umbraco, …) work for a user: a click was undone at once, as a user's header had no search. A user has the site search too, and an administrator who takes the search out of their header keeps the filters

## [1.0.76] - 2026-11-24

### Features

- A card's state (On, Found, Running, Set up) stands level with its buttons wherever the card is
- A user's access can be saved as a template (Save as template), and a new user starts from one with a click under Start from: their sites, SFTP, SQL Server and limits, never their name or password. A template is deleted from there
- Usage shows each site's kind beside its name (HTML, Python, C# / .NET, Umbraco), as its card on Web Server does. Each part has its total large and, as Apple shows storage, a stripe in groups (sites by kind, the five biggest databases each, the rest as Other) with what each colour is and its share under it; each line its size, its share in per cent and a stripe of it, lit under the pointer. From 1000 MB a size is shown in GB

## [1.0.75] - 2026-11-24

### Features

- The logo leads from Settings to the start page, and Settings has no Refresh button: the part open is read again when clicked in the menu (1.0.74)

## [1.0.74] - 2026-11-24

### Features

- The logo leads from Settings to the start page (Web Server, or SQL Server for one who starts there); elsewhere it does as before
- Settings has no Refresh button: each part is read as it opens, and the part open is read again when it is clicked in the menu

## [1.0.73] - 2026-11-24

### Other

- Test: the header's addresses test follows the choice to turn them off in Top menu, so CI passes again (1.0.73)

## [1.0.72] - 2026-11-24

### Features

- Settings has Usage with every site and database, who made it and its limit (each site and database its own), deleting a user can take their sites and databases with them, the header's parts can be turned off, and the README shows SQL Server and Usage (1.0.71)

## [1.0.71] - 2026-11-24

### Features

- Settings has Usage: every site and every database on each connection, biggest first, with who made it and its limit (red past it), measured as it opens. A name opens the site, or the SQL page on its connection; a user opens their access and limits at the size of what was clicked, its card folded out and the field lit and ready. The usage alerts moved there from General
- Deleting a user who made sites or databases asks whether those go with them, each by choice and named, and deletes them as one task with a step each
- Delete database asks with cards, the logins that go with it named (those used by it alone) and its backup files
- The SQL connection is a card as the others: its icon, where it goes (login @ host:port) under the choice, Edit as an amber pencil and Add connection as a green plus
- Top menu has Header shows: the site search, the server's IP addresses, Files and Terminal in the header, each on or off by each administrator for themselves (open terminals show Terminal anyway)
- A site opened from Settings or the SQL page leads back there (Back to Usage, say), not to All sites, also after a reload
- Only their own on a user's SQL connection ticks every action, as what they make is theirs; each can still be taken off
- A user changed or deleted from Usage shows in it at once
- A user's window has Web Server, SFTP and SQL Server as a part each, framed in its own colour with its switch at the top; SFTP is its own part while the Web Server is theirs, and its SSH keys field no longer resizes
- Create database's Also make a login for it is a card as the other choices, and once a user has made as many databases as they may, Create database goes as the SQL page shows again
- A database a user made can have its own size as well, on its connection under the user, bigger or smaller than every database there; empty, it takes that one
- A site a user made can have its own size, bigger or smaller than the one every site of theirs gets; empty, it takes that one (named in the field). Usage, the warning and the alerts go by it
- A column's type in the table designer is chosen in a dropdown of the page's own (the one chosen ticked, arrows, Enter, Escape and a letter to jump)
- The Logins tab is there as the SQL page opens, its logins read beside the databases with a spinner until they come
- Delete database and Delete user look as every other confirmation that deletes: a red title, no banner, and Delete grey and off until the name is typed as it is, then red; the name to type copies when clicked
- The SQL connection's window has its buttons on one row: Cancel, then Remove, Test connection and Save, each with its icon
- What changed under Updates shows the release notes since the version here in a window, with every change on GitHub a link away

## [1.0.70] - 2026-11-24

### Features

- Settings is a page of its own, beside Web Server and SQL Server (for administrators), opening on General; its menu is Harbor, Servers, This server and Software, with SSH and Samba as one part, Access: SSH and Samba side by side, and Samba's shares and users as lines in two cards beside each other, in place of dialogs opened one from another: a side menu with each tool as a part of its own (SQL Server, .NET, Node.js, SSH, Samba), then Scheduled jobs, Settings, Servers and Users (#server/sql, #server/jobs, …). On a phone the menu is a row above the part
- Users are cards, three beside each other with what each may reach, and a dashed card after them adds one
- The tools are cards, three beside each other with their buttons at the bottom: SQL Server, SQL tools and the sa password a card each, .NET a card each version, Samba a card for itself and, while it is on, each share and each user under their headings (and dashed cards to add a version, a share or a user)
- The backups are in Scheduled jobs: once SQL Server and its tools are here, the backup and the log shrink are each suggested while it is not in cron, and added with a click (harbor server cron on --job); removed, it is suggested again
- Settings are cards too, saved as they are changed: the top menu and an administrator's own start page in one, the public address as it is found (set by hand in a dialog, only where it cannot be), and the keep-alive with Turn on or off and its interval
- Tools, Servers and Users are no longer in the menus; Preferences, the start page, is in the menu only for a user who is not an administrator and has both Web Server and SQL Server
- A job is added or changed in a dialog of its own
- The top menu and start page are a part of Settings of their own (Top menu); General has the public address and the mail server beside each other, keep-alive under them
- Admin site is in the Settings menu under Harbor, no longer in the Tools menu: its page (#admin-site) belongs to Settings, which the top menu shows and its back link leads to
- Windows is a part of Settings under Harbor (Import sites and Copy sites as cards, while there is a Windows server or environment), no longer in the Tools menu
- The admin site's page is shown in Settings, to the right of its menu, with Admin site chosen there
- The Tools button is gone: Processes (while something runs), Files and Terminal are one group at the top, by the account (Terminal opens the terminals open, or a new shell when there are none; + in the terminals' bar opens another), and Updates is a part of Settings under Harbor (the version here, Check for updates, the update with what changed, and Roll back). The version is shown beside the server's name at the top, with Update available beside it when there is one
- Apache is a part of Settings under This server (its config, a test of it, its error logs and a restart, a card each), no longer in the Tools menu
- A Samba share's folder can be chosen with Browse…, through the server's folders
- Keep-alive keeps a log of what is wrong with the sites and environments: not answering, a certificate error, a certificate that expires within 14 days, a service that has failed, and a site stopped while it is live (visitors see the page that says it is updating). Log shows what is wrong now and what broke and was solved lately. The card says when it ran last and runs next
- Test run in the email report's dialog checks every site now and mails a test report to the addresses typed there, shown as it is sent, before anything is saved; Send test in the mail server's dialog tries what is typed there the same way
- Keep-alive's email report: to one address or more, when something breaks (and when it works again), once a day, or both, about the checks chosen. It goes through Harbor's mail server, set up under General for all the mail Harbor sends (SMTP with STARTTLS, SSL or none, its password kept for root only), with Send test
- The page is called Settings in the top menu, with a gear, and its own settings part General; the quick menu of Shell, files, Apache and updates is called Tools, with a terminal icon
- Servers: three beside each other, with a dashed card after them that adds one; another Harbor server has Open admin, its own admin in a new tab
- Settings: what is in the top menu beside Server, one choice of four: Automatic (Web Server while there are sites here, SQL Server while it or the SQL tools are installed here, or there is a SQL connection), both, Web Server only or SQL Server only. The admin opens on the one there is

- SQL Server: tables are made and changed as in Management Studio. New table and Design open a designer with a line per column: its name, a SQL Server type (nvarchar, decimal, datetime2 …) with its length, precision or scale, NULL, a default (a value, or GETDATE(), NEWID() and the like), identity and the primary key. Review SQL shows the SQL it makes (one transaction: renames, retyping, defaults, columns added and dropped, the key moved), and Run runs it. A table's rows open with Select top 1000, and a table is renamed in the designer or dropped (its name typed to confirm). Users are given this as Create and change tables
- SQL Server: the server's logins are a panel of their own, for administrators: a login is added with its password and the databases it may use with their roles (owner, datareader, datawriter, ddladmin, backupoperator), and its databases and roles changed, its password changed, locked and let in again, or deleted (with its user in each database). Its password needs 6 characters: the logins made here are not held to SQL Server's password policy. sa and the connection's own login are left alone
- A password typed in a dialog reaches the server again: the field shows only dots, and the forms sent those dots, so a SQL connection to another server was refused with the right password typed (since 1.0.45, seen now that a connection is tried before it is saved). The eye beside it shows the password itself
- A new table's schema is chosen among the database's own schemas (dbo first) in place of a text field, and Add a column has room under it
- SQL Server's own databases (master, model, msdb, tempdb) are read only in the table list: their tables can be read, not designed, dropped or added to, and the server refuses it too
- A login's whole line opens its databases and roles
- Usage limits: a user who may make sites can be given how many they may make and how big each may grow, and each SQL connection where they may create or copy databases the same of its databases. How many is held when they make, copy or restore to a new one, and New site, Create database and Copy are not shown once they have made as many as they may. Once an hour Harbor measures each site and database a user made, and Usage alerts under Settings, General mails the recipients set there when one grows past its limit, and when it is under again; Check now measures at once and shows every site and database the users made, by user, beside its limit, with what is over in red
- A user past a limit sees a red warning across the top, of the sites on Web Server and of the databases on SQL Server, with what is over and by how much, and See usage; the hourly check runs while a user has a size limit, also with the alerts off. The alert mail lists, under what changed, every site and database the users made with its size and limit
- Usage in the user menu shows a user what they have made and how big each is, beside their limits, as meters (amber near a limit, red past it); an administrator sees the same with Usage on the user's card under Users
- The header's Terminal button is not shown to a user for a moment while the page loads
- Empty lists of databases and logins show a big icon, what goes there and the button that makes the first; their tab counts only the user's own databases
- The SQL page loads with a spinner in the connection's box (and in a database's tables), with no line that pushes the page; Edit connection, Create database and Backup all show only as they will stay, and one connection there is nothing to choose or change on has no box at all, its name by the heading
- A user who is not an administrator sees only the logins of their own databases and those they made, never sa or a sysadmin
- A user's SQL connection gives every database, only their own (those they make, copy or restore to, also before they have made one, with Create databases) or chosen ones, as segments
- Users can be given Logins (create and change them) on a SQL connection: they see the Logins of their own databases, and may change a login only when it reaches none other and is not a sysadmin
- A database's tables folded out under it no longer light up all at once under the pointer
- Logins show a sysadmin as one (every database, in place of the databases whose dbo it happens to be), with a button that takes sysadmin away. A user of a login's name left without it (a database from another server) is shown, and a button links it to the login
- Create database makes a login of its own that owns it, as harbor sql create does (a chip turns it off); a new login's password needs 6 characters, as elsewhere
- The SQL page keeps the connection chosen last, also after a reload, and shows its databases, backups and logins one at a time under tabs with their counts, the one chosen kept. Add connection takes Refresh's place beside the connection, and Add login sits in the Logins header as Create database does in Databases'
- Query sends a typed script to SQL Server only as hex run by sp_executesql: sqlcmd's own commands in it ran (!! ran a shell command as root on the admin server, :r read a file)
- A user who is not an administrator is kept to the database a query is run on: the script runs as its dbo, which cannot revert, so other databases and the server are out of reach; SQL Server's own and TRUSTWORTHY databases are refused them
- A refused SQL login says which password it tried (typed, saved or Harbor's own sa), its length and whether it begins or ends with a blank, without showing it
- A query's columns fit what they hold: ids, GUIDs, numbers and dates are as wide as their values, and text such as a name takes the rest, also while its values are short. The SQL connection's password fields have an eye that shows what is in them
- Query has Snippets: the T-SQL most often written (select, insert, update, delete, count, find, a transaction, create a table, add a column, an index, table sizes, who is connected …), put in at the cursor with the table it was opened on. A change made in a table's rows shows its rows again under it
- Add SQL connection has Test connection, which tries what is typed without saving it, and Save says it is trying to log in while it does, and why not under the fields when it cannot
- The screenshots in the README show the new layout

### Fixes

- The name and the server at the top no longer wrap when the top is full: Files and Terminal show their icons alone below 1400 pixels
- A Samba password needs 6 characters, not 8
- The email report tells of what was wrong before it took it in (turned on, or a check chosen later), once: it told only of what changed after
- A SQL connection is tried before it is saved, and one that cannot log in is not kept (a wrong sa password was saved, and every action then failed with Login failed for user 'sa'). For sa on this server there is no password field: Harbor's own sa password is used (a browser filled the field with another saved password, and the login failed)
- A scheduled job's row no longer jumps when its log is opened, and the log opens once it is read, at its own height
- Add job keeps Cancel and Add job at the bottom while the form scrolls (Browse… open, say)
- Cards to choose from (Linux or Windows in Add server, and the like) share the dialog's full width
- Add server opened for one kind (a Windows server from Import from Windows, a Linux server's card) offers only that kind, and says which in its title
- The dashed card that adds the first server wraps its text, which ran out of the card
- A server's admin site is told from a Python site, which also runs from its app folder: Servers named a Python site as the admin of a server that had one
- Opening the Server page no longer shows the page's own loading under the part's

## [1.0.69] - 2026-11-24

### Features

- Servers with no other server yet: a dashed card beside this server's adds the first one, in place of a line of text, and Add server comes in the toolbar once there is one
- SQL Server: each database and the latest backup of each have a small icon by their name, and a backup's older ones fold out under it with Older (and their count) in its row, in place of a line under each
- A SQL action (create, back up, delete…) shows its steps, Connect and the work, and when no SQL Server answers or the login is refused, says so in plain words

### Fixes

- The admin's SQL connections to SQL Server here as sa get the new sa password when SQL Server is installed or its sa password changed: they kept their own copy, and SQL Server refused it
- Removing the SQL tools removes the SQL connections too, as none of them works without sqlcmd (the dialog says so)
- Install SQL Server offers to install the SQL tools, and Remove SQL Server to remove them, only when that is not already so

## [1.0.68] - 2026-11-24

### Features

- A scheduled job's log shows acme.sh's certificate runs as cards too, one per run with when it started, and its lines with the time only

### Fixes

- Issue certificate: the button takes the focus once the DNS check has found that the names point here, so Enter issues the certificate (it was disabled while DNS was checked, and lost the focus the dialog gave it)
- The SQL backup's log no longer starts each run with "Ensure SQL Server can read and overwrite backup files" before the run's time, which came out as a card of its own: the job makes the backup folder SQL Server's without saying so, as it always has
- The tests of an environment's binding compare its script without acme.sh's folders, as the other tests of the frozen scripts do (they failed in 1.0.67)

## [1.0.67] - 2026-11-24

### Fixes

- Certificates are renewed: Harbor ran acme.sh without the folders `harbor server init` installed it with, so acme.sh kept each certificate it issued in /root/.acme.sh, where its cron job never looks ("is not an issued domain, skipping"), and none was renewed. Every acme.sh call now names those folders, and the update moves the certificates kept in /root/.acme.sh to where the cron job renews them (`harbor server adopt-certificates`, `--dry-run` tells what it would do). Only certificates for names a site on the server answers to are moved: another server's, left in a server made from a copy of it, stays. One installed that acme.sh knows nowhere is named, to be issued again
- Changing the binding of an HTTPS site whose old binding was its name no longer deletes the new certificate just installed for it, and Issue certificate on a site with HTTPS no longer deletes the certificate its config serves (acme.sh then refused to issue)
- Reissue certificate installs the certificate where the site's config reads it, so each renewal reloads Apache

## [1.0.66] - 2026-11-23

### Features

- Scheduled jobs are listed by name, A to Z (their label, or Harbor's name for its own), whatever order root's crontab has them in

### Fixes

- The output buttons of a scheduled job no longer change on hover when disabled, as no button in the admin does (the test for it failed in 1.0.65)

## [1.0.65] - 2026-11-23

### Features

- Scheduled jobs: the command and where its output goes are one box, with Browse… and two buttons under it: Keep in a log (`>> /var/log/<program>.log 2>&1`, or the log it has already) and Discard (`> /dev/null 2>&1`), and a line saying where the output goes
- Scheduled jobs: a job's log says when cron runs it next, and when it was last run with Run and how it ended

### Fixes

- Scheduled jobs: a job cron has not run says why: not yet since its command was saved (cron's journal knows a changed command only from its next run), or that it should have run at a time that came and went, in place of "Not run in the last 14 days" for a job that runs every day
- Server tools: Backups shows the backup and log shrink jobs by their label and schedule as root's crontab has them, not always every 4 hours
- Scheduled jobs: while a job is edited, the form fills the window with its own Cancel and Save, without Refresh and Close under it
- Scheduled jobs: the job form has room at its top, a long command wraps instead of hiding its end, Browse… no longer looks chosen, and the common schedules have short names that fit on one line

## [1.0.64] - 2026-11-23

### Features

- Scheduled jobs: the form to add or edit a job is laid out anew, with its schedule in words under When and the common schedules as chips of their own

### Fixes

- Scheduled jobs: Esc in the form to add or edit a job goes back to the jobs instead of closing the window

## [1.0.63] - 2026-11-23

### Features

- Scheduled jobs: Run runs a job now, as cron runs it (as root, with cron's few variables and the crontab's own), in the task window, and then shows its log, so a job can be tried before it runs on its own
- Scheduled jobs: a job's log shows each run as a card of its own with the time it started, red where a line looks like an error, when the job starts its output with a line such as `----- 23.11.2026 20:00 -----` (Harbor's backup and log shrink, and scripts made like them)

## [1.0.62] - 2026-11-23

### Features

- The backup and log shrink jobs write a table of what they did (each database with its backup's size, time and speed, or its log before and after), in place of SQL Server's lines for every file. An error is still written as SQL Server gives it, below what was done before it
- Scheduled jobs: a job can have a label of its own, kept as a comment line above it in root's crontab, and shown as the job's title with the schedule under it. The backup and log shrink jobs are named Backup and Log shrink until given another
- Scheduled jobs: Clear log in a job's log empties the file the job writes its output to

### Fixes

- The log shrink no longer says all logs were shrunk when sqlcmd could not be run

## [1.0.61] - 2026-11-23

### Features

- Logs show a request the web server turned away before any site saw it (Apache's AH10244 and AH00126, gunicorn's 'Invalid request'), as bots trying `../../etc/passwd` or `/.env` make, as Blocked and not as an error or a warning, with a filter of its own

## [1.0.60] - 2026-11-20

### Features

- Sync settings to several environments syncs up to 4 at once, each in a lane of its own in the window, in the order the site's page lists them (environment, then binding). Inside Multi action, and within a data sync, still one at a time

## [1.0.59] - 2026-11-20

### Fixes

- Sync setup offers Import at startup only to a site that receives settings or data; for one that receives nothing it is not shown, and its appsettings.json is left as it is

## [1.0.58] - 2026-11-20

### Features

- Sync settings restarts an environment set to Import at startup, so uSync imports the settings it got; others are left running. A data sync still restarts its destination once, after the data
- Sync setup has Import at startup: saving sets uSync's ImportAtStartup in the site's appsettings.json (Settings, or None when off). A site that receives data imports all, as before

## [1.0.57] - 2026-11-20

### Fixes

- Sync settings… chooses no destination when there are several, and its steps name each site: Sync settings to help.kikayo.dk (Production)

### Other

- Test: a skipped environment is named by its address and environment, as the sync's steps name it

## [1.0.56] - 2026-11-20

### Fixes

- Browse… in Scheduled jobs opens the folder of the file the job runs, also when it is quoted ("/etc/acmesh"/acme.sh), instead of failing on a later path such as /dev/null
- A share's name may start with a slash, so [/] can be made and saved
- A share's Name says why it was refused (it starts with a letter or digit) instead of the browser's 'Use the requested format'

## [1.0.55] - 2026-11-20

### Fixes

- The admin lets a share's name have a slash too, by Samba's own rule, so Add share no longer stops at 'Give the share a name and a full folder path'

## [1.0.54] - 2026-11-20

### Fixes

- A Samba share's name may have a slash, as the root share an older server made ([test-01/]), so it can be saved again

## [1.0.53] - 2026-11-20

### Fixes

- An environment that proxies to localhost gets the main site's Rewrite snippets, no longer the warning that it has no ProxyPass /

## [1.0.52] - 2026-11-20

### Fixes

- The packages card's Check stands at the right of its head, as Publish all on the main site's card, and Add is at the left with Remove at the right

## [1.0.51] - 2026-11-20

### Fixes

- A site's publish deletes what its build no longer has, so a removed package's DLL and App_Plugins no longer stop the site
- The VNS.Harbor dashboard manifest carries version 18.3.2.3 too, as the package does

## [1.0.50] - 2026-11-20

### Features

- The VNS.Harbor package links to its GitHub repository, and Pack Nuget puts it in nuget/artifacts (VNS.Harbor 18.3.2.3)

### Fixes

- Remove package scrolls only the list, so its top is no longer cut off under the filter

## [1.0.49] - 2026-11-19

### Features

- Multi action marks the step a site's warning came in, with the warning under it, not a green tick
- The VNS Harbor Sync dashboard follows the backoffice language, Danish or English (VNS.Harbor 18.3.2.1)

### Fixes

- Multi action Publish all publishes the main site of a site without environments, instead of skipping it
- The dashboard's sync lines stay inside the card: Ikke ajour in Danish, the kinds in one column (VNS.Harbor 18.3.2.2)

## [1.0.48] - 2026-11-19

### Features

- Rewrite to domain can be permanent or temporary, and says it always goes to https
- Admin access can answer others with 404 or a redirect, not only 403
- Allowed IPs can close the whole site, and less space around your address
- Your own address added with a click in the Allowed IPs snippet
- General appsettings snippets for sites that are not Umbraco
- Umbraco filter splits into major versions, and what needs attention comes first on a phone

### Fixes

- A site that gets HTTPS later logs to -443-error.log, not to port 80's log
- The Rewrite snippet writes a ProxyPass, as the site's own robots.txt and sitemap.xml are
- Redirect to suggests no / when the whole site is closed
- Allowed IPs suggests only umbraco for an Umbraco site; app_plugins can break Umbraco Forms
- Snippets suggest Umbraco's paths for Umbraco sites only
- Allowed IPs for the whole site with 403 or 404 no longer asks for a redirect address
- Umbraco setting snippets only for an Umbraco site's appsettings.json

### Other

- Style: a snippet without fields has no empty space, and says what it does
- Style: even space between the fields of a snippet
- Style: every snippet choice has a line under it, centred
- Style: snippet choices as segments, not dropdowns
- Style: what others get in admin access as segments, not a half-width select

## [1.0.47] - 2026-11-18

### Fixes

- A new Umbraco 18+ site takes uploads up to 200 MB (Umbraco's own limit is about 28 MB) and resizes images to at most 5000 × 5000. Sites there already are not changed: Edit appsettings.json has both as snippets
- Edit appsettings.json has snippets of Umbraco's settings, as Edit config has its rules: larger uploads (200 MB), image size limits, image cache, image memory pool, image URL signing (HMAC), content version cleanup, unattended upgrades, production runtime mode, stronger passwords, email (SMTP), no trailing slash, the Content Delivery API and less logging. Each is merged into the file where it belongs, after it says what it sets; chosen site by site, saved by hand
- Harbor no longer gives Umbraco 18+ sites an image signing key, and takes off the one 1.0.46 gave them (by the update, and as a site is published): with it, Umbraco answered 400 to an image URL a site makes by hand (media.Url() + "?width=400"), and those images broke. A site that wants the key sets it itself and makes its image URLs with GetCropUrl
- Update SQL Server no longer restarts SQL Server after the package: the package starts it, and a restart while it upgraded its databases hung for up to 30 minutes. It waits until SQL Server lets logins in instead

## [1.0.46] - 2026-11-18

### Fixes

- Umbraco 18+ sites get an image signing key, and sites no longer say what they run in their Server header (1.0.45)

## [1.0.45] - 2026-11-18

### Fixes

- Signing in no longer fails with "Invalid CSRF token" when the sign-in page was left open past the session's idle timeout, or another tab signed in meanwhile. A request from a session that has run out goes to the sign-in page instead of the same error
- In the list of environments on a site's page, a row has its Frontend and Backend; Publish and the ⋯ menu are gone, as the row unfolds to all its buttons
- A phone has Clear logs, Check service, Issue certificate and Change environment on an environment's card
- A phone can add and remove packages on a site's page (Add and Remove beside Check). There the packages are folded: their head unfolds them, with an arrow at its right
- A phone always shows the list of sites and the list of a site's environments: it has no buttons to choose cards. The desktop's choice is kept
- A phone has Publish environments, Sync data… and Sync settings… above the environments, side by side under the title. A phone has no filter of the environments. Delete site and Delete everything are not on a phone
- On a phone, a site's name has a line of its own at the top of its page, with its badges and Publish all below it, as for a long name
- Server tools fit a phone: a tool's name and state on a line, its buttons across the line below; a row's description is below its name and buttons instead of squeezed between them
- Scheduled jobs: Browse… beside the command chooses the file a job runs from the server's folders. The command runs it (by bash or python3 when it may not be run itself) and keeps its output in /var/log/<name>.log
- Making a C# or Umbraco site installs the .NET it needs first when the server does not have it (as .NET 10 for Umbraco 18 after it was removed in Server tools): it stopped with "Umbraco.Templates@18.3.2 is not supported" and a half made site
- Who can reach the admin site, asked when it is installed, can be changed: Who can reach it… on the admin site's page (harbor admin access). Everywhere, or some IP addresses and ranges; it shows your address now, and a list without it is refused unless you tick that it locks you out. Apache checks the change before it is used
- SSH in Server tools: how root may log in over SSH, with a password or a key, a key only, or not at all (harbor server ssh-root). sshd checks the change before it is used, and one it refuses is taken back
- A share's dialog in Server tools: its name and folder side by side, how its files are written as three choices in a row, Read only, Hidden and No login as three cards, and who may log in as chips. A password and its repeat stand side by side
- Samba users in Server tools: Add user… makes a login for the shares alone (its Linux user without a shell or a home), with New password… and Delete on each; each share has Who may log in. The first user besides root closes every share any login could reach to root, so a new user reaches nothing until a share lets it in
- Samba is in Server tools: Share the server… installs Samba, shares the whole server as root and gives root a Samba password. Its shares are listed, with Edit… and Delete on each and Add share… (a folder, read only or not, the user its files are written as, hidden, no login); testparm checks a change before it is used. New password…, and Turn off / Turn on Samba without touching its shares. The address is the server's own name. harbor server init no longer asks about it (harbor server samba)
- harbor server init installs no .NET: the first site that needs it, or Add version… in Server tools, installs it, and with the first one /usr/bin/dotnet, DOTNET_ROOT, dotnet-outdated and the VNS templates
- The newest .NET can be removed when no site uses it (as 10.0 on a server whose sites all run 8.0). The newest host stays, so the other versions keep running. Only the last version stays always
- Server tools say what uses .NET and Node.js: each .NET version and Node.js has Used by N, which unfolds the sites (by their project, what they publish, a package.json or a service). A .NET version a site uses cannot be removed: its button says by whom. Change version… on Node.js shows the sites that use it, and which of them want another version than the chosen one (engines in their package.json)
- Change version… on Node.js goes down a version too (24 to 22): it stopped with "Node.js 22 was not installed", as apt does not go down by itself. Its dialog says the installed version is replaced, and chooses no version for you
- The log shrink leaves a log that is already at its smallest (two virtual log files) alone: it wrote "Cannot shrink log file 2 (…) because total number of logical log files cannot be fewer than 2" for every database every four hours, and switched their recovery model for nothing. It finds a database's log by its type, not by a name ending in _log
- Scheduled jobs: Log on each job shows when cron last ran it (the last 14 days), the end of its output (its log file, or the journal for | logger -t) and the lines that look like errors
- Browse… in Scheduled jobs shows only what a job can run: folders, programs and scripts (sh, py, js, php, pl)
- The Server menu is shorter, in groups without titles: Shell (was Server shell) and Files (/); Tools… (was Server tools…) and Servers…; Apache and Windows; Admin site; Windows (Copy sites…, Import sites…) and Apache (Edit conf, Test config, Error logs, Restart) fold out with their items under them, and are folded each time it opens. It keeps its width as they fold out. Edit conf opens apache2.conf in the editor, and Save tests it before Apache reloads. Admin app log is gone from it: it is Logs on the admin site's page
- Add environment on another Linux server: where the server has a wildcard on one of its domains (a made-up name under it resolves to its public address, as *.kikayo.dk), the suggested folder and binding go under it: umb18.linux-01.vns.dk on kikayo is umb18.kikayo.dk
- Add environment on another Linux server: the suggested folder and binding follow the server chosen where they hold this server's name (umb18.linux-01.vns.dk on linux-02 is umb18.linux-02.vns.dk), what was typed stays; DNS is checked against that server, also with HTTPS off, and HTTPS is a choice only once the binding points there, as in New site
- A dialog that needs another server (Add environment, Copy site, Import and Copy from Windows) shows the servers as cards, the chosen one with a tick, and a dashed Add server card that adds one there and chooses it. Import from Windows reads the sites at once, and again when another server is chosen: Show the sites is gone
- Another server is always one in Servers: Add environment offers a Linux or Windows server only when Servers has one, and Copy site another server likewise; the address and login are no longer typed in those dialogs. Without one, its card stays as a dashed card, Add one in Servers first, which opens Add server for that kind over the dialog; once it is added, the dialog chooses it. The admin site refuses a new environment on a server not in Servers too
- Windows in the Server menu shows only where there is Windows: Copy sites… when a site has an environment on Windows, Import sites… when a Windows server is kept in Servers (Add server, Windows). Import uses that server's share and login, no longer one typed in its dialog
- Server tools comes back where it was scrolled to after an action, and keeps its place when it is drawn again
- While the admin site starts (after an update), a request says so ("The admin site is starting. Try again in a moment.") instead of Service Unavailable
- The browser no longer offers to save the passwords typed in Harbor's dialogs (SSH, Samba, sa, Windows shares), Safari too: the field holds only dots and Harbor keeps what is typed in it, so there is no password in it to save (also not as the page is reloaded); such a dialog's form is run in place, not sent the browser's way, and password managers are told to keep out. A browser that cannot show dots in a text field keeps a password field. The sign-in page is as it was
- Server tools says whether there is an update: SQL Server, the SQL tools and Node.js as apt has them, each .NET version from Microsoft's release list (kept six hours). Update to <version> where there is one, Up to date where there is none, and the plain Update button where it cannot be told
- Servers shows Linux and Windows apart, each under a heading with its count, this server first
- Waiting for a server (Server tools, Servers, Scheduled jobs and a job's log, the sites on a Windows server) shows a turning ring
- New site and Set up site… start with Set up with HTTPS off: it is chosen, not taken for granted. Add environment follows the main site as before. In those dialogs and Add environment, the DNS check stands above the HTTPS choice: whether the name points here first
- Remove server does not uninstall Harbor where it is used: a server with sites of its own (not only environments managed from another server, nor the admin), or one an SQL connection here reaches. The dialog says why, and harbor servers remove refuses
- The update puts every server an environment runs on in Servers where it is not (an environment made by an older release, or before a server had to be chosen from Servers): a Linux one by its own hostname, a Windows one with its environment's share and login. Nothing is done on those servers (harbor servers adopt)
- A server in Servers (Linux or Windows) stays while an environment here runs on it: Remove… shows those environments, each opening its site's page to move or remove it, and Remove server is off until there are none; harbor servers remove refuses too
- Remove server always takes Harbor's key off the server, so this server cannot log in there unseen afterwards: no longer an option. Not while an environment of a site here runs there (it publishes and syncs with the key), nor when it does not answer; the dialog and the task say so
- Publish all (C# sites), Update Python packages, Set up site… and Move under main site are at the right of the main site's card head, as Who can reach it… on the admin site's, no longer beside the site's name
- Update Python packages updates a package pinned with == in requirements.txt too (moved to its latest version there, said first): pip --upgrade kept it where it was, so the update did nothing and the button stayed. Without pip's cache warning
- Move under main site shows the site and its main site side by side, the main sites as cards, and what it means in three points
- Sites no longer say what they run in their Server header (it said Kestrel): Apache takes off the one a site sends, and says only "Apache". An Umbraco 18+ site gets an image signing key of its own (Umbraco:CMS:Imaging:HMACSecretKey, kept for root only), so Umbraco's security check no longer asks for one: in a drop-in of its service, so a publish keeps it, set by the update and when a site is made, set up, published or receives a build. Not restarted by the update: it counts from the next start
- Nothing disabled reacts to the pointer any more: a disabled button, or a card that cannot be chosen (as Content and Media in Sync setup… when the site does not receive), had a hover effect
- The button that opens an environment says Frontend. A site with more environments of the same kind (subsites, each in its own folder) shows a small label with each one's folder on the overview, so they can be told apart
- In the list of sites on a phone, an environment's buttons no longer run off the row: a site looks as its card, each environment on two lines: its lock, badge and folder on the first, its state at the left of the second and its links at the right. On a site's page, a row's lock stands before its name; a narrow screen has the name and the environment's badge on the first line, the state and the links on the second

## [1.0.44] - 2026-11-18

### Fixes

- A multi sync from the overview names who started it in the sync history (and the dashboard in Umbraco), as a sync from an environment's card does: it had no name

## [1.0.43] - 2026-11-18

### Fixes

- A phone has the sync buttons on an environment's card (Sync setup…, Sync data…, Sync settings…), beside Publish, Start, Stop, Restart and Logs
- On a phone, the Deploy row no longer touches the line above the Site row when the rows between them are hidden
- The sync dialog fits a phone: Recent syncs is a short block per sync instead of a wide table, and a destination's name wraps before "Nothing to sync" or the check mark instead of running under it

## [1.0.42] - 2026-11-18

### Changes

- Every action shows all its steps from the start, in the order it takes them: those still to come are greyed, so you see how far it is and what is left. A step it does not get to (it failed before, or a site it was for is gone) is shown as not taken. Steps that only show once it runs (a Python site's packages, say) come in where they belong. Create, setup and publish have new steps of their own: setting up Apache and starting the service, cleaning up, starting the site and checking that it runs
- A new Umbraco site is offered the newest Umbraco 18 on nuget.org (18.3.2 now), not the version Harbor was released with. It is asked in the background and kept an hour; without nuget.org it is the known version. A new major version (19) stays a choice of its own, as the templates and the VNS.Harbor package follow 18
- A new server can be shared over Samba: harbor server init (which the install runs) asks, and when wanted installs Samba and shares / as root under the server's short name (linux-03 on linux-03.vns.dk), for root with a Samba password the install asks for. Without a terminal it says how to set it later (smbpasswd -a root). A share there already, and a password root has, stay as they are

## [1.0.41] - 2026-11-17

### Fixes

- Move out… has a colour and an icon of its own, as the other buttons: it no longer fades into the page
- Backoffice login is offered only on an Umbraco site of 18.3.1 or later, which the VNS.Harbor package needs, or one that has the package already: an older site (such as Umbraco 13) had the button

## [1.0.40] - 2026-11-17

### Fixes

- The publish script reaches the server over SSH by its internal address, as Harbor knows its own addresses (SSH is usually open only inside), not by the public name of its admin; SERVER still gives another. The publish token goes to the admin over HTTPS as before

## [1.0.39] - 2026-11-17

### Fixes

- A publish from a machine leaves what Python writes as it runs alone (__pycache__, *.pyc): the first publish to a Python site stopped on it, as a file the site has and the build does not
- The SSH server and port in the publish script can be given when it runs (SERVER=root@linux-01 ./publish-harbor.sh), for a server whose SSH is not open on its public name. A publish token needs no SSH

## [1.0.38] - 2026-11-17

### Fixes

- The publish script of a Python site finds the folder to send: app when the project has app/app.py, else the project's own folder when app.py is there (it failed with tar: could not chdir to 'app'). SOURCE names another, and without an app.py it says so

## [1.0.37] - 2026-11-17

### Fixes

- The first publish from a machine to a site that has files the publish would delete stops, and names them, until the site has a choice of what it keeps (KEEP=(/wwwroot/), or KEEP=(none) to let them go): a site's own files are not deleted by mistake
- The scripts a publish from a machine sends are kept where only root can write (/var/lib/harbor/sites/<site>/scripts), not in the site's folder, which its app user owns. A script it no longer sends is removed; one written on the server, there or in the site's scripts folder, stays
- The admin runs a site's script only when it and its folder are root's and only root can write them: the app user of a site that runs from its own folder could otherwise swap in a scripts folder of its own and have it run as root. Setup keeps a site's scripts folder root's
- The copy for harbor site rollback is made only when the publish before worked, and a failed publish is kept as failed: after two failures in a row, rollback still goes back to the last one that ran
- A new publish token is saved with a command for the computer chosen: Command Prompt on Windows (in %USERPROFILE%\.config\vns-harbor, where the .cmd script looks), not the macOS/Linux command. The new token stays shown while the dialog is open, also when another computer is chosen

## [1.0.36] - 2026-11-17

### Features

- Publish from your machine without SSH: a publish token of your own, made, shown once and removed in the Publish from your machine dialog (only its fingerprint is kept, root only). With it the script publishes over HTTPS to Harbor (POST /api/publish/<site>), as you and only to the sites you may publish; the output comes back as it runs, and the script fails when the publish does
- The Publish from your machine dialog asks which computer (macOS/Linux or Windows: a .cmd script, with Windows' own tar, curl and ssh) and which access (publish token or SSH as root), and its script, steps and file name follow
- Python and static sites can be published from a machine too: a Python site's app folder (its packages installed when requirements.txt changed, then restarted and checked on gunicorn's port), a static site's files. harbor site rollback works for them as well
- Update Python packages is beside the site's title, as Publish all, and only when pip says a package in requirements.txt has a newer version (how many and which in its tip). What pip says is kept an hour, and asked again after an update

## [1.0.35] - 2026-11-17

### Features

- Publish from your machine sends the build as one tar over one SSH login (no rsync on the machine, so macOS' own is no matter, and no rights from the machine's temporary folder), built for the server's architecture (it asks: linux-x64 or linux-arm64) and from the project named, or the only .csproj in the folder
- Publish from a machine checks the build before anything changes: it must have the dll the site's service starts, and none of what the site keeps on the server (App_Data, umbraco/Data, and its kept paths such as /wwwroot/), which would be a fault in the project
- The paths a site keeps from every publish, such as /wwwroot/ where its files are made on the server (KEEP in the script, harbor site receive-build --keep; kept in local-publish.json from then on)
- appsettings.json can come from the build at every publish (SEND_APPSETTINGS=y in the script, --appsettings build): appsettings.<Environment>.json on the server stays. By default the server's own stays, as before
- A scripts folder beside the publish script goes along: the site's own scripts (.sh) in its scripts folder, owned by root
- After a publish Harbor checks that the site runs and answers on its port (up to a minute); if not, the publish fails, on the machine too, with the site's log
- harbor site rollback <site>: the build before the last publish put back in seconds, the site restarted and checked
- One publish of a site at a time (a lock), and each publish is kept in local-publish.json: when, by whom from which machine, which git commit and whether it had changes not committed

### Fixes

- The scripts folder of a site published from a machine is root's again after a publish: it was given to www-data with the rest of the folder, though the admin runs those scripts as root
- The folder a site runs from keeps its own rights at a publish (such as drwxrwxr-t), not those of the machine's temporary folder
- A later publish no longer changes the binding kept for the site: it is the one the site was made with

## [1.0.34] - 2026-11-17

### Fixes

- Publish from your machine opens on a site set up before 1.0.32 too: it failed with null is not an object (site.local_publish.binding) where the site had not been published from a machine yet

## [1.0.33] - 2026-11-17

### Fixes

- Publish from your machine is offered on every C# site that is only a build here (no project, not an environment of a site elsewhere), also one set up before 1.0.32: its first publish from a machine puts the build in the folder it runs from

## [1.0.32] - 2026-11-17

### Fixes

- New site no longer fails with Could not load installed .NET templates after an update: dotnet is run from / , not from the admin's working folder, which an update can have replaced
- A site with no connection string in its settings shows no Datasource, not Unknown. Unknown is kept for a connection Harbor cannot tell
- New site: From my machine is an option of C# now, Published from an external source. The site is made and runs at once (harbor site create-external): an empty web project with its name is built as the build user, only its build is kept, and the site is set up from it with its service, Apache config and certificate. A project published to it from a machine must build the same dll. The environment comes first in the C# options again, and the local publish folder follows it (_development, _test, _staging, _production) until it is typed over

## [1.0.31] - 2026-11-17

### Features

- From my machine in New site: a C# site with no project on the server, published from your own computer and run as an environment from another server is. Harbor gives you a script for the project's folder: dotnet publish for Linux (framework-dependent), the build to the server with rsync over SSH, and harbor site receive-build there. The first run sets the site up (service, Apache, certificate when chosen); later runs put the new build in place and restart it, never touching its appsettings, database, media or App_Data, and deleting nothing in App_Plugins or uSync. The site's page shows the script again (Publish from your machine)

### Fixes

- A site that is only a build (published from a machine, or put in /var/www by hand) no longer offers a project's scripts (publish, outdated, create_prod, change_env): setup no longer gives them to a build, and the admin leaves them out where they were given before

## [1.0.30] - 2026-11-16

### Fixes

- The admin shows a spinner with Loading sites… while it opens or reloads, not an empty dark page

## [1.0.29] - 2026-11-16

### Fixes

- The Backend button of a site managed from another server opens its backoffice's own login: the one-time link connected the site to the Harbor of the server it runs on (that Harbor's token), and the site's sync then got Harbor cannot be reached

## [1.0.28] - 2026-11-16

### Fixes

- Backoffice login is never offered on a site managed from another server, and saving it there is refused: it connected the site to the Harbor of the server it runs on, which does not know it, so its sync said Harbor cannot be reached. It is set where the site is managed

## [1.0.27] - 2026-11-16

### Fixes

- Multi action runs four sites at a time, not all at once: a sync of 17 sites to one server opened more SSH logins than its sshd lets wait (MaxStartups), and it reset some of them (kex_exchange_identification: Connection reset by peer). Many builds at once also crowded the server. HARBOR_MULTI_PARALLEL sets another number
- The steps of a Multi action are named with their site, and each running site's newest step is shown as active (several sites run at once), failed when its site failed

## [1.0.26] - 2026-11-16

### Fixes

- Multi action opens with nothing looking chosen (the first choice had a ring), and its choices are more compact: four in a row have their icon above the text

## [1.0.25] - 2026-11-16

### Features

- Sync in Multi action: settings, content and media, or everything (the settings first), from each selected main site to the environments its Sync setup lets take them. Multi action is also laid out anew: grouped choices, each with its icon, and a clear chosen state

### Fixes

- Install package on several sites is no longer marked as failed by dotnet's own notes: a package added before its restore (--no-restore), and a build without the MSBuild server ("the server may have failed to start"). Real warnings, such as vulnerable packages, still count

## [1.0.24] - 2026-11-16

### Fixes

- Clear logs, Update packages and Check service no longer hang in their window: systemctl status opened a pager (lines 1-12/12 (END)) and waited for a key. It never does now

## [1.0.23] - 2026-11-16

### Fixes

- An environment on another Linux server or on Windows is headed by its folder on its card (poda.dk), with its binding listed below

## [1.0.22] - 2026-11-16

### Fixes

- A site managed from another server is headed by its folder, as on the server it is managed from (poda.dk, with the binding www.poda.dk). This server's own sites are still headed by their main binding

## [1.0.21] - 2026-11-16

### Features

- Managed elsewhere and Managed here in the overview: the environments of sites on another server, and this server's own sites, each shown alone

### Fixes

- Publishing an environment no longer deletes anything in its App_Plugins (wwwroot/App_Plugins and App_Plugins): new and updated files from the build go there, and what the build does not have stays. Only the main site's own publish may delete there
- Copy from Windows names the copy as its folder on Windows, not by its binding: poda.dk with the binding www.poda.dk is /var/www/poda.dk and the service poda.dk on Linux, as on Windows

## [1.0.20] - 2026-11-16

### Fixes

- A server added at an address, or moved to one, has its old host key forgotten in root's known_hosts too, not only Harbor's: the environments on it log in as root does, and a copy to a server set up again at the same IP failed with REMOTE HOST IDENTIFICATION HAS CHANGED
- Fix permissions on an environment on another server failed with "No module named domain_names": the helper sent over SSH now carries the names it needs, so it runs on a server with or without Harbor. Edit config there failed the same way (name __file__ is not defined): every helper sent over SSH carries them now
- Backoffice login is not offered on a site managed from another server that does not have the VNS.Harbor package: it can only be added where the site is built. A copy without its project here has the package when its build has VNS.Harbor.dll

## [1.0.19] - 2026-11-16

### Fixes

- The temporary alias suggested in Import from Windows is under the name the admin is reached by (admin.<name>): that name reaches the server now, also while it borrows another server's address. The server's own full name only when the admin is reached by IP
- The temporary alias suggested in Copy from Windows is under the Linux server's admin name that reaches it now: Harbor learns the names its admin is reached by (admin.<name>) with its status, and takes the one whose DNS points to the server, also while it borrows another server's address

## [1.0.18] - 2026-11-16

### Fixes

- Import from Windows and its Refresh no longer print a chown error for a site without a SQLite database, media or uSync on Windows (as one on SQL Server): it says there was no data to fetch
- _Publish and wwwroot/Media from Windows are _publish and wwwroot/media here (Import and Copy from Windows): Windows does not tell the cases apart, Linux does, so a site had its settings in _Publish and ran from _publish. A folder in another case is renamed, or put into the lower case one. Binaries in _Publish are not imported: the site is built here

## [1.0.17] - 2026-11-16

### Features

- Edit on a server in Servers (harbor servers edit, rename, set-host): its name and its address. A new name takes a Windows server's password with it, and the copies from Windows that name it follow. A new address is for a server given another IP, such as one that takes over the Windows server's address. Harbor logs in at the new address, then changes it in Servers and in every environment that was on the old one, so publish, refresh and take over go on there. Nothing changes on the server

## [1.0.16] - 2026-11-16

### Changes

- Import from Windows no longer imports a folder with only a build (Build from is gone): such a site is an environment of a site with its project, and Copy from Windows copies it, built from that project. It is listed, with a note that says so

## [1.0.15] - 2026-11-16

### Fixes

- Copy from Windows and Import from Windows show the temporary alias before the list of sites, and what is copied or imported and not taken over yet (with Refresh all) at the top, so it is seen and checked before the button: the button stays at the bottom while the list scrolls
- The file editor and the SQL query window close with a Close button, as the other windows, not a small x
- A long step in Processes is cut with an ellipsis, without a scrollbar
- The steps of a task window always follow the newest one: when it is opened again, and with each new step even when the list was scrolled up
- Awaiting take over in the overview: the sites copied or imported from Windows that Windows still runs

## [1.0.14] - 2026-11-16

### Changes

- Move from Windows is called Copy from Windows: nothing on Windows is removed or changed, and the site there stays the live one until you take over. The command is still harbor env windows-move

### Fixes

- Copy from Windows (until now Move from Windows) stopped after adding the temporary alias, and Take over after issuing the certificate: a setting of an environment whose settings Harbor keeps (no script in the site folder) was written to a script that is not there. It goes to Harbor's copy, as binding, HTTPS and environment changes

## [1.0.13] - 2026-11-16

### Fixes

- An environment moved from Windows and then deleted no longer counts as moved: the one on Windows can be moved again, and Refresh from Windows leaves it out

## [1.0.12] - 2026-11-16

### Features

- The temporary alias in Move from Windows and Import from Windows is filled in as {binding}.<the server's full name> (as web-02.example.com), from the server chosen or this one. Harbor learns each server's full name with its status; a typed alias is kept

### Fixes

- Move from Windows stopped with an error (AttributeError) when it added the temporary alias, after the environment had been copied and started; Import from Windows had the same fault with aliases, and Take over in both when it removed them. The aliases are given as text, as the binding change reads them

## [1.0.11] - 2026-11-16

### Features

- Windows servers in Servers: a share and its login, kept with the Windows logo (Add server, Windows). Harbor tries the login first, keeps the password for root only, and runs nothing there
- A server from Servers can be chosen wherever another server is asked for: Add environment (Linux and Windows), Copy site to another server, and Import from Windows. In Add environment the list is at the top, under the kind of server. Choosing one hides its fields; a Linux server is reached with Harbor's key, and a Windows password is never sent to the page

### Fixes

- The last site in Import from Windows is no longer cut off at the bottom of the list
- DNS for a server behind a router is checked against its public address: Harbor asks each server in Servers what the internet sees it as, and keeps it, also when a dialog lists the servers before Servers has been opened. One whose public address is not known is not called wrong for pointing to a public address in front of its internal one
- Copying or moving an environment from Windows fetches only the SQLite database from umbraco (umbraco/Data), never its logs, locks or TEMP: a file IIS holds open could not be read, and the copy failed. rclone gets filters, not --include with --exclude
- Move from Windows, Import from Windows, Refresh and Take over run in a task window with their steps, not in a terminal; Move from Windows is only in the menu when a site has an environment on Windows
- A main site with environments has no Delete site: they are built from its project, so they are deleted first, and harbor site delete says so when asked to delete the main site alone
- The tests run on GitHub again (a site's details read the moves from Windows without Path)

## [1.0.10] - 2026-11-16

### Features

- Move from Windows (Tools menu, or harbor env windows-move): every site's environments on a live Windows server are moved to a Linux server Harbor knows, as new environments of their sites. Each is built from the main site's project here, with the settings and files of the one on Windows (appsettings, umbraco, uSync, Views, wwwroot, App_Data), on HTTP with a temporary alias. The one on Windows stays the live one meanwhile
- Import from Windows (Tools menu, or harbor windows), for sites that are not environments here, on the server they move to: a site with a project is built there; a build is built from its project on that server or on one Harbor knows (Build from), and its dlls never come from Windows; static files are copied as they are. A classic ASP.NET site (Umbraco 7 and older) runs on Windows only and is not imported. A filter shows what can be imported, by kind and by name
- Refresh from Windows, for one or all: the live data is fetched again (the SQLite database, media and uSync; all files of a static site), as often as wanted. Pause the site on Windows takes it offline (app_offline.htm) while its database is copied
- Take over, once the address has moved: the temporary alias goes, a certificate is issued and it runs on HTTPS; a moved environment's Windows environment is removed from Harbor. Nothing on Windows is changed
- An environment on a Linux server added in Servers is reached with Harbor's own key: it needs no password of its own

### Fixes

- The Sync dialogs list only the recent syncs of their own kind: data in Sync data, settings in Sync settings
- Copy site: the options for this server are only shown when copying to this server (Stop the site here was shown twice), and an empty block of options takes no room
- The last mentions of the old installation are named as Harbor or as the old installation

## [1.0.9] - 2026-11-16

### Changes

- Users have a name beside their username, set in Profile (or by an administrator in Users). The menu and the sync history show it, and a sync started in the Harbor admin is named as one from Umbraco is: who, and from where (Anna Hansen (VNS Harbor)). From now on the history names a Harbor user as they are named now: a name set or changed later shows on their syncs too
- What is up to date has no button in the dashboard in Umbraco, only a line that says so and Sync … anyway (VNS.Harbor 18.3.1.7)

## [1.0.8] - 2026-11-16

### Features

- Sync history: Harbor keeps each sync (when, which way, what, who started it and whether it worked), and shows for each environment when settings, content and media were last synced there, and whether the source has changed since: Up to date, Changes not synced, Never synced or Last sync failed. In the admin's Sync dialogs and in the dashboard in Umbraco (VNS.Harbor 18.3.1.6), with the newest syncs
- What is up to date is not synced again by mistake: its button is off, with Nothing to sync, and Sync anyway when something was changed on the destination
- A site that only receives shows its tab in Umbraco too, with Receives from: when it last received, and what has not reached it yet
- A sync in Umbraco closes by itself when it went well, unless Cancel stops it, and has a Close button

### Changes

- Sync data sends only content and media. It waits for the settings only when the content or media that changed uses settings that have changed since they were synced there: a page on a new template, or a document type or data type a changed page uses (also through compositions and block element types). A new data type nobody uses holds nothing back. The reason is shown, such as "Offer uses the template Campaign". Sync everything (or harbor env data-sync --settings-first) sends the settings first. The rule holds in the admin, Umbraco and the CLI alike
- A sync's steps name the environments as the admin does: Production, not production
- The dashboard in Umbraco is called VNS Harbor Sync, its tab and its user group too; the package keeps its name. A user group made before keeps its name and alias
- What this site sends and receives is written with capitals: Settings · Content · Media, or Nothing

## [1.0.7] - 2026-11-14

### Fixes

- An environment is built as its main site would be: Development and Test as Debug, Staging and Production as Release (every environment was built as Release), also on Windows
- Publish all publishes in the order the work goes: the main site, then Development, Test, Staging and Production (it went by the environments' names)
- Each publish says which site it is building and as what, such as "Publish staging-shop.dk (Staging, Release)"

## [1.0.6] - 2026-11-14

### Features

- The VNS Harbor dashboard in Umbraco (VNS.Harbor 18.3.1.5) shows what this site itself sends and receives, with a warning when other environments may overwrite it, and Sync to above the environments it syncs to

### Fixes

- A build that names a package version uploaded minutes ago reads NuGet's package lists anew, instead of failing with "Unable to find package" until NuGet's cache runs out

## [1.0.5] - 2026-11-14

### Features

- The VNS Harbor tab (VNS.Harbor 18.3.1.4) is only in the Content section when there is something to sync: with nothing Sync setup lets the site send, it is not shown. A site Harbor does not answer for keeps the tab, so the dashboard can tell why

## [1.0.4] - 2026-11-14

### Features

- The VNS Harbor dashboard in Umbraco (VNS.Harbor 18.3.1.3) shows which way a sync goes, such as Production → Staging, on each environment and in the sync as it runs, and has Sync everything (settings, then data) where both may go

## [1.0.3] - 2026-11-14

### Fixes

- Update in the Servers window brings the other server up to the release, as an update there does: its sites, its admin, and the old installation removed when nothing uses it
- Roll back is only in the Servers window, also for this server, so it is not clicked by mistake in the settings menu
- The VNS Harbor dashboard is fetched again with each version of the package (VNS.Harbor 18.3.1.2): a browser kept the old one for days and showed sync buttons Sync setup does not allow

## [1.0.2] - 2026-11-14

### Features

- Roll back from the admin: Roll back to … in the settings menu, and for each server in the Servers window. The admin starts again on the earlier release; a release from before VNS Harbor is never gone back to

### Fixes

- The SQL check a site runs before it starts is moved from the old installation to /opt/harbor/current, so the old installation is removed after the update; nothing is restarted for it
- A new site's SQL check runs from /opt/harbor/current, not from one release, so it is there after older releases are cleaned up
- The VNS Harbor dashboard in Umbraco names the main site by the environment it runs as (such as Development), not Main
- The screenshots in the README are in the order they are used

## [1.0.1] - 2026-11-14

### Features

- Scheduled jobs: root's crontab in the Server tools, one job at a time, with when it runs written out in words
- Server tools in one column: SQL Server, the SQL tools and the sa password in one card; an older .NET can be removed when no site uses it
- SQL Server can be installed on a newer Ubuntu than Microsoft supports, with the packages for 24.04, after a warning
- harbor self uninstall takes Harbor off a server and leaves the sites running; its state and secrets are kept in an archive in /root
- A new server's Ubuntu default page in /var/www/html is removed, so it does not look like a site
- Screenshots in the README

### Fixes

- The old installation is removed after an update, also when a service file mentions it in a comment
- An update started from the old installation no longer ends with an error
- Backups are turned off when SQL Server or the SQL tools are removed, and cannot be turned on without them
- A server added again after a reinstall is reached: its old host key is forgotten
- Deleting the databases with SQL Server asks for DELETE as the other confirmations do; a disabled button looks disabled
- The users window: SFTP stands on its own, and "Environments added later" is chosen beside the environments
- An environment's rows: Run custom script stands at the right, and the space above and below the buttons is the same

## [1.0.0] - 2026-11-13

The first release of VNS Harbor.

### Features

- Harbor and the admin run from /opt/harbor: the admin is part of each release (its Python in /opt/harbor/venv, its data where it was), so an update or a rollback is always the whole of it
- A new server is set up with install.sh: the base setup, the newest release, harbor server init (Apache, acme.sh, .NET, keep-alive) and harbor admin install
- The update moves a server to Harbor in full: every site migrated, the admin and the keep-alive job on the release, and the old installation backed up and removed once nothing uses it
- A clean layout: bin/harbor, harbor/, admin/, lib/ and templates/; the old scripts, site templates, update.sh and init.sh are gone
- A new site gets no scripts folder: its tools are harbor commands, and an environment's settings go straight into Harbor
- VNS Harbor has its own mark in the header, on the login and as the icon; the VNS logo is at the bottom as Powered by VNS
- Staging and Production sites are published as Release builds, Development and Test as Debug
- A NuGet package added without a version gets the newest stable one from nuget.org

### Fixes

- A build can write in a site folder that is closed to other users (the build failed to write Umbraco's schema files)
- A publish to an environment brings the packages' own code in wwwroot/App_Plugins (the VNS Harbor dashboard, uSync and VNS.Umbraco updates); the rest of wwwroot stays as it is
- An environment's connection names Harbor's address again, so its VNS Harbor dashboard reaches Harbor
- The Servers window compares versions, so a test build no longer shows an update for a server on the same version
- The terminal in a task's window fits the window, its scrollbar is thin and dark, and the server's addresses have a pointer cursor
