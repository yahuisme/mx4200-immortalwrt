#!/usr/bin/env python3
"""Freeze the official stable release and its HomeWRK initramfs metadata."""
import argparse
import json
from pathlib import Path

from official_initramfs import resolve


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('record', type=Path)
    args = parser.parse_args()
    record = resolve()
    args.record.write_text(json.dumps(record, indent=2) + '\n')
    print('v' + record['version'])


if __name__ == '__main__':
    main()
