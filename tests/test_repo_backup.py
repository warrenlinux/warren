"""The backup commands of repo-vm.sh, with the fakes of test_repo_vm_sh.py.

restic, pg_dump and pg_restore are fakes too: the fake restic keeps snapshots as
directories in STUB_DIR/restic and logs its arguments.  The real tools are
used in the rehearsal described in docs/build-notes.md.
"""
import datetime
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from test_repo_vm_sh import (  # noqa: F401  (env and up are fixtures)
    calls, env, run, st, up)

SECRETS = {"RESTIC_REPOSITORY": "s3:https://objects.example.com/bucket",
           "RESTIC_PASSWORD": "restic-pass-word-0123",
           "AWS_ACCESS_KEY_ID": "ACCESSKEYID012345",
           "AWS_SECRET_ACCESS_KEY": "secret-access-key=with/equals="}
FIELDS = {"repository": "RESTIC_REPOSITORY", "restic_password": "RESTIC_PASSWORD",
          "access_key_id": "AWS_ACCESS_KEY_ID",
          "secret_access_key": "AWS_SECRET_ACCESS_KEY"}
HIDDEN = [v for k, v in SECRETS.items() if k != "RESTIC_REPOSITORY"]
CONTENTS = ("srv/conary-repos/contents", "srv/conary-repos/warren/contents")

RESTIC = r"""#!/usr/bin/env python3
import datetime, json, os, shutil, sys
stub, args = os.environ["STUB_DIR"], sys.argv[1:]
repo = os.path.join(stub, "restic")
with open(os.path.join(stub, "restic.calls"), "a") as log:
    log.write(" ".join(args) + "\n")
with open(os.path.join(stub, "restic.env"), "w") as out:
    for n in ("RESTIC_REPOSITORY", "RESTIC_PASSWORD", "AWS_ACCESS_KEY_ID",
              "AWS_SECRET_ACCESS_KEY"):
        out.write("%s=%s\n" % (n, os.environ[n]))
fail = dict(p.split(":") for p in os.environ.get("STUB_RESTIC", "").split())
if args[0] in fail:
    sys.exit(int(fail[args[0]]))
index = os.path.join(repo, "index.json")
if args[0] == "init":
    os.makedirs(repo)
    json.dump([], open(index, "w"))
    sys.exit()
if not os.path.exists(index):
    sys.exit(10)
snaps = json.load(open(index))
if args[0] == "backup":
    sid = "%064x" % (len(snaps) + 0xabc)
    for path in [a for a in args[1:] if a.startswith("/")]:
        shutil.copytree(path, os.path.join(repo, sid) + path)
    now = datetime.datetime.now(datetime.timezone.utc)
    snaps.append({"id": sid, "tags": [], "time": now.strftime("%Y-%m-%dT%H:%M:%S.123456789+00:00")})
    print(json.dumps({"message_type": "status"}))
    print(json.dumps({"message_type": "summary", "snapshot_id": sid},
                     separators=(",", ":")))
elif args[0] == "tag":
    next(s for s in snaps if s["id"] == args[-1])["tags"].append(args[2])
elif args[0] == "snapshots":
    want = args[args.index("--tag") + 1] if "--tag" in args else None
    print(json.dumps([s for s in snaps if want is None or want in s["tags"]]))
elif args[0] == "restore":
    assert args[args.index("--target") + 1] == "/"
    top = os.path.join(repo, args[1])
    for d, _, files in os.walk(top):
        for f in files:
            dest = "/" + os.path.relpath(os.path.join(d, f), top)
            assert dest.startswith(os.environ["ROOT"] + "/")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(os.path.join(d, f), dest)
json.dump(snaps, open(index, "w"))
"""

TOOLS = {
    "restic": RESTIC,
    "pg_dump": r"""#!/bin/bash
echo "dump of ${*: -1}"; echo "pg_dump ${*: -1}" >> "$STUB_DIR/restic.calls"
exit ${STUB_DUMP_RC:-0}
""",
    "pg_restore": r"""#!/bin/bash
if [ "$1" = --list ]; then exit ${STUB_LIST_RC:-0}; fi
cat > "$STUB_DIR/loaded.${*: -1}"
""",
    "timeout": "#!/bin/bash\nshift\n[ -z \"${STUB_AWAY:-}\" ] || exit 124\nexec \"$@\"\n",
    "flock": "#!/bin/bash\nexit ${STUB_FLOCK_RC:-0}\n",
    "qm": r"""#!/bin/bash
echo "$*" >> "$STUB_DIR/qm.calls"
[ "${*: -1}" != "${STUB_QM_FAIL:-}" ] || { echo "403 policy: permission denied" >&2; exit 1; }
cat "$STUB_DIR/qm.${*: -1}"
""",
}
# the fake interpreter of test_repo_vm_sh.py, but real for the backup's own code
PYTHON = r"""#!/bin/bash
case $1 in
    -c) case $2 in *snapshot* | *snaps*) exec %(py)s "$@" ;; esac ;;
    -) [ $# -eq 1 ] || exec %(py)s "$@" ;;
esac
exec "$(dirname "$0")/fakepython" "$@"
""" % {"py": sys.executable}


@pytest.fixture
def benv(env, up, tmp_path):  # noqa: F811
    bin_ = tmp_path / "bin"
    for name, body in dict(TOOLS, backuppython=PYTHON).items():
        (bin_ / name).write_text(body)
        (bin_ / name).chmod(0o755)
    for field, name in FIELDS.items():
        # qm ends a value with a newline or not; both must work
        end = "\n" if field == "repository" else ""
        with open(os.path.join(env["STUB_DIR"], "qm." + field), "w") as f:
            f.write(SECRETS[name] + end)
    os.makedirs(os.path.join(env["ROOT"], "run"), exist_ok=True)
    for top in CONTENTS:
        add_file(env, top, b"content of " + top.encode())
    e = dict(env, PYTHON=str(bin_ / "backuppython"), QM=str(bin_ / "qm"))
    for name in ("BACKUP_SETTINGS", "BACKUP_QM_PATH", "REPO_VM_NAME"):
        e.pop(name, None)
    return e


def add_file(env, top, data):  # noqa: F811
    sha = hashlib.sha1(data).hexdigest()
    path = os.path.join(env["ROOT"], top, sha[:2], sha[2:4], sha[4:])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with gzip.open(path, "wb") as f:
        f.write(data)
    return path


def restic_calls(env):  # noqa: F811
    path = os.path.join(env["STUB_DIR"], "restic.calls")
    return open(path).read().splitlines() if os.path.exists(path) else []


def snapshots(env):  # noqa: F811
    return json.load(open(os.path.join(env["STUB_DIR"], "restic", "index.json")))


def record(env):  # noqa: F811
    return os.path.join(env["WORK"], "repo-vm", "last-backup")


def good(env, *args, **extra):  # noqa: F811
    r = run(env, *args, **extra)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def bad(env, *args, **extra):  # noqa: F811
    r = run(env, *args, **extra)
    assert r.returncode == 1, r.stdout + r.stderr
    return r.stdout + r.stderr


@pytest.fixture
def backed_up(benv):
    good(benv, "backup-init")
    good(benv, "backup")
    return benv


# --- backup ----------------------------------------------------------------

def test_backup_dumps_both_databases_before_it_copies(backed_up):
    c = [line for line in restic_calls(backed_up)
         if line.startswith(("pg_dump", "backup", "check", "tag"))]
    assert c[:2] == ["pg_dump conary", "pg_dump warren"]
    assert [line.split()[0] for line in c[2:]] == ["backup", "check", "tag"]


def test_backup_holds_everything_a_restore_needs(backed_up):
    snap = snapshots(backed_up)[-1]
    top = os.path.join(backed_up["STUB_DIR"], "restic", snap["id"]) + backed_up["ROOT"]
    for rel in ("var/lib/conary-backup/dump/conary.pgdump",
                "var/lib/conary-backup/dump/warren.pgdump",
                "etc/conary-repos/secret/admin-password",
                "etc/pki/conary-repos/ca.key", "etc/pki/conary-repos/ca.crt"):
        assert os.path.getsize(os.path.join(top, rel)) > 0, rel
    for rel in CONTENTS:
        assert [f for _, _, files in os.walk(os.path.join(top, rel)) for f in files], rel
    # a package file still being written is left out
    line = next(c for c in restic_calls(backed_up) if c.startswith("backup"))
    assert "--exclude *.new" in line


def test_backup_is_marked_good_and_recorded(backed_up):
    snap = snapshots(backed_up)[-1]
    assert snap["tags"] == ["good"]
    assert snap["id"][:12] in open(record(backed_up)).read()
    # the dump holds password hashes: it does not stay behind
    assert not os.path.exists(os.path.join(backed_up["ROOT"], "var/lib/conary-backup/dump"))


@pytest.mark.parametrize("extra", [
    {"STUB_RESTIC": "backup:3"},       # some files could not be read
    {"STUB_RESTIC": "check:1"}, {"STUB_RESTIC": "tag:1"},
    {"STUB_DUMP_RC": "1"}, {"STUB_LIST_RC": "1"}, {"STUB_FLOCK_RC": "1"}])
def test_a_failed_backup_is_loud_and_not_good(backed_up, extra):
    before = open(record(backed_up)).read()
    text = bad(backed_up, "backup", **extra)
    assert "backup FAILED" in text
    assert "the last backup recorded here: " + before.strip() in text
    assert open(record(backed_up)).read() == before
    assert len([s for s in snapshots(backed_up) if s["tags"]]) == 1


@pytest.mark.parametrize("command", ["backup", "backup-age"])
def test_target_that_does_not_answer(backed_up, command):
    text = bad(backed_up, command, STUB_AWAY="1")
    assert "does not answer" in text and command + " FAILED" in text
    assert "the last backup recorded here: 20" in text


@pytest.mark.parametrize("rc, why", [("10", "run backup-init once"),
                                     ("12", "refuses the backup password"),
                                     ("1", "restic exit 1")])
def test_target_that_cannot_be_used(backed_up, rc, why):
    assert why in bad(backed_up, "backup", STUB_RESTIC="cat:" + rc)


def test_backup_without_init(benv):
    text = bad(benv, "backup")
    assert "run backup-init once" in text and "no backup is recorded here" in text


def test_backup_needs_a_running_instance(benv):
    good(benv, "down")
    assert "is Stopped" in bad(benv, "backup")
    assert restic_calls(benv) == []


# --- backup-age ------------------------------------------------------------

def test_age_is_that_of_the_newest_good_backup(backed_up):
    good(backed_up, "backup")
    snaps = snapshots(backed_up)
    now = datetime.datetime.now(datetime.timezone.utc)
    for snap, hours in zip(snaps, (99, 51)):
        snap["time"] = (now - datetime.timedelta(hours=hours, minutes=5)).isoformat()
    # newer, but never marked good
    snaps.append({"id": "f" * 64, "tags": [], "time": now.isoformat()})
    snaps.reverse()
    with open(os.path.join(backed_up["STUB_DIR"], "restic", "index.json"), "w") as f:
        json.dump(snaps, f)
    text = good(backed_up, "backup-age").stdout
    assert "(2 days 3 hours ago), snapshot 000000000000" in text


def test_age_without_a_good_backup(benv):
    good(benv, "backup-init")
    assert "no good backup at the target" in bad(benv, "backup-age")


# --- settings --------------------------------------------------------------

def test_settings_come_from_quartermaster(backed_up):
    assert dict(line.split("=", 1) for line in open(os.path.join(
        backed_up["STUB_DIR"], "restic.env")).read().splitlines()) == SECRETS
    q = open(os.path.join(backed_up["STUB_DIR"], "qm.calls")).read().splitlines()
    assert set(q) == {"kv get -path warrenlinux/backup -field " + f for f in FIELDS}


@pytest.mark.parametrize("field", sorted(FIELDS))
def test_a_refused_setting_stops_the_backup(backed_up, field):
    n = len(restic_calls(backed_up))
    text = bad(backed_up, "backup", STUB_QM_FAIL=field)
    assert "403 policy: permission denied" in text and "no value for" in text
    assert len(restic_calls(backed_up)) == n


def settings_file(tmp_path, **change):
    path = tmp_path / "settings"
    path.write_text("".join("%s=%s\n" % kv for kv in dict(SECRETS, **change).items()))
    return str(path)


def test_settings_from_a_file(benv, tmp_path):
    good(benv, "backup-init", BACKUP_SETTINGS=settings_file(tmp_path))
    assert not os.path.exists(os.path.join(benv["STUB_DIR"], "qm.calls"))


@pytest.mark.parametrize("target", ["s3:http://objects.example.com/bucket", "/srv/backup",
                                    "s3:http://host.lima.internal.example.com/b"])
def test_only_an_encrypted_connection(benv, tmp_path, target):
    text = bad(benv, "backup-init",
               BACKUP_SETTINGS=settings_file(tmp_path, RESTIC_REPOSITORY=target))
    assert "must start with s3:https://" in text
    assert restic_calls(benv) == []


def test_unknown_setting_is_refused_without_showing_it(benv, tmp_path):
    text = bad(benv, "backup-init", BACKUP_SETTINGS=settings_file(tmp_path, LD_PRELOAD="xyzzy"))
    assert "unknown setting" in text and "xyzzy" not in text


def test_no_secret_in_arguments_logs_or_names(backed_up):
    stub = backed_up["STUB_DIR"]
    r = [run(backed_up, "backup"), run(backed_up, "backup-age"),
         run(backed_up, "backup", STUB_AWAY="1"),
         run(backed_up, "backup", STUB_QM_FAIL="access_key_id")]
    blob = "".join(x.stdout + x.stderr for x in r)
    for name in ("limactl.calls", "restic.calls", "qm.calls"):
        blob += open(os.path.join(stub, name)).read()
    for top in (backed_up["WORK"], backed_up["ROOT"]):
        for d, _, files in os.walk(top):
            for f in files:
                blob += f + open(os.path.join(d, f), errors="replace").read()
    for secret in HIDDEN:
        assert secret not in blob


# --- restore ---------------------------------------------------------------

def new_vm(env):  # noqa: F811
    """The instance is gone, and with it everything in it."""
    os.unlink(os.path.join(env["STUB_DIR"], "instance"))
    shutil.rmtree(env["ROOT"])
    os.makedirs(os.path.join(env["ROOT"], "run"))
    shutil.rmtree(os.path.join(env["STUB_DIR"], "st"))
    os.makedirs(os.path.join(env["STUB_DIR"], "st"))


@pytest.mark.parametrize("state", ["Running", "Stopped"])
@pytest.mark.parametrize("name", ["conary-repo", "conary-restore"])
def test_restore_never_touches_an_existing_instance(backed_up, state, name):
    with open(os.path.join(backed_up["STUB_DIR"], "instance"), "w") as f:
        f.write(state + "\n")
    # the fake limactl knows one instance; let it answer to this name
    limactl = backed_up["LIMACTL"]
    text = open(limactl).read().replace('"$last" = conary-repo', '"$last" = ' + name)
    open(limactl, "w").write(text)
    n = len(calls(backed_up))
    assert "restore only creates a new one" in bad(backed_up, "restore", REPO_VM_NAME=name)
    assert [c[0] for c in calls(backed_up)[n:]] == ["list"]


def test_restore_brings_back_files_databases_and_secrets(backed_up):
    root = backed_up["ROOT"]
    keep = ["etc/conary-repos/secret/admin-password", "etc/pki/conary-repos/ca.key"]
    keep += [os.path.relpath(os.path.join(d, f), root) for top in CONTENTS
             for d, _, files in os.walk(os.path.join(root, top)) for f in files]
    assert len(keep) == 4
    before = {rel: open(os.path.join(root, rel), "rb").read() for rel in keep}
    new_vm(backed_up)
    r = good(backed_up, "restore")
    assert {rel: open(os.path.join(root, rel), "rb").read() for rel in keep} == before
    for db in ("conary", "warren"):
        assert open(os.path.join(backed_up["STUB_DIR"], "loaded." + db)).read() == \
            "dump of %s\n" % db
    # the laptop has the restored password, and the certificate the restored CA
    host = os.path.join(backed_up["WORK"], "repo-vm")
    assert open(os.path.join(host, "admin-password"), "rb").read() == before[keep[0]]
    subprocess.run(["openssl", "verify", "-CAfile", os.path.join(host, "ca.crt"),
                    os.path.join(root, "etc/pki/tls/certs/conary-repos.crt")],
                   check=True, capture_output=True)
    assert "stop nginx conary-repos" in st(backed_up, "systemctl.calls")
    assert not os.path.exists(os.path.join(root, "var/lib/conary-backup/dump"))
    assert "restore: done" in r.stdout


def test_restore_verifies_and_reports_a_failure(backed_up):
    new_vm(backed_up)
    text = bad(backed_up, "restore", STUB_RESTIC="restore:1")
    assert "restore FAILED" in text and "restore: done" not in text
    assert "--verify" in next(c for c in restic_calls(backed_up) if c.startswith("restore"))


def test_rehearsal_has_its_own_instance_files_and_port(backed_up):
    host = os.path.join(backed_up["WORK"], "repo-vm")
    before = {f: open(os.path.join(host, f), "rb").read() for f in os.listdir(host)}
    n = len(calls(backed_up))
    new_vm(backed_up)
    del backed_up["REPO_VM_PORT"]
    limactl = backed_up["LIMACTL"]
    text = open(limactl).read().replace("= conary-repo ]", "= conary-restore ]")
    open(limactl, "w").write(text)
    r = good(backed_up, "restore", REPO_VM_NAME="conary-restore")
    assert "https://127.0.0.1:8444/conary/" in r.stdout
    assert not [c for c in calls(backed_up)[n:]
                if "conary-repo" in c or "--name=conary-repo" in c]
    assert {f: open(os.path.join(host, f), "rb").read() for f in os.listdir(host)} == before
    assert os.path.exists(os.path.join(backed_up["WORK"], "repo-vm-restore", "ca.crt"))


@pytest.mark.parametrize("name", ["other-vm-a", "conary-repo2", "conary-restore -f", ""])
def test_no_other_instance_name(benv, name):
    n = len(calls(benv))
    r = run(benv, "destroy", "--yes", REPO_VM_NAME=name or "*")
    assert r.returncode == 1 and "must be conary-repo or conary-restore" in r.stderr
    assert len(calls(benv)) == n


def test_destroy_keeps_the_record_of_the_last_backup(backed_up):
    before = open(record(backed_up)).read()
    good(backed_up, "destroy", "--yes")
    assert open(record(backed_up)).read() == before


# --- inventory -------------------------------------------------------------

def test_inventory_lists_files_and_finds_damage(benv):
    r = good(benv, "inventory")
    files = [line for line in r.stdout.splitlines() if line.startswith("file ")]
    assert len(files) == 2 and all(re.fullmatch(
        r"file (localhost|repo\.warrenlinux\.org) [0-9a-f]{40} ok", f) for f in files)
    path = add_file(benv, CONTENTS[1], b"will be damaged")
    with gzip.open(path, "wb") as f:
        f.write(b"other content")
    r = run(benv, "inventory")
    assert r.returncode == 1 and r.stdout.count("DAMAGED") == 1
    with open(path, "wb") as f:
        f.write(b"no gzip file")
    assert run(benv, "inventory").stdout.count("DAMAGED") == 1
