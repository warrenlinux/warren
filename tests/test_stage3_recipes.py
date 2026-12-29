"""The packages of packages-stage3.txt: pinned sources, the final toolchain and
the order in which each takes the place of Fedora's package of that name."""
import hashlib
import os
import re
import subprocess

import pytest

import source_state
from recipe_ast import (TOOLCHAIN, attr, checksum_before_extraction, class_of,
                        load_recipe, logs_the_toolchain, recorded_setup,
                        stage_list)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GNU = "https://ftp.gnu.org/gnu/"
BP = "check-branch-protection.sh"
ZLIB = ["zlib-ng-compat:devel", "zlib-ng-compat:devellib",
        "zlib-ng-compat:lib"]
AUTOTOOLS = ["autoconf:runtime", "autoconf:data", "automake:runtime",
             "automake:data", "make:runtime", "m4:runtime", "perl:runtime"]

# name -> version, SHA-256 of the tarball (here as well, so a change of the
# recipe's hash needs a second, deliberate edit), its URL, the components of
# Warren packages it is built with besides the toolchain, the text of the step
# that runs its tests, the other files of its directory
PINNED = {
    "perl": ("5.44.0",
             "505cf43912e9480495c344c70260452e32aa2a73c546a026b3f100053b23ce91",
             "https://www.cpan.org/src/5.0/perl-5.44.0.tar.xz", ZLIB,
             "make test_harness", [BP]),
    "make": ("4.4.1",
             "dd16fb1d67bfab79a72f5e8390735c49e3e8e70b4945a15ab1f81ddb78658fb3",
             GNU + "make/make-4.4.1.tar.gz", ["perl:runtime"],
             "make check", [BP]),
    "patch": ("2.8.1",
              "3240c7959c5347c8ed347e3c4201c0337bf4240d5cf09d68889e58eeaba30e17",
              GNU + "patch/patch-2.8.1.tar.xz", ["make:runtime"],
              "check", [BP]),
    "pkgconf": ("2.5.1",
                "cd05c9589b9f86ecf044c10a2269822bc9eb001eced2582cfffd658b0a50c243",
                "https://distfiles.ariadne.space/pkgconf/pkgconf-2.5.1.tar.xz",
                ["make:runtime"], "sh run-atf-tests.sh tests",
                [BP, "run-atf-tests.sh"]),
    "gperf": ("3.2.1",
              "ed5ad317858e0a9badbbada70df40194002e16e8834ac24491307c88f96f9702",
              GNU + "gperf/gperf-3.2.1.tar.gz", ["make:runtime"],
              "check", [BP]),
    "flex": ("2.6.4",
             "e87aae032bf07c26f85ac0ed3250998c37621d95f8bd748b31f15b33c45ee995",
             "https://github.com/westes/flex/releases/download/v2.6.4/"
             "flex-2.6.4.tar.gz", ["make:runtime", "m4:runtime"],
             "make -j8 check", [BP]),
    "autoconf": ("2.73",
                 "9fd672b1c8425fac2fa67fa0477b990987268b90ff36d5f016dae57be0d6b52e",
                 GNU + "autoconf/autoconf-2.73.tar.xz",
                 ["make:runtime", "m4:runtime", "perl:runtime"],
                 "make check", []),
    "automake": ("1.18.1",
                 "168aa363278351b89af56684448f525a5bce5079d0b6842bd910fdd3f1646887",
                 GNU + "automake/automake-1.18.1.tar.xz",
                 [c for c in AUTOTOOLS if not c.startswith("automake")],
                 "make -k -j8 check", []),
    "libtool": ("2.5.4",
                "f81f5860666b0bc7d84baddefa60d1cb9fa6fceb2398cc3baca6afaa60266675",
                GNU + "libtool/libtool-2.5.4.tar.xz",
                AUTOTOOLS + ["patch:runtime"], "make check", [BP]),
    "tar": ("1.35",
            "4d62ff37342ec7aed748535323930c7cf94acf71c3591882b26a7ea50f3edc16",
            GNU + "tar/tar-1.35.tar.xz", AUTOTOOLS + ["patch:runtime"],
            "make check", [BP, "one-top-level.patch"]),
    "ninja": ("1.13.2",
              "974d6b2f4eeefa25625d34da3cb36bdcebe7fbce40f4c16ac0835fd1c0cbae17",
              "https://github.com/ninja-build/ninja/archive/v1.13.2/"
              "ninja-1.13.2.tar.gz", ["tar:runtime"], "./ninja_test", [BP, "test-tools.py"]),
    "meson": ("1.12.1",
              "64731a3a08ae94837e480f866cb1a2be9b12b9010899317f1db097ce5281a52a",
              "https://github.com/mesonbuild/meson/archive/1.12.1/"
              "meson-1.12.1.tar.gz",
              ["ninja:runtime", "patch:runtime", "pkgconf:runtime",
               "flex:runtime", "m4:runtime", "tar:runtime"] + ZLIB,
              "run-unit-tests.py 8", ["not-run.txt", "run-unit-tests.py"]),
    "xz": ("5.8.3",
        "3d3a1b973af218114f4f889bbaa2f4c037deaae0c8e815eec381c3d546b974a0",
        "https://github.com/tukaani-project/xz/releases/download/v5.8.3/xz-5.8.3.tar.gz",
        ["make:runtime", "tar:runtime"],
        "check", [BP]),
    "bzip2": ("1.0.8",
        "ab5a03176ee106d3f0fa90e381da478ddae405918153cca248e682cd0c4a2269",
        "https://sourceware.org/pub/bzip2/bzip2-1.0.8.tar.gz",
        ["make:runtime", "tar:runtime"],
        "make check", [BP]),
    "zstd": ("1.6.0",
        "2ba599ae2a257976278e7e71e998433a387bfd18aa7b78678229fd5d84f5e9b8",
        "https://github.com/facebook/zstd/releases/download/v1.6.0/zstd-1.6.0.tar.gz",
        ["make:runtime", "tar:runtime"],
        "./playTests.sh", [BP]),
    "lz4": ("1.10.0",
        "537512904744b35e232912055ccf8ec66d768639ff3abe5788d90d792ec5f48b",
        "https://github.com/lz4/lz4/archive/v1.10.0/lz4-1.10.0.tar.gz",
        ["make:runtime", "tar:runtime"],
        "make -C tests test", [BP]),
    "expat": ("2.11.0",
        "b3e3fcbb629e4d357a9cc0af5b146b85959bcf1cefe87e529d2c0a9234be737f",
        "https://github.com/libexpat/libexpat/releases/download/R_2_11_0/expat-2.11.0.tar.gz",
        ["make:runtime", "tar:runtime"],
        "check", [BP]),
    "popt": ("1.19",
        "c25a4838fc8e4c1c8aacb8bd620edb3084a3d63bf8987fdad3ca2758c63240f9",
        "http://ftp.rpm.org/popt/releases/popt-1.x/popt-1.19.tar.gz",
        ["make:runtime", "tar:runtime"],
        "make check", [BP]),
    "libmnl": ("1.0.5",
        "274b9b919ef3152bfb3da3a13c950dd60d6e2bcd54230ffeca298d03b40d0525",
        "https://netfilter.org/projects/libmnl/files/libmnl-1.0.5.tar.bz2",
        ["make:runtime", "bzip2:runtime", "tar:runtime"],
        "rtnl-link-dump > links", [BP]),
    "keyutils": ("1.6.3",
        "a61d5706136ae4c05bd48f86186bcfdbd88dd8bd5107e3e195c924cfc1b39bb4",
        "https://src.fedoraproject.org/repo/pkgs/rpms/keyutils/"
        "keyutils-1.6.3.tar.gz/sha512/"
        "f65965b8566037078b8eeffa66c6fdbe121c8c2bea7fa5bce04cf7ba5ccc50d5"
        "b48e51f4a67ca91e4d5d9a12469e7e3eb3036c920ab25e3feba6e93b4c149cf9/"
        "keyutils-1.6.3.tar.gz",
        ["make:runtime", "tar:runtime"],
        "keyctl --version", [BP]),
    "libffi": ("3.5.2",
        "f3a3082a23b37c293a4fcd1053147b371f2ff91fa7ea1b2a52e335676bac82dc",
        "https://github.com/libffi/libffi/releases/download/v3.5.2/libffi-3.5.2.tar.gz",
        ["make:runtime", "dejagnu:runtime", "expect:runtime", "tcl:runtime", "tar:runtime"],
        "make -j8 check", [BP, "branch-protection-exceptions.txt"]),
    "attr": ("2.6.0",
        "6c8a2148a7b85043b68492bce43316b0e2e214fc4e628c7ede078e76e216330b",
        "https://download.savannah.nongnu.org/releases/attr/attr-2.6.0.tar.xz",
        ["make:runtime", "perl:runtime", "xz:runtime", "tar:runtime"],
        "make check", [BP]),
    "acl": ("2.4.0",
        "73c853c3d44e1f693e5a96a986f1bd19d3d0dac2c7d453e796177774bc4e5f6a",
        "https://download.savannah.nongnu.org/releases/acl/acl-2.4.0.tar.gz",
        ["make:runtime", "perl:runtime", "attr:lib", "attr:devel", "attr:devellib", "tar:runtime"],
        "make check", [BP]),
    "ncurses": ("6.6",
        "355b4cbbed880b0381a04c46617b7656e362585d52e9cf84a67e2009b749ff11",
        "https://invisible-mirror.net/archives/ncurses/ncurses-6.6.tar.gz",
        ["make:runtime", "patch:runtime", "pkgconf:runtime", "tar:runtime"],
        "-x -o try ", [BP]),
    "readline": ("8.3",
        "fe5383204467828cd495ee8d1d3c037a7eba1389c22bc6a041f627976f9061cc",
        "https://ftp.gnu.org/gnu/readline/readline-8.3.tar.gz",
        ["make:runtime", "patch:runtime", "ncurses:lib", "ncurses:devel",
         "ncurses:devellib", "tar:runtime"],
        "./histexamp >", [BP]),
    "libedit": ("3.1",
        "432d5e7ea8b0116dd39f2eca7bc11d0eed77faa6b77ea526ace89907c23ea4a0",
        "https://www.thrysoee.dk/editline/libedit-20260512-3.1.tar.gz",
        ["make:runtime", "ncurses:lib", "ncurses:devel", "ncurses:devellib",
         "tar:runtime"],
        "./smoke", [BP, "smoke.c"]),
    "gdbm": ("1.23",
        "74b1081d21fff13ae4bd7c16e5d6e504a4c26f7cde1dca0d963a484174bbcacd",
        "https://ftp.gnu.org/gnu/gdbm/gdbm-1.23.tar.gz",
        ["make:runtime", "readline:lib", "readline:devel",
         "readline:devellib", "ncurses:lib", "ncurses:devel",
         "ncurses:devellib", "dejagnu:runtime", "expect:runtime",
         "tcl:runtime", "tar:runtime"],
        "make check", [BP]),
    "sqlite": ("3.54.1",
        "387e7f6cad4797b17848c07d453dc6606917bb356a6cfe5a3abafd38c240c71b",
        "https://www.sqlite.org/2026/sqlite-src-3540100.zip",
        ["make:runtime", "patch:runtime", "readline:lib", "readline:devel",
         "readline:devellib", "ncurses:lib", "ncurses:devel",
         "ncurses:devellib", "zlib-ng-compat:lib", "zlib-ng-compat:devel",
         "zlib-ng-compat:devellib", "tcl:runtime", "tcl:lib", "tcl:devel",
         "tcl:devellib", "tcl:data", "tar:runtime"],
        "veryquick", [BP]),
    "pcre2": ("10.49",
        "53c156e1ba416a20da8e65395daa132da0d80e76910424caca3fcdae7831d384",
        "https://github.com/PCRE2Project/pcre2/releases/download/pcre2-10.49/pcre2-10.49.tar.bz2",
        ["make:runtime", "tar:runtime", "bzip2:runtime"],
        "make -j8 check", [BP]),
    "libxcrypt": ("4.5.2",
        "71513a31c01a428bccd5367a32fd95f115d6dac50fb5b60c779d5c7942aec071",
        "https://github.com/besser82/libxcrypt/releases/download/v4.5.2/libxcrypt-4.5.2.tar.xz",
        ["make:runtime", "perl:runtime", "tar:runtime", "xz:runtime"],
        "make -j8 check", [BP]),
    "libcap": ("2.78",
        "2a2c705e382c413643a458b837575c0eb0989477ab6fb99c87adbe9a259612ad",
        "https://www.kernel.org/pub/linux/libs/security/linux-privs/libcap2/libcap-2.78.tar.gz",
        ["make:runtime", "gperf:runtime", "tar:runtime"],
        "COPTS='%(cflags)s' test", [BP]),
    "libcap-ng": ("1.0",
        "c6d1d1bff16023846300bf73b6b06339a1c0753a9c0557500bc3d71e7764f865",
        "https://github.com/stevegrubb/libcap-ng/archive/v1.0/libcap-ng-1.0.tar.gz",
        ["make:runtime", "autoconf:runtime", "autoconf:data",
         "automake:runtime", "automake:data", "libtool:runtime",
         "libtool:data", "m4:runtime", "pkgconf:runtime", "pkgconf:devel",
         "perl:runtime", "tar:runtime"],
        "src/.libs make check", [BP]),
    "libseccomp": ("2.6.1",
        "501f66c667225d53791b97e1d7cf85ab764c297d04881f60f38f451c4b0ee1be",
        "https://github.com/seccomp/libseccomp/releases/download/v2.6.1/libseccomp-2.6.1.tar.gz",
        ["make:runtime", "gperf:runtime", "tar:runtime"],
        "make -j8 check", [BP]),
    "libeconf": ("0.7.9",
        "0605f8d8a2f4668cb16e279ebcad8002cc83f44610633157e9c4b8fc183a479b",
        "https://github.com/openSUSE/libeconf/archive/v0.7.9/libeconf-0.7.9.tar.gz",
        ["make:runtime", "meson:runtime", "meson:data", "ninja:runtime",
         "pkgconf:runtime", "tar:runtime"],
        "meson test -C build", [BP]),
    "file": ("5.48",
        "ed14656883b23a364b4057c05595d93252da9bc473d30106519519d0da141283",
        "https://astron.com/pub/file/file-5.48.tar.gz",
        ["make:runtime", "patch:runtime", "zlib-ng-compat:lib",
         "zlib-ng-compat:devel", "zlib-ng-compat:devellib", "tar:runtime"],
        "make -C tests check", [BP]),
    "elfutils": ("0.197",
        "1fdf525f22dcf796d99a99ba3ea00a1f7b1ae5421bc62e8443a708920b99b904",
        "https://sourceware.org/pub/elfutils/0.197/elfutils-0.197.tar.bz2",
        ["make:runtime", "m4:runtime", "pkgconf:runtime",
         "zlib-ng-compat:lib", "zlib-ng-compat:devel",
         "zlib-ng-compat:devellib", "bzip2:lib", "bzip2:devel",
         "bzip2:devellib", "xz:lib", "xz:devel", "xz:devellib", "zstd:lib",
         "zstd:devel", "zstd:devellib", "zstd:runtime", "tar:runtime",
         "bzip2:runtime"],
        "make -j8 check", [BP]),
    "openssl": ("4.0.4",
        "88224ea8adb1e1802465e2c9095decc7ab8b44b55b9bcf734745bfc2acfa4cd2",
        "https://github.com/openssl/openssl/releases/download/openssl-4.0.4/openssl-4.0.4.tar.gz",
        ["make:runtime", "perl:runtime", "zlib-ng-compat:lib",
         "zlib-ng-compat:devel", "zlib-ng-compat:devellib", "tar:runtime"],
        "make test HARNESS_JOBS=8", [BP, "branch-protection-exceptions.txt"]),
    "cmake": ("4.5.2",
        "643d30d1e939eaf827a9a8c4f1ec3ff67c2f6df9f8b90dc523f2c37eb545a2a7",
        "https://github.com/Kitware/CMake/releases/download/v4.5.2/cmake-4.5.2.tar.gz",
        ["make:runtime", "tar:runtime", "file:runtime", "file:lib",
         "file:data", "openssl:config"] +
        [lib + ":" + c for lib in ("expat", "zlib-ng-compat", "bzip2", "xz",
                                   "zstd", "openssl")
         for c in ("lib", "devel", "devellib")],
        "bin/ctest -j8 --no-tests=error", [BP]),
    "json-c": ("0.18",
        "3112c1f25d39eca661fe3fc663431e130cc6e2f900c081738317fba49d29e298",
        "https://github.com/json-c/json-c/archive/json-c-0.18-20240915/json-c-0.18.tar.gz",
        ["make:runtime", "cmake:runtime", "patch:runtime", "tar:runtime"],
        "ctest -j8 --no-tests=error", [BP]),
}
LIBRARIES = ["xz", "bzip2", "zstd", "lz4", "expat", "popt", "libmnl",
             "keyutils", "libffi", "attr", "acl", "ncurses", "readline",
             "libedit", "gdbm", "sqlite", "pcre2", "libxcrypt", "libcap",
             "libcap-ng", "libseccomp", "libeconf", "file", "elfutils",
             "openssl", "json-c"]
# what a Fedora package of the image asks for by the name of the rpm; the build
# finds library names by itself
RPM_NAMES = {
    "xz": ["xz"], "bzip2": ["bzip2-libs"],
    "zstd": ["zstd", "libzstd.so.1[64bit]", "libzstd[aarch-64]"],
    "popt": ["popt[aarch-64]"], "keyutils": ["keyutils-libs"],
    "libffi": ["libffi"], "gdbm": ["gdbm"], "pcre2": ["pcre2"],
    "libseccomp": ["libseccomp.so.2[64bit]"],
    "openssl": ["openssl", "openssl-libs", "openssl-libs[aarch-64]"],
}
# built in stage 1 too, from the same recipe (tests/test_stage1_recipes.py)
STAGE1_TOO = ["tcl", "expect", "dejagnu", "bison"]
SECURITY = ["tar-1.35-CVE-2025-45582.patch", "tar-1.35-CVE-2026-5704.patch",
            "tar-1.35-CVE-2026-18477.patch"]


# the dist-git commit of the Fedora patches, and the SHA-256 of the list of
# their names, hashes and levels: a second, deliberate edit here as well
PATCHES = {
    "json-c": ("4d25eb8ae3ed1637a074b96e025b8f223a1baf53",
               "adb34fb4d6ba6e8ce258bd1dd76503288e2ef8c2a192c1fbe4c686fef497e407"),
    "meson": ("0ed1d7e9572145c40ccc6132338fdf9bd61b2bce",
              "8bcdcffa1717276165ec39c7f8e1d16a11f8ce1b59a0da343fecff97869fba31"),
    "libtool": ("53bc5c8c64bebb7566203686ee49655ea2361990",
                "8231d27d1151178306691e720ec71d624e028a3c2bc4317a459a233eb29a144e"),
    "tar": ("e4e337c57a86b5faa686872c6d7f22d58686e66c",
            "c217db949dee85b2c894f2ac13cf4b7c175960ccaec48bda954d081efb552de4"),
    "ncurses": ("b2310702e7f62c3fc284bb4da2b5f17834028b0e",
             "0cf31f62680a7c93290106f533f5874929cabed8ad59c8131abe89cda8e5bbbd"),
    "readline": ("97a022b1e934382ced4391e648f83c056f5ac435",
             "66c6276c1cac75c6bc808f55c176026b4b0c52cc3c87d745a1dc04ac939024f0"),
    "sqlite": ("8dbeadd9a182f09db2e6d4f34d0e161724e63c60",
             "7dc6613f30b87b51d8fed5e93a5b9126d5e7763bd392cfb00c1d873c52f86b93"),
    "file": ("d92e0521fbd4f9998a651a5b275481d07ac2757d",
             "5c58cc42d3cb968655ff24fac98d73af07d2cb4ccd211909ce149dfb7be9e875"),
}


# a package without make: the step before the tests and the first install step
INSTEAD_OF_MAKE = {
    "cmake": ("./bootstrap ", "MakeInstall"),
    "openssl": ("./Configure ", "DESTDIR="),
    "ninja": ("configure.py --bootstrap", "Install"),
    "meson": ("sha256sum -c -", "%(destdir)s"),
    "bzip2": ("bzip2 bzip2recover", "Install"),
    "zstd": ("zstd-dll", "DESTDIR="),
    "lz4": ("make -j8 -C lib", "DESTDIR="),
    "keyutils": ("make %(opts)s", "DESTDIR="),
    "ncurses": ("make -j8 -C wide/progs", "DESTDIR="),
    "sqlite": ("make -j8 all testfixture", "DESTDIR="),
    "libcap": ("make %(options)s", "DESTDIR="),
    "libeconf": ("ninja -v", "DESTDIR="),
}


@pytest.fixture(params=sorted(PINNED))
def name(request):
    return request.param


def listed():
    return stage_list("3")


def steps(name):
    """[(action, first argument with the recipe's macros expanded)]"""
    _, macros, calls = recorded_setup(load_recipe(name))
    return [(n, macros.format(a[0]).replace("%(version)s", PINNED[name][0]))
            for n, a, _ in calls if a]


def test_the_build_tools_go_to_the_build_only_label():
    # a package on the wrong label cannot be taken back
    assert listed() == [(n, "repo.warrenlinux.org@warren:1-devel") for n in (
        "perl", "make", "patch", "pkgconf", "gperf", "flex", "autoconf",
        "automake", "libtool", "tar", "ninja", "meson", "tcl", "expect",
        "dejagnu", "bison")] + [
        (n, "repo.warrenlinux.org@warren:1") for n in LIBRARIES[:-1]] + [
        ("cmake", "repo.warrenlinux.org@warren:1-devel"),
        ("json-c", "repo.warrenlinux.org@warren:1")]


@pytest.mark.parametrize("name", LIBRARIES)
def test_the_libraries_provide_the_rpm_names_the_image_needs(name):
    _, _, calls = recorded_setup(load_recipe(name))
    given = [a[0] for n, a, _ in calls if n == "Provides"]
    assert given == ["rpm: " + n for n in RPM_NAMES.get(name, [])]


@pytest.mark.parametrize("name", LIBRARIES)
def test_the_libraries_install_no_static_library(name):
    text = load_recipe(name)
    assert ("--disable-static" in text) == (
        name not in ("bzip2", "zstd", "lz4", "keyutils", "ncurses",
                 "libcap", "libeconf", "elfutils", "openssl",
                 "json-c"))
    assert ("--without-normal" in text) == (name == "ncurses")
    assert "install-static" not in text and "NO_ARLIB=0" not in text


def test_version_source_and_hash_are_pinned(name):
    text = load_recipe(name)
    cls = class_of(text)
    assert (attr(cls, "name"), attr(cls, "version"),
            attr(cls, "sha256")) == (name,) + PINNED[name][:2]
    assert next(a for n, a in steps(name) if n == "addSource") == PINNED[name][2]
    checksum_before_extraction(text)
    assert not source_state.recipe_is_capsule(text)


def test_built_by_the_toolchain_named_by_component(name):
    reqs = attr(class_of(load_recipe(name)), "buildRequires")
    assert len(reqs) == len(set(reqs))
    assert {r for r in reqs if ":" in r} == set(TOOLCHAIN) | set(PINNED[name][3])
    # a bare name of these is Fedora's package
    assert not {"gcc", "gcc-c++", "glibc-devel", "binutils", "m4", "perl",
                "autoconf", "automake", "libtool", "flex"} & set(reqs)
    logs_the_toolchain(load_recipe(name))


def test_a_package_is_listed_after_what_it_is_built_with():
    order = [n for n, _ in listed()]
    for i, n in enumerate(order):
        reqs = attr(class_of(load_recipe(n)), "buildRequires")
        before = {r.split(":")[0] for r in reqs if ":" in r} & set(order)
        assert before <= set(order[:i]), n
        # once ours is on the label no later package asks for Fedora's make,
        # and only tar itself and what comes before it use Fedora's tar
        if n not in STAGE1_TOO:
            assert ("make" in reqs) == (i <= order.index("make")), n
            assert "patch" not in reqs


def test_every_listed_package_is_pinned_here_or_in_stage_one():
    assert sorted(n for n, _ in listed()) == sorted([*PINNED, *STAGE1_TOO])
    # what stage 1 has and stage 2 does not build again
    stage1, stage2 = ({n for n, _ in stage_list(s)} for s in "12")
    assert sorted(stage1 - stage2) == sorted(STAGE1_TOO)


def test_the_tests_run_between_the_build_and_the_install(name):
    _, _, calls = recorded_setup(load_recipe(name))
    mark = PINNED[name][4]
    # r.Make('check') or a command that holds the text
    at = [i for i, (n, a, _) in enumerate(calls)
          if a and (n == "Make" and a[0] == mark
                    or n == "Run" and mark in a[0] and mark != "check")]
    assert len(at) == 1
    first, last = INSTEAD_OF_MAKE.get(name, ("Make", "MakeInstall"))
    kinds = [n if n != "Run" else a[0] for n, a, _ in calls]
    index = lambda what: next(i for i, k in enumerate(kinds) if what in k)
    assert index(first) < at[0] < index(last)
    # a failure is not swallowed: what follows || ends in false
    text = calls[at[0]][1][0]
    assert "||" not in text or text.rstrip().endswith("false; }")


def test_the_files_of_the_directory_are_pinned_and_added(name):
    cls = class_of(load_recipe(name))
    local = PINNED[name][5]
    d = os.path.join(HERE, "recipes", name)
    assert sorted(os.listdir(d)) == sorted(local + [name + ".recipe"])
    if not local:
        return
    pins = attr(cls, "local_sha256")
    assert sorted(pins) == sorted(local)
    added = [a for n, a in steps(name) if n == "addSource"]
    for f, h in pins.items():
        with open(os.path.join(d, f), "rb") as g:
            assert hashlib.sha256(g.read()).hexdigest() == h
        assert f in added


def test_compiled_packages_end_with_the_branch_protection_check(name):
    last = steps(name)[-1]
    if name in ("libffi", "openssl"):
        assert last == ("Run", "sh check-branch-protection.sh %(destdir)s "
                               "branch-protection-exceptions.txt")
    elif BP in PINNED[name][5]:
        assert last == ("Run", "sh check-branch-protection.sh %(destdir)s")
    else:
        # scripts only: the check fails when there is nothing to look at
        assert name in ("autoconf", "automake", "meson")


@pytest.mark.parametrize("name", sorted(PATCHES))
def test_fedora_patches_are_pinned_checked_and_applied_in_order(name):
    cls = class_of(load_recipe(name))
    commit, patches = attr(cls, "fedora_commit"), attr(cls, "fedora_patches")
    assert (commit, hashlib.sha256(repr(patches).encode()).hexdigest()) == \
        PATCHES[name]
    done = steps(name)
    urls = [a for n, a in done if n == "addSource"][1:1 + len(patches)]
    assert urls == ["https://src.fedoraproject.org/rpms/%s/raw/%s/f/%s"
                    % (name, commit, f) for f, _, _ in patches]
    check = next(a for n, a in done if n == "Run" and "sha256sum -c" in a)
    assert all("%s  %s\\n" % (h, f) in check for f, h, _ in patches)
    runs = [a for n, a in done if n == "Run"]
    applied = ["patch -p%d -i %s" % (l, f) for f, _, l in patches]
    if name == "tar":
        # the last security fix needs it, and it needs the one before
        applied.insert(len(applied) - 1, "patch -p1 -i one-top-level.patch")
        assert "CVE-2026-18477" in applied[-1]
    assert [r for r in runs if r.startswith("patch ")] == applied
    assert max(i for i, r in enumerate(runs) if r.startswith("patch ")) \
        < next(i for i, (n, a) in enumerate(done) if n in ("Configure", "Make")
               or n == "Run" and any(t in a for t in (
                   "autoreconf -v", "run-unit-tests.py 8", "../configure",
                   "./configure")) or n == "CMake")


def test_tar_has_the_security_fixes():
    names = [f for f, _, _ in attr(class_of(load_recipe("tar")), "fedora_patches")]
    assert [n for n in names if "CVE" in n] == SECURITY
    # Fedora's change of the default for wildcards is not wanted
    assert not [n for n in names if "wildcards" in n]


@pytest.mark.parametrize("name", ["automake", "libtool"])
def test_the_macro_files_come_with_the_programs_that_read_them(name):
    # in :devel, where Conary puts them, a build that asks for the programs has
    # no /usr/share/aclocal and aclocal stops
    _, _, calls = recorded_setup(load_recipe(name))
    assert ("ComponentSpec", ("data", "%(datadir)s/aclocal/.*"), {}) in calls


def test_tar_keeps_the_manual_of_the_tarball():
    # the patches change doc/tar.texi and no label has makeinfo; MAKEINFO=true
    # made make remove tar.info and install none
    recipe = load_recipe("tar")
    assert "'MAKEINFO=true'" not in recipe
    _, _, calls = recorded_setup(recipe)
    runs = [args[0] for name, args, _ in calls if name == "Run"]
    touch = [i for i, r in enumerate(runs) if "touch doc/tar.info*" in r]
    assert len(touch) == 1 and runs.index("autoreconf -v") < touch[0]
    assert "test -s %(destdir)s%(infodir)s/tar.info-1" in runs


def test_both_test_suites_of_meson_can_fail_the_build():
    runs = [a for n, a in steps("meson") if n == "Run"]
    unit = next(r for r in runs if "run-unit-tests.py 8" in r)
    assert "||" not in unit and ";" not in unit
    project = next(r for r in runs if "run_project_tests.py" in r)
    # nothing after the closing brace but what && joins
    assert "false; } && " in project and "; grep" not in project


def test_meson_tests_that_do_not_run_are_named_with_a_reason():
    with open(os.path.join(HERE, "recipes", "meson", "not-run.txt")) as f:
        lines = [l.rstrip("\n").split("\t") for l in f if l[0] != "#"]
    assert all(len(l) == 2 and l[1] for l in lines)
    # the list of 2026-12-28; a longer one hides tests
    assert len([l for l in lines if l[0].startswith("test cases/")]) == 9
    assert len(lines) == 19
    runs = [a for n, a in steps("meson") if n == "Run"]
    drop = next(i for i, r in enumerate(runs) if "rm -r" in r and "not-run" in r)
    assert "run-unit-tests.py 8" in runs[drop - 1]
    assert "run_project_tests.py" in runs[drop + 1]


@pytest.mark.parametrize("not_run, ok, said", [
    ("", False, "==== failures: T.test_bad"),
    ("T.test_bad\tgit\ntest cases/x\tgit\n", True,
     "unit tests: 3 found, 1 not run, 1 passed, 1 skipped"),
    ("T.test_bad\n", False, "not-run list"),
    ("T.test_bad\tgit\nT.test_gone\tgit\n", False, "T.test_gone"),
])
def test_unit_test_runner_of_meson(tmp_path, not_run, ok, said):
    (tmp_path / "mesonbuild").mkdir()
    (tmp_path / "mesonbuild" / "__init__.py").write_text("")
    (tmp_path / "mesonbuild" / "_pathlib.py").write_text("from pathlib import *\n")
    (tmp_path / "unittests").mkdir()
    (tmp_path / "unittests" / "__init__.py").write_text("")
    (tmp_path / "unittests" / "sometests.py").write_text(
        "import unittest\n"
        "class T(unittest.TestCase):\n"
        "    @classmethod\n"
        "    def setUpClass(cls): cls.ready = True\n"
        "    def test_ok(self): assert self.ready\n"
        "    def test_bad(self): self.fail('no')\n"
        "    def test_skip(self): self.skipTest('why')\n")
    (tmp_path / "list").write_text("# comment\n" + not_run)
    p = subprocess.run(
        ["python3", os.path.join(HERE, "recipes", "meson", "run-unit-tests.py"),
         "2", "list"], cwd=tmp_path, capture_output=True, text=True)
    assert (p.returncode == 0) == ok, p.stdout + p.stderr
    assert said in p.stdout


def test_meson_does_not_depend_on_the_version_of_python():
    _, _, calls = recorded_setup(load_recipe("meson"))
    text = repr(calls)
    assert "site-packages" not in text
    assert ("Symlink", ("../share/meson/meson.py", "%(bindir)s/meson"), {}) in calls
    assert ("Requires", ("meson:data", "%(bindir)s/meson"), {}) in calls
    assert ("Requires", (), {"exceptDeps": "python:.*"}) in calls


def test_all_test_programs_of_ninja_run():
    runs = " ".join(a for n, a in steps("ninja") if n == "Run")
    for t in ("ninja_syntax_test", "jobserver_test", "output_test"):
        assert "&& python3 misc/%s.py" % t in runs.replace("  ", " ")


def test_perl_is_built_without_crypt_and_with_the_zlib_of_the_system():
    runs = [a for n, a in steps("perl") if n == "Run"]
    conf = next(r for r in runs if "Configure" in r)
    assert "-Ud_crypt -Ui_crypt" in conf and "lcrypt" not in conf
    # nothing of the build machine
    for fixed in ("-Dmyhostname=", "-Dcf_by=", "-Dcf_email=", "-Dperladmin="):
        assert fixed in conf
    assert any("BUILD_ZLIB = False" in r for r in runs)


# ---- run-atf-tests.sh, pkgconf's tests without kyua ----

RUNNER = os.path.join(HERE, "recipes", "pkgconf", "run-atf-tests.sh")
PROGRAM = """. $(atf_get_srcdir)/test_env.sh
tests_init one
one_body() {
%s
}
"""
ENV = """tests_init() { TESTS="$@"; for t; do atf_test_case $t; done; }
atf_init_test_cases() { for t in ${TESTS}; do atf_add_test_case $t; done; }
"""


def atf(tmp_path, body, kyuafile="atf_test_program{name='basic'}\n"):
    (tmp_path / "Kyuafile").write_text(kyuafile)
    (tmp_path / "test_env.sh").write_text(ENV)
    (tmp_path / "basic.sh").write_text(PROGRAM % body)
    return subprocess.run(["sh", RUNNER, str(tmp_path)], capture_output=True,
                          text=True)


@pytest.mark.parametrize("body, ok", [
    (r'atf_check -o inline:"a b\n" echo a b', True),
    (r'atf_check -o inline:"a\n" echo b', False),
    ("atf_check echo unexpected", False),
    ("atf_check -o ignore echo x", True),
    ("atf_check -s exit:3 sh -c 'exit 3'", True),
    ("atf_check sh -c 'exit 3'", False),
    ("atf_check -s exit:3 true", False),
    ("atf_check sh -c 'echo x >&2'", False),
    ("atf_check -e match:'wa.n' sh -c 'echo a warn >&2'", True),
    ("atf_check -o match:nope echo a", False),
    # the first failure decides, whatever follows
    ("atf_check false\natf_check true", False),
    # an unknown check, and a case that checks nothing, are failures
    ("atf_check -o file:x true", False), ("atf_check -s signal:9 true", False),
    (":", False)])
def test_atf_runner_judges_a_case(tmp_path, body, ok):
    p = atf(tmp_path, body)
    assert (p.returncode == 0) == ok, p.stdout + p.stderr
    assert ("1 passed, 0 failed" in p.stdout) == ok
    assert ("FAILED basic:one" in p.stdout) != ok


@pytest.mark.parametrize("kyuafile", ["", "atf_test_program{name='gone'}\n"])
def test_atf_runner_fails_without_a_test_program(tmp_path, kyuafile):
    assert atf(tmp_path, "atf_check true", kyuafile).returncode != 0


def test_the_terminals_of_the_image_are_a_component_of_their_own():
    terminals = load_recipe("ncurses").split("base_terminals = '''")[1] \
        .split("'''")[0].split()
    assert len(terminals) == len(set(terminals)) == 147
    assert {"linux", "xterm-256color", "vt100", "vt220", "dumb",
            "tmux-256color", "rxvt-unicode"} <= set(terminals)
    _, _, calls = recorded_setup(load_recipe("ncurses"))
    specs = [a for n, a, _ in calls if n == "ComponentSpec"]
    # the first match decides
    assert [a[0] for a in specs] == ["devellib", "data", "terminfo"]
    data = re.compile(specs[1][1].replace("%(datadir)s", "/usr/share") + "$")
    for t in terminals:
        assert data.match("/usr/share/terminfo/%s/%s" % (t[0], t)), t
    for t in ("adm3a", "xterm+256color", "screenXlinux", "linux-basic"):
        assert not data.match("/usr/share/terminfo/%s/%s" % (t[0], t)), t
    # linker scripts have the names of libraries and would go into :lib
    script = re.compile(specs[0][1].replace("%(libdir)s", "/usr/lib64") + "$")
    for lib in ("ncurses", "ncursesw", "curses", "cursesw", "termcap"):
        assert script.match("/usr/lib64/lib%s.so" % lib)
    assert not script.match("/usr/lib64/libncurses.so.6")


def test_ncurses_is_built_for_wide_characters_and_without():
    text = load_recipe("ncurses")
    assert "'--disable-widec --without-progs'" in text
    assert "'--enable-widec'" in text
    # the version 5 interface has the same file names with another number
    assert "--with-abi-version=6" in text


def test_sqlite_has_the_options_that_programs_of_the_image_use():
    text = load_recipe("sqlite")
    # libsqlite3.so.0, the name every program is linked with
    assert "--soname=legacy" in text
    for option in ("ENABLE_COLUMN_METADATA=1", "SECURE_DELETE=1",
                   "ENABLE_UNLOCK_NOTIFY=1", "ENABLE_DBSTAT_VTAB=1",
                   "ENABLE_FTS3_PARENTHESIS=1", "ENABLE_DBPAGE_VTAB",
                   "ENABLE_SESSION", "ENABLE_PREUPDATE_HOOK"):
        assert "'%s'" % option in text
    assert "sqlite-3.54.1-CVE-2026-119586.patch" in \
        [f for f, _, _ in attr(class_of(text), "fedora_patches")]
    # the Tcl binding is for the tests only
    installs = [a for n, a in steps("sqlite") if n == "Run" and "DESTDIR" in a]
    assert len(installs) == 1 and "tcl" not in installs[0]


def test_libxcrypt_is_the_library_without_the_old_interface():
    text = load_recipe("libxcrypt")
    # libcrypt.so.2; with the old functions it would be libcrypt.so.1
    for option in ("--enable-obsolete-api=no", "--enable-hashes=all"):
        assert option in text


def test_no_program_of_libcap_needs_a_package_that_comes_later():
    text = load_recipe("libcap")
    # the module needs the headers of PAM, whatever the build root holds
    assert "PAM_CAP=no" in text and "GOLANG=no" in text


def test_a_static_library_that_is_installed_anyway_is_removed():
    assert "rm %(destdir)s%(libdir)s/lib*.a" in load_recipe("libcap")
    assert "rm %(destdir)s%(libdir)s/lib{elf,dw,asm}.a" in \
        load_recipe("elfutils")


def test_the_libraries_of_elfutils_are_in_lib():
    # libelf-0.197.so is the library, libelf.so the link for the linker
    _, _, calls = recorded_setup(load_recipe("elfutils"))
    (component, pattern), = [a for n, a, _ in calls if n == "ComponentSpec"]
    assert component == "lib"
    pattern = re.compile(pattern.replace("%(libdir)s", "/usr/lib64").replace(
        "%(version)s", PINNED["elfutils"][0]) + "$")
    for lib in ("elf", "dw", "asm"):
        assert pattern.match("/usr/lib64/lib%s-0.197.so" % lib)
        assert not pattern.match("/usr/lib64/lib%s.so" % lib)


def test_libmagic_needs_no_compression_library_but_zlib():
    text = load_recipe("file")
    for lib in ("bzlib", "xzlib", "zstdlib", "lzlib", "lrziplib"):
        assert "--disable-" + lib in text


def test_openssl_reads_its_configuration_where_the_image_has_it():
    text = load_recipe("openssl")
    assert "--openssldir=%(sysconfdir)s/pki/tls" in text
    # the crypto policy and the FIPS module are Fedora's
    assert "system-ciphers-file" not in text and "enable-fips" not in text


def test_openssl_is_built_without_what_we_left_out():
    text = load_recipe("openssl")
    for option in ("no-mdc2", "no-ec2m", "no-sm2", "no-sm3", "no-sm4"):
        assert re.search(r"\b%s " % option, text)
    for option in ("md2", "rc5", "sctp", "sslkeylog", "weak-ssl-ciphers"):
        assert "enable-" + option not in text
    assert "rm %(destdir)s%(libdir)s/lib{crypto,ssl}.a" in text


def test_cmake_is_built_without_a_cmake_and_with_our_libraries():
    text = load_recipe("cmake")
    assert not [r for r in attr(class_of(text), "buildRequires")
                if r.split(":")[0] == "cmake"]
    for lib in ("expat", "zlib", "bzip2", "liblzma", "zstd"):
        assert "--system-%s " % lib in text
    # every test runs, but none reaches for the network
    assert "CMake_TEST_NO_NETWORK=ON" in text
    assert ("Run", "bin/ctest -j8 --no-tests=error --output-on-failure") in \
        steps("cmake")


def test_json_c_is_built_with_our_cmake():
    reqs = attr(class_of(load_recipe("json-c")), "buildRequires")
    assert "cmake:runtime" in reqs and "cmake" not in reqs
    text = load_recipe("json-c")
    for option in ("CMAKE_BUILD_TYPE=Release", "ENABLE_THREADING=ON",
                   "BUILD_STATIC_LIBS=OFF", "BUILD_TESTING=ON"):
        assert "-D" + option in text
