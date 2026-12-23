#!/usr/bin/env python3
"""Reject unavailable device defaults and lost explicit requests after defconfig."""
from pathlib import Path
import re
import sys


FORBIDDEN_PACKAGES = ('usteer', 'luci-app-usteer', 'luci-i18n-usteer-zh-cn')


def config_values(text, source):
    values = {}
    for match in re.finditer(r'^CONFIG_([^=\s]+)=(.*)$|^# CONFIG_(\S+) is not set$', text, re.M):
        symbol, value, unset = match.groups()
        if unset:
            symbol, value = unset, 'n'
        if symbol in values:
            raise ValueError(f'duplicate {source} config symbol: {symbol}')
        values[symbol] = value
    return values


def check(config, packageinfo, requested=""):
    values = config_values(config, 'final')
    selections = config_values(requested, 'requested')
    forbidden = [package for package in FORBIDDEN_PACKAGES
                 if values.get('PACKAGE_' + package) in ('y', 'm')]
    if forbidden:
        raise ValueError('forbidden packages selected: ' + ', '.join(forbidden))
    defaults = sorted(key.removeprefix('MODULE_DEFAULT_') for key, value in values.items()
                      if key.startswith('MODULE_DEFAULT_') and value == 'y')
    if not defaults:
        raise ValueError('no enabled MODULE_DEFAULT packages; expected per-device defconfig')
    selected = {key.removeprefix('PACKAGE_') for key, value in values.items()
                if key.startswith('PACKAGE_') and value in ('y', 'm')}
    # Match scripts/metadata.pm: @ marks a virtual name, not part of it.
    # Scan only headers and stop once every default has a selected provider.
    missing = set(defaults) - selected
    active = False
    for field in re.finditer(r'^(Package|Provides): (.*)$', packageinfo, re.M):
        if not missing:
            break
        if field[1] == 'Package':
            active = field[2].strip() in selected
        elif active:
            missing.difference_update(name.removeprefix('@') for name in field[2].split())
    if missing:
        raise ValueError('unavailable device default packages: ' + ', '.join(sorted(missing)))

    for symbol, wanted in selections.items():
        # Kconfig represents false both as an unset comment and as absence.
        actual = values.get(symbol, 'n' if wanted == 'n' else '<unset>')
        if actual != wanted:
            kind = 'package' if symbol.startswith('PACKAGE_') else 'config'
            name = symbol.removeprefix('PACKAGE_')
            raise ValueError(f'explicit {kind} selection mismatch: {name} wanted {wanted}, got {actual}')
    return defaults


if __name__ == '__main__':
    try:
        defaults = check(Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text(),
                         Path(sys.argv[3]).read_text())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(f'Verified {len(defaults)} device default packages are selected (y/m)')
