"""A project's NuGet packages added, updated or removed by editing its .csproj (and Directory.Packages.props) as text,
never with dotnet. dotnet add/remove package reads the project with MSBuild, and a project can run code while it is
read (property functions can write files): run by root, that would give anyone who can change the project's files
(www-data, a Samba share, a user's SFTP) the whole server. The restore after it runs as the build user (build_as.py).

  csproj_packages.py set PROJECT NAME VERSION     Add the package, or give it this version
  csproj_packages.py remove PROJECT NAME...       Remove the packages

The file keeps its line endings, indentation, comments and everything else it has.
"""
import re
import sys
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
VERSION = re.compile(r"^[0-9][0-9A-Za-z.+-]*$")


def read(path):
    with open(path, newline="") as stream:
        return stream.read()


def write(path, text):
    with open(path, "w", newline="") as stream:
        stream.write(text)


def element(text, tag, name):
    """The element <tag Include="name" …/> or <tag Include="name" …>…</tag> (also Update=), case as NuGet ignores it:
    (start, end, its text) or None"""
    pattern = re.compile(r"<%s\b[^>]*?\b(?:Include|Update)\s*=\s*([\"'])\s*%s\s*\1[^>]*?(?:/>|>.*?</%s\s*>)"
                         % (tag, re.escape(name), tag), re.I | re.S)
    found = pattern.search(text)
    return (found.start(), found.end(), found.group(0)) if found else None


def with_version(item, version):
    """The element with its version: its Version attribute, or its <Version> child, or a Version attribute added"""
    if re.search(r"\bVersion\s*=\s*([\"']).*?\1", item, re.S):
        return re.sub(r"(\bVersion\s*=\s*)([\"']).*?\2", lambda found: f"{found.group(1)}{found.group(2)}{version}{found.group(2)}", item, count=1, flags=re.S)
    if re.search(r"<Version\s*>.*?</Version\s*>", item, re.S | re.I):
        return re.sub(r"(<Version\s*>).*?(</Version\s*>)", lambda found: f"{found.group(1)}{version}{found.group(2)}", item, count=1, flags=re.S | re.I)
    return re.sub(r"\s*(/?>)", lambda found: f' Version="{version}" {found.group(1)}' if found.group(1) == "/>" else f' Version="{version}">', item, count=1)


def has_version(item):
    return bool(re.search(r"\bVersion\s*=|<Version\s*>", item, re.I))


def central_file(project):
    """Directory.Packages.props beside the project or above it, when it manages the versions (NuGet's central package
    management); None otherwise"""
    for folder in [project.parent, *project.parent.parents]:
        props = folder / "Directory.Packages.props"
        if props.is_file() and not props.is_symlink():
            return props if re.search(r"<ManagePackageVersionsCentrally>\s*true\s*<", read(props), re.I) else None
    return None


def line_of(text, at):
    """Where the line at a position starts, and its indentation"""
    start = text.rfind("\n", 0, at) + 1
    return start, re.match(r"[ \t]*", text[start:]).group(0)


def newline_of(text):
    return "\r\n" if "\r\n" in text else "\n"


def insert(text, tag, line):
    """A new element with the others of its kind: after the last of them in the first ItemGroup that has any (the
    project's own packages, not one a comment sets apart further down, such as Umbraco's ICU), as that one is indented;
    else in an ItemGroup of its own at the end"""
    pattern = r"<%s\b[^>]*?(?:/>|>.*?</%s\s*>)" % (tag, tag)
    last = None
    for group in re.finditer(r"<ItemGroup\b[^>]*>(.*?)</ItemGroup\s*>", text, re.S | re.I):
        found = list(re.finditer(pattern, group.group(1), re.S | re.I))
        if found:
            last = (group.start(1) + found[-1].start(), group.start(1) + found[-1].end())
            break
    newline = newline_of(text)
    if last:
        _, indent = line_of(text, last[0])
        return text[:last[1]] + newline + indent + line + text[last[1]:]
    end = text.lower().rfind("</project>")
    if end < 0:
        raise ValueError("The project file has no </Project>")
    start, _ = line_of(text, end)
    indent = re.search(r"\n([ \t]+)<", text)
    one = indent.group(1) if indent else "  "
    group = f"{one}<ItemGroup>{newline}{one * 2}{line}{newline}{one}</ItemGroup>{newline}"
    return text[:start] + group + text[start:]


def set_package(project, name, version):
    """The package in the project at this version: added when it is not there"""
    if not NAME.fullmatch(name) or not VERSION.fullmatch(version):
        raise ValueError("Invalid package name or version")
    project = Path(project)
    text = read(project)
    central = central_file(project)
    found = element(text, "PackageReference", name)
    if found and (has_version(found[2]) or not central):
        start, end, item = found
        write(project, text[:start] + with_version(item, version) + text[end:])
        return
    if not found:
        text = insert(text, "PackageReference", f'<PackageReference Include="{name}"' + ("" if central else f' Version="{version}"') + " />")
        write(project, text)
        if not central:
            return
    # The version is Directory.Packages.props': changed there, or added
    props = read(central)
    there = element(props, "PackageVersion", name)
    if there:
        start, end, item = there
        props = props[:start] + with_version(item, version) + props[end:]
    else:
        props = insert(props, "PackageVersion", f'<PackageVersion Include="{name}" Version="{version}" />')
    write(central, props)


def remove_package(project, name):
    """The package's reference gone from the project, with its line when it was alone on it. Its version in
    Directory.Packages.props stays, as dotnet remove package leaves it."""
    if not NAME.fullmatch(name):
        raise ValueError("Invalid package name")
    project = Path(project)
    text = read(project)
    found = element(text, "PackageReference", name)
    if not found:
        raise ValueError(f"{name} is not in {project.name}")
    start, end, _ = found
    line_start, indent = line_of(text, start)
    after = re.match(r"[ \t]*\r?\n", text[end:])
    if line_start + len(indent) == start and after:
        start, end = line_start, end + after.end()
    text = text[:start] + text[end:]
    # An ItemGroup left empty goes too
    text = re.sub(r"[ \t]*<ItemGroup\s*>\s*</ItemGroup\s*>[ \t]*\r?\n", "", text)
    write(project, text)


def main(args):
    if len(args) == 4 and args[0] == "set":
        set_package(args[1], args[2], args[3])
        print(f"{args[2]} {args[3]} in {Path(args[1]).name}")
        return 0
    if len(args) >= 3 and args[0] == "remove":
        for name in args[2:]:
            remove_package(args[1], name)
            print(f"{name} removed from {Path(args[1]).name}")
        return 0
    raise ValueError("Usage: csproj_packages.py set PROJECT NAME VERSION | remove PROJECT NAME...")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
