#!/usr/bin/env python3
"""Select and revalidate older MX4200/MX4300 Releases by ID."""
from datetime import datetime
import json
import re
import sys

DATE = r'(?P<date>[0-9]{2}\.[0-9]{2}\.[0-9]{2})'
TIME = r'(?P<time>[0-9]{2}\.[0-9]{2}\.[0-9]{2})'
VERSION = r'[0-9]+\.[0-9]+\.[0-9]+'
REV = r'r[1-9][0-9]*'
PATTERNS = (
    re.compile(rf'(?P<series>MX4200|MX4300(?:-HomeWRK)?)'
               rf'-ImmortalWrt-(?:{VERSION}-)?{REV}-{DATE}_{TIME}'),
    re.compile(rf'(?P<series>MX4200)_ImmortalWrt_(?:v?{VERSION}_)?{DATE}-{TIME}(?:_{REV})?'),
    re.compile(rf'(?P<series>MX4200)_ImmortalWrt_v?{VERSION}_{REV}_{DATE}-{TIME}'),
)


def production_tag(tag):
    for pattern in PATTERNS:
        match = pattern.fullmatch(tag)
        if match:
            built = match['date'] + '_' + match['time']
            try:
                datetime.strptime(built, '%y.%m.%d_%H.%M.%S')
            except ValueError:
                return None
            return match['series'].removesuffix('-HomeWRK'), built
    return None


def published_at(row):
    value = row.get('published_at')
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', value):
        raise ValueError('Missing or invalid publication timestamp: ' + row['tag_name'])
    return datetime.fromisoformat(value)


def valid_release(row):
    return (isinstance(row, dict) and type(row.get('id')) is int and row['id'] > 0
            and isinstance(row.get('tag_name'), str) and bool(row['tag_name'])
            and type(row.get('draft')) is bool and type(row.get('prerelease')) is bool)


def select(pages, mx4200, mx4300, mx4200_id, mx4300_id, *deleted_ids):
    if not isinstance(pages, list) or not pages or any(not isinstance(page, list) for page in pages):
        raise ValueError('Invalid Release inventory pages')
    # Match the 100 entries per page in release_inventory.py. A short or empty page
    # can mean the inventory moved while GitHub was paginating it.
    if any(len(page) != 100 for page in pages[:-1]) or not 1 <= len(pages[-1]) <= 100:
        raise ValueError('Inconsistent Release inventory page sizes')
    ids, inventory = set(), {}
    for page in pages:
        for row in page:
            if not valid_release(row):
                raise ValueError('Invalid Release inventory entry')
            tag = row['tag_name']
            if row['id'] in ids or tag in inventory:
                raise ValueError('Duplicate Release ID or tag across pages')
            ids.add(row['id'])
            inventory[tag] = row
    for deleted_id in deleted_ids:
        if deleted_id in ids:
            raise ValueError(f'Deleted Release ID still listed: {deleted_id}')

    current = {}
    for series, tag, verified_id in (('MX4200', mx4200, mx4200_id), ('MX4300', mx4300, mx4300_id)):
        row, parsed = inventory.get(tag), production_tag(tag)
        if row is None or row['draft'] or row['prerelease'] or parsed is None or parsed[0] != series:
            raise ValueError('Current publication missing from inventory: ' + tag)
        if row['id'] != verified_id:
            raise ValueError('Current publication replaced in inventory: ' + tag)
        current[series] = (published_at(row), parsed[1])

    old = []
    for tag, row in inventory.items():
        parsed = production_tag(tag)
        if parsed is None or row['draft'] or row['prerelease']:
            continue
        series, built = parsed
        latest_publication, latest_build = current[series]
        # A newer build may already have published before this one. Equal
        # timestamps also cannot establish a strictly older Release.
        if published_at(row) < latest_publication and built < latest_build:
            old.append((row['id'], tag, row['published_at']))
    return old


def verify_candidate(row, release_id, tag, publication):
    # Exact tag and publication time preserve both strictly-older comparisons
    # made against the verified group's anchor during selection.
    if (not valid_release(row) or row['id'] != release_id or row['tag_name'] != tag
            or row['draft'] or row['prerelease'] or production_tag(tag) is None
            or row.get('published_at') != publication):
        raise ValueError('Release no longer matches retention candidate: ' + tag)
    published_at(row)


def main():
    args = sys.argv[1:]
    try:
        if args[0] == 'verify':
            _, release_id, tag, publication = args
            verify_candidate(json.load(sys.stdin), int(release_id), tag, publication)
        else:
            mx4200, mx4300, mx4200_id, mx4300_id, *after_delete = args
            for release_id, tag, publication in select(json.load(sys.stdin), mx4200, mx4300,
                                                       int(mx4200_id), int(mx4300_id), *map(int, after_delete)):
                print(f'{release_id}\t{tag}\t{publication}')
    except ValueError as error:
        sys.exit(str(error))


if __name__ == '__main__':
    main()
