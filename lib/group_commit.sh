# shellcheck shell=bash
# Put a generated group recipe on the build label and cook the group, for
# commit-group.sh and commit-test-group.sh.  Source it after lib/repo.sh; it
# defines functions and does nothing else.

# group_dry_cook GROUP RECIPE VERSION DIR LOG: cook the recipe FILE into
# DIR/GROUP.ccs; nothing is committed
group_dry_cook() {
    local group=$1 recipe=$2 version=$3 dir=$4 log=$5 scratch=$BOOT/tmp/dry-$1
    rm -rf "${scratch:?}"
    mkdir -p "$scratch" "$dir" || return 1
    rm -f "${dir:?}/$group.ccs"
    cp "$recipe" "$scratch"/ || return 1
    # a recipe FILE: cvc writes a changeset and commits nothing
    if ! (cd "$scratch" && repo_cvc cook "./$group.recipe") > "$log" 2>&1; then
        tail -40 "$log" >&2
        echo "FAILED $group (dry run), log $log" >&2
        return 1
    fi
    mv "$scratch/$group-$version.ccs" "$dir/$group.ccs" || return 1
    rm -rf "${scratch:?}"
    echo "dry run, nothing committed: $dir/$group.ccs"
}

# group_commit_cook GROUP RECIPE VERSION ACTION: ACTION is the plan: full (new
# source), resync (new commit of the source) or cook (the source is there).
# Every step is chained with && / || return: the caller runs it in an `if`.
# A group has the flavor of its members.  Conary refuses a cook whose flavor is
# not that of the group before; ALLOW_FLAVOR_CHANGE=1 says that it is meant.
group_commit_cook() {
    local group=$1 recipe=$2 version=$3 action=$4 dir=$BOOT/checkouts/$1 flavor=()
    [ "${ALLOW_FLAVOR_CHANGE:-0}" != 1 ] || flavor=(--allow-flavor-change)
    rm -rf "${dir:?}"
    case $action in
    full)
        mkdir -p "$dir" || return 1
        # a copy: /build is another filesystem, a hard link cannot work;
        # newpkg adds a recipe that is already in the directory
        cp "$recipe" "$dir"/ || return 1
        (cd "$dir" && repo_cvc newpkg --dir . "$group" &&
            repo_cvc commit -m "$group $version") || return 1
        ;;
    resync)
        (cd "$BOOT/checkouts" && repo_cvc checkout --dir "$dir" "$group") ||
            return 1
        cp "$recipe" "$dir"/ || return 1
        (cd "$dir" && repo_cvc commit -m "$group $version") || return 1
        ;;
    esac
    (cd "$BOOT/tmp" && repo_cvc cook "${flavor[@]}" "$group") || return 1
    rm -rf "${dir:?}"
}
