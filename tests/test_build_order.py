"""build_order.py: the order of core-packages.toml, cycles and unknown names."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import build_order  # noqa: E402
import root_checks  # noqa: E402
from build_order import SurveyError  # noqa: E402

# section 6.2 of the PRD, the core image, and what milestone 5 has added
CORE = set("""
glibc gcc gmp mpfr zlib-ng
xz bzip2 zstd lz4 ncurses readline libxcrypt attr acl libcap libcap-ng pcre2
expat popt file elfutils openssl libeconf libseccomp libmnl gdbm sqlite json-c
keyutils libedit libffi
bash coreutils sed grep gawk findutils diffutils gzip cpio util-linux e2fsprogs
shadow-utils pam sudo openssh procps-ng psmisc iproute kmod hostname
setup filesystem fedora-release fedora-repos chkconfig tzdata ca-certificates
redhat-systemd-presets crypto-policies authselect
mpdecimal python3.15 python-pycryptodomex
libtasn1 libunistring libidn2 p11-kit
libyaml PyYAML python-charset-normalizer python-configobj python-idna
python-markupsafe python-jinja2 python-jsonpointer python-jsonpatch
python-oauthlib python-urllib3 python-requests
systemd dbus nghttp2 dhcpcd python-pip
""".split())


def survey(breaks=(), capsules=None, **packages):
    """{name: requirements} -> the data of a survey file."""
    return {
        "package": {name: {"group": "library", "version": "1",
                           "license": "MIT", "source": "https://example.org/",
                           "libraries": needs.split()}
                    for name, needs in packages.items()},
        "capsule": capsules or {},
        "break": list(breaks),
    }


def order(data):
    build_order.check(data)
    return build_order.steps(build_order.graph(data))


@pytest.fixture(scope="module")
def real():
    return build_order.load(os.path.join(HERE, "core-packages.toml"))


def test_a_package_comes_after_what_it_needs():
    assert order(survey(a="b c", b="c", c="")) == [["c"], ["b"], ["a"]]


@pytest.mark.parametrize("kind", ["tools", "libraries", "tests"])
def test_each_kind_of_requirement_orders(kind):
    data = survey(a="", b="")
    data["package"]["a"][kind] = ["b"]
    assert order(data) == [["b"], ["a"]]


def test_a_cycle_is_an_error_that_names_its_members_only():
    with pytest.raises(SurveyError, match="^cycle: b needs c needs b$"):
        order(survey(a="b", b="c", c="b", d=""))


def test_a_package_that_needs_itself_is_a_cycle():
    with pytest.raises(SurveyError, match="^cycle: a needs a$"):
        order(survey(a="a"))


def test_a_break_builds_the_package_twice():
    data = survey([{"package": "a", "without": "b", "why": "optional"}],
                  a="b", b="c", c="a", d="a")
    assert order(data) == [["a (first build)"], ["c"], ["b"], ["a"], ["d"]]


def test_a_break_of_something_not_needed_is_an_error():
    with pytest.raises(SurveyError, match="a does not need c"):
        order(survey([{"package": "a", "without": "c", "why": "x"}],
                     a="b", b="", c=""))


def test_a_break_needs_a_reason():
    with pytest.raises(SurveyError, match="no why"):
        order(survey([{"package": "a", "without": "b"}], a="b", b="a"))


def test_a_break_of_one_cycle_leaves_another_an_error():
    with pytest.raises(SurveyError, match="cycle: c needs d needs c"):
        order(survey([{"package": "a", "without": "b", "why": "x"}],
                     a="b", b="a", c="d", d="c"))


def test_an_unknown_name_is_an_error():
    with pytest.raises(SurveyError, match="a needs nosuch"):
        order(survey(a="nosuch"))


def test_a_capsule_orders_nothing_but_is_known():
    capsules = {"k": {"label": "none", "why": "later"}}
    assert order(survey(capsules=capsules, a="k")) == [["a"]]


@pytest.mark.parametrize("field", ["group", "version", "license", "source"])
def test_a_missing_field_is_an_error(field):
    data = survey(a="")
    del data["package"]["a"][field]
    with pytest.raises(SurveyError, match="a: "):
        build_order.check(data)


def test_missing_lists_what_no_recipe_builds():
    data = survey(capsules={"k": {"label": "fc45-devel", "why": "x"}},
                  a="b c k zlib-ng", b="", c="", **{"zlib-ng": ""})
    data["package"]["c"]["group"] = "build-tool"
    assert build_order.missing(data, ["b", "zlib-ng-compat"]) == [
        ("c", "write"), ("k", "fc45-devel")]


def test_the_file_has_the_core_packages(real):
    assert root_checks.replaced_sources(real) == CORE


def test_planned_is_true_or_absent():
    data = survey(a="")
    data["package"]["a"]["planned"] = "no"
    with pytest.raises(SurveyError, match="a: planned"):
        build_order.check(data)


def test_the_file_has_an_order_with_every_package(real):
    names = [n for step in order(real) for n in step]
    assert sorted(n for n in names if not n.endswith(build_order.FIRST)) \
        == sorted(real["package"])


def test_sources_use_tls_or_are_listed(real):
    # popt's site has no https; the recipe pins its checksum like all others
    plain = {n for n, p in real["package"].items()
             if p.get("source") and not p["source"].startswith("https://")}
    assert plain <= {"popt"}


def test_no_selinux_or_audit_requirement(real):
    for name, package in real["package"].items():
        bad = {"libselinux", "libsemanage", "libsepol", "audit"}
        assert not bad & set(build_order.needs(package)), name


def run(*args):
    return subprocess.run([sys.executable, "build_order.py", *args], cwd=HERE,
                          capture_output=True, text=True)


def test_the_command_prints_the_steps():
    result = run()
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(" 1  ")


def test_the_command_fails_on_a_cycle(tmp_path):
    path = tmp_path / "cycle.toml"
    entry = ('[package.%s]\ngroup = "tool"\nversion = "1"\nlicense = "MIT"\n'
             'source = "https://example.org/"\ntools = ["%s"]\n')
    path.write_text(entry % ("a", "b") + entry % ("b", "a"))
    result = run(str(path))
    assert result.returncode == 1
    assert "cycle: a needs b needs a" in result.stderr
    assert result.stdout == ""


def test_the_command_refuses_an_unknown_option():
    assert run("--nosuch").returncode == 2
