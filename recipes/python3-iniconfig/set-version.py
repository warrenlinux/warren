"""Warren: put a fixed version where upstream's build takes it from git.

  python3 -I set-version.py DIRECTORY VERSION PACKAGE

DIRECTORY has pyproject.toml, PACKAGE is the Python package below it that gets
the file _version.py.
"""
import re
import sys

directory, version, package = sys.argv[1:]
path = directory + "/pyproject.toml"
with open(path, encoding="utf-8") as f:
    text = f.read()
text, count = re.subn(r'^dynamic = \[\s*"version",?\s*\]',
                      'version = "%s"' % version, text, flags=re.M)
if count != 1:
    sys.exit("set-version: %d places for the version in %s" % (count, path))
with open(path, "w", encoding="utf-8") as f:
    f.write(text)
numbers = tuple(int(n) for n in version.split("."))
with open("%s/%s/_version.py" % (directory, package), "w", encoding="utf-8") as f:
    f.write("__version__ = version = %r\n" % version)
    f.write("__version_tuple__ = version_tuple = %r\n" % (numbers,))
    f.write("__commit_id__ = commit_id = None\n")
