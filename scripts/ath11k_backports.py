#!/usr/bin/env python3
"""Install the reviewed ath11k patches after the native mac80211 chain."""
from hashlib import sha256
from pathlib import Path
import re
import sys

PATCH_DIR = Path(__file__).with_name('ath11k-patches')
PAYLOAD = ('990-rxdma-page-frag-24254.patch', '991-mesh-amsdu-26866.patch',
           '992-unique-sta-addr-25520.patch', '993-ce-rx-kmalloc-24713.patch',
           '994-lazy-monitor-27480.patch', '995-low-memory-rings-27483.patch')
SOURCE_HASH = '6ec76a4cb0988b5382b2fc5053610a56ada90b8ef6a5a4f2807cd433badb9454'
LEGACY_CHAIN_HASH = 'e4abdec9a759a297021a8d17a9f7b46e92081481d9d263482c757db4b3cf4fc3'
ATH11K_CHAIN_HASH = 'f0210d86b22bce778f2d3141c64be238b51154932c9fe83fc080cf870c38873f'
PREDECESSORS = ('build', 'subsys', 'ath', 'ath5k', 'ath9k', 'ath10k')
# Match complete predecessor chains to their native release, not to core HEAD.
PREDECESSOR_HASHES = {
    '15': {'09d119705b4e52b920cd3336ae92b3420c0afdbb335326b311bbb9dbbb9a26af'},  # 73bc086
    '20': {'d557723a86314daa774f42c0ee30af9e02cad5a0f3ce98fef42646dff7139e63',  # aea2f22
           'd8b8273b7c406c6b1b860495f3f7503352843ae0a42ad9fc89d77b9a776e1c8c'},  # 3fa0682
    '22': {'2fa74776f003e481bd18c53302b18369b79f5d4b6b3f6446c8229f9445d6d41b'},  # db4c177
    '24': {'f3c04fb94353daad8d0b0d8fd0054a38ec1b29c2a21722cfc47a742e309a4aec'},  # 717aa63
}
# Native release -> (local release, native ath11k chain), including repeat installs.
RELEASES = {
    '15': ('18', LEGACY_CHAIN_HASH),
    '20': ('21', LEGACY_CHAIN_HASH),
    '22': ('23', ATH11K_CHAIN_HASH),
    '24': ('26', ATH11K_CHAIN_HASH),
}


def assignments(text, key):
    # Count qualified/reassigned fields as well, even though only the exact
    # reviewed assignments below are allowed.
    return re.findall(rf'^[ \t]*(?:(?:override|export|unexport|private)[ \t]+)*'
                      rf'{key}[ \t]*(?:[:+?!]?=|::=|:::=)[^\n]*', text, re.M)


def chain_hash(paths):
    digest = sha256()
    for path in sorted(paths):
        digest.update(path.name.encode() + b'\0' + sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def check_predecessors(recipe, text, release):
    blocks = re.findall(r'^define Build/Patch\n(.*?)^endef$', text, re.M | re.S)
    prefix = ('\t$(if $(QUILT),rm -rf $(PKG_BUILD_DIR)/patches; mkdir -p $(PKG_BUILD_DIR)/patches)\n'
              + ''.join(f'\t$(call PatchDir,$(PKG_BUILD_DIR),$(PATCH_DIR)/{group},{group}/)\n'
                        for group in (*PREDECESSORS, 'ath11k')))
    error = 'unreviewed ath11k predecessor chain; check native Build/Patch order and replay'
    if len(blocks) != 1 or not blocks[0].startswith(prefix):
        raise ValueError(error)
    digest = sha256()
    for group in PREDECESSORS:
        directory = recipe / 'patches' / group
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError(error)
        paths = list(directory.iterdir())
        if any(p.is_symlink() or not p.is_file() or p.suffix != '.patch' for p in paths):
            raise ValueError(error)
        digest.update(group.encode() + b'\0' + bytes.fromhex(chain_hash(paths)))
    if digest.hexdigest() not in PREDECESSOR_HASHES[release]:
        raise ValueError(error)


def prepare(root):
    recipe = Path(root) / 'package/kernel/mac80211'
    makefile = recipe / 'Makefile'
    text = makefile.read_text()
    for key, value in (('PKG_SOURCE_VERSION', '7.2'), ('PKG_HASH', SOURCE_HASH)):
        if assignments(text, key) != [f'{key}:={value}']:
            raise ValueError('unreviewed ath11k source; review all backports')
    release = assignments(text, 'PKG_RELEASE')
    directory = recipe / 'patches/ath11k'
    upstream = []
    installed = set()
    payload = {name: (PATCH_DIR / name).read_bytes() for name in PAYLOAD}
    if not all(payload.values()):
        raise ValueError('empty ath11k backport')
    for path in directory.iterdir():
        if path.is_symlink() or not path.is_file() or path.suffix != '.patch':
            raise ValueError('unreviewed ath11k patch directory entry: ' + path.name)
        if path.name in payload:
            if path.read_bytes() != payload[path.name]:
                raise ValueError('conflicting ath11k patch: ' + path.name)
            installed.add(path.name)
        else:
            upstream.append(path)
    if installed and installed != set(PAYLOAD):
        raise ValueError('unreviewed ath11k package release or partial backport')
    for old, (local, expected_chain) in RELEASES.items():
        if release == [f'PKG_RELEASE:={local if installed else old}']:
            break
    else:
        raise ValueError('unreviewed ath11k package release or partial backport')
    if chain_hash(upstream) != expected_chain:
        raise ValueError('unreviewed ath11k patch chain; check upstream absorption and replay')
    check_predecessors(recipe, text, old)
    if installed:
        return
    for name, content in payload.items():
        with (directory / name).open('xb') as dest:
            dest.write(content)
    makefile.write_text(re.sub(rf'^{re.escape(release[0])}$', f'PKG_RELEASE:={local}', text, count=1, flags=re.M))


if __name__ == '__main__':
    try:
        prepare(sys.argv[1])
    except (IndexError, OSError, ValueError) as error:
        sys.exit(f'ERROR: ath11k backports: {error}')
