"""The packages of packages-stage3.txt: pinned sources, the final toolchain and
the order in which each takes the place of Fedora's package of that name."""
import hashlib
import os
import subprocess

import pytest

import source_state
from recipe_ast import (TOOLCHAIN, attr, checksum_before_extraction, class_of,
                        load_recipe, logs_the_toolchain, recorded_setup)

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
}
SECURITY = ["tar-1.35-CVE-2025-45582.patch", "tar-1.35-CVE-2026-5704.patch",
            "tar-1.35-CVE-2026-18477.patch"]


# the dist-git commit of the Fedora patches, and the SHA-256 of the list of
# their names, hashes and levels: a second, deliberate edit here as well
PATCHES = {
    "libtool": ("53bc5c8c64bebb7566203686ee49655ea2361990",
                "8231d27d1151178306691e720ec71d624e028a3c2bc4317a459a233eb29a144e"),
    "tar": ("e4e337c57a86b5faa686872c6d7f22d58686e66c",
            "c217db949dee85b2c894f2ac13cf4b7c175960ccaec48bda954d081efb552de4"),
}


@pytest.fixture(params=sorted(PINNED))
def name(request):
    return request.param


def listed():
    with open(os.path.join(HERE, "packages-stage3.txt")) as f:
        return source_state.read_stage_list(f.read(), "3")


def steps(name):
    """[(action, first argument with the recipe's macros expanded)]"""
    _, macros, calls = recorded_setup(load_recipe(name))
    return [(n, macros.format(a[0]).replace("%(version)s", PINNED[name][0]))
            for n, a, _ in calls if a]


def test_the_build_tools_go_to_the_build_only_label():
    # a package on the wrong label cannot be taken back
    assert listed() == [(n, "repo.warrenlinux.org@warren:1-devel") for n in (
        "perl", "make", "patch", "pkgconf", "gperf", "flex", "autoconf",
        "automake", "libtool", "tar")]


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
        assert ("make" in reqs) == (i <= order.index("make")), n
        assert "patch" not in reqs


def test_the_tests_run_between_the_build_and_the_install(name):
    _, _, calls = recorded_setup(load_recipe(name))
    mark = PINNED[name][4]
    # r.Make('check') or a command that holds the text
    at = [i for i, (n, a, _) in enumerate(calls)
          if a and (n == "Make" and a[0] == mark
                    or n == "Run" and mark in a[0] and mark != "check")]
    assert len(at) == 1
    kinds = [n for n, _, _ in calls]
    assert kinds.index("Make") < at[0] < kinds.index("MakeInstall")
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
    if BP in PINNED[name][5]:
        assert last == ("Run", "sh check-branch-protection.sh %(destdir)s")
    else:
        # scripts only: the check fails when there is nothing to look at
        assert name in ("autoconf", "automake")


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
        < runs.index("autoreconf -v")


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
