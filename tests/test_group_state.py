"""group_state: the group-bootstrap recipe generator, version digest, plan
and verify."""
import ast
import io
import os
import subprocess
import sys

import pytest

import capsules
import group_state
import manifest
from test_base_files_recipes import BASE
from test_stage3_recipes import MODULES

LABEL = "localhost@bootstrap:fc45"
SHA = "0" * 64
CONARY = "2.5.9_gite610af0b3d4e"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def E(name, version="1.0"):
    return manifest.Entry(name, "0", version, "1.fc45", "aarch64", SHA)


ENTRIES = [E("zlib-ng-compat", "2.3.1"), E("bash", "5.3.15"),
           E("glibc", "2.43"), E("weird", "1.0^20260101git")]


def write(tmp_path, entries=ENTRIES):
    m = tmp_path / "manifest.tsv"
    manifest.write_manifest(entries, m)
    return str(m)


def rq(*lines):
    return "\n".join(lines) + "\n"


# ---- members -------------------------------------------------------------

def test_members_are_sorted_mapped_and_include_conary():
    assert group_state.members(ENTRIES, CONARY) == [
        ("bash", LABEL + "/5.3.15", None), ("conary", LABEL + "/" + CONARY, None),
        ("glibc", LABEL + "/2.43", None),
        ("weird", LABEL + "/1.0_20260101git", None),
        ("zlib-ng-compat", LABEL + "/2.3.1", None)]


def test_members_are_independent_of_the_input_order():
    assert group_state.members(list(reversed(ENTRIES)), CONARY) == \
        group_state.members(ENTRIES, CONARY)


@pytest.mark.parametrize("bad", [
    E("bad name"), E("group-x"), E("ok", "1-2"), E("ok", "")])
def test_members_reject_a_bad_name_or_version(bad):
    with pytest.raises(ValueError):
        group_state.members([bad], CONARY)


@pytest.mark.parametrize("conary", ["", "1-2", "a b", "x'y"])
def test_members_reject_a_bad_conary_version(conary):
    with pytest.raises(ValueError):
        group_state.members(ENTRIES, conary)


def test_a_manifest_naming_conary_is_refused():
    with pytest.raises(ValueError):
        group_state.members([E("conary")], CONARY)


# ---- version digest ------------------------------------------------------

def test_version_shape_passes_the_conary_version_rule():
    v = group_state.group_version(ENTRIES, CONARY, LABEL)
    assert v.startswith("fc45_") and len(v) == len("fc45_") + 12
    assert capsules.conary_version(v) == v and "-" not in v


def test_version_is_stable_and_order_independent():
    a = group_state.group_version(ENTRIES, CONARY, LABEL)
    assert a == group_state.group_version(list(reversed(ENTRIES)), CONARY,
                                          LABEL)
    assert a == group_state.group_version(ENTRIES, CONARY, LABEL)


def test_version_changes_with_one_manifest_version():
    changed = [E("bash", "5.3.16") if e.name == "bash" else e
               for e in ENTRIES]
    assert group_state.group_version(changed, CONARY, LABEL) != \
        group_state.group_version(ENTRIES, CONARY, LABEL)


def test_version_changes_with_conary_membership_and_label():
    base = group_state.group_version(ENTRIES, CONARY, LABEL)
    assert group_state.group_version(ENTRIES, "2.5.9_git0123abcd4567",
                                     LABEL) != base
    assert group_state.group_version(ENTRIES[:-1], CONARY, LABEL) != base
    assert group_state.group_version(ENTRIES, CONARY,
                                     "localhost@bootstrap:fc46") != base


def test_version_changes_with_the_recipe_settings(monkeypatch):
    base = group_state.group_version(ENTRIES, CONARY, LABEL)
    monkeypatch.setattr(group_state, "SETTINGS",
                        dict(group_state.SETTINGS, checkOnlyByDefaultDeps=False))
    assert group_state.group_version(ENTRIES, CONARY, LABEL) != base


def test_version_changes_with_a_path_conflict_exception(monkeypatch):
    base = group_state.group_version(ENTRIES, CONARY, LABEL)
    monkeypatch.setattr(group_state, "PATH_CONFLICT_EXCEPTIONS",
                        {"/usr/x": "reason"})
    assert group_state.group_version(ENTRIES, CONARY, LABEL) != base


# ---- render --------------------------------------------------------------

def adds(tree):
    out = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "r" and node.func.attr == "add"):
            out.append(tuple(ast.literal_eval(a) for a in node.args))
    return out


def test_render_has_one_add_per_manifest_line_plus_conary():
    text = group_state.render_recipe(ENTRIES, CONARY, LABEL)
    tree = ast.parse(text)
    assert adds(tree) == [
        ("bash", LABEL + "/5.3.15"),
        ("conary", LABEL + "/" + CONARY),
        ("glibc", LABEL + "/2.43"),
        ("weird", LABEL + "/1.0_20260101git"),
        ("zlib-ng-compat", LABEL + "/2.3.1")]


def class_attrs(cls):
    out = {}
    for node in cls.body:
        if isinstance(node, ast.Assign):
            out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


def test_render_ast_shape_and_settings():
    text = group_state.render_recipe(ENTRIES, CONARY, LABEL)
    compile(text, "group-bootstrap.recipe", "exec")
    tree = ast.parse(text)
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert len(classes) == 1
    cls = classes[0]
    assert [b.id for b in cls.bases] == ["GroupRecipe"]
    attrs = class_attrs(cls)
    assert attrs["name"] == "group-bootstrap"
    assert attrs["version"] == group_state.group_version(ENTRIES, CONARY,
                                                         LABEL)
    # autoResolve False: with it on, the dependency closure is not checked
    # and providers are added quietly
    assert attrs["autoResolve"] is False
    assert attrs["depCheck"] is True
    assert attrs["checkPathConflicts"] is True
    assert attrs["checkOnlyByDefaultDeps"] is True
    # the default build requirements (bash, coreutils, python, ...) are not
    # in the repository: the cook would stop on them
    clears = [n for n in cls.body if isinstance(n, ast.Expr)
              and isinstance(n.value, ast.Call)
              and getattr(n.value.func, "id", "") == "clearBuildReqs"]
    assert len(clears) == 1
    setups = [n for n in cls.body if isinstance(n, ast.FunctionDef)]
    assert [f.name for f in setups] == ["setup"]
    search = [n for n in ast.walk(setups[0]) if isinstance(n, ast.Call)
              and getattr(n.func, "attr", "") == "setSearchPath"]
    assert len(search) == 1
    assert ast.literal_eval(search[0].args[0]) == LABEL


def test_render_is_deterministic_in_process_and_across_hash_seeds(tmp_path):
    m = write(tmp_path)
    outs = set()
    for seed in ("0", "1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        r = subprocess.run(
            [sys.executable, os.path.join(HERE, "group_state.py"), "render",
             m, CONARY], env=env, capture_output=True, check=True)
        outs.add(r.stdout)
    assert len(outs) == 1
    assert b"r.add('bash'" in outs.pop()


def test_render_without_a_path_conflict_exception_has_no_pathconflicts_call():
    assert "r.PathConflicts(" not in group_state.render_recipe(
        ENTRIES, CONARY, LABEL)


def test_render_emits_documented_path_conflict_exceptions(monkeypatch):
    monkeypatch.setattr(group_state, "PATH_CONFLICT_EXCEPTIONS",
                        {"/usr/lib/x\\..*": "shared by design"})
    text = group_state.render_recipe(ENTRIES, CONARY, LABEL)
    tree = ast.parse(text)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "attr", "") == "PathConflicts"]
    assert len(calls) == 1
    kw = calls[0].keywords[0]
    assert kw.arg == "exceptions"
    assert ast.literal_eval(kw.value) == ["/usr/lib/x\\..*"]
    assert "shared by design" in text


def test_render_refuses_a_quote_in_the_label():
    with pytest.raises(ValueError):
        group_state.render_recipe(ENTRIES, CONARY, "a'b@c:d")


def test_checkpath_conflicts_is_never_switched_off():
    assert group_state.SETTINGS["checkPathConflicts"] is True
    assert group_state.SETTINGS["depCheck"] is True
    assert group_state.SETTINGS["autoResolve"] is False


# ---- plan ----------------------------------------------------------------

def test_plan_follows_the_capsule_rules():
    v = "fc45_0123456789ab"
    assert group_state.plan(v, "", LABEL) == "full"
    assert group_state.plan(v, rq("group-bootstrap:source=%s/%s-1" % (LABEL, v)),
                            LABEL) == "cook"
    assert group_state.plan(v, rq("group-bootstrap:source=%s/fc45_x-1" % LABEL),
                            LABEL) == "resync"
    assert group_state.plan(
        v, rq("group-bootstrap:source=%s/%s-1" % (LABEL, v),
              "group-bootstrap=%s/%s-1-1" % (LABEL, v)), LABEL) == "skip"


# ---- conary on the label -------------------------------------------------

def test_conary_version_from_the_label():
    text = rq("conary:source=%s/%s-1" % (LABEL, CONARY),
              "conary=%s/%s-1-1" % (LABEL, CONARY),
              "bash=%s/5.3.15-1-1" % LABEL)
    assert group_state.label_conary_versions(text, LABEL) == [CONARY]
    assert group_state.pick_conary_version([CONARY], None) == CONARY


def test_conary_missing_says_to_run_commit_conary():
    with pytest.raises(ValueError, match="commit-conary.sh"):
        group_state.pick_conary_version([], None)


def test_conary_several_uses_the_head_one_or_fails():
    two = ["2.5.9_gitaaaaaaaaaaaa", "2.5.9_gitbbbbbbbbbbbb"]
    assert group_state.pick_conary_version(two, "2.5.9_gitbbbbbbbbbbbb") == \
        "2.5.9_gitbbbbbbbbbbbb"
    with pytest.raises(ValueError, match="more than one"):
        group_state.pick_conary_version(two, "2.5.9_gitcccccccccc")
    with pytest.raises(ValueError, match="more than one"):
        group_state.pick_conary_version(two, None)


# ---- verify the cooked members -------------------------------------------

def troves(version="fc45_0123456789ab", sources=()):
    # the shape of ``conary rq group-bootstrap=LABEL --troves --full-versions``
    lines = ["group-bootstrap=/%s/%s-1-1" % (LABEL, version)]
    for name, spec, _ in group_state.members(ENTRIES, CONARY, LABEL, sources):
        full = spec if name in {x.name for x in sources} else spec + "-1-1"
        lines.append("  %s=/%s" % (name, full))
    return rq(*lines)


@pytest.mark.parametrize("line", ["garbage", "  x=/other@l:t/x/1-1-1",
                                  "  x=1-1-1", "  x=/a@b:c/1",
                                  "  x:runtime=/a@b:c/1-1-1",
                                  "other-group=/a@b:c/1-1-1"])
def test_verify_rejects_unknown_lines(line):
    with pytest.raises(ValueError):
        group_state.verify(ENTRIES, CONARY, troves() + line + "\n")


def test_verify_needs_the_group_line_first():
    group, rest = troves().split("\n", 1)
    for text in ("", rest, rest + group + "\n",
                 troves().replace(LABEL, "a@b:c", 1)):
        with pytest.raises(ValueError):
            group_state.verify(ENTRIES, CONARY, text)


def test_verify_accepts_the_exact_set():
    n, problems = group_state.verify(ENTRIES, CONARY, troves())
    assert (n, problems) == (len(ENTRIES) + 1, [])


def test_verify_reports_missing_extra_and_wrong_version():
    text = troves().replace("  bash=", "  bashx=")
    text = text.replace("/2.43-", "/2.44-")
    n, problems = group_state.verify(ENTRIES, CONARY, text)
    assert "missing: bash" in problems
    assert "extra: bashx" in problems
    assert any(p.startswith("version: glibc") for p in problems)


def test_verify_reports_a_duplicate_member():
    text = troves() + "  bash=/%s/5.3.15-1-2\n" % LABEL
    _, problems = group_state.verify(ENTRIES, CONARY, text)
    assert any(p.startswith("duplicate: bash") for p in problems)


def test_verify_without_the_conary_member_fails():
    text = "".join(line + "\n" for line in troves().splitlines()
                   if "conary=" not in line)
    _, problems = group_state.verify(ENTRIES, CONARY, text)
    assert "missing: conary" in problems


# ---- CLI -----------------------------------------------------------------

def test_cli_render_version_plan_verify(tmp_path, capsys, monkeypatch):
    m = write(tmp_path)
    assert group_state.main(["render", m, CONARY]) == 0
    out = capsys.readouterr().out
    assert out == group_state.render_recipe(ENTRIES, CONARY, LABEL)
    assert group_state.main(["version", m, CONARY]) == 0
    v = capsys.readouterr().out.strip()
    assert v == group_state.group_version(ENTRIES, CONARY, LABEL)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert group_state.main(["plan", v, LABEL]) == 0
    assert capsys.readouterr().out.strip() == "full"
    monkeypatch.setattr("sys.stdin", io.StringIO(troves(v)))
    assert group_state.main(["verify", m, CONARY]) == 0
    assert "group-bootstrap members: 5 (4 capsules + 0 from source + conary)" in \
        capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO(troves(v) + "  zz=/a@b:c/1-1-1\n"))
    assert group_state.main(["verify", m, CONARY]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO(
        "conary=%s/%s-1-1\n" % (LABEL, CONARY)))
    assert group_state.main(["conary", LABEL]) == 0
    assert capsys.readouterr().out.strip().endswith(CONARY)


def test_cli_usage_error():
    assert group_state.main([]) == 2


# ---- our packages in place of capsules (image-sources.txt) -----------------

ONE = "repo.warrenlinux.org@warren:1"
LIST = """# comment
glibc  lib,runtime  glibc weird   # two capsules
zlib-ng-compat  lib  zlib-ng-compat
"""
# zlib-ng-compat has the very version of the capsule: only the label differs
SRC = [group_state.Source("glibc", ["lib", "runtime"], ["glibc", "weird"],
                          "2.44-1-1"),
       group_state.Source("zlib-ng-compat", ["lib"], ["zlib-ng-compat"],
                          "2.3.1-1-1")]


def test_the_image_source_list_is_read():
    assert group_state.read_image_sources(LIST) == [
        ("glibc", ["lib", "runtime"], ["glibc", "weird"]),
        ("zlib-ng-compat", ["lib"], ["zlib-ng-compat"])]


def test_a_package_can_replace_no_capsule():
    listed = group_state.read_image_sources(LIST + "handlers runtime,lib -\n")
    assert listed[-1] == ("handlers", ["runtime", "lib"], [])
    new = group_state.Source("handlers", ["runtime", "lib"], [], "1.0-1-1")
    before, after = (
        {n: v for n, v, _ in group_state.members(ENTRIES, CONARY, LABEL, s)}
        for s in (SRC, SRC + [new]))
    assert after == {**before, "handlers": ONE + "/1.0-1-1"}


def test_a_capsule_can_leave_without_a_replacement(tmp_path, capsys):
    path = tmp_path / "list"
    path.write_text("- - bash weird\nglibc lib glibc\n")
    (tmp_path / "rq-source-glibc.txt").write_text("glibc=/%s/2.44-1-1\n" % ONE)
    sources = group_state.read_sources(str(path), str(tmp_path))
    assert sources[0] == ("-", [], ["bash", "weird"], None)
    before = {n for n, _, _ in group_state.members(ENTRIES, CONARY, LABEL)}
    after = {n for n, _, _ in
             group_state.members(ENTRIES, CONARY, LABEL, sources)}
    assert before - after == {"bash", "weird"} and after < before
    count, problems = group_state.verify(
        ENTRIES, CONARY, troves(sources=sources), LABEL, sources)
    assert (count, problems) == (len(after), [])
    assert group_state.main(["sources", str(path)]) == 0
    assert capsys.readouterr().out == "glibc=%s\n" % ONE
    # one that is not there any more has to leave the list
    gone = [group_state.Source("-", [], ["nope"], None)]
    with pytest.raises(ValueError, match="nope"):
        group_state.members(ENTRIES, CONARY, LABEL, gone)


@pytest.mark.parametrize("line", [
    "- - weird", "- lib weird\ngmp lib gmp", "gmp - gmp", "- -\ngmp lib gmp",
    "- - -\ngmp lib gmp", "- - gmp\ngmp lib gmp", "- - a\n- - b\ngmp lib gmp",
    "", "# only a comment", "glibc", "glibc lib", "glibc lib, glibc", "glibc li'b glibc",
    "glibc lib glib'c", "gl:ibc lib glibc", "glibc lib glibc glibc",
    "glibc lib - glibc", "glibc lib glibc -", "glibc lib - -",
    "a lib -\na lib -",
    "gmp lib gmp\ngmp lib mpfr", "gmp lib gmp\nmpfr lib gmp"])
def test_a_bad_image_source_list_is_refused(line):
    with pytest.raises(ValueError):
        group_state.read_image_sources(line + "\n")


# one capsule each, of the same name
TOOLS = ["bash", "grep", "gawk", "diffutils", "gzip", "cpio", "hostname",
         "psmisc", "sed", "findutils", "iproute", "procps-ng"]


def test_the_tracked_list_leaves_development_files_out():
    with open(os.path.join(HERE, "image-sources.txt")) as f:
        listed = {n: (c, r) for n, c, r in group_state.read_image_sources(f.read())}
    assert listed.pop("-") == ([], [
        "fips-provider", "fuse3-libs", "gnulib-l10n", "libnsl2", "libtirpc",
        "libpkgconf", "pkgconf", "pkgconf-m4", "pkgconf-pkg-config",
        "python-pip-wheel"])
    assert {n: r for n, (_, r) in listed.items()} == {
        "glibc": ["glibc", "glibc-common", "glibc-minimal-langpack"],
        "gcc": ["libgcc", "libstdc++", "libgomp"], "gmp": ["gmp"],
        "mpfr": ["mpfr"], "zlib-ng-compat": ["zlib-ng-compat"],
        "xz": ["xz", "xz-libs"], "bzip2": ["bzip2-libs"],
        "zstd": ["zstd", "libzstd"], "lz4": ["lz4-libs"],
        "expat": ["expat"], "popt": ["popt"], "libmnl": ["libmnl"],
        "keyutils": ["keyutils-libs"], "libffi": ["libffi"],
        "attr": ["libattr"], "acl": ["libacl"],
        "ncurses": ["ncurses-base", "ncurses-libs"],
        "readline": ["readline"], "libedit": ["libedit"],
        "gdbm": ["gdbm", "gdbm-libs"], "sqlite": ["sqlite-libs"],
        "pcre2": ["pcre2", "pcre2-syntax"], "libxcrypt": ["libxcrypt"],
        "libcap": ["libcap"], "libcap-ng": ["libcap-ng"],
        "libseccomp": ["libseccomp"], "libeconf": ["libeconf"],
        "file": ["file-libs"],
        "elfutils": ["elfutils-libelf", "elfutils-libs"],
        "openssl": ["openssl", "openssl-libs"], "json-c": ["json-c"],
        "coreutils": ["coreutils", "coreutils-common"],
        "mpdecimal": ["mpdecimal"], "python3": ["python3", "python3-libs"],
        "python3-pycryptodomex": [
            "python3-pycryptodomex", "libtomcrypt", "libtommath"],
        "libtasn1": ["libtasn1"], "libunistring": ["libunistring"],
        "libidn2": ["libidn2"], "p11-kit": ["p11-kit", "p11-kit-trust"],
        **{n: [n] for n in MODULES},
        "kmod": ["kmod", "kmod-libs"], **{n: [n] for n in TOOLS},
        "pam": ["pam", "pam-libs", "authselect", "authselect-libs"],
        "util-linux": ["util-linux", "util-linux-core", "libblkid", "libmount",
                       "libuuid", "libfdisk", "libsmartcols", "liblastlog2"],
        "e2fsprogs": ["e2fsprogs", "e2fsprogs-libs", "libss", "libcom_err"],
        "shadow-utils": ["shadow-utils"], "sudo": ["sudo"],
        "systemd": ["systemd", "systemd-boot-unsigned", "systemd-libs",
                    "systemd-networkd", "systemd-pam", "systemd-resolved",
                    "systemd-shared", "systemd-sysusers", "systemd-udev",
                    "cryptsetup-libs", "device-mapper",
                    "device-mapper-libs", "libbpf"],
        "dbus": ["dbus-broker", "dbus-common"],
        "nghttp2": ["libnghttp2"], "dhcpcd": ["dhcpcd"],
        "openssh": ["openssh", "openssh-server"], "warren-tag-handlers": [],
        "chrony": [],
        **{n: [n] for n in BASE},
        "warren-release": [
            "fedora-release", "fedora-release-common",
            "fedora-release-identity-basic", "fedora-repos", "fedora-gpg-keys",
            "redhat-systemd-presets", "redhat-systemd-presets-common"]}
    # gcc:runtime is the compiler
    assert "runtime" not in listed["gcc"][0]
    # /bin/sh is promised by a component of its own
    assert "binsh" in listed["bash"][0]
    for name, (comps, _) in listed.items():
        assert ("runtime" if name in TOOLS + BASE + ["coreutils", "kmod"]
                else "python" if name.startswith("python3-")
                else "lib") in comps
        assert not {"devel", "devellib", "debuginfo"} & set(comps)
    # the settings, PAM's files among them, are in :config
    for name in ("pam", "util-linux", "shadow-utils", "sudo", "openssh"):
        assert {"runtime", "lib", "config"} <= set(listed[name][0])


def test_our_package_replaces_its_capsules():
    text = group_state.render_recipe(ENTRIES, CONARY, LABEL, sources=SRC)
    assert adds(ast.parse(text)) == [
        ("bash", LABEL + "/5.3.15"), ("conary", LABEL + "/" + CONARY),
        ("glibc", ONE + "/2.44-1-1"), ("zlib-ng-compat", ONE + "/2.3.1-1-1")]
    assert ("r.add('glibc', '%s/2.44-1-1', components=['lib', 'runtime'])" % ONE
            in text)


def test_the_group_version_changes_with_a_source_version_and_component():
    versions = {group_state.group_version(ENTRIES, CONARY, LABEL, sources=s)
                for s in ((), SRC, [SRC[0], SRC[1]._replace(version="2.3.1-2-1")],
                          [SRC[0], SRC[1]._replace(components=["lib", "doc"])])}
    assert len(versions) == 4


@pytest.mark.parametrize("source", [
    SRC[0]._replace(capsules=["glibc", "nope"]),     # not in the manifest
    SRC[0]._replace(capsules=["weird"]),             # the glibc capsule stays
    SRC[0]._replace(version="2.44"),
    SRC[0]._replace(version="2.44-x-1")])
def test_a_bad_source_is_refused(source):
    with pytest.raises(ValueError):
        group_state.members(ENTRIES, CONARY, LABEL, [source])


def test_verify_tells_our_build_from_the_capsule_of_the_same_version():
    def problems(text):
        return group_state.verify(ENTRIES, CONARY, text, LABEL, SRC)[1]
    ok = troves(sources=SRC)
    assert problems(ok) == []
    assert problems(ok.replace("%s/2.3.1-1-1" % ONE, "%s/2.3.1-1-1" % LABEL)) == [
        "version: zlib-ng-compat has ['%s/2.3.1-1-1'], wanted %s/2.3.1-1-1"
        % (LABEL, ONE)]
    assert problems(ok.replace("2.44-1-1", "2.44-2-1"))
    assert "extra: weird" in problems(
        ok + "  weird=/%s/1.0_20260101git-1-1\n" % LABEL)


@pytest.mark.parametrize("text", [
    "", "glibc=/%s/2.44-1-1\n" % LABEL, "gcc=/%s/2.44-1-1\n" % ONE,
    ("glibc=/%s/2.44-1-1\n" % ONE) * 2])
def test_a_pin_needs_exactly_the_package_on_our_label(text):
    assert group_state.pin("glibc=/%s/2.44-1-1\n" % ONE, "glibc", ONE) == \
        "2.44-1-1"
    with pytest.raises(ValueError):
        group_state.pin(text, "glibc", ONE)


def test_cli_sources(tmp_path, capsys, monkeypatch):
    m = write(tmp_path)
    (tmp_path / "list").write_text(LIST)
    for x in SRC:
        (tmp_path / ("rq-source-%s.txt" % x.name)).write_text(
            "%s=/%s/%s\n" % (x.name, ONE, x.version))
    opts = ["--sources", str(tmp_path / "list"), str(tmp_path)]
    assert group_state.main(["sources", str(tmp_path / "list")]) == 0
    assert capsys.readouterr().out == \
        "glibc=%s\nzlib-ng-compat=%s\n" % (ONE, ONE)
    assert group_state.main(opts + ["render", m, CONARY]) == 0
    assert capsys.readouterr().out == group_state.render_recipe(
        ENTRIES, CONARY, LABEL, SRC)
    assert group_state.main(opts + ["members", m, CONARY]) == 0
    assert capsys.readouterr().out == (
        "bash=%s/5.3.15\nconary=%s/%s\nglibc=%s/2.44-1-1\n"
        "zlib-ng-compat=%s/2.3.1-1-1\n" % (LABEL, LABEL, CONARY, ONE, ONE))
    for text, code in ((troves(sources=SRC), 0), (troves(), 1)):
        monkeypatch.setattr("sys.stdin", io.StringIO(text))
        assert group_state.main(opts + ["verify", m, CONARY]) == code
    assert "members: 4 (1 capsules + 2 from source + conary)" in \
        capsys.readouterr().out
