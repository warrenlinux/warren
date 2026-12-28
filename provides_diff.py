#!/usr/bin/env python3
"""Compare what two builds provide: soname dependencies, file paths, functions.

  provides_diff.py CAPSULE.ccs SOURCE.ccs   -> the differences, one a line;
                                               exit 1 if there are any
  provides_diff.py --symbols ROOT TREE      -> the same for the dynamic symbols
                                               of the shared libraries in TREE,
                                               a source build, and those of the
                                               same soname in ROOT

Many libraries have no symbol versions, so a missing function shows in no
dependency: --symbols compares the names (nm and readelf of binutils).

The first form runs ``conary showcs --all --all-troves --file-deps --lsl`` on both (conary
from $CONARY_SRC, default /src) and parses the text.  Components are not
compared: all the components of a changeset are taken together, because the
capsule keeps everything in :rpm and the source build splits :lib, :devel and
:devellib.  Only ``Provides:`` sections count for sonames, and the soname
flags (the symbol versions) are part of the dependency.

parse() and diff() are pure, so tests run on saved showcs output.
"""
import os
import re
import subprocess
import sys
import tempfile

FILE_RE = re.compile(
    r"^\s+[-dlbcps][-rwxsStT]{9}\s+\d+\s+\S+\s+\S+\s+\d+\s+"
    r"\S+\s+\S+\s+\S+\s+(?P<path>\S.*?)(?: -> .*)?$")
SECTION_RE = re.compile(r"^\s+(Provides|Requires):\s*$")
SONAME_RE = re.compile(r"^\s+(soname: \S.*)$")


def parse(text):
    """showcs output -> {'soname': set of provides, 'file': set of paths}."""
    out = {"soname": set(), "file": set()}
    section = None
    for line in text.splitlines():
        m = SECTION_RE.match(line)
        if m:
            section = m.group(1)
            continue
        m = FILE_RE.match(line)
        if m:
            out["file"].add(m.group("path"))
            section = None
            continue
        m = SONAME_RE.match(line)
        if m and section == "Provides":
            out["soname"].add(m.group(1))
        elif not line.strip():
            section = None
    return out


def diff(a, b):
    """Two parse() results -> {kind: (only in a, only in b, common)}."""
    return {kind: (a[kind] - b[kind], b[kind] - a[kind], a[kind] & b[kind])
            for kind in a}


def showcs(path):
    """The showcs text of a changeset file."""
    src = os.environ.get("CONARY_SRC", "/src")
    env = dict(os.environ, PYTHONPATH=src)
    with tempfile.TemporaryDirectory() as root:   # showcs opens a database
        res = subprocess.run(
            [sys.executable, os.path.join(src, "commands", "conary"), "showcs",
             "--root", root, "--all", "--all-troves", "--file-deps", "--lsl",
             path],
            capture_output=True, text=True, env=env)
    if res.returncode:
        raise SystemExit("showcs %s failed: %s" % (path, res.stderr.strip()))
    return res.stdout


def output(*command):
    return subprocess.run(command, capture_output=True, text=True, check=True,
                          env=dict(os.environ, LC_ALL="C")).stdout


def libraries(root):
    """{soname: path} of the shared libraries below ROOT/usr/lib64."""
    out = {}
    for d, _, names in sorted(os.walk(os.path.join(root, "usr/lib64"))):
        for name in sorted(names):
            path = os.path.join(d, name)
            if ".so" not in name or os.path.islink(path):
                continue
            with open(path, "rb") as f:
                if f.read(4) != b"\x7fELF":
                    continue
            m = re.search(r"Library soname: \[(.*)\]", output("readelf", "-d", path))
            if m and m.group(1) not in out:
                out[m.group(1)] = path
    return out


def symbols(root, only=None):
    """{'symbol': {"SONAME: NAME[@VERSION]"}}, of the sonames in ``only``."""
    found = set()
    for soname, path in libraries(root).items():
        if only is None or soname in only:
            for line in output("nm", "-D", "--defined-only", path).splitlines():
                # "ADDRESS TYPE NAME"; type A is the version itself
                kind, name = line.split()[-2:]
                if kind != "A":
                    found.add("%s: %s" % (soname, name.replace("@@", "@")))
    return {"symbol": found}


def report(d, name_a="capsule", name_b="source"):
    """The differences as lines; empty if there are none."""
    lines = []
    for kind in sorted(d):
        only_a, only_b, _ = d[kind]
        lines += ["%s only in %s: %s" % (kind, name_a, x) for x in sorted(only_a)]
        lines += ["%s only in %s: %s" % (kind, name_b, x) for x in sorted(only_b)]
    return lines


def main(argv):
    if argv[1:2] == ["--symbols"] and len(argv) == 4:
        only = libraries(argv[3])
        if not only:
            raise SystemExit("no shared library in %s" % argv[3])
        capsule, source = symbols(argv[2], only), symbols(argv[3])
    elif len(argv) == 3 and not argv[1].startswith("-"):
        capsule, source = (parse(showcs(p)) for p in argv[1:])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    lines = report(diff(capsule, source))
    print("\n".join(lines))
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
