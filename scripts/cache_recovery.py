#!/usr/bin/env python3
"""Disposable cache restore boundary; core build and cleanup errors stay fatal."""
import argparse
from pathlib import Path
import shutil
import stat
import subprocess
import tarfile
import gzip
import zlib
import sys
from contextlib import redirect_stdout

try:
    from . import cache_helper
except ImportError:
    import cache_helper

try:
    from . import cache as toolchain, bootstrap_cache as bootstrap
except ImportError:
    import cache as toolchain
    import bootstrap_cache as bootstrap


def clear(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if stat.S_ISDIR(mode):
        shutil.rmtree(path)
    else:
        path.unlink()


def clear_restored(kind, root):
    if kind == 'toolchain':
        for name in ('build_dir', 'staging_dir'):
            clear(root / name)
    elif kind == 'bootstrap':
        bootstrap.clear_host(root)
    else:
        clear(root)
        root.mkdir(parents=True, exist_ok=True)


def prepare_compiler_cache(root):
    def check(path, expected):
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return
        if not expected(mode):
            raise ValueError(f'invalid compiler cache path: {path.relative_to(root)}')

    layout = {'ccache', 'go-build', 'go-host'}
    names = {p.name for p in root.iterdir()}
    ccache = root / 'ccache'
    if not names & layout:
        # Promote the previous flat ccache archive once, before Docker mounts it.
        ccache.mkdir()
        for name in names:
            (root / name).rename(ccache / name)
    elif 'ccache' not in names or names - layout:
        raise ValueError('invalid compiler cache layout: mixed or incomplete generations')
    for name in layout:
        check(root / name, stat.S_ISDIR)
    # ccache reads stats at both bucket depths, even when zeroing counters.
    digits = '0123456789abcdef'
    check(ccache / 'tmp', stat.S_ISDIR)
    for first in digits:
        bucket = ccache / first
        check(bucket, stat.S_ISDIR)
        check(bucket / 'stats', stat.S_ISREG)
        for second in digits:
            check(bucket / second, stat.S_ISDIR)
            check(bucket / second / 'stats', stat.S_ISREG)
    # Reject blocking metadata before ccache, Go or the marker readers run.
    for name in ('ccache/ccache.conf', 'go-build/toolchain', 'go-build/trim.txt', 'go-host/key'):
        check(root / name, stat.S_ISREG)


def extract_rolling(candidate, root):
    # tar can stop at its end marker before the decoder checks the trailer.
    # Drain the same pipe, without extracting a second tar or decoding twice.
    codec = 'zstd' if candidate.suffix == '.zst' else 'gzip'
    with subprocess.Popen([codec, '-dc', '--', str(candidate)], stdout=subprocess.PIPE) as decoder:
        subprocess.run(['tar', '-xf', '-', '-C', str(root)], stdin=decoder.stdout, check=True)
        while decoder.stdout.read(1024 * 1024):
            pass
        if decoder.wait():
            raise ValueError(f'{codec} decoding failed')


def restore(kind, root, archive, expected, restored, outcome):
    exact = kind in ('toolchain', 'bootstrap')
    candidate = archive / (kind + '.tar.gz')
    # Cleanup is outside the archive rejection catch: permissions/programming
    # errors are not corruption and must not permit a contaminated build.
    clear_restored(kind, root)
    state = 'miss' if outcome == 'success' and not restored else 'unknown'
    try:
        if outcome == 'success' and restored and (not exact or restored == expected):
            if kind == 'toolchain':
                candidate = toolchain.toolchain_archive.candidate(archive)
            elif not exact:
                current = archive / (kind + '.tar.zst')
                if current.exists() or current.is_symlink():
                    if candidate.exists() or candidate.is_symlink():
                        raise ValueError(f'ambiguous {kind} cache archives')
                    candidate = current
            if candidate is None:
                raise FileNotFoundError('cache archive not present')
            if not stat.S_ISREG(candidate.lstat().st_mode):
                raise ValueError('nonregular cache archive')
            if exact:
                keyfile = archive / 'key'
                if not stat.S_ISREG(keyfile.lstat().st_mode):
                    raise ValueError('nonregular exact cache metadata')
                with redirect_stdout(sys.stderr):
                    owner = toolchain if kind == 'toolchain' else bootstrap
                    if not owner.restore(root, archive, expected):
                        raise FileNotFoundError('cache archive disappeared before restore')
            else:
                extract_rolling(candidate, root)
                if kind == 'ccache':
                    prepare_compiler_cache(root)
            state = 'hit'
    except (ValueError, EOFError, tarfile.TarError, gzip.BadGzipFile, zlib.error) as exc:
        state = 'rejected'
        print(f'::warning::Cache restore rejected; cold {kind}: {exc}', file=sys.stderr)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        # A missing local input or a generic extraction failure does not
        # establish that the fetched archive is bad.
        print(f'::warning::Cache restore unverified; cold {kind}: {exc}', file=sys.stderr)
    hit = state == 'hit'
    if not hit:
        clear_restored(kind, root)
    # Only extracted data survives restore. Empty the upload bind mount before
    # compilation so old archives neither consume disk nor join a later save.
    archive.mkdir(parents=True, exist_ok=True)
    for path in archive.iterdir():
        clear(path)
    print('hit=' + str(hit).lower())
    print('matched-key=' + (restored if hit else ''))
    print('state=' + state)


def check_save(prefix, key, state):
    """Only a miss with a confirmed vacant current-ref key can seed the cache."""
    ok = False
    if state == 'miss':
        try:
            if prefix not in (cache_helper.PREFIX['tc'], cache_helper.PREFIX['tb']):
                raise ValueError('expected an exact cache tier')
            ref = cache_helper.validate(prefix, key)
            # The action can report a transport error as a miss. Inventory
            # must confirm vacancy, regardless of the listed cache versions.
            if any(e['key'] == key and e['ref'] == ref for e in cache_helper.inv()):
                raise ValueError('exact key still listed after cache miss')
            ok = True
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            with redirect_stdout(sys.stderr):
                cache_helper.warn(f'exact save denied; cold build continues: {exc}')
    elif state == 'rejected':
        # restore@v6 reports the matched key, not the served version, ref or ID.
        # Even a sole current-ref row is ambiguous; leave eviction to maintenance.
        print('::warning::Rejected exact cache cannot be identified; retaining caches and skipping save',
              file=sys.stderr)
    else:
        print('::warning::Exact cache restore unverified; skipping save for this key', file=sys.stderr)
    print('save=' + str(ok).lower())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    unpack = commands.add_parser('restore')
    unpack.add_argument('kind', choices=['ccache', 'dl', 'toolchain', 'bootstrap'])
    unpack.add_argument('root', type=Path)
    unpack.add_argument('archive', type=Path)
    unpack.add_argument('expected')
    unpack.add_argument('--restored', default='')
    unpack.add_argument('--outcome', default='success')
    save = commands.add_parser('check-save')
    save.add_argument('prefix')
    save.add_argument('key')
    save.add_argument('--state', choices=['miss', 'unknown', 'rejected'], required=True)
    args = parser.parse_args()
    if args.mode == 'restore':
        restore(args.kind, args.root, args.archive, args.expected, args.restored, args.outcome)
    else:
        check_save(args.prefix, args.key, args.state)
