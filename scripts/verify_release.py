#!/usr/bin/env python3
"""Bind release tags and verify draft/public release identity and image bytes."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import quote

API_TIMEOUT = 30
ASSET_TIMEOUT = '120s'

try:
    from .build_profile import load
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_profile import load


def expected_release(path, group, tag):
    """Read only the pre-upload proof, not firmware files or remote digests."""
    profile = load(Path(__file__).resolve().parents[1] / 'user/default')
    groups = profile['release_groups']
    inventory = json.loads(Path(path).read_text())
    if not isinstance(inventory, dict) or set(inventory) != set(groups) or group not in groups:
        raise ValueError('Invalid frozen release groups')
    for key, entry in inventory.items():
        assets = entry.get('assets') if isinstance(entry, dict) else None
        if (not isinstance(assets, dict) or set(assets) != set(groups[key]['images'])
                or not isinstance(entry.get('body'), str) or not entry['body'].strip()
                or any(not isinstance(row, dict) or type(row.get('size')) is not int or row['size'] <= 0
                       or not isinstance(row.get('digest'), str)
                       or not re.fullmatch(r'sha256:[0-9a-f]{64}', row['digest']) for row in assets.values())):
            raise ValueError('Invalid frozen release assets or notes: ' + key)
    if inventory[group].get('tag') != tag:
        raise ValueError('Frozen release tag mismatch')
    return inventory[group]


def expected_commit():
    workflow_sha = os.environ.get('GITHUB_SHA', '')
    if not re.fullmatch(r'[0-9a-f]{40}', workflow_sha):
        raise ValueError('GITHUB_SHA must be an explicit full commit SHA')
    return workflow_sha


def lookup(endpoint, allow_missing=False):
    args = ['gh', 'api', endpoint]
    if not allow_missing:
        return json.loads(subprocess.check_output(args, timeout=API_TIMEOUT))
    # Distinguish a confirmed absent ref from transport, auth or API failures.
    # gh --include writes the status line followed by headers and the JSON body.
    response = subprocess.run([*args, '--include'], stdout=subprocess.PIPE, timeout=API_TIMEOUT)
    headers, separator, body = response.stdout.partition(b'\r\n\r\n')
    status = re.fullmatch(rb'HTTP/\d(?:\.\d)? (\d{3})(?: [^\r\n]*)?',
                          headers.splitlines()[0] if headers else b'')
    if separator and status and response.returncode == 1 and status[1] == b'404':
        error = json.loads(body)
        if isinstance(error, dict) and error.get('message') == 'Not Found':
            return None
    if response.returncode or not separator or not status or status[1] != b'200':
        raise ValueError('Cannot read GitHub object: ' + endpoint)
    obj = json.loads(body)
    if not isinstance(obj, dict):
        raise ValueError('Malformed GitHub object: ' + endpoint)
    return obj


def creation_attempts(kind, name):
    # Only continue on a confirmed 404 immediately after creation. Never retry writes.
    for delay in (0, 1, 2, 4, 8):
        if delay:
            print(f'Waiting {delay}s for created {kind}: {name}', file=sys.stderr)
            time.sleep(delay)
        yield
    raise ValueError(f'Created {kind} not visible: {name}')


def verify_tag(tag, repository, workflow_sha, allow_missing=False):
    ref = lookup(f'repos/{repository}/git/ref/tags/{quote(tag, safe="")}', allow_missing)
    if ref is None and allow_missing:
        return False
    if not isinstance(ref, dict) or ref.get('ref') != f'refs/tags/{tag}':
        raise ValueError('Missing or unexpected exact release tag ref: ' + tag)
    target = ref.get('object')
    seen = set()
    # At most ten annotated tag objects; never follow a cycle or a non-tag object.
    for _ in range(11):
        if (not isinstance(target, dict) or not isinstance(target.get('sha'), str)
                or not re.fullmatch(r'[0-9a-f]{40}', target['sha'])):
            raise ValueError('Missing or malformed release tag object')
        sha = target['sha']
        if target.get('type') == 'commit':
            if sha != workflow_sha:
                raise ValueError('Release tag commit does not match GITHUB_SHA: ' + tag)
            return True
        if target.get('type') != 'tag' or sha in seen:
            raise ValueError('Unexpected release tag object type or cycle')
        seen.add(sha)
        if len(seen) > 10:
            raise ValueError('Release tag chain exceeds dereference limit')
        target = json.loads(subprocess.check_output([
            'gh', 'api', f'repos/{repository}/git/tags/{sha}'], timeout=API_TIMEOUT)).get('object')


def verify(tag, inventory, group, *, draft_url=None, expected_id=None):
    frozen = expected_release(inventory, group, tag)
    expected = frozen['assets']
    workflow_sha = expected_commit()
    repository = os.environ['GITHUB_REPOSITORY']
    draft = draft_url is not None
    slug = tag
    if draft:
        prefix = f'https://github.com/{repository}/releases/tag/'
        if not draft_url.startswith(prefix):
            raise ValueError('Unexpected uploaded draft URL: ' + tag)
        slug = draft_url[len(prefix):]
        if slug != tag and not re.fullmatch(r'untagged-[0-9a-f]+', slug):
            raise ValueError('Unexpected uploaded draft URL: ' + tag)

    def read_release(expected_id):
        endpoint = f'repos/{repository}/releases/tags/{quote(slug, safe="")}'
        if draft and expected_id is None:
            for _ in creation_attempts('draft', tag):
                release = lookup(endpoint, allow_missing=True)
                if release is not None:
                    break
        else:
            release = lookup(endpoint)
        release_id = release.get('id')
        if (release.get('tag_name') != tag or release.get('name') != tag
                or release.get('body') != frozen['body']
                or type(release_id) is not int or release_id <= 0
                or (draft and release.get('html_url') != draft_url)
                or (expected_id is not None and release_id != expected_id)
                or release.get('draft') is not draft or release.get('prerelease') is not False):
            raise ValueError('Unexpected release identity/state: ' + tag)
        return release

    release = read_release(expected_id)
    release_id = release['id']
    verify_tag(tag, repository, workflow_sha)
    assets = release['assets']
    if len(assets) != len(expected):
        raise ValueError('Release asset count mismatch')
    if {asset['name'] for asset in assets} != set(expected):
        raise ValueError('Release asset names mismatch')
    for asset in assets:
        name = asset['name']
        row = expected[name]
        if asset['state'] != 'uploaded' or type(asset['size']) is not int or asset['size'] != row['size']:
            raise ValueError('Release asset state/size mismatch: ' + name)
        digest = row['digest']
        if asset.get('digest'):
            if asset['digest'] != digest:
                raise ValueError('Release asset digest mismatch: ' + name)
        else:
            # Older GitHub assets may lack digest metadata. Stream a readback,
            # avoiding another firmware-sized allocation or temporary artifact.
            asset_id = asset.get('id')
            if type(asset_id) is not int or asset_id <= 0:
                raise ValueError('Missing or invalid release asset ID: ' + name)
            # Bound pipe reads as well as wait(); gh may stall before EOF.
            with subprocess.Popen(['timeout', '--kill-after=5s', ASSET_TIMEOUT,
                                   'gh', 'api', f'repos/{repository}/releases/assets/{asset_id}',
                                   '-H', 'Accept: application/octet-stream'], stdout=subprocess.PIPE) as proc:
                assert proc.stdout is not None
                actual = 'sha256:' + hashlib.file_digest(proc.stdout, 'sha256').hexdigest()
                status = proc.wait()
                if status in (124, 137):
                    raise ValueError('Release asset download timed out: ' + name)
                if status or actual != digest:
                    raise ValueError('Release asset download mismatch: ' + name)
    if any(not asset.get('digest') for asset in assets):
        # A download proves the bytes of an ID, not that it is still attached.
        def asset_identity(rows):
            keys = ('id', 'name', 'state', 'size', 'digest', 'updated_at')
            return sorted((tuple(row.get(key) for key in keys) for row in rows), key=lambda row: row[1])

        if asset_identity(read_release(release_id)['assets']) != asset_identity(assets):
            raise ValueError('Release assets changed during verification')
    state = 'draft' if draft else 'published release'
    print(f'Verified {state} {tag} (ID {release_id}): title, notes, tag commit, asset names, sizes and SHA-256', file=sys.stderr)
    return release_id


def main():
    import argparse
    if sys.argv[1:2] in (['--check-tags'], ['--require-tags'], ['--wait-tags']):
        _, mode, *tags = sys.argv
        tags, created = (tags[:2], tags[2:]) if mode == '--wait-tags' else (tags, [])
        if len(tags) != 2 or len(set(tags)) != 2:
            raise ValueError('Expected two distinct production release tags')
        sha, repository = expected_commit(), os.environ['GITHUB_REPOSITORY']
        if mode == '--wait-tags':
            if not created or len(set(created)) != len(created) or not set(created) <= set(tags):
                raise ValueError('Expected the newly created subset of release tags')
            # One shared backoff. Recheck both SHAs, but only new refs may return 404.
            for _ in creation_attempts('tag', ', '.join(created)):
                verified = [verify_tag(tag, repository, sha, tag in created) for tag in tags]
                if all(verified):
                    return
        missing = [tag for tag in tags if not verify_tag(tag, repository, sha, mode == '--check-tags')]
        for tag in missing:
            print(tag)
        return
    parser = argparse.ArgumentParser()
    parser.add_argument('--group', required=True)
    identities = parser.add_mutually_exclusive_group()
    identities.add_argument('--draft-url')
    identities.add_argument('--expected-id', type=int)
    parser.add_argument('tag')
    parser.add_argument('inventory')
    args = parser.parse_args()
    print(verify(args.tag, args.inventory, args.group, draft_url=args.draft_url, expected_id=args.expected_id))


if __name__ == '__main__':
    main()
