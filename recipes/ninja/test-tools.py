#!/usr/bin/python3
# Warren: what ninja's tests use of taskset(1) and script(1), which no build
# root has.  Linked to as `taskset` and `script`; used for the tests only.
#
#   taskset -c CPU COMMAND...       run COMMAND on that CPU
#   script -qfec COMMAND /dev/null  run COMMAND on a terminal, copy its output
#                                   and exit with its status
import os
import pty
import sys

name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
if name == 'taskset' and len(args) > 2 and args[0] == '-c':
    # a CPU this process may use: number 0 may not be one
    os.sched_setaffinity(0, {sorted(os.sched_getaffinity(0))[int(args[1])]})
    os.execvp(args[2], args[2:])
elif name == 'script' and len(args) == 3 and args[0] == '-qfec':
    status = pty.spawn(['bash', '-c', args[1]])
    sys.exit(os.waitstatus_to_exitcode(status))
sys.exit('test-tools.py: not supported: %r' % sys.argv)
