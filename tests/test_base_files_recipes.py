"""The base files of the image: names, users, directories, presets, encryption
settings, time zones, certificates and alternatives, in place of Fedora's."""
import hashlib
import os
import re
import subprocess
import sys

import pytest

import source_state
from recipe_ast import (attr, checksum_decides, class_of, load_recipe,
                        recorded_setup, stage_list)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPES = os.path.join(HERE, "recipes")
# in the order in which they are built: bash comes after the third
BASE = ["warren-release", "setup", "filesystem", "crypto-policies", "tzdata",
        "ca-certificates", "alternatives"]
# name -> version, the hashes of what is downloaded, the rpm names that
# capsules of the image ask for
PINNED = {
    "warren-release": ("1", [], []),
    "setup": ("1.0", [
        "13d982c67a4f8c2bbea2d33fbddfcdabf006a54c98b0f2cc24256f71cb379d40"],
        []),
    "filesystem": ("1.0", [], [
        "filesystem", "filesystem[unmerged-sbin-symlinks]"]),
    "crypto-policies": ("20260713", [], ["crypto-policies"]),
    "tzdata": ("2026f", [
        "01b4a91cec5167ed48c11e8ab78f2048cead78ce94b0cafcad0ae8c5a3044d3d",
        "5a18da01393679ef2559214dc687563f7f3d05691f6f58b7fbc0166f3e796cd6"],
        ["tzdata"]),
    "ca-certificates": ("2026.2.94", [
        "6d177e33ab54b338edfee24dc3868585833636716a320a725137ab4a15927292"],
        ["ca-certificates"]),
    "alternatives": ("1.33", [
        "c973a38d46d75ab2b411ab141e4c320a66dc4cc98832c3f2f6c5999531057861"],
        ["alternatives"]),
}


def path(*parts):
    return os.path.join(RECIPES, *parts)


def read(*parts):
    with open(path(*parts), encoding="utf-8") as f:
        return f.read()


def calls_of(name):
    return recorded_setup(load_recipe(name))[2]


def required(name):
    return [a[0] for n, a, _ in calls_of(name) if n == "Requires" and a]


@pytest.mark.parametrize("name", BASE)
def test_version_hashes_and_files_are_pinned(name):
    text = load_recipe(name)
    cls = class_of(text)
    version, hashes, rpms = PINNED[name]
    assert (attr(cls, "name"), attr(cls, "version")) == (name, version)
    for h in hashes:
        assert text.count(h) == 1
    if hashes:
        steps = [a[0] for n, a, _ in calls_of(name) if n == "Run"]
        check, = [i for i, s in enumerate(steps) if "sha256sum -c" in s]
        # the first thing that is done with the files
        assert check == 0
        checksum_decides(steps[check])
    assert not source_state.recipe_is_capsule(text)
    files = sorted(set(os.listdir(path(name))) - {name + ".recipe"})
    pins = attr(cls, "local_sha256") if files else {}
    assert sorted(pins) == files
    for f, h in pins.items():
        with open(path(name, f), "rb") as g:
            assert hashlib.sha256(g.read()).hexdigest() == h
    assert [a[0] for n, a, _ in calls_of(name) if n == "Provides"
            and a[0].startswith("rpm: ")] == ["rpm: " + r for r in rpms]


def test_the_presets_are_there_before_the_first_unit():
    # bash:binsh is in the step before the capsules whose scripts need /bin/sh
    assert "filesystem:runtime" in required("bash")
    assert "setup:runtime" in required("filesystem")
    assert "warren-release:runtime" in required("setup")
    order = [n for n, _ in stage_list("3")]
    at = order.index("bash")
    assert order[at - 3:at] == BASE[:3]


def os_release():
    return dict(l.split("=", 1) for l in
                read("warren-release", "os-release").splitlines())


def test_the_system_says_it_is_warren():
    given = os_release()
    assert given["ID"] == "warren"
    assert given["NAME"] == '"Warren Linux"'
    assert given["HOME_URL"] == '"https://warrenlinux.org/"'
    for f in ("os-release", "issue", "issue.net"):
        assert not re.search("fedora|red ?hat", read("warren-release", f), re.I)


def test_no_repository_or_key_of_fedora_is_installed():
    for name in BASE:
        for n, a, _ in calls_of(name):
            for word in a:
                assert not re.search(r"yum\.repos\.d|rpm-gpg", str(word))


def presets(name):
    """[(verb, unit)] of a preset file."""
    lines = [l.split() for l in read("warren-release", name).splitlines()]
    return [tuple(l) for l in lines if l and not l[0].startswith("#")]


def test_a_unit_that_no_preset_names_is_off():
    assert presets("99-default-disable.preset") == [("disable", "*")]
    named = presets("80-warren.preset")
    units = [u for _, u in named]
    assert len(units) == len(set(units))
    assert {v for v, _ in named} == {"enable", "disable"}
    assert ("enable", "sshd.service") in named
    assert ("disable", "getty@.service") in named


def test_cloud_init_makes_the_user_warren_without_a_password():
    text = read("warren-release", "10-warren.cfg")
    # cloud-init has no code for "warren"
    assert re.search(r"^  distro: fedora$", text, re.M)
    assert re.search(r"^    name: warren$", text, re.M)
    assert re.search(r"^    lock_passwd: true$", text, re.M)


def colon(name):
    return [l.split(":") for l in read("setup", name).splitlines()]


def test_no_account_has_a_password_and_only_root_a_shell():
    users = colon("passwd")
    assert {u[1] for u in users} == {"x"}
    assert [u[0] for u in users if not u[6].endswith("/nologin")] == ["root"]
    assert [u[0] for u in users if u[2] == "0"] == ["root"]
    shadow = {u[0]: u[1] for u in colon("shadow")}
    assert sorted(shadow) == sorted(u[0] for u in users)
    # none is empty, and none is a hash
    assert all(p.strip("!*") == "" and p for p in shadow.values())
    assert sorted(g[0] for g in colon("gshadow")) == \
        sorted(g[0] for g in colon("group"))


def test_sysusers_has_the_same_users_and_groups_as_the_files():
    users, groups = {}, {}
    for line in read("setup", "setup.sysusers").splitlines():
        words = line.split()
        if line.startswith("u "):
            users[words[1]] = tuple(words[2].split(":"))
        elif line.startswith("g "):
            groups[words[1]] = words[2]
    assert users == {u[0]: (u[2], u[3]) for u in colon("passwd")}
    assert groups == {g[0]: g[2] for g in colon("group")}
    assert {gid for _, gid in users.values()} <= set(groups.values())


def test_updates_leave_the_accounts_of_the_system_alone():
    kept = next(a[0] for n, a, _ in calls_of("setup")
                if n == "InitialContents").replace("%(sysconfdir)s", "/etc")
    for f in ("passwd", "group", "shadow", "gshadow", "subuid", "subgid"):
        assert re.fullmatch(kept, "/etc/" + f)
    modes = {f: k["mode"] for n, a, k in calls_of("setup")
             if n == "Install" for f in a[:1]}
    assert modes["shadow"] == modes["gshadow"] == 0o600


def made_directories():
    return {a[0]: k["mode"] for n, a, k in calls_of("filesystem")
            if n == "MakeDirs"}


def test_only_the_temporary_directories_can_be_written_by_all():
    modes = made_directories()
    assert {d for d, m in modes.items() if m & 0o002} == {"/tmp", "/var/tmp"}
    assert all(modes[d] == 0o1777 for d in ("/tmp", "/var/tmp"))
    assert modes["/root"] & 0o007 == 0


def test_no_directory_is_shared_with_a_capsule():
    # it would put filesystem into the step of that capsule, and in a step the
    # install scripts of capsules run first, without /bin
    assert not set(made_directories()) & {
        "/etc/profile.d", "/usr/share/doc", "/usr/share/pkgconfig",
        "/usr/lib64/pkgconfig", "/usr/lib/systemd", "/usr/lib/systemd/system",
        "/usr/lib/systemd/user", "/usr/lib/sysusers.d", "/usr/lib/tmpfiles.d",
        "/usr/share/bash-completion"}


def test_usr_is_merged_and_every_link_ends_in_a_directory_of_the_package():
    links = {a[1]: a[0] for n, a, _ in calls_of("filesystem")
             if n == "Symlink"}
    assert links["/bin"] == "usr/bin" and links["/usr/sbin"] == "bin"
    for link, target in links.items():
        end = os.path.normpath(os.path.join(os.path.dirname(link), target))
        while end in links:
            end = os.path.normpath(
                os.path.join(os.path.dirname(end), links[end]))
        assert end in made_directories(), link


sys.path.insert(0, path("ca-certificates"))
import certdata2p11kit as conv  # noqa: E402


def octal(data):
    return "".join("\\%03o" % b for b in data)


KEY = bytes.fromhex("3003020101")
# version, serial, algorithm, issuer, validity, subject, key
CERT = conv.element(0x30, conv.element(0x30, bytes.fromhex(
    "a003020102" "020101" "3000" "3000" "3000" "3000") + KEY))


def certdata(server="CKT_NSS_TRUSTED_DELEGATOR",
             email="CKT_NSS_MUST_VERIFY_TRUST", after="CK_BBOOL CK_FALSE",
             serial=b"\x01"):
    common = ('CKA_LABEL UTF8 "Test \\xc3\\xa9 Root"\n'
              "CKA_ISSUER MULTILINE_OCTAL\n%s\nEND\n"
              "CKA_SERIAL_NUMBER MULTILINE_OCTAL\n%s\nEND\n")
    return ("# comment\nBEGINDATA\n"
            "CKA_CLASS CK_OBJECT_CLASS CKO_CERTIFICATE\n"
            + common % (octal(b"issuer"), octal(b"\x01")) +
            "CKA_VALUE MULTILINE_OCTAL\n%s\nEND\n" % octal(CERT) +
            "CKA_NSS_SERVER_DISTRUST_AFTER %s\n" % after +
            "CKA_CLASS CK_OBJECT_CLASS CKO_NSS_TRUST\n"
            + common % (octal(b"issuer"), octal(serial)) +
            "CKA_TRUST_SERVER_AUTH CK_TRUST %s\n" % server +
            "CKA_TRUST_EMAIL_PROTECTION CK_TRUST %s\n" % email)


SERVER_ONLY = conv.quoted(conv.extended_key_usage(["1.3.6.1.5.5.7.3.1"]))


def test_a_root_is_trusted_only_for_the_purposes_of_mozilla():
    out, trusted, distrusted = conv.convert(certdata())
    assert (trusted, distrusted) == (1, 0)
    assert "value: " + SERVER_ONLY in out
    assert out.count("trusted: true") == 1 and "x-distrusted" not in out
    assert conv.pem("PUBLIC KEY", KEY) in out
    assert conv.pem("CERTIFICATE", CERT) in out
    assert 'label: "Test \u00e9 Root"' in out
    assert 'nss-server-distrust-after: "%00"' in out


def test_the_extension_is_the_der_of_x509():
    # critical, id-kp-serverAuth
    assert conv.extended_key_usage(["1.3.6.1.5.5.7.3.1"]).hex() == (
        "30160603551d250101ff040c300a06082b06010505070301")


def test_a_date_after_which_new_certificates_are_refused_is_kept():
    date = b"270630235959Z"
    out, _, _ = conv.convert(certdata(
        after="MULTILINE_OCTAL\n%s\nEND" % octal(date)))
    assert 'nss-server-distrust-after: "270630235959Z"' in out


def test_a_distrusted_certificate_is_distrusted():
    out, trusted, distrusted = conv.convert(certdata(
        "CKT_NSS_NOT_TRUSTED", "CKT_NSS_NOT_TRUSTED"))
    assert (trusted, distrusted) == (0, 1)
    assert "x-distrusted: true" in out and "\ntrusted: true" not in out


def test_a_root_without_a_purpose_is_left_out():
    assert conv.convert(certdata("CKT_NSS_MUST_VERIFY_TRUST"))[1:] == (0, 0)


@pytest.mark.parametrize("text, message", [
    (certdata("CKT_NSS_NEW"), "unknown trust"),
    (certdata(serial=b"\x02"), "without a certificate"),
    (certdata().split("CKA_CLASS CK_OBJECT_CLASS CKO_NSS_TRUST")[0],
     "without a trust object"),
    (certdata().replace("\\001\nEND", "\\901\nEND"), "not octal"),
    (certdata(after="MULTILINE_OCTAL\n%s\nEND" % octal(b"soon")),
     "not a date"),
])
def test_what_the_converter_does_not_know_stops_the_build(text, message):
    with pytest.raises(ValueError, match=message):
        conv.convert(text)


def test_the_certificate_directory_has_the_mode_that_trust_extract_gives_it():
    modes = {d.rsplit("/", 1)[-1]: k["mode"]
             for n, a, k in calls_of("ca-certificates") if n == "MakeDirs"
             for d in a}
    assert modes.pop("directory-hash") == 0o555
    assert set(modes.values()) == {0o755}


@pytest.mark.parametrize("script", [
    ("ca-certificates", "update-ca-trust"), ("ca-certificates", "40-ca-trust"),
    ("setup", "profile"), ("setup", "bashrc"), ("setup", "lang.sh"),
    ("alternatives", "beakerlib.sh")])
def test_the_shell_files_can_be_parsed(script):
    subprocess.run(["bash", "-n", path(*script)], check=True)
