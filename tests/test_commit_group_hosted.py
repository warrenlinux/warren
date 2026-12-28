"""commit-group.sh in hosted mode takes our packages from their label and stops
on a failed query, cook or commit; a dry run commits nothing.

A byte copy of the script runs against a stub lib/repo.sh with canned rq
output (see script_stub.py).  Each failure test asserts the exit status, the
message and that no later step (commit, cook, verify) was called.
"""
import pytest

import manifest
from script_stub import run_copy, script_copy

SHA = "0" * 64
LABEL = "localhost@bootstrap:fc45"

ONE = "repo.warrenlinux.org@warren:1"

# repo_conary answers from canned files; SRC_RQ and SRC_RQ_EXIT decide the
# query of our package s; FAIL_CVC names a repo_cvc subcommand that fails.
STUB_REPO = r'''
repo_conary() {
    _log repo_conary "$@"
    case "$*" in
    "rq --labels") cat "$BOOT/stub-labels.txt" ;;
    "rq s=repo.warrenlinux.org@warren:1 --full-versions")
        echo "$SRC_RQ"; return "$SRC_RQ_EXIT" ;;
    "rq group-bootstrap=localhost@bootstrap:fc45 --troves --full-versions")
        cat "$BOOT/stub-group-troves.txt" ;;
    *) return 99 ;;
    esac
}
repo_cvc() {
    _log repo_cvc "$@"
    [ "$1" != "${FAIL_CVC:-}" ] || return 1
    case "$1 $2" in
    "cook ./"*) : > "group-bootstrap-$(sed -n "s/.*version = '\(.*\)'/\1/p" group-bootstrap.recipe).ccs" ;;
    esac
}
'''

ENTRIES = [manifest.Entry("aaa", "0", "1.0", "1.fc45", "aarch64", SHA),
           manifest.Entry("s", "0", "2.0", "1.fc45", "aarch64", SHA)]
FOUND = "s=/%s/2.0-1-1" % ONE


def run_script(tmp_path, mode="hosted", listed="s lib s\n", src_rq=(0, FOUND),
               fail_cvc="", **env):
    """Run commit-group.sh; returns (process, calls.log text)."""
    w = script_copy(tmp_path, "commit-group.sh", STUB_REPO,
                    links=("group_state.py", "source_state.py"))
    (w / "image-sources.txt").write_text(listed)
    work = tmp_path / "work"
    work.mkdir()
    manifest.write_manifest(ENTRIES, str(work / "manifest.tsv"))
    boot = tmp_path / "boot"
    boot.mkdir()
    (boot / "stub-labels.txt").write_text(
        "conary=%s/2.5.9-1-1\n" % LABEL)
    (boot / "stub-group-troves.txt").write_text("")
    return run_copy(w, "commit-group.sh", boot, [work], REPO_MODE=mode,
                    REPO_LABEL=LABEL, SRC=str(tmp_path / "no-src"),
                    SRC_RQ_EXIT=str(src_rq[0]), SRC_RQ=src_rq[1],
                    FAIL_CVC=fail_cvc, **env)


def test_dry_run_writes_the_members_and_commits_nothing(tmp_path):
    p, calls = run_script(tmp_path, DRY_RUN="1", DRY_DIR=str(tmp_path / "dry"))
    assert p.returncode == 0, p.stderr
    assert "dry run, nothing committed" in p.stdout
    assert (tmp_path / "dry" / "group-bootstrap.ccs").exists()
    out = tmp_path / "work" / "group-bootstrap"
    assert (out / "members.txt").read_text() == (
        "aaa=%s/1.0\nconary=%s/2.5.9\ns=%s/2.0-1-1\n" % (LABEL, LABEL, ONE))
    assert "components=['lib']" in (out / "group-bootstrap.recipe").read_text()
    assert "repo_cvc commit" not in calls and "repo_cvc newpkg" not in calls
    assert "rq group-bootstrap=" not in calls


def test_a_failed_dry_run_or_a_mistyped_one_commits_nothing(tmp_path):
    for name, value, code, fail in (("a", "1", 1, "cook"), ("b", "yes", 2, "")):
        d = tmp_path / name
        d.mkdir()
        p, calls = run_script(d, fail_cvc=fail, DRY_RUN=value,
                              DRY_DIR=str(d / "dry"))
        assert p.returncode == code
        assert "repo_cvc commit" not in calls and "newpkg" not in calls


def test_local_mode_has_capsules_only(tmp_path):
    p, calls = run_script(tmp_path, mode="local")
    assert "rq s=" not in calls
    assert "s=%s/2.0\n" % LABEL in (
        tmp_path / "work" / "group-bootstrap" / "members.txt").read_text()


@pytest.mark.parametrize("src_rq,said", [
    # a good line and a bad exit status: the status counts
    ((2, FOUND), "the query for s=%s failed" % ONE),
    ((0, ""), "want exactly one s on"),
    ((0, "s=/%s/2.0-1-1" % LABEL), "want exactly one s on")])
def test_no_build_of_ours_stops_before_cvc(tmp_path, src_rq, said):
    # the capsule must never be taken in its place
    p, calls = run_script(tmp_path, src_rq=src_rq)
    assert p.returncode == 1 and said in p.stderr
    assert "repo_cvc" not in calls
    assert "rq group-bootstrap=" not in calls


@pytest.mark.parametrize("fail,later", [
    ("cook", ["rq group-bootstrap="]),
    ("commit", ["repo_cvc cook", "rq group-bootstrap="]),
])
def test_failed_cook_or_commit_runs_no_later_step(tmp_path, fail, later):
    p, calls = run_script(tmp_path, fail_cvc=fail)
    assert p.returncode == 1
    assert "FAILED group-bootstrap, log" in p.stderr
    assert "repo_cvc %s" % fail in calls
    assert "cooked" not in p.stdout
    for step in later:
        assert step not in calls
