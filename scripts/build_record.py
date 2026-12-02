#!/usr/bin/env python3
"""Collect compact build provenance, retaining partial evidence on failure."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

try:
    from .build_profile import load
    from .firmware_images import collect as collect_images
    from .external_packages import (ADVANCED_REBOOT_PACKAGES, ARCH, DEVICE_MANIFESTS,
                                    FORMAL_BOARDS, PACKAGE_ROW, PROXY_KERNEL_PACKAGES,
                                    PROXY_PACKAGE_NAMES, REPOSITORIES)
except ImportError:
    # Also support direct execution and importlib file-based test loaders.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_profile import load
    from firmware_images import collect as collect_images
    from external_packages import (ADVANCED_REBOOT_PACKAGES, ARCH, DEVICE_MANIFESTS,
                                   FORMAL_BOARDS, PACKAGE_ROW, PROXY_KERNEL_PACKAGES,
                                   PROXY_PACKAGE_NAMES, REPOSITORIES)


def validate_external(record):
    """Validate snapshot metadata, not Git identities or APK signatures anew."""
    if (not isinstance(record, dict) or type(record.get('version')) is not int
            or record['version'] != 1 or record.get('architecture') != ARCH):
        raise ValueError('Expected provenance version 1 and architecture ' + ARCH)

    def rows(field, expected):
        values = record.get(field)
        if (not isinstance(values, list) or len(values) != len(expected)
                or any(not isinstance(row, dict) or not isinstance(row.get('name'), str)
                       for row in values)
                or {row['name'] for row in values} != set(expected)):
            raise ValueError('Incomplete or duplicate external ' + field)
        return values

    def sha256(value, label):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', value):
            raise ValueError('Invalid SHA-256: ' + label)

    for row in rows('repositories', REPOSITORIES):
        url = row.get('url')
        if not isinstance(url, str) or any(char.isspace() for char in url):
            raise ValueError('Invalid HTTPS repository URL: ' + row['name'])
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            raise ValueError('Invalid HTTPS repository URL: ' + row['name'])
        for field in ('index_sha256', 'key_sha256'):
            sha256(row.get(field), row['name'] + '/' + field)

    expected = {name: tag for tag, repo in REPOSITORIES.items() for name in repo['packages']}
    for row in rows('packages', expected):
        name, version = row['name'], row.get('version')
        if (not isinstance(version, str) or not version.strip()
                or row.get('arch') not in (ARCH, 'noarch')
                or row.get('repository') != expected[name]):
            raise ValueError('Invalid external package identity: ' + name)
        filename = row.get('filename')
        if (not isinstance(filename, str) or filename != f'{name}-{version}.apk'
                or not re.fullmatch(r'[A-Za-z0-9_.+~\-]+\.apk', filename)):
            raise ValueError('Invalid external APK filename: ' + name)
        sha256(row.get('sha256'), name)
    return record


def validate_device_manifest(data, board, external):
    rows = [PACKAGE_ROW.fullmatch(line) for line in data.decode('ascii').split('\n')[:-1]]
    if not data.endswith(b'\n') or not rows or not all(rows):
        raise ValueError('expected nonempty APK name/version rows')
    names = [row[1] for row in rows]
    if names != sorted(set(names)):
        raise ValueError('expected sorted unique package names')
    actual = ADVANCED_REBOOT_PACKAGES.intersection(names)
    expected = set() if board == 'linksys_homewrk' else ADVANCED_REBOOT_PACKAGES
    if actual != expected:
        raise ValueError('unexpected Advanced Reboot package inventory for this board')
    installed = {row[1]: row[2] for row in rows if row is not None}
    if 'sing-box' in installed or not PROXY_KERNEL_PACKAGES <= installed.keys():
        raise ValueError('unexpected proxy core or missing proxy kernel packages')
    if external is not None and any(installed.get(row['name']) != row['version'] for row in external['packages']
                                    if row['name'] in PROXY_PACKAGE_NAMES):
        raise ValueError('proxy package does not match signed APK provenance')


def collect(source, destination, *, require_device_manifests=False):
    os.umask(0o022)
    source, destination = Path(source), Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    errors, warnings, revisions = [], [], []

    def write(name, data):
        try:
            (destination / name).write_text(data)
        except OSError as exc:
            errors.append(f'Write failed: {name}: {exc}')

    def copy(path, name):
        try:
            if not path.is_file() or not path.stat().st_size:
                errors.append('Missing or empty: ' + str(path))
                return
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        except OSError as exc:
            errors.append(f'Copy failed: {path}: {exc}')

    def revision(label, path):
        try:
            top = subprocess.check_output(['git', '-C', str(path), 'rev-parse', '--show-toplevel'], text=True).rstrip('\n')
            if Path(top) != path.resolve():
                raise ValueError('not a separate Git checkout')
            sha = subprocess.check_output(['git', '-C', str(path), 'rev-parse', '--verify', 'HEAD'], text=True).strip()
            url = subprocess.check_output(['git', '-C', str(path), 'remote', 'get-url', 'origin'], text=True).strip()
            if not re.fullmatch(r'[0-9a-f]{40}', sha) or not url:
                raise ValueError('invalid revision')
            revisions.append(dict(name=label, url=url, sha=sha))
        except (OSError, ValueError, subprocess.CalledProcessError):
            errors.append('Git revision unavailable: ' + label)

    try:
        profile = load(Path(__file__).resolve().parents[1] / 'user/default')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        profile = None
        errors.append('Build profile unavailable: ' + str(exc))
    try:
        inventory = subprocess.check_output(
            ['dpkg-query', '-W', '-f=${Package}\t${Architecture}\t${Version}\n'], text=True)
        if not inventory.strip():
            errors.append('Empty container package inventory')
        write('dpkg-packages.tsv', '\n'.join(sorted(inventory.splitlines())) + '\n')
    except (OSError, subprocess.CalledProcessError) as exc:
        errors.append(f'Container package inventory failed: {exc}')

    revision('source', source)
    feeds = {p.name for p in (source / 'feeds').glob('*') if (p / '.git').exists()}
    # The configured inventory must not shrink when one checkout loses .git.
    # feeds.conf overrides the default, just as it does for scripts/feeds.
    feed_config = source / 'feeds.conf'
    if not feed_config.exists():
        feed_config = source / 'feeds.conf.default'
    if feed_config.exists():
        try:
            feeds.update(re.findall(r'^\s*src-git(?:-full)?\s+([\w-]+)\s+',
                                    feed_config.read_text(), re.M))
        except OSError as exc:
            errors.append(f'Feed configuration unavailable: {exc}')
    if not feeds:
        errors.append('No Git feed revisions')
    for name in sorted(feeds):
        feed = source / 'feeds' / name
        # Without this guard Git can silently return the parent source identity.
        if not (feed / '.git').exists():
            errors.append('Git revision unavailable: feed/' + name)
        else:
            revision('feed/' + name, feed)
    copy(source / '.config', 'final.config')
    provenance = source / '.external-packages/provenance.json'
    copy(provenance, 'external-packages.json')
    for name in ('feeds.conf', 'feeds.conf.default'):
        if (source / name).is_file():
            copy(source / name, name)
    external = None
    try:
        external = validate_external(json.loads(provenance.read_text()))
    except (OSError, ValueError) as exc:
        errors.append('External package provenance invalid: ' + str(exc))
    if (source / '.custom-revisions.tsv').exists() or (source / '.custom-revisions.tsv').is_symlink():
        errors.append('Unexpected custom package provenance; proxy packages must use signed official APKs')
    write('revisions.json', json.dumps(revisions, indent=2) + '\n')

    targets = source / 'bin/targets'
    entries = []
    manifests_record = dict(common=[], devices={})
    if profile:
        directory = targets / profile['target']
        manifests = sorted(directory.glob('*.manifest'))
        if not manifests:
            errors.append('No package manifest')
        for path in manifests + [directory / 'profiles.json']:
            copy(path, str(Path('targets') / path.relative_to(targets)))
        # Native Image/Manifest reads TARGET_DIR_ORIG, not the installed device roots.
        manifests_record['common'] = [str(Path('targets') / p.relative_to(targets)) for p in manifests]
        try:
            entries = collect_images(targets, profile)
        except (OSError, ValueError) as exc:
            errors.append('Firmware images invalid: ' + str(exc))
        capture = source / DEVICE_MANIFESTS
        if require_device_manifests or capture.exists() or capture.is_symlink():
            groups = profile.get('release_groups', {}).values()
            board_images = {board: {name for name in group['images']
                                    if '-' + board + '-squashfs-' in name}
                            for group in groups for board in group['profiles']}
            if set(board_images) != set(FORMAL_BOARDS) or any(len(names) != 2 for names in board_images.values()):
                errors.append('Device manifest boards do not match the formal image contract')
            if capture.is_symlink() or (capture.exists() and not capture.is_dir()):
                errors.append('Invalid device manifest directory: ' + str(capture))
            else:
                for path in sorted(capture.glob('*.manifest')):
                    if path.stem not in FORMAL_BOARDS:
                        errors.append('Unexpected device manifest: ' + path.name)
                for board in FORMAL_BOARDS:
                    path = capture / (board + '.manifest')
                    try:
                        if path.is_symlink() or not path.is_file():
                            if not path.is_symlink() and not path.exists():
                                errors.append('Missing device manifest: ' + board)
                                continue
                            raise ValueError('expected a regular, non-symlink file')
                        data = path.read_bytes()
                        validate_device_manifest(data, board, external)
                        archived = Path('device-manifests') / path.name
                        (destination / archived).parent.mkdir(parents=True, exist_ok=True)
                        (destination / archived).write_bytes(data)
                        manifests_record['devices'][board] = dict(
                            path=str(archived), digest='sha256:' + hashlib.sha256(data).hexdigest(),
                            images=[entry for entry in entries if entry['name'] in board_images.get(board, ())])
                    except (OSError, ValueError) as exc:
                        errors.append(f'Invalid device manifest: {board}: {exc}')
    write('sha256sums', ''.join(f"{e['digest'].removeprefix('sha256:')}  {profile['target']}/{e['name']}\n" for e in entries) if profile else '')

    environment = {}
    try:
        environment = dict(line.split('=', 1) for line in (destination / 'environment.txt').read_text().splitlines())
    except (OSError, ValueError):
        warnings.append('Runner environment record unavailable or malformed')
    def env(key, variable):
        return environment.get(key) or os.environ.get(variable)
    recipe = {key: env(key, var) for key, var in (
        ('repository', 'GITHUB_REPOSITORY'), ('workflow_sha', 'GITHUB_SHA'),
        ('run_id', 'GITHUB_RUN_ID'), ('run_attempt', 'GITHUB_RUN_ATTEMPT'))}
    builder = {key: env(key, var) for key, var in (
        ('runner_os', 'RUNNER_OS'), ('runner_arch', 'RUNNER_ARCH'),
        ('image_id', 'IMAGE_ID'), ('builder_fingerprint', 'BUILDER_FINGERPRINT'))}
    if not all(recipe.values()) or not all(builder.values()):
        warnings.append('Incomplete optional recipe/builder identity')
    config = None
    try:
        with (source / '.config').open('rb') as stream:
            config = dict(path='final.config', digest='sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest())
    except OSError:
        pass  # The missing/copy diagnostic was recorded above.
    record = dict(version=1, recipe=recipe, source=next((r for r in revisions if r['name'] == 'source'), None),
                  feeds=[r for r in revisions if r['name'].startswith('feed/')],
                  custom_sources=[], external_packages=external,
                  builder=builder, config=config, images=entries, package_manifests=manifests_record)
    if profile:
        record.update(system=profile['system'], device=profile['device'], target=profile['target'])
    write('build.json', json.dumps(record, indent=2) + '\n')
    write('diagnostics.json', json.dumps(dict(errors=errors, warnings=warnings), indent=2) + '\n')
    for path in [destination, *destination.rglob('*')]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() else 0o644)
    if errors:
        raise SystemExit('; '.join(errors))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('destination')
    parser.add_argument('--require-device-manifests', action='store_true')
    collect(**vars(parser.parse_args()))
