#!/usr/bin/env python3
"""Keep the latest two chunks of a noisy desktop client's private log."""
import os
import sys
from pathlib import Path


def write_log(stream, path, limit=1024 * 1024):
    while True:
        with path.open("ab") as log:
            remaining = limit - log.tell()
            while remaining > 0:
                data = stream.read1(min(remaining, 65536))
                if not data:
                    return
                log.write(data)
                log.flush()
                remaining -= len(data)
        path.replace(path.with_suffix(".log.1"))


if __name__ == "__main__":
    os.umask(0o077)
    write_log(sys.stdin.buffer, Path(sys.argv[1]))
