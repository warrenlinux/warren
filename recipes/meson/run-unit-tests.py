#!/usr/bin/python3
# Warren: run Meson's unit tests (unittests/*tests.py) on several processes.
# Upstream spreads them with pytest-xdist, which no label has; on one process
# they take 8 minutes.  Run it in the source directory:
#
#   run-unit-tests.py PROCESSES NOT-RUN-FILE
#
# Every test found is run once, except those of NOT-RUN-FILE ("TEST<TAB>reason"
# lines; "test cases/" is for the project tests), and the counts must add up to the number found.  Exit 1 on a failure,
# an error, an unexpected success, no test at all, or a test in NOT-RUN-FILE that
# does not exist or has no reason.
import multiprocessing
import os
import sys
import unittest

sys.path.insert(0, os.getcwd())
# as upstream's run_unittests.py: before anything imports pathlib
from mesonbuild import _pathlib  # noqa: E402
sys.modules['pathlib'] = _pathlib
os.environ['MESON_UNIT_TEST_BACKEND'] = 'ninja'

TESTS = {}


def collect(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            collect(t)
        else:
            # a class imported by a second module is the same test
            name = t.id()
            TESTS['.'.join(name.split('.')[-2:])] = t


def run(name):
    result = unittest.TestResult()
    result.buffer = True
    # a suite of one: it runs setUpClass and tearDownClass
    unittest.TestSuite([TESTS[name]]).run(result)
    for kind in ('errors', 'failures'):
        bad = getattr(result, kind)
        if bad:
            return name, kind, '\n'.join(text for _, text in bad)
    if result.unexpectedSuccesses:
        return name, 'unexpected successes', ''
    if result.skipped:
        return name, 'skipped', result.skipped[0][1]
    if result.expectedFailures:
        return name, 'expected failures', ''
    return name, 'passed', ''


def main(argv):
    procs = int(argv[1])
    with open(argv[2]) as f:
        lines = [l.rstrip('\n').split('\t') for l in f
                 if l.strip() and not l.startswith(('#', 'test cases/'))]
    not_run = {l[0]: l[1] for l in lines if len(l) == 2 and l[1].strip()}
    loader = unittest.TestLoader()
    collect(loader.discover('unittests', '*tests.py', os.getcwd()))
    if loader.errors:
        print('\n'.join(loader.errors))
        return 1
    if len(not_run) != len(lines) or not set(not_run) <= set(TESTS):
        print('not-run list: bad line, or no such test: %s'
              % ' '.join(sorted(set(not_run) - set(TESTS))))
        return 1
    names = sorted(set(TESTS) - set(not_run))
    for name, reason in sorted(not_run.items()):
        print('not run: %s: needs %s' % (name, reason))
    counts = {'not run': len(not_run)}
    bad = 0
    with multiprocessing.get_context('fork').Pool(procs) as pool:
        for name, kind, text in pool.imap_unordered(run, names):
            counts[kind] = counts.get(kind, 0) + 1
            if kind not in ('passed', 'skipped', 'expected failures'):
                bad += 1
                print('==== %s: %s\n%s' % (kind, name, text))
            elif kind == 'skipped':
                print('skipped: %s: %s' % (name, text))
            sys.stdout.flush()
    print('unit tests: %d found, %s' % (len(TESTS), ', '.join(
        '%d %s' % (n, k) for k, n in sorted(counts.items()))))
    return 1 if bad or not names or sum(counts.values()) != len(TESTS) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
