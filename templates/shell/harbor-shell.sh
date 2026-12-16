# Made by Harbor (put here by the admin): a user's shell in the admin (HARBOR_SHELL set, a sandbox as their own Linux
# user) says No access for what is not theirs: a command of an administrator's (in sbin, out of their PATH), sudo and
# su, and systemctl's changes to the server. Anything else not found is said as bash says it, without Ubuntu's
# command-not-found, which cannot read apt in the sandbox and printed its warnings. Every other shell is left alone, but
# for dotnet (last here).
if [ -n "${HARBOR_SHELL:-}" ] && [ -n "${BASH_VERSION:-}" ]; then
	command_not_found_handle() {
		for folder in /usr/local/sbin /usr/sbin /sbin; do
			if [ -x "$folder/$1" ]; then
				printf '%s: No access\n' "$1" >&2
				return 126
			fi
		done
		printf '%s: command not found\n' "$1" >&2
		return 127
	}
	sudo() {
		printf 'sudo: No access\n' >&2
		return 126
	}
	su() {
		printf 'su: No access\n' >&2
		return 126
	}
	# The whole system, a folder right under it, the sites' folder or a site's own folder: never theirs to remove. What
	# is in their sites still is. A message, not the guard: the sandbox is (the system read-only, only their sites theirs)
	rm() {
		for target in "$@"; do
			case "$target" in
				-*) continue ;;
			esac
			resolved=$(realpath -m -- "$target" 2>/dev/null) || resolved=$target
			# The first that fits decides (a * here matches a / too)
			case "$resolved" in
				/ | /var/www) ;;
				/var/www/*/*) continue ;;
				/var/www/*) ;;
				/*/*) continue ;;
				/*) ;;
				*) continue ;;
			esac
			printf 'rm: No access\n' >&2
			return 126
		done
		command rm "$@"
	}
	systemctl() {
		for word in "$@"; do
			case "$word" in
				-*) ;;
				reboot | poweroff | halt | kexec | soft-reboot | suspend | hibernate | hybrid-sleep | suspend-then-hibernate | rescue | emergency | \
					default | isolate | start | stop | restart | try-restart | reload | reload-or-restart | try-reload-or-restart | enable | disable | \
					reenable | mask | unmask | kill | clean | freeze | thaw | set-property | revert | edit | link | preset | preset-all | daemon-reload | \
					daemon-reexec | set-default | set-environment | unset-environment | import-environment)
					printf 'systemctl %s: No access\n' "$word" >&2
					return 126
					;;
				*) break ;;
			esac
		done
		command systemctl "$@"
	}
fi
# In every shell, an administrator's too: VNS.Harbor is a part of Harbor, and stays in an Umbraco site's project. Taken out
# another way (by hand in the file, another kind of shell), it is put back each night and by the next publish
if [ -n "${BASH_VERSION:-}" ]; then
	dotnet() {
		local word own="" project="." file
		# dotnet remove [project] package NAME, and .NET 10's dotnet package remove NAME [--project project]
		case "${1:-} ${2:-}" in
			"remove "* | "package remove")
				for word in "$@"; do
					word=${word#--project=}
					case "$word" in
						remove | package | --*) ;;
						[Vv][Nn][Ss].[Hh][Aa][Rr][Bb][Oo][Rr]) own=1 ;;
						*.csproj) project=$word ;;
						*) if [ -d "$word" ]; then project=$word; fi ;;
					esac
				done
				;;
		esac
		if [ -n "$own" ]; then
			project=$(realpath -m -- "$project" 2>/dev/null) || project=$PWD
			for file in "$project" "$project"/*.csproj; do
				case "$file" in
					/var/www/*.csproj) ;;
					*) continue ;;
				esac
				if grep -qiE "Include *= *[\"']Umbraco\.Cms[\"']" -- "$file" 2>/dev/null; then
					printf 'VNS.Harbor is a part of Harbor: it stays in an Umbraco site and cannot be removed\n' >&2
					return 1
				fi
			done
		fi
		command dotnet "$@"
	}
fi
