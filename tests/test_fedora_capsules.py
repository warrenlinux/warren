"""The Fedora packages a build root may hold (fedora-build-capsules.txt): the
list only gets shorter, and a package that is not on it stops the build."""
import os

import pytest

import group_state
import source_state
from recipe_ast import stage_list
from test_build_source_sh import stage_run

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FC45 = "localhost@bootstrap:fc45"
ONE = "repo.warrenlinux.org@warren:1"

# The list of 2026-12-28.  Lines leave the file as packages are built from
# source; nothing is added here without a decision of the user (the four of
# warren-test-service: 2026-12-28).
ANY_BUILD = """
alternatives audit-libs bash bzip2-libs ca-certificates coreutils
coreutils-common crypto-policies curl cyrus-sasl-lib diffutils elfutils-libelf
elfutils-libs expat fedora-gpg-keys fedora-release fedora-release-common
fedora-release-identity-basic fedora-repos file-libs filesystem findutils
fips-provider gawk gdbm-libs gnulib-l10n gnupg2 gnupg2-dirmngr
gnupg2-gpg-agent gnupg2-gpgconf gnupg2-keyboxd gnupg2-verify gnutls grep gzip
ima-evm-utils-libs json-c keyutils-libs krb5-libs libacl libarchive libassuan
libattr libbrotli libcap libcap-ng libcbor libcom_err libcurl libeconf
libevent libffi libfido2 libfsverity libgcrypt libgpg-error libidn2 libksba
libnghttp2 libnghttp3 libpsl libselinux libsepol libssh libssh-config libtasn1
libtomcrypt libtommath libtool-ltdl libunistring libusb1 libuuid libverto
libxcrypt libxml2 libzstd lua-libs lz4-libs mpdecimal ncurses-base
ncurses-libs nettle ngtcp2 ngtcp2-crypto-ossl npth openldap openssl-libs
p11-kit p11-kit-trust pam-libs pcre2 pcre2-syntax popt publicsuffix-list-dafsa
python-pip-wheel python3 python3-libs python3-pycryptodomex python3-rpm
readline redhat-systemd-presets redhat-systemd-presets-common rpm
rpm-build-libs rpm-libs rpm-sequoia rpm-sign-libs sed setup sqlite-libs
systemd-libs systemd-shared systemd-sysusers tpm2-tss tzdata xz xz-libs
""".split()
ONE_BUILD = {
    "bzip2": "tar",
    "libblkid": "tcl warren-test-service",
    "libmount": "tcl warren-test-service",
    "libseccomp": "warren-test-service",
    "libsmartcols": "tcl",
    "make": "make perl",
    "systemd": "warren-test-service",
    "systemd-devel": "procps-ng",
    "tar": "autoconf automake flex gperf libtool make "
           "patch perl pkgconf tar",
    "util-linux-core": "tcl",
}


def allowed():
    with open(os.path.join(HERE, "fedora-build-capsules.txt")) as f:
        return source_state.read_allowed_capsules(f.read())


def test_the_list_only_gets_shorter():
    for name, packages in allowed().items():
        if packages is None:
            assert name in ANY_BUILD
        else:
            assert name in ANY_BUILD or packages <= set(ONE_BUILD[name].split())


def test_no_build_may_use_a_package_that_the_image_has_from_warren():
    replaced = set()
    with open(os.path.join(HERE, "image-sources.txt")) as f:
        for name, _, capsules in group_state.read_image_sources(f.read()):
            # what leaves the image for nothing can still be in a build root
            if name != group_state.LEFT_OUT:
                replaced.update(capsules)
    assert {"bash", "libuuid", "tzdata", "openssl-libs"} <= replaced
    # tcl and the test service ask for these by Fedora's names
    by_name = {"util-linux-core", "libsmartcols", "libblkid", "libmount",
               "libseccomp"}
    assert replaced & set(allowed()) == by_name
    assert all(allowed()[n] for n in by_name)


def test_no_toolchain_package_is_allowed():
    assert not [n for n in allowed() if source_state.TOOLCHAIN_RE.match(n)]


def test_what_warren_has_is_allowed_only_for_what_was_built_before_it():
    order = [n for n, _ in stage_list("3")]
    for name, packages in allowed().items():
        if name in order and packages and "warren-test-service" not in packages:
            # the bash on the label required Fedora's filesystem, and with it
            # setup, until our bash was built after ours
            late = {"filesystem", "bash"} if name in ("setup", "filesystem") else set()
            assert packages <= set(order[:order.index(name) + 1]) | late, name
        assert packages is not None or name not in order


LIST = "# comment\nbash\nmake perl make  # until ours\n"
ROOT = ("[12:00:02] installing 1 of 1:\n"
        "    bash=%s/5.3-1-1\n    bash:rpm=%s/5.3-1-1\n"
        "    gcc:runtime=%s/16.2.0-1-1\n" % (FC45, FC45, ONE))
MAKE = "    make:rpm=%s-devel/4.4.1-1-1\n" % FC45


def test_the_capsules_of_a_root_are_listed_once_each():
    assert source_state.fedora_capsules("tar", LIST, ROOT) == ["bash"]
    assert source_state.fedora_capsules("perl", LIST, ROOT + MAKE) == \
        ["bash", "make"]


@pytest.mark.parametrize("package, root, message", [
    ("tar", ROOT + MAKE, "build root of tar: make$"),
    ("perl", ROOT + MAKE.replace("make", "cmake"), "build root of perl: cmake$"),
    ("tar", "nothing here\n", "no trove is listed"),
    ("tar", ROOT + "make=garbage\n", "cannot parse"),
])
def test_another_capsule_or_an_unreadable_root_is_refused(package, root, message):
    with pytest.raises(ValueError, match=message):
        source_state.fedora_capsules(package, LIST, root)


def test_our_own_package_of_that_name_is_no_capsule():
    ours = "    make:runtime=%s-devel/4.4.1-1-1\n" % ONE
    assert source_state.fedora_capsules("tar", LIST, ROOT + ours) == ["bash"]


@pytest.mark.parametrize("text", ["bash\nbash\n", "ba/sh\n", "make a=b\n"])
def test_a_bad_list_is_an_error(text):
    with pytest.raises(ValueError):
        source_state.read_allowed_capsules(text)


def test_command(tmp_path, capsys):
    (tmp_path / "list").write_text(LIST)
    (tmp_path / "root").write_text(ROOT + MAKE)
    args = [str(tmp_path / "list"), str(tmp_path / "root")]
    assert source_state.main(["fedora-capsules", "perl"] + args) == 0
    assert capsys.readouterr().out == "2 Fedora capsules, all allowed: bash make\n"
    assert source_state.main(["fedora-capsules", "tar"] + args) == 1
    assert "make" in capsys.readouterr().err


def test_the_build_stops_before_the_commit(tmp_path):
    # the recorded root of a real build, with one package more
    with open(os.path.join(HERE, "tests", "fixtures",
                           "rmake-installing-final.log")) as f:
        text = f.read()
    line, = [l for l in text.splitlines(True)
             if l.startswith("    python3=%s/" % FC45)]
    info = tmp_path / "root.log"
    info.write_text(text.replace(line, line + "    cmake=%s/4.1-1-1\n" % FC45))
    p, log = stage_run(tmp_path, "3", "gmp devel\n", state="commit",
                       info=str(info))
    assert p.returncode == 1
    assert "not allowed in the build root of gmp: cmake" in p.stderr
    assert "commit-source commit" not in log and "rmake commit" not in log


def test_the_capsules_of_every_build_are_printed(tmp_path):
    p, _ = stage_run(tmp_path, "3", "gmp devel\n", state="commit")
    assert p.returncode == 0, p.stderr
    for which in ("dry run", "job"):
        lines = [l for l in p.stdout.splitlines()
                 if l.startswith("source: gmp: %s: " % which)
                 and "Fedora capsules, all allowed: " in l]
        assert len(lines) == 1 and " python3 " in lines[0]
