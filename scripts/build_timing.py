"""Estimate long native time.pl stages without changing make or its output."""
from collections import Counter
import os
from pathlib import Path
import re
import signal
import sys
import time


def timers(proc):
    for path in proc.glob('[0-9]*/cmdline'):
        try:
            with path.open('rb') as stream:
                args = stream.read(512).split(b'\0', 3)
        except OSError:  # Child exited during sampling.
            continue
        if len(args) != 4 or args[0].split(b'/')[-1] != b'perl' or not args[1].endswith(b'/scripts/time.pl'):
            continue
        match = re.fullmatch(rb'time: ([a-zA-Z0-9_./+@-]+/(?:host-)?(?:compile|install))', args[2])
        if match:
            yield match[1].decode('ascii')


if __name__ == '__main__':
    counts = Counter()
    parent = int(sys.argv[1])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        while os.getppid() == parent:
            counts.update(set(timers(Path('/proc'))))
            time.sleep(1)
    finally:
        for name, seconds in counts.most_common(10):
            print(f'Build sample: {name} ~{seconds}s (parallel stages may overlap)')
