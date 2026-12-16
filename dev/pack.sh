#!/bin/bash
# Usage: dev/pack.sh           pack nuget/ into packages/, when packages/ does not have it as it is now
#        dev/pack.sh --check   only say whether it can be packed (the version is new, or nothing is changed)
# The VNS.Harbor package a release of Harbor brings along: harbor/install/packages.py puts packages/ on each server.
# A version is never packed again with other contents: NuGet keeps the first it has seen of a version, so a changed
# package needs a new <Version> in nuget/VNS.Harbor.csproj. packages/sources.json has what each was made from.
# One package is kept for each major version of Umbraco; git has the ones before.
set -euo pipefail
cd "$(dirname "$0")/.."

_sources=packages/sources.json
_version=$(sed -n 's|.*<Version>\(.*\)</Version>.*|\1|p' nuget/VNS.Harbor.csproj | head -1)
_package="VNS.Harbor.${_version}.nupkg"

# The contents of what the package is made from. The manifest's version follows the project's at each build: left out
source_hash() {
	python3 - <<'PY'
import hashlib, re
from pathlib import Path
left_out = {"bin", "obj", "artifacts"}
digest = hashlib.sha256()
for path in sorted(path for path in Path("nuget").rglob("*") if path.is_file()):
    if left_out & set(path.parts) or path.name == ".DS_Store" or path.suffix == ".sln":
        continue
    data = path.read_bytes()
    if path.name == "umbraco-package.json":
        data = re.sub(rb'"version": "[^"]*"|\?v=[^"]*"', b"", data)
    digest.update(str(path).encode() + b"\0" + hashlib.sha256(data).digest())
print(digest.hexdigest())
PY
}

_hash=$(source_hash)
_packed=$(python3 -c 'import json, sys; from pathlib import Path; path = Path(sys.argv[1]); print(json.loads(path.read_text()).get(sys.argv[2], "") if path.is_file() else "")' "${_sources}" "${_package}")
if [[ -f packages/${_package} ]]; then
	if [[ ${_packed} == "${_hash}" ]]; then
		echo "packages/${_package} is nuget/ as it is now."
		exit 0
	fi
	echo "nuget/ is changed since ${_package} was packed: give it a new <Version> in nuget/VNS.Harbor.csproj." >&2
	exit 1
fi
if [[ ${1:-} == --check ]]; then
	echo "${_package} is new: it will be packed."
	exit 0
fi

_work=$(mktemp -d)
trap 'rm -rf "${_work}"' EXIT
echo "Pack ${_package}"
dotnet pack nuget/VNS.Harbor.csproj -c Release -o "${_work}" --nologo -v quiet
mkdir -p packages
# The one before for the same Umbraco goes, when the new one is made
rm -f packages/VNS.Harbor."${_version%%.*}".*.nupkg
cp "${_work}/${_package}" packages/
chmod 644 "packages/${_package}"
python3 - "${_sources}" "${_package}" "${_hash}" <<'PY'
import json, sys
from pathlib import Path
path, package, digest = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
known = json.loads(path.read_text()) if path.is_file() else {}
known = {name: value for name, value in known.items() if (path.parent / name).is_file()} | {package: digest}
path.write_text(json.dumps(known, indent="\t", sort_keys=True) + "\n")
PY
echo "packages/${_package} comes with the next release of Harbor."
