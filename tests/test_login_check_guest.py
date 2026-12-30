"""lib/login-check-guest.sh: the checks that read files, against a small root,
and the way an answer of ssh is judged.  The logins themselves need the VM."""
import os
import subprocess

import pytest

from script_stub import HERE

GUEST = os.path.join(HERE, "lib", "login-check-guest.sh")
UNIX = "auth required pam_unix.so\n"


def run(root, code, **env):
    p = subprocess.run(["bash", "-c", '. "$1"\n' + code, "bash", GUEST],
                       env=dict(os.environ, ROOT=str(root), **env),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout


@pytest.fixture
def root(tmp_path):
    for d in ("etc/pam.d", "usr/lib/pam.d", "usr/lib64/security"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "usr/lib64/security/pam_unix.so").touch()
    (tmp_path / "etc/pam.d/system-auth").write_text(UNIX)
    return tmp_path


@pytest.mark.parametrize("path, text, ok", [
    ("etc/pam.d/login", UNIX, True),
    ("etc/pam.d/login", "auth required pam_gone.so\n", False),
    ("usr/lib/pam.d/login", "auth required pam_gone.so\n", False),
    # hidden by the file of that name in /etc
    ("usr/lib/pam.d/system-auth", "auth required pam_gone.so\n", True),
    # allowed to be missing, and a comment
    ("etc/pam.d/login", "-session optional pam_gone.so\n", True),
    ("etc/pam.d/login", "#auth required pam_gone.so\n" + UNIX, True),
    ("etc/authselect", "", False)])
def test_pam_files(root, path, text, ok):
    (root / path).write_text(text)
    out = run(root, "pam_files")
    assert out.startswith("CHECK %s pam-files: " % ("OK" if ok else "FAIL")), out


def test_a_link_for_system_auth_is_of_authselect(root):
    f = root / "etc/pam.d/system-auth"
    f.rename(root / "etc/pam.d/real")
    f.symlink_to("real")
    assert run(root, "pam_files").startswith("CHECK FAIL pam-files: ")


@pytest.mark.parametrize("change, ok", [
    ("cat", True),
    ("sed 1d", False),
    ("sed 's/4511/4111/'", False),
    ("sed '$a 4755 root:root /usr/bin/new'", False),
    ("sed 's/root:root/user:root/'", False)])
def test_setuid_list(root, change, ok):
    out = run(root, 'setuid_found() { echo "$SETUID" | %s; }\nsetuid_programs' % change)
    assert out.startswith("CHECK %s setuid-programs: " % ("OK" if ok else "FAIL")), out


def test_a_setuid_file_is_found(root):
    f = root / "usr/new program"
    f.touch()
    f.chmod(0o2755)
    (root / "usr/plain").touch()
    lines = run(root, "setuid_found").splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("2755 ") and lines[0].endswith(" /usr/new program")


@pytest.mark.parametrize("answer, ok", [
    ("u@127.0.0.1: Permission denied (publickey,password).", True),
    # sshd is down: nobody was refused
    ("ssh: connect to host 127.0.0.1 port 22: Connection refused", False),
    ("root", False), ("", False)])
def test_only_an_answer_of_sshd_is_a_refusal(root, answer, ok):
    assert run(root, 'refused "$ANSWER" && echo yes || echo no',
               ANSWER=answer).strip() == ("yes" if ok else "no")


# systemctl of the guest: $ON names the units that run
SYSTEMCTL = """
systemctl() {
    case "$1 $2" in
    status*) ;;
    *) case " $ON " in *" $2 "*) echo active ;; *) echo inactive; return 3 ;; esac ;;
    esac
}
"""
CLOCK_STUBS = SYSTEMCTL + """
chronyc() { [ -n "$TRACKING" ] && echo "$TRACKING"; }
clock
"""
LOOKUP_STUBS = SYSTEMCTL + """
resolvectl() { [ "$1" != dns ] || echo "$DNS"; }
timeout() { [ -n "$FOUND" ]; }
name_lookup
"""
RESOLVED = "systemd-resolved.service"
STUB = "../run/systemd/resolve/stub-resolv.conf"
SERVER = "Global:\nLink 2 (eth0): 192.168.5.1"


@pytest.mark.parametrize("on, tracking, ok", [
    ("chronyd.service", "Leap status     : Normal", True),
    # no time server was reached
    ("chronyd.service", "Leap status     : Not synchronised", True),
    ("chronyd.service", "", False),
    ("", "Leap status     : Normal", False),
    ("chronyd.service systemd-timesyncd.service",
     "Leap status     : Normal", False)])
def test_clock(tmp_path, on, tracking, ok):
    out = run(tmp_path, CLOCK_STUBS, ON=on, TRACKING=tracking,
              LOGS=str(tmp_path)).splitlines()[-1]
    assert out.startswith("CHECK %s clock: " % ("OK" if ok else "FAIL")), out
    assert not ok or tracking.split(": ")[1] in out


@pytest.mark.parametrize("on, link, dns, found, ok", [
    (RESOLVED, STUB, SERVER, "yes", True),
    (RESOLVED, STUB, "Link 2 (eth0): fd00::1", "yes", True),
    # the internet was not reached
    (RESOLVED, STUB, SERVER, "", True),
    ("", STUB, SERVER, "yes", False),
    (RESOLVED, "/run/other", SERVER, "yes", False),
    (RESOLVED, None, SERVER, "yes", False),
    (RESOLVED, STUB, "Global:\nLink 2 (eth0):", "", False)])
def test_name_lookup(root, on, link, dns, found, ok):
    if link:
        (root / "etc/resolv.conf").symlink_to(link)
    out = run(root, LOOKUP_STUBS, ON=on, DNS=dns, FOUND=found,
              LOGS=str(root)).splitlines()[-1]
    assert out.startswith("CHECK %s name-lookup: " % ("OK" if ok else "FAIL")), out
    assert not ok or ("pool.ntp.org %sfound" % ("" if found else "not ")) in out
