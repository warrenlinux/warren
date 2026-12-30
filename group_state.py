#!/usr/bin/env python3
"""Generator, version digest and checks for commit-group.sh (group-bootstrap).

  group_state.py [SOURCES] render MANIFEST CONARY_VERSION [LABEL]  -> the recipe, stdout
  group_state.py [SOURCES] version MANIFEST CONARY_VERSION [LABEL]
                                                         -> the group version
  group_state.py [SOURCES] members MANIFEST CONARY_VERSION [LABEL]
                                                         -> NAME=LABEL/VERSION
                                                            of each member
  group_state.py sources LIST                            -> the packages of
                                                            image-sources.txt
  group_state.py conary LABEL [HEAD_VERSION] < rq        -> conary's version
                                                            on the label
  group_state.py plan VERSION LABEL < rq                 -> skip | cook |
                                                            resync | full
  group_state.py [SOURCES] verify MANIFEST CONARY_VERSION [LABEL] < rq-troves
                                                         -> member count; exit
                                                            1 on a mismatch

SOURCES is ``--sources LIST RQDIR``: image-sources.txt, and the directory with
``rq-source-NAME.txt``, the output of ``conary rq NAME=LABEL --full-versions``,
for each package.  It replaces the capsules LIST names by our packages, each
pinned to its full version on SOURCE_LABEL, and leaves out the capsules of the
line "- - CAPSULE...".  Without it every
member is a capsule.  rq-troves is
``conary rq group-bootstrap=LABEL --troves --full-versions``.

The group has one ``r.add(name, 'LABEL/VERSION')`` per manifest line (the
upstream version the capsule has on the label, not the full version: a resync
bumps the source count and the add still matches), one for conary and one per
package of ours, with the components that are installed.  The
members are sorted by name, so the output is the same for the same inputs
whatever the hash seed.

The group version is ``fc45_<12 hex digits>`` of a SHA-256 over the recipe
text (version placeholder), so the members, the settings, the path-conflict
exceptions, the label and the generator's own output are all covered.  The same
content gives the same version; any change gives a new one, which is what makes
commit-group.sh recook.
"""
import collections
import hashlib
import os
import re
import sys

import capsule_state
import source_state
import capsules
import manifest
from repository import FC45, ONE

DEFAULT_LABEL = FC45
GROUP_NAME = "group-bootstrap"
CLASS_NAME = "GroupBootstrap"

# Class attributes of the GroupRecipe.  GroupRecipe is an image group, which
# turns autoResolve on; an autoResolve group skips the dependency-closure
# check and quietly adds providers from the label.  autoResolve False with
# depCheck True makes the cook check the closure of exactly these troves and
# fail on an unresolved dependency.  checkPathConflicts stays on.
SETTINGS = {
    "autoResolve": False,
    "depCheck": True,
    "checkPathConflicts": True,
    "checkOnlyByDefaultDeps": True,
}

# Path regexps passed to r.PathConflicts(exceptions=...), each with its reason.
# Empty: the cook found no conflict that needed one (see docs/build-notes.md).
PATH_CONFLICT_EXCEPTIONS = {}

FULL_RE = source_state.FULL_RE
LABEL_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+:[A-Za-z0-9._-]+\Z")
# a line of rq --full-versions: NAME=/label/version, indented below a group
LINE_RE = re.compile(r"^(?P<indent>\s*)(?P<name>[^=\s:]+)="
                     r"/(?P<label>[^/\s]+)/(?P<ver>[^/\s\[]+)\Z")
# where the packages of image-sources.txt come from
SOURCE_LABEL = ONE
# in place of a package: the capsules of the line leave the image, and nothing
# of ours takes their place
LEFT_OUT = "-"

# a package of ours: its components in the image, the capsules it replaces and
# its full version on SOURCE_LABEL
Source = collections.namedtuple("Source", "name components capsules version")


def check_label(label):
    if not isinstance(label, str) or not LABEL_RE.match(label):
        raise ValueError("%r is not a Conary label" % (label,))
    return label


def read_image_sources(text):
    """[(name, components, capsules)] of image-sources.txt; a lone "-" is no
    capsule.  The line "- - CAPSULE..." comes back as (LEFT_OUT, [], capsules).
    """
    out, taken = [], set()
    for line in source_state.list_lines(text):
        words = line.split()
        left_out = words[:2] == [LEFT_OUT, LEFT_OUT]
        replaces = left_out or len(words) != 3 or words[2] != "-"
        capsule_names = words[2:] if replaces else []
        names = words[left_out:1] + capsule_names
        if len(words) < 3 or not all(map(source_state.NAME_RE.match, names)):
            raise ValueError("bad line in the image source list: %r" % line)
        components = [] if left_out else words[1].split(",")
        if not all(re.match(r"[a-z]+\Z", c) for c in components):
            raise ValueError("bad components in the image source list: %r"
                             % line)
        # names of packages, and names of capsules, are used once each
        new = {("package", words[0])}
        new |= {("capsule", c) for c in capsule_names}
        if len(new) != len(words[:1] + capsule_names) or new & taken:
            raise ValueError("listed twice in the image source list: %r" % line)
        taken |= new
        out.append((words[0], components, capsule_names))
    if not [name for name, _, _ in out if name != LEFT_OUT]:
        raise ValueError("the image source list names no package")
    return out


def rq_lines(text):
    """The matches of LINE_RE; ValueError on any other line."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = LINE_RE.match(line)
        if not m or not FULL_RE.match(m.group("ver")):
            raise ValueError("cannot parse rq line: %r" % line)
        out.append(m)
    return out


def pin(rq_text, name, label):
    """The one full version of NAME on LABEL that rq printed."""
    found = [m for m in rq_lines(rq_text) if not m.group("indent")]
    if len(found) != 1 or found[0].group("name", "label") != (name, label):
        raise ValueError("want exactly one %s on %s, rq printed %r"
                         % (name, label, rq_text))
    return found[0].group("ver")


def read_sources(list_path, rqdir):
    """The Sources of LIST, pinned by the rq files of RQDIR."""
    with open(list_path) as fh:
        listed = read_image_sources(fh.read())
    out = []
    for name, components, capsule_names in listed:
        if name == LEFT_OUT:
            out.append(Source(name, components, capsule_names, None))
            continue
        with open(os.path.join(rqdir, "rq-source-%s.txt" % name)) as fh:
            out.append(Source(name, components, capsule_names,
                              pin(fh.read(), name, SOURCE_LABEL)))
    return out


def packages(sources):
    """The Sources that are packages: not the line of the left out capsules."""
    return [s for s in sources if s.name != LEFT_OUT]


def members(entries, conary_version, label=DEFAULT_LABEL, sources=()):
    """Sorted (name, "LABEL/VERSION", components) of every member: the
    capsules of the manifest that no source replaces and conary, at their
    upstream version and whole (components None), and the sources."""
    out = {}
    for e in entries:
        name, version = capsules.check_entry(e)
        if name == "conary":
            raise ValueError("the manifest lists conary; the group adds it")
        out[name] = ("%s/%s" % (label, version), None)
    for s in sources:
        for name in s.capsules:
            if name not in out:
                raise ValueError("%s, which %s replaces, is not in the manifest"
                                 % (name, s.name))
            del out[name]
    for s in packages(sources):
        if s.name in out:
            raise ValueError("the capsule %s stays beside our package of that "
                             "name" % s.name)
        if not FULL_RE.match(s.version):
            raise ValueError("%s: %r is not a full version"
                             % (s.name, s.version))
        out[s.name] = ("%s/%s" % (SOURCE_LABEL, s.version), s.components)
    out["conary"] = ("%s/%s" % (label, capsules.conary_version(conary_version)),
                     None)
    return sorted((n, spec, comps) for n, (spec, comps) in out.items())


def group_version(entries, conary_version, label=DEFAULT_LABEL, sources=()):
    """``fc45_<12 hex>``: a digest of the recipe text with a placeholder
    version, so any change to the recipe (members, settings, exceptions,
    label, generator) changes the version."""
    body = _render(entries, conary_version, label, "@VERSION@", sources)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]
    return "%s_%s" % (label.rsplit(":", 1)[1], digest)


def render_recipe(entries, conary_version, label=DEFAULT_LABEL, sources=()):
    """The GroupRecipe text; values enter only through repr()."""
    return _render(entries, conary_version, label,
                   group_version(entries, conary_version, label, sources),
                   sources)


def _render(entries, conary_version, label, version, sources=()):
    check_label(label)
    lines = [
        "# Generated by warren group_state.py; do not edit.",
        "# One add per capsule in the manifest, plus conary, each pinned to",
        "# its upstream version on the label, and one per package of",
        "# image-sources.txt, pinned to its full version.",
        "",
        "",
        "class %s(GroupRecipe):" % CLASS_NAME,
        "    name = %r" % GROUP_NAME,
        "    version = %r" % version,
        "",
        "    # GroupRecipe is an image group, whose autoResolve default skips",
        "    # the dependency-closure check; the group checks it instead.",
    ]
    lines += ["    %s = %r" % kv for kv in SETTINGS.items()]
    lines += ["", "    # a group builds nothing; the default build requirements (bash,",
              "    # coreutils, python, ...) are not in the repository",
              "    clearBuildReqs()", "", "    def setup(r):",
              "        r.setSearchPath(%r)" % label]
    for name, spec, comps in members(entries, conary_version, label, sources):
        lines.append("        r.add(%r, %r%s)" % (
            name, spec, ", components=%r" % comps if comps else ""))
    if PATH_CONFLICT_EXCEPTIONS:
        lines.append("        # shared paths allowed by design, with the reason")
        for pattern, reason in sorted(PATH_CONFLICT_EXCEPTIONS.items()):
            lines.append("        # %s: %s" % (pattern, reason.replace("\n", " ")))
        lines.append("        r.PathConflicts(exceptions=%r)"
                     % sorted(PATH_CONFLICT_EXCEPTIONS))
    return "\n".join(lines) + "\n"


def label_conary_versions(rq_text, label):
    """Upstream versions of the conary binary troves on the label."""
    binaries, _ = capsule_state.parse_rq(rq_text, label)
    return sorted(set(binaries.get("conary", ())))


def pick_conary_version(versions, head_version):
    """The conary version to pin: the only one, or the HEAD one if cooked."""
    if not versions:
        raise ValueError("no conary trove on the label: run commit-conary.sh "
                         "first")
    if len(versions) == 1:
        return versions[0]
    if head_version in versions:
        return head_version
    raise ValueError("more than one conary on the label (%s) and none is the "
                     "checkout's (%s)" % (", ".join(versions), head_version))


def plan(version, rq_text, label):
    """skip | cook | resync | full, with capsule_state's semantics."""
    binaries, sources = capsule_state.parse_rq(rq_text, label)
    return capsule_state.decide(GROUP_NAME, version, binaries, sources)


def group_members(troves_text, group, label):
    """Sorted (name, label, full version) of the members of GROUP, from
    ``conary rq GROUP=LABEL --troves --full-versions``: the group at column 0
    and one indented line per member.  Components are not listed by --troves
    and are rejected here."""
    found = rq_lines(troves_text)
    top = [m.group("name", "label") for m in found if not m.group("indent")]
    if top != [(group, label)] or found[0].group("indent"):
        raise ValueError("want the one line %s on %s first, got %r"
                         % (group, label, top))
    return sorted(m.group("name", "label", "ver")
                  for m in found if m.group("indent"))


def verify(entries, conary_version, troves_text, label=DEFAULT_LABEL,
           sources=()):
    """(number of member names found, problems) against the members: a
    capsule and conary at their upstream version, a source at its full
    version, each on its own label."""
    found = collections.defaultdict(list)
    for name, where, full in group_members(troves_text, GROUP_NAME, label):
        found[name].append((where, full))
    want = {n: spec for n, spec, _ in
            members(entries, conary_version, label, sources)}
    full_names = {s.name for s in packages(sources)}
    problems = ["missing: %s" % n for n in sorted(want) if n not in found]
    for name in sorted(found):
        have = ["%s/%s" % (where, full if name in full_names
                           else full.split("-")[0])
                for where, full in found[name]]
        if name not in want:
            problems.append("extra: %s" % name)
            continue
        if len(have) > 1:
            problems.append("duplicate: %s %s" % (name, have))
        if want[name] not in have:
            problems.append("version: %s has %s, wanted %s"
                            % (name, have, want[name]))
    return len(found), problems


def main(argv):
    try:
        return _main(argv)
    except ValueError as exc:
        sys.stderr.write("group_state: %s\n" % exc)
        return 1


def _main(argv):
    sources = ()
    if argv[:1] == ["--sources"] and len(argv) > 3:
        sources = read_sources(argv[1], argv[2])
        argv = argv[3:]
    cmd = argv[0] if argv else ""
    if cmd in ("render", "version", "members", "verify") and \
            len(argv) in (3, 4):
        entries = manifest.read_manifest(argv[1])
        label = check_label(argv[3] if len(argv) == 4 else DEFAULT_LABEL)
        if cmd == "render":
            sys.stdout.write(render_recipe(entries, argv[2], label, sources))
        elif cmd == "version":
            print(group_version(entries, argv[2], label, sources))
        elif cmd == "members":
            for name, spec, _ in members(entries, argv[2], label, sources):
                print("%s=%s" % (name, spec))
        else:
            want = len(members(entries, argv[2], label, sources))
            ours = len(packages(sources))
            count, problems = verify(entries, argv[2], sys.stdin.read(), label,
                                     sources)
            print("%s members: %d (%d capsules + %d from source + conary)"
                  % (GROUP_NAME, count, want - ours - 1, ours))
            for p in problems:
                sys.stderr.write("%s\n" % p)
            return 1 if problems or count != want else 0
        return 0
    if cmd == "sources" and len(argv) == 2:
        with open(argv[1]) as fh:
            for name, _, _ in read_image_sources(fh.read()):
                if name != LEFT_OUT:
                    print("%s=%s" % (name, SOURCE_LABEL))
        return 0
    if cmd == "conary" and len(argv) in (2, 3):
        versions = label_conary_versions(sys.stdin.read(), argv[1])
        print(pick_conary_version(versions, argv[2] if len(argv) == 3
                                  else None))
        return 0
    if cmd == "plan" and len(argv) == 3:
        print(plan(argv[1], sys.stdin.read(), argv[2]))
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
