#!/usr/bin/env python3
"""Read-only admission; delete old generations only after a verified save.

The single standard writer counts every generation, ref and legacy entry,
plus candidate and packaging headroom inside a 10 GB repository cap.
Workflow concurrency excludes overlapping runs; inventory must be readable.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

try:
    from . import bootstrap_cache, cache
except ImportError:
    try:
        from scripts import bootstrap_cache, cache
    except ImportError:
        import bootstrap_cache, cache

# Admit against the packers' caps, then check the live repository budget separately.
PROFILE = cache.PROFILE
PREFIX = PROFILE['cache_prefix']
SLOTS = {PREFIX['tc']: cache.LIMITS['toolchain'], PREFIX['tb']: bootstrap_cache.LIMIT,
         PREFIX['cc']: cache.LIMITS['ccache'], PREFIX['dl']: cache.LIMITS['dl']}
PREFIXES = sorted(SLOTS, key=len, reverse=True)
BUDGET = 10_000_000_000
HEADROOM = 64 * 1024 * 1024


API_TIMEOUT = 30


class InventoryChanged(ValueError):
    """A cache snapshot is inconsistent or still shows a deleted ID."""


def readback(check):
    # Share one retry budget for pagination drift and stale IDs. Never re-delete.
    def snapshot():
        entries = inv()
        check(entries)
        return entries

    for delay in (2, 4):
        try:
            return snapshot()
        except InventoryChanged:
            time.sleep(delay)
    return snapshot()


def delete_cache(cache_id):
    try:
        subprocess.run(['gh', 'cache', 'delete', str(cache_id)], check=True, timeout=API_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        # The server may have applied the deletion before the client failed.
        raise ValueError(f'unconfirmed deletion of cache {cache_id}: {exc}') from exc


def inv():
    raw = subprocess.check_output(['gh', 'api', '--paginate', '--slurp',
                                  'repos/{owner}/{repo}/actions/caches?per_page=100'], text=True, timeout=API_TIMEOUT)
    pages = json.loads(raw)
    if not isinstance(pages, list) or not pages:
        raise ValueError('missing cache inventory pages')
    entries = []
    seen = set()
    total = None
    for page in pages:
        if (not isinstance(page, dict) or type(page.get('total_count')) is not int
                or page['total_count'] < 0 or not isinstance(page.get('actions_caches'), list)):
            raise ValueError('invalid cache inventory page')
        if total is not None and page['total_count'] != total:
            raise InventoryChanged('cache inventory changed during pagination')
        total = page['total_count']
        for e in page['actions_caches']:
            if (type(e['id']) is not int or e['id'] <= 0 or type(e['size_in_bytes']) is not int
                    or e['size_in_bytes'] < 0 or e['id'] in seen
                    or not isinstance(e['key'], str) or not e['key'].strip()
                    or not isinstance(e['ref'], str) or not e['ref'].strip()):
                raise ValueError('invalid or duplicate cache inventory entry')
            seen.add(e['id'])
            entries.append(e)
    if len(entries) != total:
        raise InventoryChanged('incomplete cache inventory')
    return entries


def owner(key):
    # Retired toolchain keys share the standard prefix; charge as legacy,
    # never restore/save/prune them as standard generations.
    if any(key.startswith(prefix) for prefix in PROFILE.get('retired_cache_prefix', [])):
        return None
    return next((p for p in PREFIXES if key.startswith(p)), None)


def warn(message):
    print('::warning::Cache safety: ' + str(message).replace('\n', ' '))


def validate(prefix, key):
    if prefix not in SLOTS or owner(key) != prefix or key == prefix:
        raise ValueError('cache key ownership mismatch')
    ref = os.environ['GITHUB_REF']
    if not ref.startswith('refs/heads/'):
        raise ValueError('cache writes require a current branch ref')
    return ref


def admit(prefix, archive, key):
    ok = False
    try:
        ref = validate(prefix, key)
        path = Path(archive)
        if path.is_symlink() or not path.is_file():
            raise ValueError('replacement archive missing or linked')
        size = path.stat().st_size
        if size == 0:
            raise ValueError('replacement archive empty')
        if size > SLOTS[prefix]:
            raise ValueError(f'{prefix}: archive exceeds per-entry cap ({size} > {SLOTS[prefix]} bytes)')
        entries = inv()
        if any(e['key'] == key and e['ref'] == ref for e in entries):
            raise ValueError('candidate key already exists on the current ref')
        used = sum(e['size_in_bytes'] for e in entries)
        # Include wrapper tar/compression expansion and metadata, not just the
        # inner gzip. Never subtract an old generation before it is deleted.
        reserve = size + max(HEADROOM, (size + 99) // 100)
        ok = used + reserve <= BUDGET
        print(f'cache budget: inventory={used} candidate+margin={reserve} cap={BUDGET}')
        if not ok:
            warn('repository budget exceeded; retaining old caches')
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        warn(f'admission denied; retaining old caches: {exc}')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
        if ok:
            # Bind cleanup to the complete pre-save inventory, not timestamps.
            ids = json.dumps(sorted(e['id'] for e in entries), separators=(',', ':'))
            f.write('before-ids=' + ids + '\n')
        f.write('save=' + str(ok).lower() + '\n')
    return ok


def saved_id(entries, keep, ref, before_ids):
    matches = [e for e in entries if e['key'] == keep and e['ref'] == ref
               and e['id'] not in before_ids]
    # Versions can share a key. Do not guess which one the action saved.
    if len(matches) > 1:
        raise ValueError('cache retention readback failed: ambiguous saved key on the current ref')
    if matches and matches[0]['size_in_bytes'] > 0:
        return matches[0]['id']
    return None


def cleanup(prefix, keep, before):
    deleted = []
    attempted = False
    try:
        ref = validate(prefix, keep)
        before_ids = json.loads(before)
        if not isinstance(before_ids, list) or any(type(i) is not int or i <= 0 for i in before_ids):
            raise ValueError('invalid admission cache IDs')
        before_ids = set(before_ids)
        # Only retry a complete inventory whose upload is not yet visible.
        for delay in (0, 2, 4):
            if delay:
                time.sleep(delay)
            entries = inv()
            confirmed = saved_id(entries, keep, ref, before_ids)
            if confirmed:
                break
        else:
            raise ValueError('no new positive-size cache ID for the saved key and branch')
        # Only prune IDs seen before the save; a later writer may share this tier.
        owned = {e['id'] for e in entries if owner(e['key']) == prefix}
        old = [e['id'] for e in entries if e['id'] in before_ids and e['id'] in owned
               and e['ref'] == ref and e['key'] != keep]
        if not old:
            print('cache cleanup verified: removed 0 old generations; new/protected retained')
            return True
        protected = owned.difference(old)
        for cache_id in old:
            attempted = True
            delete_cache(cache_id)
            deleted.append(cache_id)

        def check_cleanup(after):
            remaining = {e['id'] for e in after}
            if confirmed != saved_id(after, keep, ref, before_ids) or not protected <= remaining:
                raise ValueError('new/protected cache retention readback failed')
            if not remaining.isdisjoint(deleted):
                raise InventoryChanged('old generation deletion not confirmed')

        readback(check_cleanup)
        print(f'cache cleanup verified: removed {len(deleted)} old generations; new/protected retained')
        return True
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        state = ('no further deletion; already deleted IDs=' + repr(deleted)
                 if attempted else 'retaining old caches')
        warn(f'cleanup unverified; {state}: {exc}')
        return False


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == 'admit':
        admit(*sys.argv[2:])
    elif len(sys.argv) == 5 and sys.argv[1] == 'cleanup':
        # Admission denial is read-only and may continue to a smaller tier.
        # An attempted upload must be confirmed before later admissions.
        sys.exit(0 if cleanup(*sys.argv[2:]) else 1)
    else:
        sys.exit('usage: cache_helper.py admit PREFIX ARCHIVE KEY | cleanup PREFIX KEY BEFORE_IDS')
