#!/bin/bash
# For the tests of the build alone, never installed.  Runs the regress tests of
# OpenSSH in four copies of the tree at once, each with its own port, and names
# every test that failed; "make tests" stops at the first one.
top=$PWD
all=$(printf 'p:\n\t@echo $(LTESTS)\n' |
      make -s -C regress -f Makefile -f - p) && [ -n "$all" ] || exit 1
rm -rf "$top.t"
mkdir -p "$top.t"
i=0
for t in $all; do
    # a test with a port of its own is not run beside another such test
    if grep -qE '(^|[^0-9])33([0-9][0-9])?([^0-9]|$)' "regress/$t.sh"; then
        echo "$t" >> "$top.t/0"
    else
        i=$((i % 4 + 1))
        echo "$t" >> "$top.t/$((i % 4))"
    fi
done
for n in 0 1 2 3; do
    (
        d=$top.t/tree$n
        cp -a "$top" "$d" && cd "$d" || exit 1
        while read -r t; do
            if make t-exec abs_top_srcdir="$d" BUILDDIR="$d" LTESTS="$t" \
                TEST_SSH_PORT=$((4300 + 100 * n)) > "../log.$t" 2>&1 < /dev/null
            then
                grep -aE '^(ok|SKIPPED|skipped)' "../log.$t" | sed "s/^/$t: /"
                echo "$t" >> ../passed
            else
                echo "$t: FAILED"
                tail -n 25 "../log.$t"
                echo "$t" >> ../failed
            fi
        done < "../$n"
    ) &
done
wait
want=$(echo $all | wc -w)
got=$(cat "$top.t/passed" 2> /dev/null | wc -l)
echo "regress: $got of $want tests passed; failed:" $(cat "$top.t/failed" 2> /dev/null)
[ "$got" -eq "$want" ]
