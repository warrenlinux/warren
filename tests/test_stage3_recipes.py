"""The packages of packages-stage3.txt: pinned sources, the final toolchain and
the order in which each takes the place of Fedora's package of that name."""
import hashlib
import os
import re
import subprocess

import pytest

import source_state
from test_base_files_recipes import BASE
from recipe_ast import (TOOLCHAIN, attr, checksum_before_extraction, class_of,
                        code_of, load_recipe, logs_the_toolchain, recorded_setup,
                        stage_list)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GNU = "https://ftp.gnu.org/gnu/"
NOBIN = "check-no-binaries.py"
PYTEST = ["python3-%s:python" % n for n in (
    "pytest", "pluggy", "iniconfig", "packaging", "pygments")]
BP = "check-branch-protection.sh"
ZLIB = ["zlib-ng-compat:devel", "zlib-ng-compat:devellib",
        "zlib-ng-compat:lib"]
AUTOTOOLS = ["autoconf:runtime", "autoconf:data", "automake:runtime",
             "automake:data", "make:runtime", "m4:runtime", "perl:runtime"]



def dev(*libraries):
    """The components a program needs to be compiled with LIBRARIES."""
    return [l + ":" + c for l in libraries for c in ("lib", "devel", "devellib")]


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
    "bash": ("5.3",
        "0d5cd86965f869a26cf64f4b71be7b96f90a3ba8b3d74e27e8e9d9d5550f31ba",
        "https://ftp.gnu.org/gnu/bash/bash-5.3.tar.gz",
        ["make:runtime", "patch:runtime", "tar:runtime"] + dev("ncurses"),
        "make', 'check'", [BP, "dot-bash_logout", "dot-bash_profile", "dot-bashrc", "known-differences.txt"]),
    "grep": ("3.12",
        "2649b27c0e90e632eadcd757be06c6e9a4f48d941de51e7c0f83ff76408a07b9",
        "https://ftp.gnu.org/gnu/grep/grep-3.12.tar.xz",
        ["make:runtime", "pkgconf:runtime", "perl:runtime", "tar:runtime", "xz:runtime"] + dev("pcre2"),
        'make -j8 check', [BP]),
    "gawk": ("5.4.1",
        "07f6f7342b7febe4313fc2c2542ad93d64fe20ad8717200109f105a826f5fd37",
        "https://ftp.gnu.org/gnu/gawk/gawk-5.4.1.tar.xz",
        ["make:runtime", "tar:runtime", "xz:runtime"] + dev("gmp", "mpfr", "readline"),
        'PAGER=cat make check', [BP]),
    "diffutils": ("3.12",
        "7c8b7f9fc8609141fdea9cece85249d308624391ff61dedaf528fcb337727dfd",
        "https://ftp.gnu.org/gnu/diffutils/diffutils-3.12.tar.xz",
        ["make:runtime", "perl:runtime", "patch:runtime", "tar:runtime", "xz:runtime"],
        'make -j8 check', [BP]),
    "gzip": ("1.14",
        "01a7b881bd220bfdf615f97b8718f80bdfd3f6add385b993dcf6efd14e8c0ac6",
        "https://ftp.gnu.org/gnu/gzip/gzip-1.14.tar.xz",
        ["make:runtime", "patch:runtime", "perl:runtime", "tar:runtime", "xz:runtime"],
        'make -j8 check', [BP]),
    "cpio": ("2.15",
        "937610b97c329a1ec9268553fb780037bcfff0dcffe9725ebc4fd9c1aa9075db",
        "https://ftp.gnu.org/gnu/cpio/cpio-2.15.tar.bz2",
        ["make:runtime", "patch:runtime", "tar:runtime", "bzip2:runtime"],
        'make check', [BP]),
    "hostname": ("3.25",
        "5bb5d1be011158090157c9e7587ae5606c262a5020ecdc5caac6686b9910592e",
        "https://deb.debian.org/debian/pool/main/h/hostname/hostname_3.25.tar.xz",
        ["make:runtime", "tar:runtime", "xz:runtime"],
        'test "$(./hostname)" = "$(uname -n)" && ./hostname --version', [BP]),
    "psmisc": ("23.7",
        "58c55d9c1402474065adae669511c191de374b0871eec781239ab400b907c327",
        "https://sourceforge.net/projects/psmisc/files/psmisc/psmisc-23.7.tar.xz",
        ["make:runtime", "dejagnu:runtime", "expect:runtime", "tar:runtime", "xz:runtime"] + dev("ncurses"),
        'make check', [BP]),
    "sed": ("4.10",
        "b8e72182b2ec96a3574e2998c47b7aaa64cc20ce000d8e9ac313cc07cecf28c7",
        "https://ftp.gnu.org/gnu/sed/sed-4.10.tar.xz",
        ["make:runtime", "perl:runtime", "tar:runtime", "xz:runtime"] + dev("acl", "attr"),
        'make -j8 check', [BP]),
    "findutils": ("4.11.0",
        "bfd19cb06cc71f3352d567e90284d8cdac02ac89774bbeadf0b533b0c11432fd",
        "https://ftp.gnu.org/gnu/findutils/findutils-4.11.0.tar.xz",
        ["make:runtime", "perl:runtime", "dejagnu:runtime", "expect:runtime", "tar:runtime", "xz:runtime"],
        'make -j8 check', [BP]),
    "coreutils": ("9.11",
        "394024eda0a5955217ceda9cd1201e65dc8fa3aa29c2951135a49521d57c3cc3",
        "https://ftp.gnu.org/gnu/coreutils/coreutils-9.11.tar.xz",
        ["make:runtime", "perl:runtime", "autoconf:runtime", "autoconf:data", "automake:runtime", "automake:data", "m4:runtime", "attr:runtime", "acl:runtime", "patch:runtime", "tar:runtime", "xz:runtime"] + dev("acl", "attr", "gmp", "libcap", "openssl"),
        'make -j8 check', [BP]),
    "iproute": ("7.0.0",
        "e62890f7b5de63c05a3bf331dc8deb4c015c336013f341a4edf46969797f2f4e",
        "https://www.kernel.org/pub/linux/utils/net/iproute2/iproute2-7.0.0.tar.xz",
        ["make:runtime", "bison:runtime", "bison:data", "flex:runtime", "m4:runtime", "pkgconf:runtime", "tar:runtime", "xz:runtime"] + dev("elfutils", "libcap", "libmnl", "zlib-ng-compat", "zstd"),
        './ip/ip -V', [BP]),
    "kmod": ("34.2",
        "5a5d5073070cc7e0c7a7a3c6ec2a0e1780850c8b47b3e3892226b93ffcb9cb54",
        "https://www.kernel.org/pub/linux/utils/kernel/kmod/kmod-34.2.tar.xz",
        ["make:runtime", "pkgconf:runtime", "tar:runtime", "xz:runtime"] + dev("xz", "zlib-ng-compat", "zstd", "openssl"),
        './testsuite/test-$t', [BP]),
    "procps-ng": ("4.0.6",
        "67bea6fbc3a42a535a0230c9e891e5ddfb4d9d39422d46565a2990d1ace15216",
        "https://downloads.sourceforge.net/procps-ng/procps-ng-4.0.6.tar.xz",
        ["make:runtime", "pkgconf:runtime", "tar:runtime", "xz:runtime"] + dev("ncurses", "systemd"),
        'make check', [BP]),
    "pam": ("1.7.4",
        "c343f85891c6fbdd039599612a63144a4c6ebc1b74cad7cfd1e49315d67c0ab2",
        "https://github.com/linux-pam/linux-pam/releases/download/v1.7.4/Linux-PAM-1.7.4.tar.xz",
        ["meson:runtime", "meson:data", "ninja:runtime", "pkgconf:runtime", "flex:runtime", "bison:runtime", "bison:data", "m4:runtime", "tar:runtime", "xz:runtime"] + dev("libxcrypt", "libeconf", "gdbm"),
        "meson test -C build-tests", [BP, "other.pamd", "pam.tmpfiles", "password-auth.pamd", "postlogin.pamd", "system-auth.pamd", "systemd-run0.pamd", "systemd-user.pamd"]),
    "util-linux": ("2.42.4",
        "fbd62a100ab7bb8746ba0661255c3c48185b1e9021507c624da01fbc696330ec",
        "https://www.kernel.org/pub/linux/utils/util-linux/v2.42/util-linux-2.42.4.tar.xz",
        ["make:runtime", "pkgconf:runtime", "sqlite:runtime", "bzip2:runtime", "tar:runtime", "xz:runtime"] + dev("pam", "ncurses", "readline", "sqlite", "zlib-ng-compat", "libcap-ng", "libxcrypt", "libeconf", "file", "systemd"),
        "tests/run.sh", [BP, "chsh-chfn.pamd", "login.pamd", "remote.pamd", "runuser-l.pamd", "runuser.pamd", "su-l.pamd", "su.pamd"]),
    "e2fsprogs": ("1.47.4",
        "fd5bf388cbdbe006a3d3b318d983b2948382440acc85a87f1e7d108653e8db0b",
        "https://www.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/v1.47.4/e2fsprogs-1.47.4.tar.xz",
        ["make:runtime", "pkgconf:runtime", "perl:runtime", "procps-ng:runtime", "bzip2:runtime", "acl:runtime", "tar:runtime", "xz:runtime"] + dev("util-linux"),
        "fullcheck", [BP]),
    "shadow-utils": ("4.21.1",
        "152995040083fff50aab77be76e674efe1dab32958e03deb37f8cbd06efb0e5a",
        "https://github.com/shadow-maint/shadow/releases/download/4.21.1/shadow-4.21.1.tar.xz",
        ["make:runtime", "pkgconf:runtime", "cmake:runtime", "tar:runtime", "xz:runtime"] + dev("pam", "acl", "attr", "libxcrypt", "libeconf"),
        "make check", [BP, "login.defs", "passwd.pamd", "useradd.default"]),
    "sudo": ("1.9.17p2",
        "4a38a1ab3adb1199257edc2a7c4a2bd714665eb605b04368843b06dada2cfcfb",
        "https://www.sudo.ws/dist/sudo-1.9.17p2.tar.gz",
        ["make:runtime", "patch:runtime", "pkgconf:runtime", "tar:runtime"] + dev("pam", "openssl", "zlib-ng-compat"),
        "make check", [BP, "sudo-i.pamd", "sudo.pamd", "sudoers"]),
    "openssh": ("10.7p2",
        "16f91007ae0b9730bafaa2d5f2ecf085e03e815d2c4283c325b4bfbb20d12460",
        "https://cdn.openbsd.org/pub/OpenBSD/OpenSSH/portable/openssh-10.7p2.tar.gz",
        ["make:runtime", "pkgconf:runtime", "openssl:runtime", "tar:runtime"] + dev("pam", "openssl", "zlib-ng-compat", "libxcrypt"),
        "bash run-tests.sh", [BP, "run-tests.sh", "sshd-keygen.target", "sshd-keygen@.service", "sshd.pamd", "sshd.service", "sshd.socket", "sshd.sysusers", "sshd@.service", "testshell.c", "warren-sshd.conf"]),
    "mpdecimal": ("4.0.1",
        "96d33abb4bb0070c7be0fed4246cd38416188325f820468214471938545b1ac8",
        "https://www.bytereef.org/software/mpdecimal/releases/mpdecimal-4.0.1.tar.gz",
        ["make:runtime", "tar:runtime"],
        "make check", [BP]),
    "python3": ("3.15.3",
        "56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8",
        "https://www.python.org/ftp/python/3.15.3/Python-3.15.3.tar.xz",
        ["make:runtime", "patch:runtime", "pkgconf:runtime", "xz:runtime", "openssl:runtime", "openssl:config", "util-linux:runtime", "tar:runtime"] + dev("openssl", "libffi", "sqlite", "expat", "readline", "ncurses", "gdbm", "bzip2", "xz", "zstd", "zlib-ng-compat", "mpdecimal", "util-linux"),
        "./python run-tests.py", [BP, "missing-pip.patch", "not-run.txt", "run-tests.py"]),
    "python3-pycryptodomex": ("3.24.2",
        "856fd601df1fd3479c76022b54280f50e6da174292d2e995e3080db605446f3e",
        "https://github.com/Legrandin/pycryptodome/archive/v3.24.2x/pycryptodomex-3.24.2.tar.gz",
        ["python3:devel", "python3:devellib", "gmp:lib", "tar:runtime"],
        "python3 -m Cryptodome.SelfTest", [BP]),
    "libtasn1": ("4.21.0",
        "1d8a444a223cc5464240777346e125de51d8e6abf0b8bac742ac84609167dc87",
        "https://ftp.gnu.org/gnu/libtasn1/libtasn1-4.21.0.tar.gz",
        ["make:runtime", "tar:runtime"],
        "make -j8 check", [BP]),
    "libunistring": ("1.1",
        "827c1eb9cb6e7c738b171745dac0888aa58c5924df2e59239318383de0729b98",
        "https://ftp.gnu.org/gnu/libunistring/libunistring-1.1.tar.xz",
        ["make:runtime", "tar:runtime", "xz:runtime"],
        "make -j8 check", [BP]),
    "libidn2": ("2.3.8",
        "f557911bf6171621e1f72ff35f5b1825bb35b52ed45325dcdee931e5d3c0787a",
        "https://ftp.gnu.org/gnu/libidn/libidn2-2.3.8.tar.gz",
        ["make:runtime", "tar:runtime"] + dev("libunistring"),
        "make -j8 check", [BP]),
    "p11-kit": ("0.26.6",
        "5fda95dc89964af32dbd8e01b139c166717cf96c4fee3d601bcd60bdb23d23c6",
        "https://github.com/p11-glue/p11-kit/releases/download/0.26.6/p11-kit-0.26.6.tar.xz",
        ["meson:runtime", "meson:data", "ninja:runtime", "pkgconf:runtime", "tar:runtime", "xz:runtime",
         "libtasn1:runtime"] + dev("libffi", "libtasn1"),
        "meson test -C build", [BP, "trust-extract-compat"]),
    "libyaml": ("0.2.5",
        "c642ae9b75fee120b2d96c712538bd2cf283228d2337df2cf2988e3c02678ef4",
        "https://github.com/yaml/libyaml/releases/download/0.2.5/yaml-0.2.5.tar.gz",
        ["make:runtime", "tar:runtime"],
        "make -C src check", [BP, NOBIN]),
    "python3-flit-core": ("3.12.0",
        "18f63100d6f94385c6ed57a72073443e1a71a4acb4339491615d0f16d6ff01b2",
        "https://files.pythonhosted.org/packages/source/f/flit_core/flit_core-3.12.0.tar.gz",
        ["tar:runtime"],
        None, [NOBIN]),
    "python3-installer": ("1.0.1",
        "052c7fc3721d54c696e2dea019be67539d7b144e924f559f54beb3121831c364",
        "https://files.pythonhosted.org/packages/source/i/installer/installer-1.0.1.tar.gz",
        ["python3-flit-core:python", "tar:runtime"],
        None, [NOBIN]),
    "python3-setuptools": ("83.0.0",
        "025bccbbf0fa05b6192bc64ae1e7b16e001fd6d6d4d5de03c97b1c1ade523bef",
        "https://files.pythonhosted.org/packages/source/s/setuptools/setuptools-83.0.0.tar.gz",
        ["python3-installer:python", "tar:runtime"],
        None, [NOBIN]),
    "python3-packaging": ("26.2",
        "ff452ff5a3e828ce110190feff1178bb1f2ea2281fa2075aadb987c2fb221661",
        "https://files.pythonhosted.org/packages/source/p/packaging/packaging-26.2.tar.gz",
        ["python3-flit-core:python", "python3-installer:python", "tar:runtime"],
        None, [NOBIN]),
    "python3-pygments": ("2.20.0",
        "6757cd03768053ff99f3039c1a36d6c0aa0b263438fcab17520b30a303a82b5f",
        "https://files.pythonhosted.org/packages/source/p/pygments/pygments-2.20.0.tar.gz",
        ["python3-flit-core:python", "python3-installer:python", "tar:runtime"],
        None, [NOBIN]),
    "python3-cython": ("3.2.8",
        "46ff1a7cd4cd6e92ff13682e0bff603d84c4c8ec3c1c57eefe2120852901ac41",
        "https://github.com/cython/cython/archive/3.2.8/Cython-3.2.8.tar.gz",
        ["make:runtime", "python3:devel", "python3:devellib", "python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        "runtests.py --no-pyregr", [NOBIN]),
    "python3-pluggy": ("1.6.0",
        "7dcc130b76258d33b90f61b658791dede3486c3e6bfb003ee5c9bfb396dd22f3",
        "https://files.pythonhosted.org/packages/source/p/pluggy/pluggy-1.6.0.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        None, [NOBIN, "set-version.py"]),
    "python3-iniconfig": ("2.3.0",
        "b485a7f6c060b2e758b6e58fd1bf7349a6f99954110ca61ceb59af25cf4ff458",
        "https://github.com/pytest-dev/iniconfig/archive/v2.3.0/iniconfig-2.3.0.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        None, [NOBIN, "set-version.py"]),
    "python3-pytest": ("9.1.1",
        "1088fbde8f2b49d95a549a195707afa7a76a3ce9bcadc26b6d71f0ffda5fe313",
        "https://files.pythonhosted.org/packages/source/p/pytest/pytest-9.1.1.tar.gz",
        ["python3-pluggy:python", "python3-iniconfig:python", "python3-packaging:python", "python3-pygments:python", "python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        "python3 -m pytest -q --collect-only", [NOBIN, "set-version.py"]),
    "python3-pyyaml": ("6.0.3",
        "c7b45011e052458ae79015d5eea3046c37d099023d4b253dde26ee1c29ea2f36",
        "https://github.com/yaml/pyyaml/archive/6.0.3.tar.gz",
        ["python3:devel", "python3:devellib", "python3-cython:python", "python3-setuptools:python", "python3-installer:python", "tar:runtime"] + PYTEST + dev("libyaml"),
        "python3 -m pytest -q", [BP, NOBIN]),
    "python3-charset-normalizer": ("3.4.9",
        "5b7bcc5c09e1e8c1ba0173bbb829385bde1dc8e2f8f47230a690f27882b755d2",
        "https://github.com/ousret/charset_normalizer/archive/refs/tags/3.4.9.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN]),
    "python3-configobj": ("5.0.9",
        "03c881bbf23aa07bccf1b837005975993c4ab4427ba57f959afdd9d1a2386848",
        "https://files.pythonhosted.org/packages/source/c/configobj/configobj-5.0.9.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN]),
    "python3-idna": ("3.18",
        "ffb385a7e039654cef1ab9ef32c6fafe283c0c0467bba1d9029738ce4a14a848",
        "https://files.pythonhosted.org/packages/source/i/idna/idna-3.18.tar.gz",
        ["python3-flit-core:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN]),
    "python3-markupsafe": ("3.0.2",
        "cd182103704bfafefce25369fd27f14a5f578f078b7f3ddd1ce2cb940b86403a",
        "https://github.com/pallets/markupsafe/archive/3.0.2/markupsafe-3.0.2.tar.gz",
        ["python3:devel", "python3:devellib", "python3-setuptools:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [BP, NOBIN]),
    "python3-jinja2": ("3.1.6",
        "0137fb05990d35f1275a587e9aee6d56da821fc83491a0fb838183be43f66d6d",
        "https://files.pythonhosted.org/packages/source/j/jinja2/jinja2-3.1.6.tar.gz",
        ["python3-markupsafe:python", "python3-flit-core:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN]),
    "python3-jsonpointer": ("2.4",
        "585cee82b70211fa9e6043b7bb89db6e1aa49524340dde8ad6b63206ea689d88",
        "https://files.pythonhosted.org/packages/source/j/jsonpointer/jsonpointer-2.4.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        "python3 -m unittest", [NOBIN]),
    "python3-jsonpatch": ("1.33",
        "9fcd4009c41e6d12348b4a0ff2563ba56a2923a7dfee731d004e212e1ee5030c",
        "https://files.pythonhosted.org/packages/source/j/jsonpatch/jsonpatch-1.33.tar.gz",
        ["python3-jsonpointer:python", "python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        "python3 -m unittest", [NOBIN]),
    "python3-oauthlib": ("4.0.1",
        "3d73febdb6faa00f277c81fb04be7b7586fb96fc3b7f0b9c772dada69a25ede7",
        "https://files.pythonhosted.org/packages/source/o/oauthlib/oauthlib-4.0.1.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN, "not-run.txt"]),
    "python3-urllib3": ("2.8.1",
        "14bcd4fa5d72e274be5a4734f11df59b9d993e34ae7495b3d190f75fbb118cbe",
        "https://github.com/urllib3/urllib3/archive/2.8.1/urllib3-2.8.1.tar.gz",
        ["python3-idna:python", "python3-flit-core:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN, "not-run.txt", "set-version.py"]),
    "python3-requests": ("2.34.2",
        "d3c132d905099fa3468bb5cb273c2bdf5a7a92dce987c93b198820b3a7b57228",
        "https://github.com/requests/requests/archive/v2.34.2/requests-v2.34.2.tar.gz",
        ["patch:runtime", "openssl:runtime", "ca-certificates:runtime", "python3-charset-normalizer:python", "python3-idna:python", "python3-urllib3:python", "python3-setuptools:python", "python3-installer:python", "tar:runtime"] + PYTEST,
        "python3 -m pytest -q", [NOBIN, "check-tls.py", "system-certs.patch", "without_httpbin.py"]),
    "python3-pyelftools": ("0.33",
        "5507d69b42ac7211e5db57b42f427376b2cf3e3ab9a72b9239f4fc243566869d",
        "https://github.com/eliben/pyelftools/archive/v0.33/pyelftools-0.33.tar.gz",
        ["python3-setuptools:python", "python3-installer:python", "tar:runtime"],
        None, [NOBIN]),
    # tests/test_systemd_recipe.py has the rest of the two
    "systemd": ("262.2",
        "116432ee9dce9bfef4c7da7963c6de41899ab44197f2876ee99545707a5c7c1f",
        "https://github.com/systemd/systemd/archive/v262.2/systemd-262.2.tar.gz",
        ["meson:runtime", "meson:data", "ninja:runtime", "pkgconf:runtime", "gperf:runtime", "python3-jinja2:python", "python3-markupsafe:python", "python3-pyelftools:python", "util-linux:runtime", "tar:runtime"] + dev("util-linux", "pam", "libxcrypt", "libcap", "acl", "kmod", "libseccomp", "openssl", "elfutils", "pcre2", "libidn2", "p11-kit", "xz", "bzip2", "lz4", "zstd", "zlib-ng-compat"),
        "meson test -C build", [BP, "10-map-count.conf", "10-oomd-defaults.conf", "10-oomd-per-slice-defaults.conf", "10-timeout-abort.conf", "60-block-scheduler.rules", "98-default-mac-none.link", "systemd-udev-trigger-no-reload.conf"]),
    "dbus": ("1.16.6",
        "b22886548ec21a2a8347b47f32f0b97ec911c4cac86c421dc1e9ac52ed4d354a",
        "https://dbus.freedesktop.org/releases/dbus/dbus-1.16.6.tar.xz",
        ["meson:runtime", "meson:data", "ninja:runtime", "pkgconf:runtime", "tar:runtime", "xz:runtime"] + dev("expat", "systemd"),
        "meson test -C build", [BP]),
    "nghttp2": ("1.72.0",
        "19c0d906518f5bdd83d15a682380c5feada51af719ba80060d0d8b770ee7ef6e",
        "https://github.com/nghttp2/nghttp2/releases/download/v1.72.0/nghttp2-1.72.0.tar.xz",
        ["make:runtime", "pkgconf:runtime", "tar:runtime", "xz:runtime"],
        "make -j8 check", [BP]),
    # tests/test_dhcpcd_pip_recipes.py has the rest of the two
    "dhcpcd": ("10.5.3",
        "d6ed68a8ab4abe8759c5ec35545d2b3e4abbb9bf3c184d2c7a88eb4cac887fe1",
        "https://github.com/NetworkConfiguration/dhcpcd/releases/download/v10.5.3/dhcpcd-10.5.3.tar.xz",
        ["make:runtime", "tar:runtime", "xz:runtime"],
        "make -C tests test", [BP, "dhcpcd.service", "dhcpcd.sysusers",
                               "dhcpcd.tmpfiles", "dhcpcd@.service"]),
    "python-pip": ("26.3.1",
        "ee241985dd691cdaad474d27452e5014a546fb24b174c8b6419f8b77792c6a79",
        "https://files.pythonhosted.org/packages/source/p/pip/pip-26.3.1.tar.gz",
        ["patch:runtime", "openssl:runtime", "ca-certificates:runtime", "python3-flit-core:python", "python3-installer:python", "tar:runtime"],
        "python3 check-pip.py", [NOBIN, "EXTERNALLY-MANAGED", "check-pip.py", "system-certs.patch"]),
    # tests/test_chrony_recipe.py has the rest
    "chrony": ("4.9",
        "4924c6f530105bcd5b9e9e33c48a2ae1bfd889222c8480bc41601110efc864d0",
        "https://chrony-project.org/releases/chrony-4.9.tar.gz",
        ["make:runtime", "tar:runtime"] + dev("libcap", "libseccomp"),
        "make quickcheck", [BP, "chrony-keys.conf", "chrony.sysusers",
                            "chrony.tmpfiles"]),
}
LIBRARIES = ["xz", "bzip2", "zstd", "lz4", "expat", "popt", "libmnl",
             "keyutils", "libffi", "attr", "acl", "ncurses", "readline",
             "libedit", "gdbm", "sqlite", "pcre2", "libxcrypt", "libcap",
             "libcap-ng", "libseccomp", "libeconf", "file", "elfutils",
             "openssl", "json-c"]
TOOLS = ["bash", "grep", "gawk", "diffutils", "gzip", "cpio", "hostname",
         "psmisc", "sed", "findutils", "coreutils", "iproute", "kmod",
         "procps-ng"]
# disks, users and login
LOGIN = ["pam", "util-linux", "e2fsprogs", "shadow-utils", "sudo", "openssh"]
# Python and what Conary needs of it
PYTHON = ["mpdecimal", "python3", "python3-pycryptodomex"]
# certificates, and names in other scripts
TRUST = ["libtasn1", "libunistring", "libidn2", "p11-kit"]
# what builds and tests Python modules; seven are built before pytest is there,
# and their tests ran once with it (docs/build-notes.md)
PYTHON_TOOLS = ["python3-" + n for n in (
    "flit-core", "installer", "setuptools", "packaging", "pygments", "cython",
    "pluggy", "iniconfig", "pytest")]
# what cloud-init uses
MODULES = ["libyaml"] + ["python3-" + n for n in (
    "pyyaml", "charset-normalizer", "configobj", "idna", "markupsafe", "jinja2",
    "jsonpointer", "jsonpatch", "oauthlib", "urllib3", "requests")]
# init and the message bus
INIT = ["systemd", "dbus"]
# what the user keeps of Fedora's (docs/build-notes.md)
KEPT = ["nghttp2", "dhcpcd", "python-pip"]
# built once without systemd, and again with it
REBUILT = {"util-linux": {"systemd"}, "procps-ng": {"systemd"}}
# can be built with SELinux, and are not
SELINUX = ["psmisc", "sed", "findutils", "coreutils", "iproute",
           "procps-ng"] + [n for n in LOGIN if n != "e2fsprogs"]
# what a Fedora package of the image asks for by the name of the rpm; the build
# finds library names by itself
RPM_NAMES = {
    "xz": ["xz"], "bzip2": ["bzip2-libs"],
    "zstd": ["zstd", "libzstd.so.1[64bit]", "libzstd[aarch-64]"],
    "popt": ["popt[aarch-64]"], "keyutils": ["keyutils-libs"],
    "libffi": ["libffi"], "gdbm": ["gdbm"], "pcre2": ["pcre2"],
    "libseccomp": ["libseccomp.so.2[64bit]"],
    "openssl": ["openssl", "openssl-libs", "openssl-libs[aarch-64]"],
    "coreutils": ["coreutils", "coreutils-common"],
}
RPM_NAMES.update({n: [n] for n in TOOLS if n != "coreutils"})
RPM_NAMES["kmod"].append("libkmod.so.2[64bit]")
RPM_NAMES["procps-ng"].append("procps")
RPM_NAMES.update({n: [n] for n in LOGIN})
RPM_NAMES["pam"].append("libpam.so.0[64bit]")
RPM_NAMES["util-linux"] += ["util-linux-core"] + [
    "lib%s.so.1[64bit]" % n for n in ("blkid", "fdisk", "mount")]
RPM_NAMES["openssh"] = ["openssh-server"]
RPM_NAMES.update({"libtasn1": ["libtasn1"], "libidn2": ["libidn2.so.0[64bit]"],
                  "p11-kit": ["p11-kit-trust"]})
RPM_NAMES.update({"python3-" + n: ["python3dist[%s]" % n] for n in (
    "configobj", "jinja2", "jsonpatch", "oauthlib", "pyyaml", "requests")})
RPM_NAMES.update({"nghttp2": ["libnghttp2.so.14[64bit]", "libnghttp2[aarch-64]"],
                  "dhcpcd": ["dhcpcd"]})
RPM_NAMES["systemd"] = ["systemd", "systemd-udev"]
RPM_NAMES["python3"] = ["python[abi]", "python[abi]-3.15"]
# built in stage 1 too, from the same recipe (tests/test_stage1_recipes.py)
STAGE1_TOO = ["tcl", "expect", "dejagnu", "bison"]
SECURITY = ["tar-1.35-CVE-2025-45582.patch", "tar-1.35-CVE-2026-5704.patch",
            "tar-1.35-CVE-2026-18477.patch"]


# the dist-git commit of the Fedora patches, and the SHA-256 of the list of
# their names, hashes and levels: a second, deliberate edit here as well
PATCHES = {
    "python3": ("dd140b735793a530ae8fb9b70671e5b7a242ce72",
                "aa1d848fcb14417d54edfb63f028d1672bfdeb973edf3105f72461e01e251d65"),
    "sudo": ("43462f3e6cfca42ded5082bdbf2d85fe7a60eeca",
             "5459397d8674f3eeeba4ab762c7e439b278c420f005cb8dca0ac7180e2edac50"),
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
    "bash": ("2768211b5135c7169f513965d79e9f89e0ca6124",
               "e01f235bec3520a622dfad96a31ec01fd87b5134a93317cd4713f58ef132ce60"),
    "diffutils": ("f5bfb31c883d73fddbe99dc5ac8d254f700af008",
               "96b063258a41a9471c254cc85a8d7265df55a7233a12e1425affd025da3fdef1"),
    "gzip": ("716438fae20b37dab5cbabf8f91ce0839a283d60",
               "e17a64ff2d30c728bbc668cf6eada01977b6eb8c609b1acecfb65c0e48ebabab"),
    "cpio": ("71eb8b05f5018ca52f1e6d25d54b9d54f93349cd",
               "54f822643df97a3626a907f402091e4951088bd0cbf0c1c276b528a6bc4a1363"),
    "coreutils": ("08a268447f66d6a0552cf6fd5056265bf82da808",
               "160b8bc5a40d66014963938a817bcb8e2a3041b0592b57be5f954ff2e75e681d"),
}


# a package without make: the step before the tests and the first install step
INSTEAD_OF_MAKE = {
    "mpdecimal": ("make -j8", "MakeInstall"),
    "python3": ("make -j8", "DESTDIR="),
    "python3-pycryptodomex": ("setup.py bdist_wheel", "%(destdir)s"),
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
    "bash": ("make -j8", "MakeInstall"),
    "grep": ("make -j8", "MakeInstall"),
    "gawk": ("make -j8", "MakeInstall"),
    "diffutils": ("make -j8", "MakeInstall"),
    "gzip": ("make -j8", "MakeInstall"),
    "cpio": ("make -j8", "MakeInstall"),
    "psmisc": ("make -j8", "MakeInstall"),
    "sed": ("make -j8", "MakeInstall"),
    "findutils": ("make -j8", "MakeInstall"),
    "coreutils": ("make -j8", "MakeInstall"),
    "kmod": ("make -j8", "MakeInstall"),
    "procps-ng": ("make -j8", "MakeInstall"),
    "hostname": ("make CFLAGS=", "DESTDIR="),
    "iproute": ("make -j8 V=1", "DESTDIR="),
    "pam": ("ninja -v -j8 -C build", "DESTDIR="),
    "p11-kit": ("ninja -v -j8 -C build", "DESTDIR="),
    "util-linux": ("make -j8", "MakeInstall"),
    "systemd": ("ninja -v -j8 -C build", "DESTDIR="),
    "dbus": ("ninja -v -j8 -C build", "DESTDIR="),
    "e2fsprogs": ("make -j8 V=1", "DESTDIR="),
    "shadow-utils": ("make -j8", "MakeInstall"),
    "sudo": ("make -j8", "MakeInstall"),
    "openssh": ("make -j8", "MakeInstall"),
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
        ("json-c", "repo.warrenlinux.org@warren:1")] + [
        (n, "repo.warrenlinux.org@warren:1")
        for n in BASE[:3] + TOOLS + LOGIN + BASE[3:] + ["chrony"] + PYTHON + TRUST] + [
        (n, "repo.warrenlinux.org@warren:1-devel") for n in PYTHON_TOOLS] + [
        (n, "repo.warrenlinux.org@warren:1") for n in MODULES] + [
        ("python3-pyelftools", "repo.warrenlinux.org@warren:1-devel")] + [
        (n, "repo.warrenlinux.org@warren:1") for n in INIT + KEPT]


@pytest.mark.parametrize("name", LIBRARIES + TOOLS + LOGIN + PYTHON + TRUST + MODULES + INIT + KEPT)
def test_the_packages_provide_the_rpm_names_the_image_needs(name):
    _, _, calls = recorded_setup(load_recipe(name))
    given = [a[0] for n, a, _ in calls if n == "Provides"]
    # bash is also /bin/sh, which many scripts name
    assert [g for g in given if g != "file: /bin/sh"] == [
        "rpm: " + n for n in RPM_NAMES.get(name, [])]
    assert ("file: /bin/sh" in given) == (name == "bash")


@pytest.mark.parametrize("name", LIBRARIES + TRUST + ["nghttp2"])
def test_the_libraries_install_no_static_library(name):
    text = load_recipe(name)
    assert ("--disable-static" in text) == (
        name not in ("bzip2", "zstd", "lz4", "keyutils", "ncurses",
                 "libcap", "libeconf", "elfutils", "openssl",
                 "json-c", "p11-kit"))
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
        assert before - REBUILT.get(n, set()) <= set(order[:i]), n
        # once ours is on the label no later package asks for Fedora's make,
        # and only tar itself and what comes before it use Fedora's tar
        if n not in STAGE1_TOO:
            assert ("make" in reqs) == (i <= order.index("make")), n
            assert "patch" not in reqs


def test_every_listed_package_is_pinned_here_or_in_stage_one():
    assert sorted(n for n, _ in listed()) == sorted(
        [*PINNED, *STAGE1_TOO, *BASE])
    # what stage 1 has and stage 2 does not build again
    stage1, stage2 = ({n for n, _ in stage_list(s)} for s in "12")
    assert sorted(stage1 - stage2) == sorted(STAGE1_TOO)


def test_the_tests_run_between_the_build_and_the_install(name):
    _, _, calls = recorded_setup(load_recipe(name))
    mark = PINNED[name][4]
    if mark is None:
        assert name in PYTHON_TOOLS + ["python3-pyelftools"]
        return
    # r.Make('check') or a command that holds the text
    at = [i for i, (n, a, _) in enumerate(calls)
          if a and (n == "Make" and a[0] == mark
                    or n == "Run" and mark in a[0] and mark != "check")]
    assert len(at) == 1
    wheel = ("build_wheel", "python3 -m installer")
    first, last = INSTEAD_OF_MAKE.get(
        name, ("Make", "MakeInstall") if not name.startswith(("python3-", "python-")) else wheel)
    kinds = [n if n != "Run" else a[0] for n, a, _ in calls]
    index = lambda what: next(i for i, k in enumerate(kinds) if what in k)
    if name == "python3-pytest":
        # it tests what it has installed
        assert index(first) < index(last) < at[0]
    else:
        assert index(first) < at[0] < index(last)
    # a failure is not swallowed: what follows || ends in false
    text = calls[at[0]][1][0]
    # (what gawk forgives has a test of its own; chrony prints its log last)
    assert "||" not in text or name in ("gawk", "chrony") or text.rstrip().endswith(
        ("false; }", "|| exit 1; done"))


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
        assert name in ["autoconf", "automake", "meson", "python3-pyelftools",
                        "python-pip"] + PYTHON_TOOLS + MODULES


@pytest.mark.parametrize("name", sorted(PATCHES))
def test_fedora_patches_are_pinned_checked_and_applied_in_order(name):
    cls = class_of(load_recipe(name))
    commit, patches = attr(cls, "fedora_commit"), attr(cls, "fedora_patches")
    assert (commit, hashlib.sha256(repr(patches).encode()).hexdigest()) == \
        PATCHES[name]
    done = steps(name)
    urls = [a for n, a in done if n == "addSource"][1:1 + len(patches)]
    # Fedora has a repository for each version of Python
    assert urls == ["https://src.fedoraproject.org/rpms/%s/raw/%s/f/%s"
                    % ({"python3": "python3.15"}.get(name, name), commit, f)
                    for f, _, _ in patches]
    check = next(a for n, a in done if n == "Run" and "sha256sum -c" in a)
    assert all("%s  %s\\n" % (h, f) in check for f, h, _ in patches)
    runs = [a for n, a in done if n == "Run"]
    applied = ["patch -p%d -i %s" % (l, f) for f, _, l in patches]
    if name == "tar":
        # the last security fix needs it, and it needs the one before
        applied.insert(len(applied) - 1, "patch -p1 -i one-top-level.patch")
        assert "CVE-2026-18477" in applied[-1]
    if name == "python3":
        applied.append("patch -p1 -i missing-pip.patch")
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


def not_run_list(name):
    """[[test, reason]] of the not-run.txt of a recipe."""
    with open(os.path.join(HERE, "recipes", name, "not-run.txt")) as f:
        lines = [l.rstrip("\n").split("\t") for l in f if l[0] != "#"]
    assert all(len(l) == 2 and l[1] for l in lines)
    return lines


def run_runner(directory, name, script, *args, **env):
    """Run a test runner of recipes/NAME in DIRECTORY."""
    return subprocess.run(
        ["python3", os.path.join(HERE, "recipes", name, script), *args],
        cwd=directory, capture_output=True, text=True,
        env=dict(os.environ, **env))


def test_meson_tests_that_do_not_run_are_named_with_a_reason():
    lines = not_run_list("meson")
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
    p = run_runner(tmp_path, "meson", "run-unit-tests.py", "2", "list")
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


@pytest.mark.parametrize("name", TOOLS + LOGIN)
def test_selinux_is_an_option_that_is_off(name):
    text = load_recipe(name)
    (cls, _, calls), (cls_on, _, _) = (
        recorded_setup(text, selinux=x) for x in (False, True))
    lib = {"libselinux:devel", "libselinux:devellib"}
    assert not lib & set(cls.buildRequires)
    assert lib <= set(cls_on.buildRequires) if name in SELINUX else \
        "selinux" not in code_of(text)
    if name not in SELINUX:
        return
    # the build without it fails if a program is linked with the library
    links = [i for i, (n, a, _) in enumerate(calls)
             if n == "Run" and a[0].startswith("! readelf -d ")
             and "NEEDED.*lib(selinux|audit)[.]" in a[0]]
    install = max(i for i, (n, a, _) in enumerate(calls)
                  if n == "MakeInstall" or n == "Run" and ("install DESTDIR" in a[0]
                                                or "meson install" in a[0]))
    assert len(links) == 1 and links[0] > install
    _, _, with_it = recorded_setup(text, selinux=True)
    assert not [a for n, a, _ in with_it if a and "readelf -d" in str(a[0])]


@pytest.mark.parametrize("name", ["psmisc", "sed", "findutils", "coreutils",
                                  "procps-ng", "util-linux", "shadow-utils",
                                  "sudo", "openssh"])
def test_configure_is_told_about_selinux(name):
    text = load_recipe(name)
    on, off = {
        "psmisc": ("--enable-selinux", "--disable-selinux"),
        "procps-ng": ("--enable-libselinux", "--disable-libselinux"),
    }.get(name, ("--with-selinux", "--without-selinux"))
    for selinux, want in ((True, on), (False, off)):
        _, macros, calls = recorded_setup(text, selinux=selinux)
        conf, = [macros.format(a[0]) for n, a, _ in calls if n == "Configure"]
        assert want in conf.split()


@pytest.mark.parametrize("needed, ok", [
    ("libc.so.6", True), ("libselinux.so.1", False), ("libaudit.so.1", False)])
def test_the_link_check_decides(tmp_path, needed, ok):
    _, _, calls = recorded_setup(load_recipe("sed"))
    step, = [a[0] for n, a, _ in calls if n == "Run" and "! readelf" in a[0]]
    root, fake = tmp_path / "root", tmp_path / "bin"
    for d in (root, fake):
        d.mkdir()
    for f, text in ((root / "sed", ""), (fake / "readelf",
                    "#!/bin/sh\necho ' (NEEDED) Shared library: [%s]'\n" % needed)):
        f.write_text(text)
        f.chmod(0o755)
    # GNU find has -perm /111; here every file is a program
    (fake / "find").write_text("#!/bin/sh\necho %s\n" % (root / "sed"))
    (fake / "find").chmod(0o755)
    p = subprocess.run(["sh", "-ec", step.replace("%(destdir)s", str(root))],
                       env=dict(os.environ, PATH="%s:%s" % (fake, os.environ["PATH"])))
    assert (p.returncode == 0) == ok


def bash_runs():
    return [a[0] for n, a, _ in recorded_setup(load_recipe("bash"))[2]
            if n == "Run"]


def bash_check(tmp_path, log):
    step, = [r for r in bash_runs() if "known-differences.txt" in r and "diff " in r]
    (tmp_path / "check.log").write_text(log)
    with open(os.path.join(HERE, "recipes", "bash", "known-differences.txt")) as f:
        (tmp_path / "known-differences.txt").write_text(f.read())
    return subprocess.run(["sh", "-ec", step], cwd=tmp_path,
                          capture_output=True, text=True).returncode == 0


def bash_log(drop="", extra="", count=86):
    """What "make check" of bash prints when only the known tests differ."""
    with open(os.path.join(HERE, "recipes", "bash", "known-differences.txt")) as f:
        known = re.split(r"^(run-.*)\n", f.read(), flags=re.M)[1:]
    known = dict(zip(known[::2], known[1::2]))
    names = list(known) + ["run-trap", "run-x"]
    names += ["run-%d" % i for i in range(count - len(names))]
    out = "make output\nAny output from any test is an anomaly\r\n"
    for n in names:
        out += n + "\r\nwarning: may differ\r\n"
        if n != drop:
            out += known.get(n, "").replace("\n", " \r\n")
        if n == "run-trap":
            out += "113a114\r\n> CHLD\r\n"
        if n == "run-x":
            out += extra
    return out


def test_a_new_difference_in_the_tests_of_bash_fails_the_build(tmp_path):
    assert bash_check(tmp_path, bash_log())
    assert not bash_check(tmp_path, bash_log(extra="1c1\r\n"))
    # one that is gone, and tests that did not run
    assert not bash_check(tmp_path, bash_log(drop="run-printf"))
    assert not bash_check(tmp_path, bash_log(count=40))
    assert not bash_check(tmp_path, "")


def test_the_signal_test_of_bash_must_pass_by_itself():
    step, = [r for r in bash_runs() if "./run-trap" in r]
    assert "for i in 1 2 3 4 5; do" in step
    assert step.endswith("./run-trap && exit 0; done; exit 1")


def test_bash_does_not_look_for_programs_in_the_current_directory():
    text = load_recipe("bash")
    assert 'DEFAULT_PATH_VALUE "/usr/local/bin:/usr/bin"' in text


@pytest.mark.parametrize("left, output, ok", [
    ("_pma", "warning: personality: Operation not permitted\n1\n2\n", True),
    ("_pma", "1\n1\n", False), ("_other", "1\n2\n", False),
    ("_pma _other", "1\n2\n", False)])
def test_only_the_warning_of_a_container_is_forgiven_to_gawk(
        tmp_path, left, output, ok):
    step, = [a for n, a in steps("gawk") if n == "Run" and "make check" in a]
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "pma.ok").write_text("1\n2\n")
    for f in left.split():
        (tmp_path / "test" / f).write_text(output)
    (tmp_path / "make").write_text("#!/bin/sh\nexit 2\n")
    (tmp_path / "make").chmod(0o755)
    p = subprocess.run(["sh", "-ec", step], cwd=tmp_path, capture_output=True,
                       env=dict(os.environ, PATH="%s:%s" % (
                           tmp_path, os.environ["PATH"])))
    assert (p.returncode == 0) == ok


def test_the_security_fixes_of_the_tools_are_applied():
    for name, want in (("coreutils", ("CVE-2026-56391", "unexpand-heap")),
                       ("gzip", ("CVE-2026-41911",))):
        names = repr(attr(class_of(load_recipe(name)), "fedora_patches"))
        assert all(w in names for w in want)


def test_what_belongs_to_other_packages_is_not_installed():
    # kill is of util-linux or procps-ng, uptime of procps-ng; tc and routel
    # are Fedora's iproute-tc, rmt comes with tar
    assert "--enable-no-install-program=kill,uptime" in load_recipe("coreutils")
    assert "{tc,routel}" in load_recipe("iproute")
    assert "--with-rmt=%(sysconfdir)s/rmt" in load_recipe("cpio")


@pytest.mark.parametrize("line, ok", [
    ("SUBDIRS = gl find xargs locate doc", True),
    # the makefile changed and the edit no longer fits
    ("SUBDIRS = gl find xargs locate", False)])
def test_locate_is_left_out_of_findutils(tmp_path, line, ok):
    step, = [a for n, a in steps("findutils") if n == "Run" and "SUBDIRS" in a]
    (tmp_path / "Makefile.in").write_text(
        line + "\nbuilt_programs = find xargs frcode locate updatedb\n")
    p = subprocess.run(["sh", "-ec", step], cwd=tmp_path, capture_output=True)
    assert (p.returncode == 0) == ok
    if ok:
        assert (tmp_path / "Makefile.in").read_text().startswith(
            "SUBDIRS = gl find xargs doc\n")


def test_bin_sh_is_promised_once_bash_and_the_link_are_there():
    # crypto-policies runs /bin/sh, and /bin is a link of filesystem.  In
    # bash:runtime the promise, the link or a requirement on filesystem would
    # install one of the two too late
    _, _, calls = recorded_setup(load_recipe("bash"))
    path = "%(datadir)s/bash/bin-sh"
    assert ("ComponentSpec", ("binsh", path), {}) in calls
    assert [a for n, a, _ in calls if n == "Provides" and "/bin/sh" in a[0]] == [
        ("file: /bin/sh", path)]
    assert [a for n, a, _ in calls if n == "Requires"] == [
        ("bash:runtime", path), ("filesystem:runtime", path)]
    assert not [a for n, a in steps("bash") if n == "Run" and "ln -s usr/" in a]


def test_what_uses_libsystemd_is_built_with_ours():
    # none asks for Fedora's headers any more
    assert [n for n in PINNED if "systemd-devel" in
            attr(class_of(load_recipe(n)), "buildRequires")] == []
    _, macros, calls = recorded_setup(load_recipe("util-linux"))
    conf, = [macros.format(a[0]) for n, a, _ in calls if n == "Configure"]
    assert {"--with-systemd", "--with-udev"} <= set(conf.split())
    _, macros, calls = recorded_setup(load_recipe("procps-ng"))
    conf, = [macros.format(a[0]) for n, a, _ in calls if n == "Configure"]
    # /usr/sbin is a link in the image: sysctl goes where Fedora has it
    assert {"--with-systemd", "--disable-kill",
            macros.format("--sbindir=%(bindir)s")} <= set(conf.split())


# every program of these packages that runs as root for another user, with its
# mode: a new one is a decision, here and in the recipe
SETUID = {
    "pam": {"unix_chkpwd": 0o4755, "pam_timestamp_check": 0o4755},
    "util-linux": {"su": 0o4755, "mount": 0o4755, "umount": 0o4755,
                   "chfn": 0o4711, "chsh": 0o4711},
    "e2fsprogs": {},
    "shadow-utils": {n: 0o4755 for n in (
        "chage", "gpasswd", "newgrp", "passwd", "newuidmap", "newgidmap")},
    "sudo": {"sudo": 0o4511},
    "openssh": {},
}


def braces(path):
    m = re.fullmatch(r"(.*)\{(.*)\}(.*)", path)
    return [m[1] + p + m[3] for p in m[2].split(",")] if m else [path]


@pytest.mark.parametrize("name", LOGIN)
def test_the_setuid_programs_are_those_on_the_list(name):
    _, _, calls = recorded_setup(load_recipe(name))
    modes = [(p, m) for n, a, _ in calls if n == "SetModes"
             for g in a[:-1] for p in braces(g) for m in a[-1:]]
    modes += [(a[-1], k["mode"]) for n, a, k in calls if "mode" in k]
    assert {p: m for p, m in modes if m & 0o6000} == {
        "%(bindir)s/" + p: m for p, m in SETUID[name].items()}


def pamd(package):
    """{file: [(type, control, module, arguments)]} of a package's PAM files."""
    d = os.path.join(HERE, "recipes", package)
    out = {}
    for f in sorted(os.listdir(d)):
        if f.endswith(".pamd"):
            with open(os.path.join(d, f)) as g:
                rules = [l.split() for l in g if l.strip() and l[0] != "#"]
            out[f[:-5]] = [(r[0].lstrip("-"), r[1], r[2], r[3:]) for r in rules]
    return out


def test_pam_refuses_what_no_rule_allows():
    files = pamd("pam")
    assert {(t, c, m) for t, c, m, _ in files["other"]} == {
        (t, "required", "pam_deny.so")
        for t in ("auth", "account", "password", "session")}
    for f in ("system-auth", "password-auth"):
        for kind in ("auth", "password"):
            rules = [r for r in files[f] if r[0] == kind]
            assert rules[-1][1:3] == ("required", "pam_deny.so"), f
            # the password is the only thing that is enough by itself
            assert [r[2] for r in rules if r[1] == "sufficient"] == ["pam_unix.so"]


@pytest.mark.parametrize("name", LOGIN)
def test_pam_files_name_no_module_or_file_that_left_the_image(name):
    # authselect's files, and the modules of an SELinux or audit build
    gone = {"config-util", "fingerprint-auth", "smartcard-auth", "pam_selinux.so",
            "pam_sepermit.so", "pam_tty_audit.so", "pam_chroot.so",
            "pam_postgresok.so"}
    assert not gone & {m for rules in pamd(name).values() for _, _, m, _ in rules}


def test_the_shared_rules_need_no_module_of_another_package():
    # pam_pwquality wants a dictionary that the image has not: nobody but root
    # could change a password
    own = {"pam_env.so", "pam_faildelay.so", "pam_unix.so", "pam_deny.so",
           "pam_keyinit.so", "pam_limits.so"}
    with open(os.path.join(HERE, "recipes", "pam", "system-auth.pamd")) as f:
        lines = f.read().splitlines()
    # "-": may be missing
    assert [l for l in lines if l.startswith("-")] == [
        "-session   optional     pam_systemd.so"]
    for f in ("system-auth", "password-auth"):
        rules = pamd("pam")[f]
        assert {m for _, _, m, _ in rules} == own | {"pam_systemd.so"}
        change, = [a for t, _, m, a in rules
                   if (t, m) == ("password", "pam_unix.so")]
        assert change == ["yescrypt", "shadow", "nullok", "minlen=8"]


def test_only_root_may_skip_the_password_of_su():
    assert [r[2] for r in pamd("util-linux")["su"]
            if r[0] == "auth" and r[1] == "sufficient"] == ["pam_rootok.so"]
    # sudo asks for the user's password by the rules every service shares
    assert not [r for rules in pamd("sudo").values() for r in rules
                if r[0] == "auth" and r[1] == "sufficient"]


def test_root_cannot_log_in_over_ssh_with_a_password():
    with open(os.path.join(HERE, "recipes", "openssh", "warren-sshd.conf")) as f:
        conf = dict(l.split(None, 1) for l in f.read().splitlines()
                    if l.strip() and l[0] != "#")
    assert conf["PermitRootLogin"] == "prohibit-password"
    # through PAM this one would take a password from root all the same
    assert conf["KbdInteractiveAuthentication"] == "no"
    assert conf["UsePAM"] == "yes"
    _, _, calls = recorded_setup(load_recipe("openssh"))
    # sshd takes the first value it finds: ours come before the defaults
    assert [a for n, a, _ in calls if n == "Run" and "cat " in a[0]] == [
        ("cat warren-sshd.conf sshd_config.out > "
         "%(destdir)s%(sysconfdir)s/ssh/sshd_config",)]
    assert "install-nokeys" in str([k for n, _, k in calls if n == "MakeInstall"])


def test_nothing_of_the_tests_of_openssh_is_installed():
    _, _, calls = recorded_setup(load_recipe("openssh"))
    assert not [a for n, a, _ in calls if n == "Install"
                and ("test" in a[0] or a[0].endswith((".so", ".sh")))]


def test_the_unit_tests_of_shadow_cannot_be_left_out_in_silence():
    runs = [a[0] for n, a, _ in recorded_setup(load_recipe("shadow-utils"))[2]
            if n == "Run"]
    at = next(i for i, r in enumerate(runs) if "make check" in r)
    assert runs[at + 1] == \
        'grep -q "^# TOTAL: [1-9]" tests/unit/test-suite.log'


def test_only_these_tests_of_util_linux_are_left_out():
    run, = [a[0] for n, a, _ in recorded_setup(load_recipe("util-linux"))[2]
            if n == "Run" and "tests/run.sh" in a[0]]
    assert re.search('--exclude="([^"]*)"', run)[1].split() == [
        "lsblk/lsblk", "setarch/setarch", "lsfd/mkfds-eventpoll",
        "lsfd/column-xmode", "lsfd/option-hyperlink"]


def test_e2scrub_is_not_installed():
    _, _, calls = recorded_setup(load_recipe("e2fsprogs"))
    gone = [a[0] for n, a, _ in calls if n == "Remove" and "scrub" in a[0]]
    assert len(gone) == 4


@pytest.mark.parametrize("name, source, sha256", [
    ("mpdecimal", "https://speleotrove.com/decimal/dectest.zip",
     "b70a224cd52e82b7a8150aedac5efa2d0cb3941696fd829bdbe674f9f65c3926"),
    ("python3-pycryptodomex",
     "https://files.pythonhosted.org/packages/34/26/"
     "f5d29e25ffdb535afef2d35cdb55b325298f96debd670da4c325e08d70f4/"
     "setuptools-83.0.0.tar.gz",
     "025bccbbf0fa05b6192bc64ae1e7b16e001fd6d6d4d5de03c97b1c1ade523bef"),
])
def test_a_second_source_is_pinned_and_checked(name, source, sha256):
    done = steps(name)
    f = source.rsplit("/", 1)[1]
    assert attr(class_of(load_recipe(name)), "other_sha256") == {f: sha256}
    assert ("addSource", source) in done
    check = next(a for n, a in done if n == "Run" and "sha256sum -c" in a)
    assert "%s  %s\\n" % (sha256, f) in check


def test_python_uses_our_libraries_and_leaves_out_tk():
    runs = [a for n, a in steps("python3") if n == "Run"]
    configure = next(a for n, a in steps("python3") if n == "Configure")
    for option in ("--with-system-expat", "--with-system-libmpdec",
                   "--enable-shared", "--with-ensurepip=no",
                   "--with-wheel-pkg-dir=%(datadir)s/python-wheels"):
        assert option in configure.split()
    assert "rm -r Modules/expat Modules/_decimal/libmpdec" in runs
    gone = next(r for r in runs if "ensurepip/_bundled" in r).split()
    assert {"test", "idlelib", "tkinter", "turtle.py", "turtledemo"} <= set(gone)


FAKE_REGRTEST = """import sys
assert sys.argv[1:] == ["-j2", "-i", "test_one"]
print("0:00:01 load avg: 1.0 [ 1/3] test_a passed")
print("0:00:01 load avg: 1.0 [ 2/3] test_tk skipped")
print("0:00:01 [ 3/3/1] test.test_w.x skipped (resource denied) -- running")
sys.exit(%d)
"""


@pytest.mark.parametrize("lines, status, said", [
    ("test_tk\tTk\ntest.test_w.*\tWindows\n", 0, None),
    ("test_tk\tTk\ntest.test_w.*\tWindows\n", 2, None),
    ("test_tk\tTk\n", 0, "test.test_w.x (skipped, not on the list)"),
    ("test_tk\tTk\ntest.test_w.*\tWindows\ntest_a\tno\n", 0,
     "test_a (on the list, not skipped)"),
    ("test_tk\ntest.test_w.*\tWindows\n", 0, "test_tk"),
])
def test_runner_of_the_tests_of_python(tmp_path, lines, status, said):
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "__init__.py").write_text("")
    (tmp_path / "test" / "__main__.py").write_text(FAKE_REGRTEST % status)
    (tmp_path / "list").write_text("# comment\nignore test_one\twhy\n" + lines)
    p = run_runner(tmp_path, "python3", "run-tests.py", "list", "-j2",
                   PYTHONPATH=str(tmp_path))
    assert (p.returncode == 0) == (status == 0 and said is None), p.stdout
    assert ("not-run list: " in p.stdout) == (said is not None)
    assert said is None or said in p.stdout


def test_what_is_not_run_of_python_is_a_short_list():
    lines = not_run_list("python3")
    # the list of 2026-12-30; a longer one hides tests
    assert len(lines) == 30
    assert [l[0] for l in lines if l[0].startswith("ignore ")] == [
        "ignore test_manual_unwind_finds_expected_frames"]


def test_trust_reads_the_directories_that_ca_certificates_fills():
    _, macros, calls = recorded_setup(load_recipe("p11-kit"))
    setup = next(a[0] for n, a, _ in calls if n == "Run" and "meson setup" in a[0])
    assert ("-Dtrust_paths=/etc/pki/ca-trust/source:"
            "/usr/share/pki/ca-trust-source ") in setup
    assert "-Dtrust_module=enabled" in setup
    # without :data the module is not found and no certificate is written
    assert ("Requires", ("p11-kit:data", "%(bindir)s/trust"), {}) in calls


def test_the_server_that_lends_keys_is_not_packaged():
    _, _, calls = recorded_setup(load_recipe("p11-kit"))
    removed = {a[0] for n, a, _ in calls if n == "Remove"}
    assert {"%(libdir)s/pkcs11/p11-kit-client.so",
            "%(libexecdir)s/p11-kit/p11-kit-server"} <= removed


@pytest.mark.parametrize("uid, args, rc, out", [
    (0, [], 0, "written"), (0, ["x"], 2, "usage"), (1000, [], 2, "only root")])
def test_a_changed_anchor_writes_the_certificate_files(tmp_path, uid, args, rc, out):
    with open(os.path.join(HERE, "recipes", "p11-kit", "trust-extract-compat")) as f:
        text = f.read()
    update = tmp_path / "update-ca-trust"
    update.write_text("#!/bin/sh\necho written\n")
    update.chmod(0o755)
    # UID is read-only in bash
    text = text.replace("/usr/bin/update-ca-trust", str(update)).replace(
        "$UID", str(uid))
    p = subprocess.run(["bash", "-c", text, "trust-extract-compat", *args],
                       capture_output=True, text=True)
    assert p.returncode == rc and out in p.stdout + p.stderr
