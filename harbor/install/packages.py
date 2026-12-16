"""The NuGet packages that belong to Harbor (VNS.Harbor), which come with each release in its packages/ folder: put in
/var/lib/harbor/nuget, a NuGet source of every user on the server, so a site gets them without nuget.org.

The folder is outside the releases and nothing in it is removed: a site can use the package of an earlier release, also
after that release is gone (only the three newest are kept) and after a rollback.
"""
import filecmp
import os
import shutil

from harbor.core.paths import INSTALL

FEED = "/var/lib/harbor/nuget"
# NuGet's machine-wide settings: read for root and for the build user alike, beside each one's own, which are left alone
SOURCE = "/etc/opt/NuGet/Config/harbor.config"
SOURCE_TEXT = f"""<?xml version="1.0" encoding="utf-8"?>
<!-- Made by VNS Harbor: the packages that come with it. The folder is there as long as this file is -->
<configuration>
	<packageSources>
		<add key="harbor" value="{FEED}" />
	</packageSources>
</configuration>
"""


def install(system, source=INSTALL / "packages"):
	"""The release's packages put in the server's folder, and the folder made a NuGet source. Harmless to repeat"""
	feed = system.path(FEED)
	feed.mkdir(parents=True, exist_ok=True)
	feed.chmod(0o755)
	for package in sorted(source.glob("*.nupkg")):
		target = feed / package.name
		if target.is_file() and filecmp.cmp(package, target, shallow=False):
			continue
		# Whole or not at all: a build may read the folder now
		temporary = feed / f".{package.name}.new"
		shutil.copyfile(package, temporary)
		temporary.chmod(0o644)
		os.replace(temporary, target)
		system.say(f"{package.stem} is on this server ({FEED}).")
	# After the folder: a source that is not there stops every restore on the server
	config = system.path(SOURCE)
	if not config.is_file() or config.read_text() != SOURCE_TEXT:
		config.parent.mkdir(parents=True, exist_ok=True)
		config.write_text(SOURCE_TEXT)
		config.chmod(0o644)
