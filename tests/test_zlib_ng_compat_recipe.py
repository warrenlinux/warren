"""recipes/zlib-ng-compat/zlib-ng-compat.recipe: the pinned source and build."""
import hashlib
import os
import re

import pytest

from recipe_ast import (attr, check_stage2_requirements,
                        checksum_before_extraction, class_of,
                        logs_the_toolchain, recorded_setup)

RECIPE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "recipes", "zlib-ng-compat", "zlib-ng-compat.recipe")

# Pinned here as well, so that changing the recipe's hash needs a second,
# deliberate edit.  Checked against Fedora dist-git's SHA512 for
# zlib-ng-2.3.3.tar.gz (rpms/zlib-ng, branch f45, file "sources").
PINNED_SHA256 = "f9c65aa9c852eb8255b636fd9f07ce1c406f061ec19a2e7d508b318ca0c907d1"
PINNED_VERSION = "2.3.3"


@pytest.fixture(scope="module")
def text():
    with open(RECIPE) as f:
        return f.read()


@pytest.fixture(scope="module")
def cls(text):
    return class_of(text)


def test_trove_name_and_version(cls):
    assert cls.bases[0].id == "CPackageRecipe"
    assert attr(cls, "name") == "zlib-ng-compat"
    assert attr(cls, "version") == PINNED_VERSION


def test_sha256_is_pinned(cls):
    sha = attr(cls, "sha256")
    assert re.fullmatch(r"[0-9a-f]{64}", sha)
    assert sha == PINNED_SHA256


def test_source_is_the_upstream_release_tarball(text):
    urls = [a[0] for n, a, _ in recorded_setup(text)[2]
            if n == "addSource" and "/" in a[0]]
    assert urls == [
        "https://github.com/zlib-ng/zlib-ng/archive/refs/tags/%(version)s.tar.gz"]


def test_compat_mode_is_on(text):
    assert re.search(r"-DZLIB_COMPAT=ON\b", text)


def test_checksum_is_checked_before_extraction(text):
    checksum_before_extraction(text)


def test_libdir_follows_the_macro(text):
    assert "-DCMAKE_INSTALL_LIBDIR=%(libdir)s" in text


# ---- the toolchain, the tests and the check of what is installed ----

def test_build_requires_the_source_built_toolchain(text):
    lines = [l.strip() for l in text.splitlines()]
    assert lines.count("clearBuildReqs()") == 1
    assert lines.index("clearBuildReqs()") < lines.index("buildRequires = [")
    reqs = attr(class_of(text), "buildRequires")
    check_stage2_requirements(reqs, [])
    assert {"cmake", "gzip"} <= set(reqs)


def test_the_toolchain_is_logged_before_the_build(text):
    logs_the_toolchain(text)


def test_stripped_with_the_strip_of_binutils(text):
    assert recorded_setup(text)[1].strip == "strip -g"


def test_local_files_are_pinned_and_checked(text, cls):
    pinned = attr(cls, "local_sha256")
    here = os.path.dirname(RECIPE)
    assert set(pinned) == set(os.listdir(here)) - {os.path.basename(RECIPE)}
    for name, want in pinned.items():
        with open(os.path.join(here, name), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == want
    _, macros, calls = recorded_setup(text)
    added = [a[0] for n, a, _ in calls if n == "addSource"]
    assert set(pinned) <= set(added)
    check, = [a[0] for n, a, _ in calls if n == "Run" and "sha256sum -c" in a[0]]
    for name, want in pinned.items():
        assert "%s  %s" % (want, name) in macros.format(check)


def test_the_testsuite_decides_between_make_and_install(text):
    _, _, calls = recorded_setup(text)
    cmake, = [a[0] for n, a, _ in calls if n == "CMake"]
    assert "-DBUILD_TESTING=ON" in cmake and "-DWITH_GTEST=OFF" in cmake
    names = [n for n, _, _ in calls]
    at, = [i for i, (n, a, _) in enumerate(calls)
           if n == "Run" and "ctest" in a[0]]
    # nothing after ctest that could hide its exit status, no tests is an error
    assert calls[at][1][0] == (
        "cd build && ctest -j8 --no-tests=error --output-on-failure")
    assert names.index("Make") < at < names.index("MakeInstall")


def test_what_is_installed_is_checked_for_branch_protection(text):
    _, _, calls = recorded_setup(text)
    assert calls[-1][:2] == (
        "Run", ("sh check-branch-protection.sh %(destdir)s",))
    assert calls[-2][0] == "MakeInstall"
