#!/bin/bash
# Install group-bootstrap into an empty root and check the result.
#
# Usage (as root: file ownership, chroot for scriptlets, device nodes):
#   devenv/run --root bash /distro/install-root.sh /distro/work [--force]
#
# Needs the repository filled by commit-capsules.sh, commit-conary.sh and
# commit-group.sh, and the members.txt the last one wrote.  ROOT is /build/root (the ROOT environment variable
# overrides it, for the tests).  It must be absent or empty; --force removes
# and recreates it (lib/root_guard.sh; nothing else is ever removed).
#
# Runs `conary update group-bootstrap=LABEL --root ROOT` with dependency
# checking on (no --no-deps, no --resolve), imports Fedora's public key
# (fedora-45-key.asc) into the root's rpm database, without which a running
# system cannot install or roll back to a capsule, applies the presets to the
# units of the capsules, and then runs the checks of root_checks.py:
#   1. conary query --root lists the members and the group
#   2. rpm --root -qa NEVRAs equal the manifest's, without the capsules that our
#      packages replace (image-sources.txt), and each of ours is installed at
#      the version the group pins; the key is the only one in the database
#   3. conary verify --all --root: no difference except rpm %ghost files and
#      the accepted ones (root_checks.py ACCEPTED, each with its reason)
#   4. /etc/passwd and /etc/group hold root, sshd and the systemd-* users
#   5. chroot conary --version prints the version, chroot conary query lists
#      the same number of troves
# Every check is run and printed; the exit status is 1 if any failed.
# On success it writes the marker $ROOT.ok (removed first thing on every run);
# make-image.sh needs it.
# Log: $BOOT/logs/install-root.log (the install), install-root-checks.log.
#
# Another group's root, e.g. the test group (all unset or empty: as above):
#   ROOT_GROUP      the group installed instead of group-bootstrap
#   ROOT_CHANGESET  a changeset file of it (absolute), installed instead of
#                   ROOT_GROUP=LABEL: a dry run of commit-test-group.sh
#   ROOT_EXTRAS     file of the troves the root holds beyond group-bootstrap's,
#                   NAME or NAME=label/version per line
#                   (commit-test-group.sh writes it).  Each adds 1 to the counts
#                   of checks 1 and 5 and must be installed at that version
#                   (check 6); check 7 is what the offline install did for the
#                   service packages.
#   REPO_LABEL      the group's label
# With any of the first three set, ROOT must be given (never /build/root) and
# BOOT defaults to /build/warren-test/bootstrap.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# another group never shares a root or a state directory with group-bootstrap;
# before lib/repo.sh, which gives BOOT its default
if [ -n "${ROOT_GROUP:-}${ROOT_CHANGESET:-}${ROOT_EXTRAS:-}" ]; then
    case ${ROOT:-} in
    "" | /build/root | /build/root/*)
        echo "install-root: ROOT_GROUP, ROOT_CHANGESET and ROOT_EXTRAS need a ROOT of their own" >&2
        exit 2 ;;
    esac
    : "${BOOT:=/build/warren-test/bootstrap}"
fi
# shellcheck source=lib/repo.sh
. "$HERE/lib/repo.sh"
# shellcheck source=lib/root_guard.sh
. "$HERE/lib/root_guard.sh"

force=0
args=()
for a in "$@"; do
    case $a in
    --force) force=1 ;;
    *) args+=("$a") ;;
    esac
done
[ ${#args[@]} -eq 1 ] || { echo "usage: $0 WORKDIR [--force]" >&2; exit 2; }
[ -d "${args[0]}" ] || { echo "no directory ${args[0]}" >&2; exit 2; }
WORK=$(cd "${args[0]}" && pwd)
MANIFEST=$WORK/manifest.tsv
[ -f "$MANIFEST" ] || { echo "no manifest $MANIFEST" >&2; exit 2; }
MEMBERS=$WORK/group-bootstrap/members.txt
[ -s "$MEMBERS" ] || { echo "no $MEMBERS (run commit-group.sh)" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "install-root: run as root (devenv/run --root)" >&2; exit 2; }
ROOT=${ROOT:-/build/root}
CHECKS=$HERE/root_checks.py
LOG=$BOOT/logs/install-root.log
CLOG=$BOOT/logs/install-root-checks.log
GROUP=${ROOT_GROUP:-group-bootstrap}
TARGET=$GROUP=$REPO_LABEL
extras=()
if [ -n "${ROOT_EXTRAS:-}" ]; then
    [ -s "$ROOT_EXTRAS" ] || { echo "install-root: no extras file $ROOT_EXTRAS" >&2; exit 2; }
    while read -r spec; do
        [ -z "$spec" ] || extras+=("$spec")
    done < "$ROOT_EXTRAS"
fi
if [ -n "${ROOT_CHANGESET:-}" ]; then
    case $ROOT_CHANGESET in
    /*) [ -s "$ROOT_CHANGESET" ] ;;
    *) false ;;
    esac || { echo "install-root: ROOT_CHANGESET must be an absolute path of a changeset file, not '$ROOT_CHANGESET'" >&2; exit 2; }
    TARGET=$ROOT_CHANGESET
fi
# group-bootstrap's root holds the members and the group
troves=$((1 + ${#extras[@]}))

from_source=$(python3 "$CHECKS" from-source "$MEMBERS")

# a failed or interrupted install must not leave a root that looks complete
root_ok_clear "$ROOT"
root_prepare "$ROOT" "$force"

repo_init
trap repo_stop EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
repo_start

echo "install-root: $TARGET into $ROOT"
start=$SECONDS
rc=0
repo_conary update "$TARGET" --root "$ROOT" > "$LOG" 2>&1 || rc=$?
elapsed=$((SECONDS - start))
if [ "$rc" -ne 0 ]; then
    tail -40 "$LOG" >&2
    echo "install-root: FAILED (exit $rc after ${elapsed}s), log $LOG" >&2
    exit 1
fi
echo "install-root: installed in ${elapsed}s, log $LOG"
rpmkeys --root "$ROOT" --import "$HERE/fedora-45-key.asc" >> "$LOG" 2>&1 || {
    tail -5 "$LOG" >&2
    echo "install-root: cannot import fedora-45-key.asc" >&2
    exit 1
}
# Fedora's systemd did this when it was installed.  30-units does it for the
# packages of Warren; its work is not repeated here, check 7 looks at it.
preset_capsule_units() {
    local unit files
    local -a units=()
    files=$(rpm --root "$ROOT" -qal) || return 1
    while read -r unit; do
        [ ! -f "$ROOT$unit" ] || [ -L "$ROOT$unit" ] || units+=("${unit##*/}")
    done < <(grep -E '^/usr/lib/systemd/system/[^/]+\.(service|socket|timer|path|target|mount|slice)$' <<< "$files")
    [ ${#units[@]} -gt 0 ] || return 0
    echo "presets of the capsules' units: ${units[*]}"
    chroot "$ROOT" /usr/bin/env SYSTEMD_OFFLINE=1 systemctl preset -- "${units[@]}"
}
preset_capsule_units >> "$LOG" 2>&1 || {
    tail -5 "$LOG" >&2
    echo "install-root: cannot apply the presets to the units of the capsules" >&2
    exit 1
}
du -sxh "$ROOT" | sed 's/^/install-root: root size: /'

: > "$CLOG"
failed=0
# check LABEL CMD...: run, print the output, count a failure
check() {
    local label=$1 crc=0
    shift
    echo "--- $label" | tee -a "$CLOG"
    "$@" > "$BOOT/logs/check.step" 2>&1 || crc=$?
    tee -a "$CLOG" < "$BOOT/logs/check.step"
    if [ "$crc" -ne 0 ]; then
        echo "CHECK FAILED: $label (exit $crc)" | tee -a "$CLOG"
        failed=$((failed + 1))
    else
        echo "check ok: $label" | tee -a "$CLOG"
    fi
}

# the commands that produce a check's input are run first so that their own
# failure fails the check instead of being hidden in a pipe
c1() {
    repo_conary query --root "$ROOT" > "$BOOT/logs/ir-query.txt" &&
        python3 "$CHECKS" count "$MEMBERS" "$troves" < "$BOOT/logs/ir-query.txt"
}
# installed_at SPEC...: each trove is installed once, at its version where the
# spec, NAME[=label/version], gives one
installed_at() {
    local spec bad=0
    for spec in "$@"; do
        repo_conary query "${spec%%=*}" --full-versions --root "$ROOT" \
            > "$BOOT/logs/ir-extra.txt" &&
            python3 "$CHECKS" pinned "$spec" < "$BOOT/logs/ir-extra.txt" || bad=1
    done
    return "$bad"
}
# the fingerprint of fedora-45-key.asc; rpm lists a key as a package
FEDORA_KEY=4f50a6114cd5c6976a7f1179655a4b02f577861e
fedora_key() {
    local keys
    keys=$(rpm --root "$ROOT" -q gpg-pubkey --qf '%{VERSION}\n') &&
        [ "$keys" = "$FEDORA_KEY" ] || {
        echo "the keys of the rpm database are not Fedora's one: $keys" >&2
        return 1
    }
}
c2() {
    # shellcheck disable=SC2086 # the specs are words
    fedora_key && rpm --root "$ROOT" -qa --qf '%{NAME}\t%{EPOCHNUM}\t%{VERSION}\t%{RELEASE}\t%{ARCH}\n' \
        > "$BOOT/logs/ir-rpmqa.all" &&
        sed '/^gpg-pubkey\t/d' "$BOOT/logs/ir-rpmqa.all" > "$BOOT/logs/ir-rpmqa.txt" &&
        python3 "$CHECKS" nevra-diff "$MANIFEST" "$MEMBERS" < "$BOOT/logs/ir-rpmqa.txt" &&
        installed_at $from_source
}
# The shipped /etc/ld.so.conf of glibc, from the rpm of the work directory
shipped_ld_so_conf() {
    local rpms=("$WORK"/rpms/glibc-[0-9]*.rpm)
    [ "${#rpms[@]}" -eq 1 ] && [ -f "${rpms[0]}" ] || return 1
    rpm2cpio "${rpms[0]}" | cpio -i --to-stdout ./etc/ld.so.conf 2> /dev/null
}
# --all leaves out a group of a local cook, the one a changeset file holds, and
# everything below it: name it instead
verify_what=--all
[ -z "${ROOT_CHANGESET:-}" ] || verify_what=$GROUP
# set for another group's root, which must show that something was compared
verify_nonempty=
[ ${#extras[@]} -eq 0 ] || verify_nonempty=1
c3() {
    local vrc=0 ldopt=()
    # /etc/ld.so.conf is explained only for a root with a package of ours and
    # the file equal to the shipped one plus the lines Conary adds
    if [ -n "$from_source" ]; then
        shipped_ld_so_conf > "$BOOT/logs/ir-ld.so.conf.shipped" || {
            echo "cannot read glibc's shipped /etc/ld.so.conf from $WORK/rpms" >&2
            return 1
        }
        ldopt=(--ld-so-conf "$BOOT/logs/ir-ld.so.conf.shipped" "$ROOT/etc/ld.so.conf")
    fi
    # stdout is the list of differences; the warnings go to stderr
    repo_conary verify "${verify_what:---all}" --root "$ROOT" > "$BOOT/logs/ir-verify.txt" \
        2> "$BOOT/logs/ir-verify.err" || vrc=$?
    echo "conary verify exit status $vrc; output $BOOT/logs/ir-verify.txt, $BOOT/logs/ir-verify.err"
    if [ "$vrc" -ne 0 ]; then return 1; fi
    # setup's passwd always differs after an install: nothing at all means that
    # nothing was verified
    if [ -n "${verify_nonempty:-}" ] && [ ! -s "$BOOT/logs/ir-verify.txt" ]; then
        echo "conary verify compared nothing" >&2
        return 1
    fi
    # the rpm %ghost files: rpm owns them but does not install their content
    rpm --root "$ROOT" -qa --qf '[%{FILEFLAGS:fflags}\t%{FILENAMES}\n]' \
        > "$BOOT/logs/ir-ghosts.txt" &&
        python3 "$CHECKS" verify-classify "$BOOT/logs/ir-ghosts.txt" \
            ${ldopt[@]+"${ldopt[@]}"} < "$BOOT/logs/ir-verify.txt"
}
c4() { python3 "$CHECKS" passwd-check "$ROOT"; }
c5() {
    chroot "$ROOT" conary --version > "$BOOT/logs/ir-version.txt" 2>&1 &&
        python3 "$CHECKS" version 2.5.9 < "$BOOT/logs/ir-version.txt" &&
        chroot "$ROOT" conary query > "$BOOT/logs/ir-chroot-query.txt" 2>&1 &&
        python3 "$CHECKS" count "$MEMBERS" "$troves" < "$BOOT/logs/ir-chroot-query.txt"
}
c_fedora() {
    rpm --root "$ROOT" -qa --qf '%{NAME}\t%{SOURCERPM}\n' > "$BOOT/logs/ir-sources.all" &&
        sed '/^gpg-pubkey\t/d' "$BOOT/logs/ir-sources.all" > "$BOOT/logs/ir-sources.txt" &&
        python3 "$CHECKS" fedora-sources "$HERE/core-packages.toml" < "$BOOT/logs/ir-sources.txt"
}
c6() { installed_at "${extras[@]}"; }
c7() { python3 "$CHECKS" service-root "$ROOT"; }
check "1 conary query --root lists the members + $troves troves" c1
check "2 rpm -qa NEVRAs equal the manifest" c2
check "3 conary verify $verify_what: only accepted differences" c3
check "4 /etc/passwd and /etc/group" c4
check "5 chroot conary --version and query" c5
# in local mode every package is Fedora's
[ -z "$from_source" ] || check "no Fedora package that Warren builds" c_fedora
if [ ${#extras[@]} -gt 0 ]; then
    check "6 the extra troves at their versions" c6
    check "7 the service packages in the root" c7
fi
rm -f "$BOOT/logs/check.step"

if [ "$failed" -ne 0 ]; then
    echo "install-root: $failed check(s) FAILED, log $CLOG" >&2
    exit 1
fi
root_ok_set "$ROOT"
echo "install-root: all checks passed (install ${elapsed}s)"
