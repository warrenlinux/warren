#!/usr/bin/env python3
"""Build order of the packages in core-packages.toml.

  build_order.py [FILE]            -> the packages in build order, in steps: a
                                      package needs only packages of earlier
                                      steps, so one step can be built in any
                                      order
  build_order.py --missing [FILE]  -> NAME TAB kind, one per requirement that
                                      no recipe builds: "write" for a package
                                      of the file without recipes/NAME, else
                                      the label its Fedora capsule is on

A requirement is a name in ``tools``, ``libraries`` or ``tests``: another
package of the file, or a Fedora capsule listed under ``[capsule.NAME]``.
Any other name is an error, and so is a cycle: the message prints it.  The way
out is a ``[[break]]`` entry, which builds a package twice, the first time
without one requirement.  The programs of ``[base]`` are in every chroot and do
not order anything.
"""
import os
import sys
import tomllib

KINDS = ("tools", "libraries", "tests")
GROUPS = ("library", "tool", "login", "python", "system", "warren",
          "build-tool", "toolchain")
FIRST = " (first build)"
HERE = os.path.dirname(os.path.abspath(__file__))
# packages whose recipe has the name of the binary package
RECIPES = {"zlib-ng": "zlib-ng-compat", "ninja-build": "ninja",
           "python3.15": "python3",
           "python-pycryptodomex": "python3-pycryptodomex",
           "PyYAML": "python3-pyyaml", "Cython": "python3-cython",
           "pytest": "python3-pytest", "pyelftools": "python3-pyelftools",
           **{"python-" + n: "python3-" + n for n in (
               "charset-normalizer", "configobj", "flit-core", "idna",
               "iniconfig", "installer", "jinja2", "jsonpatch", "jsonpointer",
               "markupsafe", "oauthlib", "packaging", "pluggy", "pygments",
               "requests", "setuptools", "urllib3")}}


class SurveyError(ValueError):
    pass


def check(data):
    """Raise SurveyError for a field or a name the file does not explain."""
    packages, capsules = data["package"], data.get("capsule", {})
    both = sorted(set(packages) & set(capsules))
    if both:
        raise SurveyError("both a package and a capsule: %s" % ", ".join(both))
    for name, package in packages.items():
        if package.get("group") not in GROUPS:
            raise SurveyError("%s: unknown group %r"
                              % (name, package.get("group")))
        for field in ("version", "license"):
            if not package.get(field):
                raise SurveyError("%s: no %s" % (name, field))
        if package.get("planned", True) is not True:
            raise SurveyError("%s: planned is true or absent" % name)
        if not package.get("source") and package["group"] != "warren":
            raise SurveyError("%s: no source" % name)
        for need in needs(package):
            if need not in packages and need not in capsules:
                raise SurveyError("%s needs %s, which is neither a package "
                                  "nor a capsule of the file" % (name, need))
    for name, capsule in capsules.items():
        if not capsule.get("why") or not capsule.get("label"):
            raise SurveyError("capsule %s: no why or label" % name)


def needs(package):
    return [need for kind in KINDS for need in package.get(kind, ())]


def graph(data):
    """{package: set of packages built before it}, breaks applied."""
    packages = data["package"]
    edges = {name: {n for n in needs(package) if n in packages}
             for name, package in packages.items()}
    for entry in data.get("break", ()):
        name, without = entry.get("package"), entry.get("without")
        if not entry.get("why"):
            raise SurveyError("break of %s: no why" % name)
        if without not in edges.get(name, ()):
            raise SurveyError("break: %s does not need %s" % (name, without))
        first = name + FIRST
        edges.setdefault(first, set(edges[name]))
        edges[first].discard(without)
    # what the left-out requirement needs, directly or not, uses the first build
    for entry in data.get("break", ()):
        name, first = entry["package"], entry["package"] + FIRST
        for other in _below(edges, entry["without"]):
            if other != name and name in edges[other]:
                edges[other].remove(name)
                edges[other].add(first)
        edges[name].add(first)
    return edges


def _below(edges, start):
    """start and everything it needs."""
    seen, todo = set(), [start]
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(edges[name])
    return seen


def find_cycle(edges):
    """The names on one cycle, the first one repeated at the end."""
    name, path = min(edges), []
    while name not in path:
        path.append(name)
        name = min(edges[name])
    return path[path.index(name):] + [name]


def steps(edges):
    """[[names], ...]: each step needs only what earlier steps built."""
    left = {name: set(before) for name, before in edges.items()}
    result = []
    while left:
        ready = sorted(name for name, before in left.items() if not before)
        if not ready:
            raise SurveyError("cycle: %s" % " needs ".join(find_cycle(left)))
        result.append(ready)
        for name in ready:
            del left[name]
        for before in left.values():
            before.difference_update(ready)
    return result


def missing(data, recipes):
    """[(name, kind)] for the requirements that no recipe builds yet."""
    packages, capsules = data["package"], data.get("capsule", {})
    wanted = {n for package in packages.values() for n in needs(package)}
    wanted |= {n for n, p in packages.items() if p["group"] == "build-tool"}
    result = []
    for name in sorted(wanted):
        if name in capsules:
            result.append((name, capsules[name]["label"]))
        elif RECIPES.get(name, name) not in recipes:
            result.append((name, "write"))
    return result


def load(path):
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    check(data)
    return data


def main(argv):
    args = argv[1:]
    show_missing = args[:1] == ["--missing"]
    if show_missing:
        args = args[1:]
    if len(args) > 1 or (args and args[0].startswith("-")):
        print(__doc__, file=sys.stderr)
        return 2
    path = args[0] if args else os.path.join(HERE, "core-packages.toml")
    try:
        data = load(path)
        order = steps(graph(data))
    except (SurveyError, tomllib.TOMLDecodeError) as err:
        print("build_order: %s: %s" % (path, err), file=sys.stderr)
        return 1
    if show_missing:
        for name, kind in missing(data, os.listdir(
                os.path.join(HERE, "recipes"))):
            print("%s\t%s" % (name, kind))
        return 0
    for number, names in enumerate(order, 1):
        print("%2d  %s" % (number, ", ".join(names)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
