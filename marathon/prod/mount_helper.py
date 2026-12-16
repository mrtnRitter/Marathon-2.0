"""Generate the Linux mount helper and its sudoers entry for the installer."""

# IMPORTS
from pathlib import Path
from shlex import quote


# CONFIG
helper_file = Path("/usr/local/libexec/marathon-mount")
sudoers_file = Path("/etc/sudoers.d/marathon")


# FUNC
def helper_text(
    mount_root: str = "/mnt/marathon",
    owner: str = "marathon",
    path_value: str = "/usr/sbin:/usr/bin:/sbin:/bin",
    timeout_s: int = 25,
    outer_timeout_s: int = 45,
) -> str:
    """Return the POSIX shell script for the root-owned CIFS mount helper."""
    return f'''#!/bin/sh
set -u
PATH={quote(path_value)}; export PATH
export LC_ALL=C
umask 077
''' + r'''
exec 3>&2 2>/dev/null
fail() {
    printf 'marathon-mount: %s\n' "$2" >&3
    exit "$1"
}
invalid() { fail 2 'ungültige Eingabe'; }
failed() { fail 7 'Einhängen fehlgeschlagen'; }
timed_out() { fail 6 'Zeitlimit'; }

if [ "${1-}" != --inner ]; then
''' + f'''    timeout -k 5 {quote(str(outer_timeout_s))} /bin/sh "$0" --inner "$@" 2>&3
''' + r'''    status=$?
    case "$status" in
        124|137) timed_out ;;
        *) exit "$status" ;;
    esac
fi
shift
# Keep timeout supervising the group until a foreground command exits.
trap 'exit 143' TERM
''' + f'''mount_root={quote(mount_root)}
owner={quote(owner)}
''' + r'''
case "${1-}:$#" in
    mount:3|umount:2) ;;
    *) invalid ;;
esac
addr=$2
case "$addr" in
    .|..|*'
'*) invalid ;;
esac
printf '%s\n' "$addr" | grep -Eq '^[A-Za-z0-9._-]{1,253}$' || invalid
server="$mount_root/$addr"

if [ "$1" = umount ]; then
    [ ! -L "$server" ] && [ -d "$server" ] || exit 0
    for target in "$server"/* "$server"/.[!.]* "$server"/..?*; do
        [ ! -L "$target" ] && [ -d "$target" ] || continue
        timeout -k 2 5 mountpoint -q "$target" >/dev/null 3>&-
        case "$?" in
            0) timeout -k 2 10 umount -l "$target" >/dev/null 3>&- || continue ;;
            124|137) continue ;;
        esac
        rmdir "$target" >/dev/null 3>&-
    done
    rmdir "$server" >/dev/null 3>&-
    exit 0
fi

share=$3
case "$share" in
    ''|*/*|*\\*|.|..|*'
'*) invalid ;;
esac
[ "${#share}" -le 240 ] || invalid
if printf '%s\n' "$share" | LC_ALL=C grep -q '[[:cntrl:]]'; then
    invalid
fi
unset username password domain
IFS= read -r username && IFS= read -r password || invalid
[ "${#username}" -gt 0 ] && [ "${#username}" -le 1024 ] && [ "${#password}" -le 1024 ] || invalid

case "$username" in
    *,*) invalid ;;
    *\\*) domain=${username%%\\*}; username=${username#*\\} ;;
    *@*) domain=${username#*@}; username=${username%%@*} ;;
esac

target="$server/$share"
[ ! -L "$server" ] && [ ! -L "$target" ] || failed
timeout -k 2 5 mountpoint -q "$target" >/dev/null 3>&-
case "$?" in
    0) exit 0 ;;
    124|137) timed_out ;;
esac
command -v mount.cifs >/dev/null || fail 3 'cifs-utils fehlt'
mkdir -p "$target" >/dev/null 3>&- &&
    chown root:root "$mount_root" "$server" "$target" >/dev/null 3>&- &&
    chmod 0755 "$mount_root" "$server" "$target" >/dev/null 3>&- || failed

''' + f'''err=$(PASSWD="$password" timeout -k 5 {quote(str(timeout_s))} mount -t cifs "//$addr/$share" "$target" -o "username=$username${{domain:+,domain=$domain}},uid=$owner,gid=$owner,file_mode=0660,dir_mode=0770,nosuid,nodev,noexec" 2>&1 >/dev/null 3>&-)
''' + r'''status=$?
case "$status" in
    0) exit 0 ;;
    124|137) timed_out ;;
esac
case "$err" in
    *'mount error(13)'*) fail 4 'Anmeldung abgelehnt' ;;
    *'mount error(2)'*|*'mount error(6)'*|*'mount error(112)'*|*'mount error(113)'*|*'mount error(115)'*)
        fail 5 'Server oder Freigabe nicht erreichbar' ;;
    *) failed ;;
esac
'''


def sudoers_text(helper: Path = helper_file, user: str = "marathon") -> str:
    """Return the sudoers rule for running the helper as root without a password."""
    return f"{user} ALL=(root) NOPASSWD: {helper}\n"
