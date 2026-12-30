# The functions of BeakerLib that the tests of alternatives use.  A test that
# fails is counted, and the script ends with 1 then.
passes=0 failures=0

_result() {     # RC TEXT
    if [ "$1" = 0 ]; then passes=$((passes + 1)); echo "   [ PASS ] $2"
    else failures=$((failures + 1)); echo "   [ FAIL ] $2"; fi
}
rlJournalStart() { :; }
rlJournalPrintText() { :; }
rlJournalEnd() {
    echo "alternatives: $passes passed, $failures failed"
    [ "$failures" = 0 ] && [ "$passes" -gt 0 ]
}
rlGetTestState() { [ "$failures" = 0 ]; }
rlPhaseStart() { echo ":: ${2-$1}"; }
rlPhaseStartSetup() { echo ":: setup"; }
rlPhaseStartCleanup() { echo ":: cleanup"; }
rlPhaseEnd() { :; }
rlRun() {       # [-l|-s|-t] COMMAND [EXPECTED [TEXT]]
    local rc
    while [[ $1 == -* ]]; do shift; done
    eval "$1"; rc=$?
    case ",${2:-0}," in *",$rc,"*) _result 0 "$1" ;; *) _result 1 "$1 (rc=$rc)" ;; esac
    return $rc
}
rlAssertEquals() { [ "$2" = "$3" ]; _result $? "$1: $2 = $3"; }
