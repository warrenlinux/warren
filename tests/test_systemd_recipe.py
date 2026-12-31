"""The recipes of systemd and D-Bus: what is left out, the ids, which services an
update restarts, and what the package says it needs."""
import os
import re
import subprocess

import pytest

from recipe_ast import attr, class_of, load_recipe, recorded_setup

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPES = os.path.join(HERE, "recipes")


def calls(name):
    return recorded_setup(load_recipe(name))[2]


def runs(name):
    return [a[0] for n, a, _ in calls(name) if n == "Run"]


def options(name):
    setup, = [r for r in runs(name) if "meson setup" in r]
    return dict(re.findall(r"-D([\w-]+)=(\S*)", setup))


def tags(name):
    out = {}
    for n, a, _ in calls(name):
        if n == "TagSpec":
            out.setdefault(a[0], []).extend(a[1:])
    return out


def test_what_the_plan_leaves_out_is_off():
    got = options("systemd")
    for name in ("selinux audit bpf-framework libcryptsetup tpm2 libfido2 gnutls "
                 "libcurl microhttpd xkbcommon polkit homed importd sysupdate "
                 "remote vmspawn nspawn man").split():
        assert got[name] == "disabled", name
    for name in ("timesyncd", "machined", "portabled", "tpm", "install-tests"):
        assert got[name] == "false", name
    for name in ("bootloader", "pam", "kmod", "seccomp", "openssl", "libmount",
                 "blkid", "acl"):
        assert got[name] == "enabled", name


def test_no_setuid_program():
    assert options("dbus")["traditional_activation"] == "false"
    assert "test ! -e %(destdir)s%(libexecdir)s/dbus-1/dbus-daemon-launch-helper" \
        in runs("dbus")
    for name in ("systemd", "dbus"):
        assert not [a for n, a, k in calls(name) if n == "SetModes"
                    or int(k.get("mode") or 0) & 0o6000]


def test_the_group_ids_are_those_of_setup():
    with open(os.path.join(RECIPES, "setup", "group")) as f:
        ids = {l.split(":")[0]: l.split(":")[2] for l in f if ":" in l}
    got = {k[:-4]: v for k, v in options("systemd").items() if k.endswith("-gid")}
    assert len(got) == 19
    # a group that setup has not is made by sysusers.d with this id
    assert {n: v for n, v in got.items() if ids.get(n, v) != v} == {}
    assert {"adm", "wheel", "tty", "utmp"} <= set(got) & set(ids)


def test_an_update_restarts_these_services_and_no_other(tmp_path):
    units = tmp_path / "usr/lib/systemd/system"
    units.mkdir(parents=True)
    for unit in ("systemd-networkd", "systemd-logind", "user@", "emergency"):
        (units / (unit + ".service")).write_text(
            "#  licence\n\n[Unit]\nDescription=[Unit]\n\n[Service]\nExecStart=/x\n")
    (units / "alias.service").symlink_to("systemd-logind.service")
    step, = [r for r in runs("systemd") if "X-RestartIfChanged" in r]
    subprocess.run(["bash", "-c", step.replace("%(destdir)s", str(tmp_path))
                    .replace("%(unitdir)s", "/usr/lib/systemd/system")], check=True)
    marked = {p.name for p in units.iterdir() if not p.is_symlink()
              and "[Unit]\nX-RestartIfChanged=no\n" in p.read_text()}
    assert marked == {"systemd-logind.service", "user@.service",
                      "emergency.service"}
    assert (units / "alias.service").is_symlink()
    # a unit without a [Unit] section fails the cook
    (units / "bad.service").write_text("[Service]\n")
    assert subprocess.run(["bash", "-c", step.replace("%(destdir)s", str(tmp_path))
                           .replace("%(unitdir)s", "/usr/lib/systemd/system")]
                          ).returncode


def test_the_programs_of_the_restarted_services_are_tagged():
    restarted = attr(class_of(load_recipe("systemd")), "restarted")
    top = "%(prefix)s/lib/systemd/systemd"
    assert sorted(tags("systemd")["unit-program"]) == sorted(
        [top] + [top + "-" + s for s in restarted])
    # a restart of these ends sessions or cuts every program off the bus
    assert not {"logind", "user"} & set(restarted)
    assert any("X-RestartIfChanged=no" in r and "dbus.service" in r
               for r in runs("dbus"))


@pytest.mark.parametrize("name, path, tag", [
    ("systemd", "systemd-networkd.service", "units"),
    ("systemd", "getty@.service", "units"),
    ("systemd", "system-systemd\\x2dmute\\x2dconsole.slice", "units"),
    ("systemd", "multi-user.target.wants/getty.target", None),
    ("systemd", "service.d/10-timeout-abort.conf", None),
    ("dbus", "dbus.socket", "units"),
])
def test_the_unit_files_are_tagged(name, path, tag):
    pattern, = tags(name)["units"]
    pattern = pattern.replace("%(unitdir)s", "/u").replace(
        "%(prefix)s/lib/systemd/system", "/u")
    assert bool(re.fullmatch(pattern, "/u/" + path)) == bool(tag)


def test_what_is_loaded_at_run_time_is_required():
    cls = class_of(load_recipe("systemd"))
    loaded = attr(cls, "loaded")
    required = [a[0] for n, a, _ in calls("systemd") if n == "Requires"]
    assert required == [lib + ":lib" for lib in loaded]
    # each is a library it is compiled with; libcap is linked in the usual way
    built_with = {r.split(":")[0] for r in attr(cls, "buildRequires")
                  if r.endswith(":devellib")} - {"glibc", "gcc", "libcap"}
    assert set(loaded) == built_with


def test_the_origin_of_every_file_from_fedora():
    text = load_recipe("systemd")
    files = {f for f in os.listdir(os.path.join(RECIPES, "systemd"))
             if not f.endswith((".recipe", ".sh"))}
    origins = text.split("file_origins")[1].split(")")[0]
    assert set(re.findall(r"'([^']+)'", origins)) == files
    assert re.search(r"'Fedora rpms/systemd [0-9a-f]{40}, MIT'", text)


def test_the_presets_name_only_units_that_exist_here():
    for name in ("80-warren.preset", "80-warren-user.preset"):
        with open(os.path.join(RECIPES, "warren-release", name)) as f:
            text = f.read()
        assert "dbus" not in text and "timesyncd" not in text


def test_one_part_of_one_test_is_skipped_without_root(tmp_path):
    step, = [r for r in runs("systemd") if "test-process-util.c" in r]
    source = tmp_path / "src/test/test-process-util.c"
    source.parent.mkdir(parents=True)
    line = "        if (ERRNO_IS_NEG_PRIVILEGE(r))\n"
    source.write_text("TEST(other) {\n%s}\nTEST(pidref_from_same_root_fs) {\n%s}\n"
                      % (line, line))
    subprocess.run(["bash", "-c", step], cwd=tmp_path, check=True)
    before, after = source.read_text().split("TEST(pidref")
    assert line in before and "|| geteuid() != 0)" in after
    # upstream changed the test: the cook fails and somebody looks
    source.write_text("TEST(other) {}\n")
    assert subprocess.run(["bash", "-c", step], cwd=tmp_path).returncode
