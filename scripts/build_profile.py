#!/usr/bin/env python3
"""Load the checked-in build contract shared by CI helpers."""
import json
import os
from pathlib import Path
import re


def load(profile=None):
    # Runner helpers use the checked-out profile, even when DK_PROFILE names
    # a container-only mount. In /cache-scripts that checkout is absent, so
    # container helpers use the explicitly mounted DK_PROFILE instead.
    profile = Path(profile or os.environ.get('DK_PROFILE') or Path(__file__).resolve().parents[1] / 'user/default')
    if not (profile / 'build.json').is_file() and os.environ.get('DK_PROFILE'):
        profile = Path(os.environ['DK_PROFILE'])
    data = json.loads((profile / 'build.json').read_text())
    if (data['system'], data['device'], data['target']) != ('immortalwrt', 'MX4200', 'qualcommax/ipq807x'):
        raise ValueError('unsupported firmware profile')
    prefixes = data['cache_prefix']
    if set(prefixes) != {'tc', 'tb', 'cc', 'dl'} or any(
            not re.fullmatch(kind + r'-v[0-9]+-mx4200-arm64' + ('-' if kind in ('tc', 'tb') else '[.]'), prefix)
            for kind, prefix in prefixes.items()):
        raise ValueError('invalid cache namespaces')
    stem = f"{data['system']}-{data['target'].replace('/', '-')}-linksys_"
    official = stem + 'homewrk-initramfs-uImage.itb'
    if data['external_images'] != [official]:
        raise ValueError('invalid external firmware attachment')
    groups = data['release_groups']
    if set(groups) != {'mx4200', 'mx4300-homewrk'}:
        raise ValueError('invalid release groups')
    names = []
    for key, models in [('mx4200', ('mx4200v1', 'mx4200v2')), ('mx4300-homewrk', ('mx4300', 'homewrk'))]:
        group = groups[key]
        if group['device'] != key.split('-')[0].upper() or group['profiles'] != ['linksys_' + m for m in models]:
            raise ValueError('invalid release device or profiles')
        expected = [stem + model + '-squashfs-' + suffix for model in models
                    for suffix in ('factory.ubi' if model == 'homewrk' else 'factory.bin', 'sysupgrade.bin')]
        if 'homewrk' in models:
            expected.append(official)
        if not isinstance(group['images'], list) or sorted(group['images']) != sorted(expected):
            raise ValueError('release images differ from native profiles')
        names.extend(group['images'])
    if 'images' in data:
        raise ValueError('define images only in release groups')
    return dict(data, images=names)


if __name__ == '__main__':
    profile = load(Path(__file__).resolve().parents[1] / 'user/default')
    for tier, prefix in profile['cache_prefix'].items():
        print(f'MX_{tier.upper()}_PREFIX={prefix}')
