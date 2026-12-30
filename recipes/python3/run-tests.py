# Warren: run Python's test suite and compare what was skipped with a list.  Run
# by the new interpreter in its build directory:
#
#   ./python run-tests.py NOT-RUN-FILE [option of `python -m test`]...
#
# NOT-RUN-FILE has "NAME<TAB>reason" lines ('#' starts a comment): a test file
# that skips itself, or a pattern (*) of such files; "ignore NAME" is one test
# that is not run.  Exit 1 when the tests fail, when a file is skipped that is
# not on the list, and when a line has no reason or fits nothing.
import fnmatch
import re
import subprocess
import sys

SKIPPED = re.compile(r'\[ *\d+/\d+(?:/\d+)?\] (\S+) skipped')


def main(argv):
    with open(argv[1], encoding='utf-8') as f:
        lines = [l.rstrip('\n').split('\t') for l in f
                 if l.strip() and not l.startswith('#')]
    bad = [l[0] for l in lines if len(l) != 2 or not l[1].strip()]
    ignored = [l[0].split()[1] for l in lines if l[0].startswith('ignore ')]
    names = [l[0] for l in lines if not l[0].startswith('ignore ')]
    command = [sys.executable, '-m', 'test', *argv[2:]]
    for name in ignored:
        command += ['-i', name]
    skipped = set()
    with subprocess.Popen(command, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as p:
        for raw in p.stdout:
            line = raw.decode('utf-8', 'backslashreplace')
            sys.stdout.write(line.encode('ascii', 'backslashreplace').decode())
            sys.stdout.flush()
            if m := SKIPPED.search(line):
                skipped.add(m[1])
    for name, reason in (l for l in lines if len(l) == 2):
        print('not run: %s: %s' % (name, reason))
    bad += ['%s (skipped, not on the list)' % s for s in sorted(skipped)
            if not any(fnmatch.fnmatchcase(s, n) for n in names)]
    bad += ['%s (on the list, not skipped)' % n for n in names
            if not fnmatch.filter(skipped, n)]
    for text in bad:
        print('not-run list: ' + text)
    return 1 if bad or p.returncode else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
