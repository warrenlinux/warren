"""The recipes of dhcpcd and pip: the service that stays off, the hooks, and that
pip keeps to virtual environments and to the certificates of the system."""
import configparser
import fnmatch
import os
import re
import subprocess
import sys
import zipfile

import pytest

from recipe_ast import load_recipe, recorded_setup

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPES = os.path.join(HERE, "recipes")
BUNDLE = "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"


def path(*names):
    return os.path.join(RECIPES, *names)


def read(*names):
    with open(path(*names)) as f:
        return f.read()


def calls(name):
    return recorded_setup(load_recipe(name))[2]


def runs(name):
    return [a[0] for n, a, _ in calls(name) if n == "Run"]


def test_the_service_of_dhcpcd_is_off():
    # the first line of all preset files that matches a unit decides
    lines = []
    for name in ("80-warren.preset", "99-default-disable.preset"):
        lines += [l.split() for l in read("warren-release", name).splitlines()
                  if l and not l.startswith("#")]
    for unit in ("dhcpcd.service", "dhcpcd@.service"):
        assert next(verb for verb, pattern in lines
                    if fnmatch.fnmatch(unit, pattern)) == "disable"
        text = read("dhcpcd", unit)
        assert "\nExecStart=/usr/bin/dhcpcd -q --nobackground" in text
        assert "/sbin/" not in text


def test_dhcpcd_gives_up_its_rights_and_filters_system_calls():
    configure, = [r for r in runs("dhcpcd") if "./configure" in r]
    options = set(configure.split())
    assert {"--privsepuser=dhcpcd", "--enable-privsep", "--enable-seccomp",
            "--without-udev"} <= options
    # the user that it names is made by the package, with the directory
    assert re.match(r"u dhcpcd - ", read("dhcpcd", "dhcpcd.sysusers"))
    assert read("dhcpcd", "dhcpcd.tmpfiles") == "d /var/lib/dhcpcd 0755 root dhcpcd -\n"
    assert "--dbdir=%(localstatedir)s/lib/dhcpcd" in options
    tags = {a[0] for n, a, _ in calls("dhcpcd") if n == "TagSpec"}
    assert tags == {"unit-program", "sysusers", "tmpfiles", "units"}


@pytest.mark.parametrize("change, ok", [
    ({}, True),
    ({"config.h": '#define PRIVSEP_USER\t\t "nobody"\n'}, False),
    ({"config.h": '#define PRIVSEP_USER\t\t "dhcpcd"\n#define\tDISABLE_SECCOMP\n'}, False),
    ({"config.mk": "HOOKSCRIPTS=\t50-ntp.conf\n"}, False),
    ({"config.mk": "PRIVSEP_SRCS+=\tprivsep-linux.c\nHOOKSCRIPTS=\t\n"}, False)])
def test_what_configure_found_is_checked(tmp_path, change, ok):
    files = {"config.h": '#define PRIVSEP_USER\t\t "dhcpcd"\n',
             "config.mk": "PRIVSEP_SRCS+=\tprivsep-linux.c\nHOOKSCRIPTS=\t50-ntp.conf\n"}
    for name, text in dict(files, **change).items():
        (tmp_path / name).write_text(text)
    step, = [r for r in runs("dhcpcd") if "DISABLE_SECCOMP" in r]
    p = subprocess.run(["bash", "-c", step], cwd=tmp_path)
    assert (p.returncode == 0) == ok


def test_pip_refuses_to_install_outside_of_an_environment():
    # where Python looks (PEP 668)
    assert ("Install", ("EXTERNALLY-MANAGED", "%(libdir)s/python3.15/"),
            {"mode": 0o644}) in calls("python-pip")
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(path("python-pip", "EXTERNALLY-MANAGED"))
    message = parser["externally-managed"]["Error"]
    assert "python3 -m venv" in message and "Conary" in message


def test_the_wheel_is_where_python_looks_for_it():
    assert ("--with-wheel-pkg-dir=%(datadir)s/python-wheels" in
            load_recipe("python3"))
    installed = [a for n, a, _ in calls("python-pip") if n == "Install"]
    assert ("src/dist/pip-%(version)s-py3-none-any.whl",
            "%(datadir)s/python-wheels/") in installed


def test_pip_is_not_in_the_image():
    with open(os.path.join(HERE, "image-sources.txt")) as f:
        rows = [l.split() for l in f if l.strip() and not l.startswith("#")]
    assert "python-pip" not in [r[0] for r in rows]
    # and Fedora's wheel does not come back
    assert "python-pip-wheel" in next(r for r in rows if r[0] == "-")


def test_no_windows_program_and_no_list_of_certificates():
    steps = runs("python-pip")
    assert "rm src/src/pip/_vendor/distlib/*.exe" in steps
    step, = [r for r in steps if "cacert.pem" in r]
    assert "patch -d src -p1 -i ../system-certs.patch" in step
    # the patch replaces all code of the module, which follows its docstring
    hunk = read("python-pip", "system-certs.patch").split('\n """\n', 1)[1]
    found = {}
    exec("".join(l[1:] for l in hunk.splitlines(True) if l[0] in " +"), found)
    assert found["where"]() == BUNDLE


@pytest.mark.parametrize("extra, core, ok", [
    ([], BUNDLE, True), (["pip/_vendor/distlib/t64.exe"], BUNDLE, False),
    (["pip/_vendor/certifi/cacert.pem"], BUNDLE, False), ([], "cacert.pem", False)])
def test_check_pip_looks_into_the_wheel(tmp_path, extra, core, ok):
    wheel = tmp_path / "pip.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("pip/_vendor/certifi/core.py", "return %r\n" % core)
        for name in extra:
            z.writestr(name, "")
    p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\n"
                        "sys.dont_write_bytecode = True\n"
                        "from importlib import import_module as i\n"
                        "i('check-pip').check_contents(%r)"
                        % (path("python-pip"), str(wheel))], capture_output=True)
    assert (p.returncode == 0) == ok, p.stderr
