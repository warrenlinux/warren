#!/bin/bash
# Generate, commit and cook group-bootstrap: the capsules of the manifest, our
# packages in place of the capsules that image-sources.txt names, and conary.
#
# Usage (in the container):  commit-group.sh WORKDIR
#   devenv/run env REPO_MODE=hosted DRY_RUN=1 bash /distro/commit-group.sh /distro/work
#   devenv/run env REPO_MODE=hosted bash /distro/commit-group.sh /distro/work
#
# DRY_RUN=1 cooks the recipe FILE into $DRY_DIR/group-bootstrap.ccs and commits
# nothing.  Both runs write WORKDIR/group-bootstrap/: the recipe and
# members.txt, NAME=label/version of each member, which install-root.sh and
# boot-vm.sh compare the root and the guest with.
#
# WORKDIR holds manifest.tsv.  The recipe is generated into
# WORKDIR/group-bootstrap/group-bootstrap.recipe (group_state.py render): one
# r.add per manifest line plus conary, each pinned to its upstream version on
# the label.  conary's version is read from the label (run commit-conary.sh
# first); it is not derived from the checkout's HEAD, which can be ahead of
# the cooked conary.  The group version is a content digest (group_state.py
# version): the same content prints "skip", a changed manifest, conary or
# recipe setting recooks.  Dependency checking and path-conflict checking are
# on (see docs/build-notes.md).  After the cook the group's members must be
# exactly the pinned ones.  In local mode there are no builds of our own and
# every member is a capsule.
#
# Environment: DRY_DIR (/build/bootstrap-dry); ALLOW_FLAVOR_CHANGE=1 for one run
# in which members with another build option (SELinux) change the flavor of the
# group.  Log: $BOOT/logs/group.log.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=lib/repo.sh
. "$HERE/lib/repo.sh"
# shellcheck source=lib/group_commit.sh
. "$HERE/lib/group_commit.sh"

[ $# -eq 1 ] || { echo "usage: $0 WORKDIR" >&2; exit 2; }
[ -d "$1" ] || { echo "no directory $1" >&2; exit 2; }
WORK=$(cd "$1" && pwd)
MANIFEST=$WORK/manifest.tsv
# anything but these is refused: a mistyped dry run must not commit
case ${DRY_RUN:-0} in
0 | 1) ;;
*) echo "commit-group: DRY_RUN must be 0 or 1, not '$DRY_RUN'" >&2; exit 2 ;;
esac
: "${DRY_DIR:=/build/bootstrap-dry}"
[ -f "$MANIFEST" ] || { echo "no manifest $MANIFEST" >&2; exit 2; }
STATE=$HERE/group_state.py
OUT=$WORK/group-bootstrap
LOG=$BOOT/logs/group.log
GROUP=group-bootstrap

repo_init
trap repo_stop EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
repo_start

RQ=$BOOT/rq-group.txt
repo_conary rq --labels > "$RQ"

# the checkout's own version, only to warn when the cooked conary differs
head_version=
if commit=$(git -C "$SRC" rev-parse --short=12 HEAD 2>/dev/null); then
    head_version=$(python3 "$HERE/conary_state.py" version "$SRC/Makefile" \
        "$commit" 2>/dev/null) || head_version=
fi
conary_version=$(python3 "$STATE" conary "$REPO_LABEL" ${head_version:+"$head_version"} < "$RQ") || {
    echo "commit-group: cannot pick conary's version from $REPO_LABEL" >&2
    exit 1
}
if [ "$conary_version" != "$head_version" ]; then
    echo "commit-group: WARNING: conary on the label is $conary_version, the checkout at $SRC is ${head_version:-unknown}; the group pins the label's" >&2
fi
# Our packages (image-sources.txt), each pinned to its latest version by
# Conary's order (no --all-versions).  A failed query stops the script: the
# capsule is never pinned instead.
sources=()
if [ "$REPO_MODE" = hosted ]; then
    listed=$(python3 "$STATE" sources "$HERE/image-sources.txt")
    while read -r spec; do
        repo_conary rq "$spec" --full-versions < /dev/null > "$BOOT/rq-source-${spec%%=*}.txt" || {
            echo "commit-group: the query for $spec failed" >&2
            exit 1
        }
    done <<< "$listed"
    sources=(--sources "$HERE/image-sources.txt" "$BOOT")
fi
# state COMMAND: group_state.py COMMAND for the members of this run
state() {
    python3 "$STATE" ${sources[@]+"${sources[@]}"} "$1" "$MANIFEST" "$conary_version" "$REPO_LABEL"
}
version=$(state version)
echo "commit-group: $GROUP $version (conary $conary_version)"

mkdir -p "$OUT"
for kind in render members; do
    case $kind in render) file=$OUT/$GROUP.recipe ;; members) file=$OUT/members.txt ;; esac
    state "$kind" > "$file.part"
    mv "$file.part" "$file"
done

# the dry run ends here: nothing below it is reached
if [ "${DRY_RUN:-0}" = 1 ]; then
    group_dry_cook "$GROUP" "$OUT/$GROUP.recipe" "$version" "$DRY_DIR" "$LOG"
    exit 0
fi

# the cooked group's members against the manifest; prints the count line
verify_group() {
    repo_conary rq "$GROUP=$REPO_LABEL" --troves --full-versions \
        > "$BOOT/rq-group-troves.txt" && state verify < "$BOOT/rq-group-troves.txt"
}

action=$(python3 "$STATE" plan "$version" "$REPO_LABEL" < "$RQ")
if [ "$action" = skip ]; then
    echo "commit-group: skip, $GROUP=$version is already on $REPO_LABEL"
    verify_group || { echo "FAILED $GROUP: members do not match the pins" >&2; exit 1; }
    exit 0
fi
echo "commit-group: $action"

if ! group_commit_cook "$GROUP" "$OUT/$GROUP.recipe" "$version" "$action" > "$LOG" 2>&1; then
    echo "FAILED $GROUP, log $LOG" >&2
    exit 1
fi
echo "commit-group: cooked $GROUP=$version, log $LOG"
if ! verify_group; then
    echo "FAILED $GROUP: members do not match the pins" >&2
    exit 1
fi
echo "commit-group: cook warnings (count per class, from $LOG):"
python3 "$HERE/capsule_state.py" warnings "$LOG"
