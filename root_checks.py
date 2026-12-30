#!/usr/bin/env python3
"""Checks on the root installed by install-root.sh.

  root_checks.py nevra-diff MANIFEST MEMBERS < rpm-qa
                                                  -> missing/extra NEVRAs; exit 1
                                                     (MEMBERS: members.txt of
                                                     commit-group.sh; a capsule that
                                                     a package of ours replaces must
                                                     have no rpm entry)
  root_checks.py from-source MEMBERS              -> NAME=LABEL/VERSION of our
                                                     packages, not capsules
  root_checks.py fedora-sources CORE < rpm-sources
                                                  -> the Fedora source packages in
                                                     the root with their rpms;
                                                     exit 1 when Warren builds one
                                                     of them (CORE:
                                                     core-packages.toml; rpm-sources:
                                                     rpm -qa with
                                                     '%{NAME}\\t%{SOURCERPM}\\n')
  root_checks.py count MEMBERS EXTRA < conary-query
                                                  -> trove count; exit 1 unless
                                                     members + EXTRA
  root_checks.py verify-classify GHOSTS [--ld-so-conf SHIPPED ACTUAL] < conary-verify
                                                  -> accepted differences with
                                                     reasons; exit 1 on any other
                                                     (GHOSTS: rpm file list, below;
                                                     --ld-so-conf: only given when
                                                     the root holds a package of
                                                     ours, accepts SHIPPED + the
                                                     lines Conary adds as ACTUAL)
  root_checks.py passwd-check ROOT                -> root, sshd, systemd-* users
                                                     and their groups; exit 1
  root_checks.py pinned NAME[=LABEL/VERSION] < conary-query-full-versions
                                                  -> exit 1 unless NAME is
                                                     installed once, at that
                                                     version when one is given
  root_checks.py service-root ROOT                -> what the offline install did
                                                     for the service packages of
                                                     the test group; exit 1
  root_checks.py version VERSION_PREFIX < conary-version
                                                  -> exit 1 unless it starts so

rpm-qa is ``rpm --root R -qa --qf '%{NAME}\\t%{EPOCHNUM}\\t%{VERSION}\\t
%{RELEASE}\\t%{ARCH}\\n'``: EPOCHNUM prints 0 for no epoch, the manifest's
convention.  GHOSTS is ``rpm --root R -qa --qf '[%{FILEFLAGS:fflags}\\t%{FILENAMES}\\n]'``.
gpg-pubkey pseudo packages are not packages of the set and are
reported as extra like any other.
"""
import collections
import fnmatch
import os
import re
import sys
import tomllib

import manifest
import source_state

GHOST_REASON = ("rpm %ghost: rpm owns the path but does not install its "
                "content; scriptlets and programs create or change it, or "
                "nothing does")

# Differences of `conary verify --all` that are expected and are not %ghost
# files: each is a file that an rpm scriptlet legitimately rewrites after
# Conary laid down the capsule's payload.  (glob, kinds, reason).  Only add an
# entry after the difference has been seen in a real run and explained; a path
# that matches nothing here (and is no %ghost) fails the stage.
ACCEPTED = [
    ("/etc/passwd", ("Mod",),
     "setup's config file; the sysusers and useradd scriptlets add the "
     "system users"),
    ("/etc/group", ("Mod",), "setup's config file; scriptlets add the groups"),
    ("/etc/shadow", ("Mod",),
     "setup's config file; scriptlets add the users' entries"),
    ("/etc/gshadow", ("Mod",),
     "setup's config file; scriptlets add the groups' entries"),
    ("/usr/lib64/gconv/gconv-modules.cache", ("Mod",),
     "glibc ships it empty (not %ghost); glibc's scriptlet regenerates it "
     "with iconvconfig"),
    ("/var/lib/dhcpcd", ("Mod",),
     "group dhcpcd (gid created in the root's /etc/group by the package's "
     "sysusers) is looked up in the host's group database when verify stats "
     "the file, so it reads as +<gid>; the directory is correct"),
]


# Not in ACCEPTED: only explained when the root holds a package of ours and the
# file is glibc's shipped one plus the lines below.
LD_SO_CONF = "/etc/ld.so.conf"
# the second one for the dynamic loader, which is in /usr/lib
LD_SO_CONF_LINES = ("/usr/lib64\n", "/usr/lib64\n/usr/lib\n")
LD_SO_CONF_REASON = ("glibc's config file; Conary adds the directory of each "
                     "shared library that is not in a capsule "
                     "(image-sources.txt)")


def ld_so_conf_ok(shipped, actual):
    """True when ACTUAL is SHIPPED (the content of glibc's rpm, which ours
    has too) with exactly the lines Conary adds."""
    if shipped and not shipped.endswith("\n"):
        shipped += "\n"
    return actual in [shipped + lines for lines in LD_SO_CONF_LINES]


SAMPLE = 5
SAMPLE_ALL = 12


def read_nevras(text):
    """Set of (name, epoch, version, release, arch) from rpm -qa output."""
    out = set()
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 5:
            raise ValueError("bad rpm -qa line %r" % line)
        name, epoch, version, release, arch = parts
        out.add((name, str(int(epoch)), version, release, arch))
    return out


def manifest_nevras(entries):
    return {(e.name, e.epoch, e.version, e.release, e.arch) for e in entries}


def fmt(t):
    return "%s-%s:%s-%s.%s" % t


def read_members(text):
    """{name: "label/version"} of members.txt (commit-group.sh)."""
    out = {}
    for line in text.splitlines():
        name, eq, spec = line.partition("=")
        if not eq or name in out or spec.count("/") != 1:
            raise ValueError("bad member line %r" % line)
        out[name] = spec
    if not out:
        raise ValueError("no member is listed")
    return out


def from_source(members):
    """NAME=label/version of our own packages: they are pinned at the full
    version, a capsule and conary at the upstream one."""
    return ["%s=%s" % (n, spec) for n, spec in sorted(members.items())
            if source_state.FULL_RE.match(spec.split("/")[1])]


def nevra_diff(entries, rpm_qa_text, members=None):
    """(missing, extra): sorted NEVRA strings, manifest vs installed.

    ``members``: only the manifest's packages that are capsules of the group
    are wanted; the rpm of one that a package of ours replaces is extra.
    """
    if members is not None:
        ours = {m.partition("=")[0] for m in from_source(members)}
        entries = [e for e in entries
                   if e.name in members and e.name not in ours]
    want = manifest_nevras(entries)
    have = read_nevras(rpm_qa_text)
    return (sorted(fmt(t) for t in want - have),
            sorted(fmt(t) for t in have - want))


def replaced_sources(core):
    """The source packages of core-packages.toml that the image has from Warren.
    Build tools are left out: they are on :1-devel, not in the image.  So are the
    planned packages, which are still Fedora's."""
    names = {n for n, p in core["package"].items()
             if p["group"] != "build-tool" and not p.get("planned")}
    if not names:
        raise ValueError("core-packages.toml names no package of the image")
    return names


def fedora_sources(text):
    """{source package: [rpm names]} of rpm -qa output."""
    out = collections.defaultdict(list)
    for line in text.splitlines():
        name, _, source = line.partition("\t")
        m = re.match(r"^(.+)-[^-]+-[^-]+\.(?:no)?src\.rpm$", source)
        if not m:
            raise ValueError("no source package in %r" % line)
        out[m.group(1)].append(name)
    if not out:
        raise ValueError("no rpm is listed")
    return {k: sorted(v) for k, v in out.items()}


def count_troves(text):
    return len([l for l in text.splitlines() if l.strip()])


# one difference: "   Del -rw-r--r--    1 root  root  26121 2026-03-31 15:27:12 UTC /path[ -> target]"
VERIFY_RE = re.compile(
    r"^\s+(\w+)\s+[-dlcbps][-rwxsStT]{9}\s+\d+\s+\S+\s+\S+\s+\d+\s+"
    r"\d{4}-\d\d-\d\d\s+\d\d:\d\d:\d\d\s+\S+\s+(/.*?)(?: -> .*)?$")
VERIFY_NEW_RE = re.compile(r"^\s+--->")
# "Update  name (old -> new)": the trove a group of differences belongs to
VERIFY_HEADER_RE = re.compile(r"^(Update|Install)\s+\S+")
# `conary verify` repeats each missing file as a warning
VERIFY_WARNING_RE = re.compile(r"^warning: (/.*) is missing \(use remove")


def parse_ghosts(text):
    """Set of paths that rpm lists as %ghost, from the GHOSTS output."""
    out = set()
    for line in text.splitlines():
        if not line.strip():
            continue
        flags, sep, path = line.partition("\t")
        if not sep:
            raise ValueError("bad ghost list line %r" % line)
        if "g" in flags:
            out.add(path)
    return out


def parse_verify(text):
    """[(kind, path)] from `conary verify` output.  Trove header lines and the
    missing-file warnings (a repeat of a Del line) are skipped; any other line
    is returned with kind '?' so that it fails the stage."""
    out = []
    after_mod = False
    for line in text.splitlines():
        if not line.strip() or VERIFY_HEADER_RE.match(line):
            continue
        m = VERIFY_RE.match(line)
        if m:
            out.append((m.group(1), m.group(2)))
            after_mod = m.group(1) == "Mod"
            continue
        # a Mod is followed by a line with the new attributes
        if after_mod and VERIFY_NEW_RE.match(line):
            after_mod = False
            continue
        after_mod = False
        if not VERIFY_WARNING_RE.match(line):
            out.append(("?", line.strip()))
    return out


def classify_verify(diffs, ghosts=frozenset(), accepted=None,
                    allow_ld_so_conf=False):
    """(accepted, rejected): lists of (kind, path[, reason]).  allow_ld_so_conf:
    the root holds a package of ours and /etc/ld.so.conf has the expected
    content (ld_so_conf_ok())."""
    table = ACCEPTED if accepted is None else accepted
    ok, bad = [], []
    for kind, path in diffs:
        if kind != "?" and path in ghosts:
            ok.append((kind, path, GHOST_REASON))
            continue
        if allow_ld_so_conf and kind == "Mod" and path == LD_SO_CONF:
            ok.append((kind, path, LD_SO_CONF_REASON))
            continue
        for glob, kinds, reason in table:
            if fnmatch.fnmatchcase(path, glob) and (kinds is None
                                                    or kind in kinds):
                ok.append((kind, path, reason))
                break
        else:
            bad.append((kind, path))
    return ok, bad


def pinned_problem(spec, query_text):
    """Why ``conary query NAME --full-versions`` does not show the trove SPEC
    (NAME or NAME=label/version) installed exactly once, or None."""
    name, eq, version = spec.partition("=")
    lines = [l for l in query_text.splitlines() if l.strip()]
    good = (len(lines) == 1 and
            (lines[0] == "%s=/%s" % (name, version) if eq
             else lines[0].startswith(name + "=")))
    return None if good else "want %s once, installed: %s" % (
        spec, " ".join(lines) or "none")


# The service packages of the test group (services.txt), as their recipes and
# presets ship them: what an install into a root without /proc must have done.
SERVICE_USERS = ("chrony", "warrentest")
# units that must be in 30-units' known list, the units that got their preset;
# other packages of the image have units there too
SERVICE_UNITS = ("chrony-wait.service", "chronyd-restricted.service",
                 "chronyd.service", "warrentestd.service")
ENABLED_UNITS = ("chronyd.service", "warrentestd.service")
DISABLED_UNITS = ("chrony-wait.service", "chronyd-restricted.service",
                  "systemd-timesyncd.service")
# left to the boot: systemd-tmpfiles does not run without /proc
BOOT_DIRECTORIES = ("/var/lib/chrony", "/var/log/chrony",
                    "/var/lib/warrentest")


def enablement_links(root):
    """{unit: [its .wants or .requires directories]} of /etc/systemd/system."""
    out = collections.defaultdict(list)
    top = os.path.join(root, "etc/systemd/system")
    for entry in sorted(os.listdir(top)):
        directory = os.path.join(top, entry)
        if entry.endswith((".wants", ".requires")) and os.path.isdir(directory):
            for unit in os.listdir(directory):
                if os.path.islink(os.path.join(directory, unit)):
                    out[unit].append(entry)
    return dict(out)


def service_root(root):
    """(lines to print, problems) of the service packages in ROOT."""
    report, problems = [], []
    users = read_colon_file(os.path.join(root, "etc/passwd"))
    groups = read_colon_file(os.path.join(root, "etc/group"))
    for name in SERVICE_USERS:
        if name not in users or name not in groups:
            problems.append("no user and group %s" % name)
        else:
            report.append("user and group %s created" % name)
    try:
        with open(os.path.join(root, "var/lib/warren/units")) as fh:
            known = sorted(fh.read().split())
    except FileNotFoundError:
        known = []
    report.append("/var/lib/warren/units: %s" % (" ".join(known) or "empty"))
    for unit in SERVICE_UNITS:
        if unit not in known:
            problems.append("%s is not in the known list" % unit)
    for unit in known:
        if not os.path.lexists(os.path.join(root, "usr/lib/systemd/system",
                                            unit)):
            problems.append("%s is in the known list and not installed" % unit)
    links = enablement_links(root)
    for unit in ENABLED_UNITS:
        if unit not in links:
            problems.append("%s is not enabled" % unit)
        else:
            report.append("%s enabled: %s" % (unit, " ".join(links[unit])))
    for unit in DISABLED_UNITS:
        if unit in links:
            problems.append("%s is enabled: %s" % (unit, " ".join(links[unit])))
        else:
            report.append("%s not enabled" % unit)
    try:
        st = os.lstat(os.path.join(root, "etc/chrony.keys"))
        report.append("/etc/chrony.keys %o uid %d gid %d"
                      % (st.st_mode & 0o7777, st.st_uid, st.st_gid))
    except FileNotFoundError:
        problems.append("no /etc/chrony.keys")
    for path in BOOT_DIRECTORIES:
        report.append("%s %s" % (
            path, "exists" if os.path.lexists(root + path)
            else "absent: left to the boot"))
    return report, problems


def read_colon_file(path):
    names = set()
    with open(path, encoding="utf-8", errors="surrogateescape") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#"):
                fields = line.split(":")
                if len(fields) < 3 or not fields[0]:
                    raise ValueError("malformed line in %s: %r" % (path, line))
                names.add(fields[0])
    return names


def passwd_problems(users, groups):
    problems = []
    for need in ("root", "sshd"):
        if need not in users:
            problems.append("user %s missing from /etc/passwd" % need)
        if need not in groups:
            problems.append("group %s missing from /etc/group" % need)
    sysd = sorted(u for u in users if u.startswith("systemd-"))
    if not sysd:
        problems.append("no systemd-* user in /etc/passwd")
    for u in sysd:
        if u not in groups:
            problems.append("group %s missing from /etc/group" % u)
    return problems


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd in ("nevra-diff", "count") and len(argv) == 3:
        with open(argv[2 if cmd == "nevra-diff" else 1]) as fh:
            members = read_members(fh.read())
    if cmd == "nevra-diff" and len(argv) == 3:
        entries = manifest.read_manifest(argv[1])
        missing, extra = nevra_diff(entries, sys.stdin.read(), members)
        print("manifest %d, from source %d, missing %d, extra %d"
              % (len(entries), len(from_source(members)), len(missing),
                 len(extra)))
        for m in missing:
            print("missing %s" % m)
        for e in extra:
            print("extra   %s" % e)
        return 1 if missing or extra else 0
    if cmd == "from-source" and len(argv) == 2:
        with open(argv[1]) as fh:
            for spec in from_source(read_members(fh.read())):
                print(spec)
        return 0
    if cmd == "fedora-sources" and len(argv) == 2:
        with open(argv[1], "rb") as fh:
            replaced = replaced_sources(tomllib.load(fh))
        found = fedora_sources(sys.stdin.read())
        print("from Fedora: %d rpms of %d source packages"
              % (sum(map(len, found.values())), len(found)))
        for source, rpms in sorted(found.items()):
            print("    %s: %s" % (source, " ".join(rpms)))
        bad = sorted(replaced & set(found))
        for source in bad:
            print("FAIL %s is built from source, but %s of Fedora is here"
                  % (source, " ".join(found[source])))
        return 1 if bad else 0
    if cmd == "count" and len(argv) == 3:
        want = len(members) + int(argv[2])
        have = count_troves(sys.stdin.read())
        print("troves %d, expected %d" % (have, want))
        return 0 if have == want else 1
    if cmd == "verify-classify" and len(argv) in (2, 5):
        ld_ok = False
        if len(argv) == 5:
            if argv[2] != "--ld-so-conf":
                sys.stderr.write(__doc__)
                return 2
            with open(argv[3], encoding="utf-8") as sh, \
                    open(argv[4], encoding="utf-8") as ac:
                ld_ok = ld_so_conf_ok(sh.read(), ac.read())
        with open(argv[1], encoding="utf-8", errors="surrogateescape") as fh:
            ghosts = parse_ghosts(fh.read())
        ok, bad = classify_verify(parse_verify(sys.stdin.read()), ghosts,
                                  allow_ld_so_conf=ld_ok)
        print("verify differences: %d accepted, %d unexplained"
              % (len(ok), len(bad)))
        # one line per reason, not one per path: there are tens of thousands
        by_reason = collections.defaultdict(list)
        for kind, path, reason in ok:
            by_reason[reason].append((kind, path))
        for reason, items in sorted(by_reason.items()):
            kinds = collections.Counter(k for k, _ in items)
            print("accepted %d (%s): %s" % (
                len(items), ", ".join("%s %d" % kv for kv in sorted(kinds.items())),
                reason))
            for kind, path in sorted(items, key=lambda i: i[1])[:SAMPLE]:
                print("    e.g. %-4s %s" % (kind, path))
            if len(items) <= SAMPLE_ALL:
                for kind, path in sorted(items, key=lambda i: i[1])[SAMPLE:]:
                    print("         %-4s %s" % (kind, path))
        for kind, path in bad:
            print("UNEXPLAINED %-4s %s" % (kind, path))
        return 1 if bad else 0
    if cmd == "passwd-check" and len(argv) == 2:
        etc = os.path.join(argv[1], "etc")
        problems = passwd_problems(read_colon_file(os.path.join(etc, "passwd")),
                                   read_colon_file(os.path.join(etc, "group")))
        for p in problems:
            print("FAIL %s" % p)
        if not problems:
            users = sorted(u for u in read_colon_file(
                os.path.join(etc, "passwd")) if u.startswith("systemd-"))
            print("passwd ok: root, sshd, %s" % ", ".join(users))
        return 1 if problems else 0
    if cmd == "pinned" and len(argv) == 2:
        query = sys.stdin.read()
        problem = pinned_problem(argv[1], query)
        print(problem or "installed: %s" % query.strip())
        return 1 if problem else 0
    if cmd == "service-root" and len(argv) == 2:
        report, problems = service_root(argv[1])
        for line in report:
            print(line)
        for p in problems:
            print("FAIL %s" % p)
        return 1 if problems else 0
    if cmd == "version" and len(argv) == 2:
        text = sys.stdin.read().strip()
        print("conary --version: %s" % text)
        return 0 if text.startswith(argv[1]) else 1
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
