"""install-root.sh in hosted mode leaves no ROOT.ok after a failure.

A byte copy of the script runs against a stub lib/repo.sh and PATH stubs for
id (so the root gate passes unprivileged), rpm and chroot; see script_stub.py.
The fixture is green in local mode (the positive control), so each failure
test fails only through the guard it names.  Every member is a capsule unless a
test says otherwise, so check 3 never needs glibc's rpm.
"""
import os
import subprocess

import pytest

import manifest
from script_stub import run_copy, script_copy, stub_tools

SHA = "0" * 64
LABEL = "localhost@bootstrap:fc45"
ENTRIES = [manifest.Entry("aaa", "0", "1.0", "1.fc45", "aarch64", SHA),
           manifest.Entry("s", "0", "2.0", "1.fc45", "aarch64", SHA)]

# The update fills ROOT/etc even when it fails, so in local mode (green
# fixture) only the update guard stops a run that would write ROOT.ok.  The query lists manifest + 2 troves; s has an :rpm component.
STUB_REPO = r'''
repo_conary() {
    _log repo_conary "$@"
    case "$*" in
    "update group-bootstrap=$REPO_LABEL --root $ROOT")
        mkdir -p "$ROOT/etc"
        [ -z "${SEED_ROOT:-}" ] || cp -R "$BOOT/stub-root/." "$ROOT/"
        printf 'root:x:0:0::/root:/bin/sh\nsshd:x:74:74::/:/sbin/nologin\nsystemd-x:x:990:990::/:/sbin/nologin\n' > "$ROOT/etc/passwd"
        printf 'root:x:0:\nsshd:x:74:\nsystemd-x:x:990:\n' > "$ROOT/etc/group"
        return "${UPDATE_RC:-0}" ;;
    "update ${ROOT_CHANGESET:-none} --root $ROOT" | "update group-warren-test=$REPO_LABEL --root $ROOT")
        mkdir -p "$ROOT/etc" "$ROOT/var/lib/warren"
        cp -R "$BOOT/stub-root/." "$ROOT/" ;;
    "query chrony --full-versions --root $ROOT")
        echo "chrony=/repo.warrenlinux.org@warren:1-test/${CHRONY_VERSION:-4.9-1-1}" ;;
    "query group-warren-test --full-versions --root $ROOT")
        echo "group-warren-test=/repo.warrenlinux.org@warren:1-test/test_1-1-1" ;;
    "verify group-warren-test --root $ROOT" | "verify --all --root $ROOT")
        [ -n "${VERIFY_EMPTY:-}" ] || cat "$BOOT/stub-verify.txt" ;;
    "query --root $ROOT") cat "$BOOT/stub-query.txt" ;;
    "query s --full-versions --root $ROOT") echo "s=/$S_INSTALLED" ;;
    *) return 99 ;;
    esac
}
'''

KEY = "4f50a6114cd5c6976a7f1179655a4b02f577861e"
TOOLS = {
    "id": '[ "$1" = -u ] && { echo 0; exit 0; }; exec /usr/bin/id "$@"',
    "rpmkeys": '[ -s "$4" ] && exit "${KEY_RC:-0}"',
    "rpm": 'case "$*" in *FILEFLAGS*) ;; *" -qal") printf "%s\\n" ${CAPSULE_FILES:-} ;; '
           '*"-q gpg-pubkey"*) echo "${KEYS-' + KEY + '}" ;; '
           '*SOURCERPM*) printf "aaa\\t%s-1.0-1.fc45.src.rpm\\n" "${AAA_SOURCE:-aaa}"; '
           'printf "gpg-pubkey\\t(none)\\n" ;; *) cat "$BOOT/stub-rpmqa.txt"; '
           'printf "gpg-pubkey\\t0\\tabc\\t1\\t(none)\\n" ;; esac',
    "chroot": 'case "$*" in *--version*) echo 2.5.9 ;; '
              '*"systemctl preset"*) echo "$*" >> "$BOOT/presets"; exit "${PRESET_RC:-0}" ;; '
              '*) cat "$BOOT/stub-query.txt" ;; esac',
}


def run_script(tmp_path, mode, update_rc=0, stale_marker=False, verify="",
               extra_query=(), stub_root=None, env_extra=None, s_member=None,
               s_rpm=True):
    """Run install-root.sh; returns (process, calls.log text, ROOT.ok path)."""
    w = script_copy(tmp_path, "install-root.sh", STUB_REPO,
                    links=("lib/root_guard.sh", "root_checks.py", "core-packages.toml", "fedora-45-key.asc",
                           "source_state.py"))
    work = tmp_path / "work"
    work.mkdir()
    manifest.write_manifest(ENTRIES, str(work / "manifest.tsv"))
    (work / "group-bootstrap").mkdir()
    (work / "group-bootstrap" / "members.txt").write_text(
        "aaa=%s/1.0\ns=%s\nconary=%s/2.5.9\n"
        % (LABEL, s_member or LABEL + "/2.0", LABEL))
    boot = tmp_path / "boot"
    boot.mkdir()
    (boot / "stub-query.txt").write_text(
        "".join("%s=1-1-1\n" % n
                for n in ("aaa", "s", "conary", "group") + tuple(extra_query)))
    (boot / "stub-verify.txt").write_text(verify)
    (boot / "stub-root").mkdir()
    if stub_root:
        stub_root(boot / "stub-root")
    (boot / "stub-rpmqa.txt").write_text(
        "".join("%s\t%s\t%s\t%s\t%s\n" % (e.name, e.epoch, e.version,
                                          e.release, e.arch)
                for e in ENTRIES if e.name != "s" or s_rpm))
    root = tmp_path.resolve() / "root"     # the update stub fills it
    marker = tmp_path.resolve() / "root.ok"
    if stale_marker:
        marker.write_text("")
    stubs = stub_tools(tmp_path, TOOLS)
    env = dict(REPO_MODE=mode, REPO_LABEL=LABEL, ROOT=str(root),
               UPDATE_RC=str(update_rc),
               PATH=str(stubs) + os.pathsep + os.environ["PATH"])
    env.update(env_extra or {})
    p, calls = run_copy(w, "install-root.sh", boot, [work], **env)
    return p, calls, marker


UNIT = "/usr/lib/systemd/system/"


def capsule_units(root):
    (root / UNIT[1:]).mkdir(parents=True)
    (root / UNIT[1:] / "a.service").write_text("")
    (root / UNIT[1:] / "ours.service").write_text("")
    (root / UNIT[1:] / "alias.service").symlink_to("a.service")


@pytest.mark.parametrize("rc", [0, 1])
def test_the_presets_are_applied_to_the_units_of_the_capsules(tmp_path, rc):
    files = [UNIT + n for n in ("a.service", "alias.service", "gone.timer",
                                "x.service.d/y.conf")] + ["/usr/bin/a"]
    p, _, marker = run_script(tmp_path, "local", stub_root=capsule_units, env_extra={
        "CAPSULE_FILES": " ".join(files), "PRESET_RC": str(rc),
        "ROOT_CHANGESET": "", "SEED_ROOT": "1"})
    asked = (tmp_path / "boot" / "presets").read_text().splitlines()
    # not our own unit, an alias, a drop-in or a file that is not there
    assert [l.split("systemctl ")[1] for l in asked] == ["preset -- a.service"]
    assert (p.returncode, marker.exists()) == ((0, True) if rc == 0 else (1, False))


def test_green_fixture_writes_the_marker(tmp_path):
    p, calls, marker = run_script(tmp_path, "local")
    assert p.returncode == 0, p.stdout + p.stderr
    assert marker.exists()
    assert "check ok: 2 rpm -qa NEVRAs equal the manifest" in p.stdout


@pytest.mark.parametrize("env, said", [
    ({"KEY_RC": "1"}, "cannot import fedora-45-key.asc"),
    ({"KEYS": ""}, "are not Fedora's one"),
    ({"KEYS": KEY + "\n1234"}, "are not Fedora's one")])
def test_the_root_has_the_key_of_fedora_and_no_other(tmp_path, env, said):
    p, _, marker = run_script(tmp_path, "local", env_extra=env)
    assert p.returncode == 1
    assert said in p.stdout + p.stderr
    assert not marker.exists()


@pytest.mark.parametrize("mode", ["local", "hosted"])
def test_failed_update_leaves_no_marker_and_runs_no_check(tmp_path, mode):
    p, calls, marker = run_script(tmp_path, mode, update_rc=3,
                                  stale_marker=True)
    assert p.returncode == 1
    assert "install-root: FAILED (exit 3 after" in p.stderr
    assert not marker.exists()
    assert "repo_conary update" in calls
    for later in ("repo_conary query", "repo_conary verify", "rpm ", "chroot "):
        assert later not in calls


OURS = "repo.warrenlinux.org@warren:1/2.0-1-1"
FEDORA_CHECK = "no Fedora package that Warren builds"


@pytest.mark.parametrize("s_member, source, said", [
    (OURS, "aaa", "check ok: "),
    (OURS, "util-linux", "CHECK FAILED: "),
    # a root of capsules only
    (None, "util-linux", None)])
def test_a_fedora_package_that_warren_builds_stops(tmp_path, s_member, source, said):
    p, _, marker = run_script(tmp_path, "hosted", s_member=s_member,
                              s_rpm=not s_member,
                              env_extra={"S_INSTALLED": OURS, "AAA_SOURCE": source})
    if said:
        assert said + FEDORA_CHECK in p.stdout, p.stdout
    else:
        assert FEDORA_CHECK not in p.stdout
        assert marker.exists()


@pytest.mark.parametrize("mode", ["local", "hosted"])
@pytest.mark.parametrize("s_rpm,installed,said", [
    (False, OURS, None),
    (True, OURS, "extra   s-0:2.0-1.fc45.aarch64"),
    (False, LABEL + "/2.0-1-1", "want s=%s once" % OURS)])
def test_our_package_in_place_of_a_capsule(tmp_path, mode, s_rpm, installed,
                                           said):
    p, _, marker = run_script(tmp_path, mode, stale_marker=True,
                              s_member=OURS, s_rpm=s_rpm,
                              env_extra={"S_INSTALLED": installed})
    if said:
        assert "CHECK FAILED: 2 rpm -qa NEVRAs" in p.stdout and said in p.stdout
    else:
        assert "check ok: 2 rpm -qa NEVRAs equal the manifest" in p.stdout
    # check 3 needs glibc's rpm, which this work directory does not have
    assert "cannot read glibc's shipped /etc/ld.so.conf" in p.stdout
    assert p.returncode == 1 and not marker.exists()


def test_no_members_file_stops_before_the_root_is_touched(tmp_path):
    w = script_copy(tmp_path, "install-root.sh", STUB_REPO,
                    links=("lib/root_guard.sh", "root_checks.py"))
    (tmp_path / "manifest.tsv").write_text("")
    p, calls = run_copy(w, "install-root.sh", tmp_path, [tmp_path],
                        ROOT=str(tmp_path / "root"))
    assert p.returncode == 2 and "run commit-group.sh" in p.stderr
    assert "repo_" not in calls


# --- another group's root -----------------------------------------------------

# one line of `conary verify`: setup's passwd after the sysusers files
VERIFY = ("Update  setup (/localhost@bootstrap:fc45/2.15.1-1-1 -> "
          "/localhost@bootstrap:fc45//local@local:LOCAL/2.15.1-1-1)\n"
          "   Mod -rw-r--r--    1 root     root         1130 2026-12-24 "
          "23:44:11 UTC /etc/passwd\n")
UNITS = ("chrony-wait.service", "chronyd-restricted.service",
         "chronyd.service", "warrentestd.service")
EXTRAS = ["group-warren-test",
          "chrony=repo.warrenlinux.org@warren:1-test/4.9-1-1"]


def service_tree(root, enabled=("chronyd.service", "warrentestd.service"),
                 known=UNITS, missing=None, installed=UNITS):
    """What the offline install of the service packages leaves.  missing: the
    file, passwd or group, that has no chrony."""
    units = root / "usr" / "lib" / "systemd" / "system"
    units.mkdir(parents=True)
    for unit in installed:
        (units / unit).write_text("")
    (root / "etc").mkdir()
    names = ("root", "sshd", "systemd-x", "chrony", "warrentest")
    for name, line in (("passwd", "%s:x:1:1::/:/bin/sh\n"),
                       ("group", "%s:x:1:\n")):
        (root / "etc" / name).write_text("".join(
            line % n for n in names if (name, n) != (missing, "chrony")))
    (root / "etc" / "chrony.keys").write_text("")
    (root / "var" / "lib" / "warren").mkdir(parents=True)
    (root / "var" / "lib" / "warren" / "units").write_text(
        "".join(u + "\n" for u in known))
    wants = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants.mkdir(parents=True)
    for unit in enabled:
        (wants / unit).symlink_to("/usr/lib/systemd/system/" + unit)


def run_group(tmp_path, extras=EXTRAS, changeset=False, verify=VERIFY,
              extra_query=("chrony", "group-warren-test"), tree=service_tree,
              **env):
    spec = tmp_path / "extras.txt"
    spec.write_text("".join(e + "\n" for e in extras))
    env = dict(env, ROOT_GROUP="group-warren-test", ROOT_EXTRAS=str(spec))
    if changeset:
        ccs = tmp_path / "group.ccs"
        ccs.write_text("changeset")
        env["ROOT_CHANGESET"] = str(ccs)
    return run_script(tmp_path, "local", verify=verify, stub_root=tree,
                      extra_query=extra_query, env_extra=env)


@pytest.mark.parametrize("changeset", [False, True])
def test_group_root_passes_all_checks(tmp_path, changeset):
    p, calls, marker = run_group(tmp_path, changeset=changeset)
    assert p.returncode == 0, p.stdout + p.stderr
    assert marker.exists()
    assert "troves 6, expected 6" in p.stdout       # checks 1 and 5
    assert p.stdout.count("troves 6, expected 6") == 2
    assert "check ok: 6 the extra troves at their versions" in p.stdout
    assert "check ok: 7 the service packages in the root" in p.stdout
    assert "/var/lib/chrony absent: left to the boot" in p.stdout
    if changeset:
        assert "repo_conary update %s --root" % (tmp_path / "group.ccs") in calls
        assert "repo_conary verify group-warren-test --root" in calls
        assert "verify --all" not in calls
    else:
        assert "repo_conary update group-warren-test=%s --root" % LABEL in calls
        assert "repo_conary verify --all --root" in calls


def test_units_of_other_packages_may_be_in_the_known_list(tmp_path):
    more = tuple(UNITS) + ("sshd.service",)
    p, _, _ = run_group(tmp_path, tree=lambda r: service_tree(
        r, known=more, installed=more))
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.parametrize("kwargs,failed", [
    ({"extra_query": ("chrony",)}, "1 conary query --root lists"),
    ({"CHRONY_VERSION": "4.9-2-1"}, "6 the extra troves"),
    ({"verify": ""}, "3 conary verify --all"),
    ({"verify": VERIFY.replace("/etc/passwd", "/etc/chrony.keys")},
     "3 conary verify --all"),
    ({"tree": lambda r: service_tree(r, enabled=(
        "chronyd.service", "warrentestd.service",
        "chronyd-restricted.service"))}, "7 the service packages"),
    ({"tree": lambda r: service_tree(r, enabled=("warrentestd.service",))},
     "7 the service packages"),
    ({"tree": lambda r: service_tree(r, known=UNITS[1:])},
     "7 the service packages"),
    ({"tree": lambda r: service_tree(r, installed=UNITS[1:])},
     "7 the service packages"),
    ({"tree": lambda r: service_tree(r, missing="passwd")},
     "7 the service packages"),
    ({"tree": lambda r: service_tree(r, missing="group")},
     "7 the service packages"),
], ids=["count", "version", "nothing-verified", "difference", "restricted-on",
        "chronyd-off", "known-list", "not-installed",
        "no-user", "no-group"])
def test_group_root_check_fails(tmp_path, kwargs, failed):
    p, _, marker = run_group(tmp_path, **kwargs)
    assert p.returncode == 1, p.stdout + p.stderr
    assert "CHECK FAILED: " + failed in p.stdout
    assert not marker.exists()


def test_default_root_has_no_extra_checks(tmp_path):
    p, calls, _ = run_script(tmp_path, "local")
    assert "troves 4, expected 4" in p.stdout
    assert "CHECK OK: 6" not in p.stdout and "--- 6 " not in p.stdout
    assert "repo_conary update group-bootstrap=%s --root" % LABEL in calls
    assert "repo_conary verify --all --root" in calls


# stands in for lib/root_guard.sh where ROOT is a real path: whatever the
# script does, nothing outside the test directory is touched
STUB_GUARD = '''
root_ok_clear() { echo "repo_guard_passed $1" >> "$BOOT/calls.log"; exit 9; }
'''


@pytest.mark.parametrize("name", ["ROOT_GROUP", "ROOT_CHANGESET",
                                  "ROOT_EXTRAS"])
@pytest.mark.parametrize("root", ["", "/build/root", "/build/root/x"])
def test_another_group_never_gets_the_default_root(tmp_path, name, root):
    w = script_copy(tmp_path, "install-root.sh", STUB_REPO)
    (w / "lib" / "root_guard.sh").write_text(STUB_GUARD)
    env = {name: "x", "ROOT": root,
           "PATH": str(stub_tools(tmp_path, TOOLS)) + os.pathsep
           + os.environ["PATH"]}
    p, calls = run_copy(w, "install-root.sh", tmp_path, [tmp_path], **env)
    assert p.returncode == 2 and "need a ROOT of their own" in p.stderr, p.stderr
    assert "repo_" not in calls


@pytest.mark.parametrize("name,value,message", [
    ("ROOT_CHANGESET", "relative.ccs", "must be an absolute path"),
    ("ROOT_CHANGESET", "/nonexistent.ccs", "must be an absolute path"),
    ("ROOT_EXTRAS", "/nonexistent", "no extras file"),
])
def test_bad_group_option(tmp_path, name, value, message):
    p, calls, _ = run_script(tmp_path, "local", env_extra={name: value})
    assert p.returncode == 2 and message in p.stderr
    assert "repo_" not in calls


@pytest.mark.parametrize("group,boot", [
    ("group-warren-test", "/build/warren-test/bootstrap"), (None, "")])
def test_state_directory_of_another_group(tmp_path, group, boot):
    """Without BOOT: the default of lib/repo.sh, never for another group."""
    w = script_copy(tmp_path, "install-root.sh",
                    'REPO_LABEL=x\nrepo_init() { echo "BOOT=$BOOT"; exit 7; }\n',
                    links=("lib/root_guard.sh", "root_checks.py", "core-packages.toml", "fedora-45-key.asc",
                           "source_state.py"))
    # the stub library wants BOOT: give it the empty default here
    stub = w / "lib" / "repo.sh"
    stub.write_text(stub.read_text().replace(': "${BOOT:?}"', ': "${BOOT:=}"'))
    (tmp_path / "manifest.tsv").write_text("")
    (tmp_path / "group-bootstrap").mkdir()
    (tmp_path / "group-bootstrap" / "members.txt").write_text("a=l/1\n")
    env = dict(os.environ, ROOT=str(tmp_path.resolve() / "root"),
               PATH=str(stub_tools(tmp_path, TOOLS)) + os.pathsep
               + os.environ["PATH"])
    env.pop("BOOT", None)
    env.pop("ROOT_GROUP", None)
    if group:
        env["ROOT_GROUP"] = group
    p = subprocess.run(["bash", str(w / "install-root.sh"), str(tmp_path)],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 7 and "BOOT=%s\n" % boot in p.stdout, p.stderr
