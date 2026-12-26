# shellcheck shell=bash
# Backup and restore inside the repository VM.  Sourced by repo-vm-guest.sh,
# which has the paths, REPOS, repo_settings, pg, say and die.  Runs as root.
#
# Every command except inventory reads its settings from stdin as NAME=value
# lines (see BACKUP_NAMES), so no key or password is in an argument.  restic
# gets them in its environment and encrypts before it sends anything.
#
#   backup-init     create the restic repository; an existing one is an error
#   backup          dump both databases, then copy the dumps, the package files
#                   and the secrets of the VM; check; mark the snapshot "good"
#   backup-age      time and age of the newest good snapshot
#   backup-restore  put the newest good snapshot into this VM (destroys what
#                   the VM serves; repo-vm.sh allows it only in a new VM)
#   inventory       checksum of every table and package file, for a comparison
#
# The databases go first: package files are only ever added, so files that are
# newer than the dump do no harm, while a dump that is newer than the files
# would name files that are not in the backup.

BACKUP_NAMES="RESTIC_REPOSITORY RESTIC_PASSWORD AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY"
# a fixed name: a snapshot is found again from a VM with any host name
BACKUP_HOST=warren-repositories
DUMPS=/var/lib/conary-backup/dump
BACKUP_TIMEOUT=${BACKUP_TIMEOUT:-30}

backup_settings() {
    local line name
    while IFS= read -r line; do
        name=${line%%=*}
        case " $BACKUP_NAMES " in
        *" $name "*) export "$name=${line#*=}" ;;
        *) die "backup: unknown setting on stdin" ;;
        esac
    done
    for name in $BACKUP_NAMES; do
        [ -n "${!name:-}" ] || die "backup: no value for $name"
    done
    # plain http only to the laptop itself, for a rehearsal
    case $RESTIC_REPOSITORY in
    s3:https://* | s3:http://host.lima.internal:*) ;;
    *) die "backup: RESTIC_REPOSITORY must start with s3:https://" ;;
    esac
    export RESTIC_CACHE_DIR=$R/var/cache/restic
}

# Fail early and plainly: restic itself retries for many minutes.
backup_reach() {
    local rc=0
    timeout "$BACKUP_TIMEOUT" restic cat config > /dev/null || rc=$?
    case $rc in
    0) ;;
    10) die "backup: there is no backup repository at the target; run backup-init once" ;;
    12) die "backup: the target refuses the backup password" ;;
    124) die "backup: the target does not answer within ${BACKUP_TIMEOUT}s" ;;
    *) die "backup: cannot use the target (restic exit $rc)" ;;
    esac
}

backup_paths() {
    local name
    echo "$DUMPS"
    echo /etc/conary-repos/secret
    echo /etc/pki/conary-repos
    for name in $REPOS; do
        repo_settings "$name"
        echo "$TOP/contents"
    done
}

# "ID TIME AGE" of the newest good snapshot; fails when there is none
backup_newest() {
    local json
    json=$(restic snapshots --json --host "$BACKUP_HOST" --tag good) ||
        die "backup: cannot list the snapshots"
    "$PYTHON" -c '
import datetime, json, re, sys
snaps = json.load(sys.stdin) or []
if not snaps:
    sys.exit(1)
def when(s):
    # restic writes nanoseconds, which not every Python reads
    return datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", s["time"]))
last = max(snaps, key=when)
age = datetime.datetime.now(datetime.timezone.utc) - when(last)
hours = int(age.total_seconds() // 3600)
print(last["id"], when(last).isoformat(), "%d days %d hours" % divmod(hours, 24))
' <<< "$json"
}

cmd_backup_init() {
    local rc=0
    timeout "$BACKUP_TIMEOUT" restic init || rc=$?
    [ "$rc" = 0 ] || die "backup-init: failed (restic exit $rc)"
    say "backup-init: done"
}

cmd_backup() {
    local name out id paths
    exec 9> "$R/run/conary-backup.lock"
    flock -n 9 || die "backup: another backup is running"
    backup_reach
    # removes only locks whose process is gone
    restic unlock > /dev/null
    rm -rf "$R${DUMPS:?}"
    (umask 077; mkdir -p "$R$DUMPS")
    trap 'rm -rf "$R${DUMPS:?}"' EXIT
    for name in $REPOS; do
        repo_settings "$name"
        (umask 077; runuser -u postgres -- pg_dump -Fc -d "$DBNAME" > "$R$DUMPS/$DBNAME.pgdump") ||
            die "backup: cannot dump database $DBNAME"
        pg_restore --list "$R$DUMPS/$DBNAME.pgdump" > /dev/null ||
            die "backup: the dump of $DBNAME cannot be read"
    done
    mapfile -t paths < <(backup_paths)
    # *.new is a package file still being written; its commit is not in the dump
    out=$(restic backup --json --host "$BACKUP_HOST" --exclude '*.new' "${paths[@]/#/$R}") ||
        die "backup: incomplete, not marked good"
    id=$(sed -n 's/.*"message_type":"summary".*"snapshot_id":"\([0-9a-f]*\)".*/\1/p' <<< "$out")
    [ -n "$id" ] || die "backup: restic names no snapshot"
    restic check > /dev/null || die "backup: the check of the target failed, not marked good"
    restic tag --add good "$id" > /dev/null || die "backup: cannot mark the snapshot good"
    show_newest
}

cmd_backup_age() {
    backup_reach
    show_newest
}

show_newest() {
    local newest id when age
    newest=$(backup_newest) || die "backup: there is no good backup at the target"
    read -r id when age <<< "$newest"
    say "backup: last good $when ($age ago), snapshot ${id:0:12}"
}

cmd_backup_restore() {
    local newest id name
    backup_reach
    newest=$(backup_newest) || die "backup: there is no good backup at the target"
    id=${newest%% *}
    systemctl stop nginx conary-repos
    for name in $REPOS; do
        repo_settings "$name"
        find "$R$TOP/contents" -mindepth 1 -delete
    done
    restic restore "$id" --target / --verify > /dev/null ||
        die "backup-restore: restic could not restore everything"
    for name in $REPOS; do
        repo_settings "$name"
        pg -c "drop database $DBNAME"
        pg -c "create database $DBNAME owner $SVC"
        runuser -u postgres -- pg_restore --exit-on-error -d "$DBNAME" < "$R$DUMPS/$DBNAME.pgdump" ||
            die "backup-restore: cannot load the dump of $DBNAME"
        # the service user can have another number in another VM
        chown -R "$SVC:$SVC" "$R$TOP"
    done
    rm -rf "$R${DUMPS:?}"
    relabel "$R/srv/conary-repos" "$ETC" "$CADIR"
    say "backup-restore: done (snapshot ${id:0:12})"
}

# One line for each table and package file.  The name of a package file is the
# SHA-1 of its uncompressed content, so a damaged file shows without a second
# copy; it makes the command fail.
cmd_inventory() {
    local name table bad=0
    for name in $REPOS; do
        repo_settings "$name"
        while read -r table; do
            printf 'table %s %s %s\n' "$name" "$table" \
                "$(pgsvc -c "copy \"$table\" to stdout" | LC_ALL=C sort | sha - | cut -d' ' -f1)"
        done < <(pgsvc -c "select tablename from pg_tables where schemaname = 'public' order by 1")
        "$PYTHON" - "$name" "$R$TOP/contents" << 'PY' || bad=1
import gzip, hashlib, os, sys, zlib
name, top = sys.argv[1:]
bad = 0
for d, dirs, files in os.walk(top):
    dirs.sort()
    for f in sorted(files):
        path = os.path.join(d, f)
        want = os.path.relpath(path, top).replace(os.sep, "")
        digest = hashlib.sha1()
        try:
            with gzip.open(path) as src:
                while block := src.read(1 << 20):
                    digest.update(block)
            ok = digest.hexdigest() == want
        except (OSError, EOFError, zlib.error):
            ok = False
        bad += not ok
        print("file", name, want, "ok" if ok else "DAMAGED")
sys.exit(1 if bad else 0)
PY
    done
    [ "$bad" = 0 ] || die "inventory: damaged package files"
}
