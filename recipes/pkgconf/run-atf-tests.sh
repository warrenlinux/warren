#!/bin/sh
# Warren: run pkgconf's own tests without kyua and atf, which no label has.
#
#   run-atf-tests.sh TESTDIR
#
# TESTDIR/Kyuafile names the programs TESTDIR/NAME.sh, as for kyua.  They are
# atf-sh programs that use atf_check, atf_get_srcdir,
# atf_test_case and atf_add_test_case.  Those four are written here, with the
# meaning atf gives them: atf_check runs a command and compares its exit
# status (0 unless -s exit:N), its output and its error output (each empty
# unless -o or -e says inline:TEXT, match:REGEX or ignore).  Every test case runs in its own
# empty directory and stops at its first failed check.  Exit 1 when a case
# fails, a program lists no case, or a case makes no check.
set -u
[ $# -eq 1 ] && [ -d "$1" ] || { echo "usage: $0 TESTDIR" >&2; exit 2; }
dir=$(cd "$1" && pwd)
top=$(mktemp -d) || exit 2
trap 'rm -rf "$top"' EXIT

atf_get_srcdir() { echo "$dir"; }
atf_test_case() { :; }
atf_add_test_case() { echo "$1" >> "$top/cases"; }
# expect WHAT SPEC FILE: compare FILE with SPEC
expect() {
    case $2 in
    ignore) return 0 ;;
    match:*) grep -Eq -- "${2#match:}" "$3" && return 0
        echo "$1 does not match '${2#match:}':"; cat "$3"; return 1 ;;
    empty) : > "$top/want" ;;
    inline:*) printf '%b' "${2#inline:}" > "$top/want" ;;
    *) echo "run-atf-tests: cannot check '$2'" >&2; return 1 ;;
    esac
    cmp -s "$top/want" "$3" && return 0
    echo "$1 differs (- expected, + found):"
    diff -u "$top/want" "$3"
    return 1
}
atf_check() {
    status=0 out=empty err=empty
    while getopts s:o:e: opt; do
        case $opt in
        s) case $OPTARG in
           exit:*[!0-9]* | exit:) echo "run-atf-tests: cannot check '$OPTARG'" >&2; exit 1 ;;
           exit:*) status=${OPTARG#exit:} ;;
           *) echo "run-atf-tests: cannot check '$OPTARG'" >&2; exit 1 ;;
           esac ;;
        o) out=$OPTARG ;;
        e) err=$OPTARG ;;
        *) exit 1 ;;
        esac
    done
    shift $((OPTIND - 1))
    OPTIND=1
    echo check >> "$top/checks"
    rc=0
    "$@" > "$top/stdout" 2> "$top/stderr" || rc=$?
    ok=1
    [ "$rc" = "$status" ] || { echo "exit status $rc, expected $status"; ok=; }
    expect "the output" "$out" "$top/stdout" || ok=
    expect "the error output" "$err" "$top/stderr" || ok=
    [ -n "$ok" ] || { echo "command: $*"; cat "$top/stderr"; exit 1; }
}

sed -n "s/^atf_test_program{name='\([^']*\)'}\$/\1/p" "$dir/Kyuafile" > "$top/programs"
[ -s "$top/programs" ] || { echo "run-atf-tests: $dir/Kyuafile names no program" >&2; exit 1; }
passed=0 failed=0
for p in $(cat "$top/programs"); do
    program=$dir/$p.sh
    : > "$top/cases"
    ( . "$program" && atf_init_test_cases ) || { echo "FAILED $p: cannot be read"; exit 1; }
    [ -s "$top/cases" ] || { echo "FAILED $p: lists no test case"; exit 1; }
    for t in $(cat "$top/cases"); do
        : > "$top/checks"
        rm -rf "$top/run" && mkdir "$top/run" || exit 1
        if ( . "$program" && cd "$top/run" && "${t}_body" ) > "$top/log" 2>&1 &&
           [ -s "$top/checks" ]; then
            passed=$((passed + 1))
        else
            failed=$((failed + 1))
            echo "FAILED $p:$t"
            [ -s "$top/checks" ] || echo "no check was made"
            cat "$top/log"
        fi
    done
done
echo "run-atf-tests: $passed passed, $failed failed"
[ "$failed" = 0 ] && [ "$passed" -gt 0 ]
