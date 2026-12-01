"""Replay real dual publication with a local gh boundary; no remote mutations."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_cache_workflow import ROOT, step

GROUPS = {'mx4200': 'MX4200', 'mx4300-homewrk': 'MX4300'}
RELEASE_IDS = {'mx4200': 100001, 'mx4300-homewrk': 100002}
TAG_SUFFIX = '-ImmortalWrt-r123-26.11.24_00.00.00'
OLD_MX4200 = 'MX4200-ImmortalWrt-25.12.2-r100-26.11.22_00.00.00'
OLD_MX4300 = 'MX4300-ImmortalWrt-r100-26.11.22_00.00.00'
OLD_HOMEWRK = 'MX4300-HomeWRK-ImmortalWrt-25.12.2-r99-26.11.21_00.00.00'
OLD_UNDERSCORE = 'MX4200_ImmortalWrt_v25.12.1_26.11.21-00.00.00_r99'
INITRAMFS = 'immortalwrt-qualcommax-ipq807x-linksys_homewrk-initramfs-uImage.itb'
RELEASE_ENDPOINT = 'repos/fixture/repo/releases/'
REF_ENDPOINT = 'repos/fixture/repo/git/ref/tags/'
MAIN = ['api', 'repos/fixture/repo/git/ref/heads/main', '--jq', '.object.sha']
LIST_RELEASES = ['api', '--paginate', '--slurp', 'repos/fixture/repo/releases?per_page=100']
STUB = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
from pathlib import Path
from urllib.parse import unquote
root = Path(os.environ['STUB_ROOT']); a = sys.argv[1:]; mode = os.environ.get('CASE', 'fresh')
endpoint = 'repos/fixture/repo/releases/'
old_tag = os.environ['FIXTURE_OLD_MX4200']
assert os.environ['GH_TOKEN'] == 'fixture-release-token'
with (root/'calls').open('a') as stream: stream.write(json.dumps(a)+'\n')
if a[0] == 'api' and a[1].endswith('/git/ref/heads/main'):
    count = int((root/'checked').read_text())+1 if (root/'checked').exists() else 1
    (root/'checked').write_text(str(count))
    if mode == 'error' or (count >= 4 and mode == 'recheck-error') or (count == 6 and mode == 'tag-main-error'):
        sys.exit(17)
    if mode == 'empty': sys.exit(0)
    if mode == 'malformed': print('null'); sys.exit(0)
    stale = (mode == 'stale' or (count >= 4 and mode == 'advance')
             or (count >= 3 and mode == 'between-groups')
             or (count >= 7 and mode == 'between-deletions')
             or (count >= 6 and mode == 'before-tag-delete'))
    print('b'*40 if stale else os.environ['GITHUB_SHA']); sys.exit(0)
if a[:2] == ['release', 'create']:
    second = a[2].startswith('MX4300-ImmortalWrt-')
    if mode == 'late-extra' and not second:
        (root/'firmware/mx4300-homewrk/extra.itb').write_bytes(b'not preflighted')
    assets = []
    for i, filename in enumerate(a[3:a.index('--target')], 1):
        p = Path(filename)
        if mode == 'changed-at-upload' and i == 1:
            p.write_bytes(b'x' * p.stat().st_size)
        payload = p.read_bytes()
        assets.append(dict(id=(100 if second else 0) + i, name=p.name, size=len(payload),
                           state='uploaded', digest='sha256:' + hashlib.sha256(payload).hexdigest()))
        (root/f'asset-{assets[-1]["id"]}').write_bytes(payload)
        if mode == 'local-unavailable-after-upload': p.unlink()
    (root/(a[2] + '.json')).write_text(json.dumps(assets))
    sys.exit(19 if mode == 'create-error' or (second and mode == 'second-create-error') else 0)
if a[0] == 'api' and '/releases/tags/' in a[1]:
    tag = unquote(a[1].split('/releases/tags/')[1])
    group = 'mx4300-homewrk' if tag.startswith('MX4300-ImmortalWrt-') else 'mx4200'
    if mode == 'verify-error' or (group == 'mx4300-homewrk' and mode == 'second-verify-error'): sys.exit(23)
    assets = json.loads((root/(tag + '.json')).read_text())
    if mode == 'readback': sys.exit(8)
    if mode == 'bad-json': print('{'); sys.exit(0)
    if mode == 'missing': assets.pop()
    if mode == 'extra': assets.append(dict(name='metadata.json'))
    if mode == 'name': assets[0]['name'] = 'unexpected.bin'
    if mode == 'duplicate': assets[0] = assets[1]
    if mode == 'size': assets[0]['size'] += 1
    if mode == 'state': assets[0]['state'] = 'new'
    if mode == 'digest': assets[0]['digest'] = 'sha256:wrong'
    if mode in ('no-digest', 'download-corrupt', 'download-failed'):
        for asset in assets: asset.pop('digest')
    release_id = json.loads(os.environ['FIXTURE_RELEASE_IDS'])[group]
    print(json.dumps(dict(id=release_id, tag_name='wrong' if mode == 'tag' else tag,
                          name='wrong' if mode in ('title','title-error') else tag,
                          target_commitish=os.environ['GITHUB_SHA'], draft=mode == 'draft',
                          prerelease=mode == 'prerelease', assets=assets))); sys.exit(0)
if a[0] == 'api' and '/git/ref/tags/' in a[1]:
    if a[2:] == ['--jq', '.object.sha']:
        tag = a[1].split('/git/ref/tags/')[1]
        if tag == old_tag and mode == 'old-bad-ref': print('0'*39); sys.exit(0)
        print(hashlib.sha1(tag.encode()).hexdigest())
        sys.exit(31 if tag == old_tag and mode == 'old-ref-error' else 0)
    assert len(a) == 2
    if mode in ('tag-ref','tag-ref-error'): sys.exit(29)
    print(json.dumps(dict(object=dict(type='tag' if mode == 'annotated' else 'commit',
         sha='c'*40 if mode == 'annotated' else 'b'*40 if mode in ('tag-error','tag-sha') else os.environ['GITHUB_SHA'])))); sys.exit(0)
if a[0] == 'api' and '/git/tags/' in a[1]:
    print(json.dumps(dict(object=dict(type='commit',sha=os.environ['GITHUB_SHA'])))); sys.exit(0)
if a[0] == 'api' and '/releases/assets/' in a[1]:
    assert a[2:] == ['-H','Accept: application/octet-stream']
    asset_id = int(a[1].rsplit('/', 1)[-1])
    sys.stdout.buffer.write(b'wrong content' if mode == 'download-corrupt' else (root/f'asset-{asset_id}').read_bytes())
    sys.exit(8 if mode == 'download-failed' else 0)
if a == ['api','--paginate','--slurp','repos/fixture/repo/releases?per_page=100']:
    if (root/'last-deleted').exists() and (root/'last-deleted').read_text() == '2':
        if mode == 'post-list-error': print((root/'rows').read_text()); sys.exit(17)
        if mode == 'post-list-malformed': print('{'); sys.exit(0)
        pages = json.loads((root/'rows').read_text())
        if mode == 'post-list-invalid-page': pages.append([])
        if mode == 'post-list-invalid-row': pages[-1][-1] = dict(tag_name='Other')
        if mode == 'post-list-peer-replaced':
            next(row for page in pages for row in page if row['id'] == 100002)['id'] = 100003
        print(json.dumps(pages)); sys.exit(0)
    print((root/'rows').read_text()); sys.exit(1 if mode == 'list' else 0)
if a[0] == 'api' and a[1].startswith(endpoint) and a[1][len(endpoint):].isdigit():
    assert len(a) == 2
    release_id = int(a[1][len(endpoint):])
    row = next(row for page in json.loads((root/'rows').read_text()) for row in page if row['id'] == release_id)
    if row['tag_name'] == old_tag:
        if mode == 'old-replaced': print('HTTP 404', file=sys.stderr); sys.exit(1)
        if mode == 'old-unavailable': print('HTTP 503', file=sys.stderr); sys.exit(1)
        if mode == 'old-malformed': print('{'); sys.exit(0)
        if mode == 'old-wrong-id': row['id'] += 1000000
        if mode == 'old-string-id': row['id'] = str(row['id'])
        if mode == 'old-tag-changed': row['tag_name'] = row['tag_name'].replace('-r100-', '-r101-')
        if mode == 'old-draft': row['draft'] = True
        if mode == 'old-prerelease': row['prerelease'] = True
        if mode == 'old-bad-state': row.pop('draft')
        if mode == 'old-republished': row['published_at'] = '2026-11-23T00:10:00Z'
        if mode == 'old-missing-publication': row.pop('published_at')
    print(json.dumps(row)); sys.exit(0)
if a[:3] == ['api', '--method', 'DELETE'] and a[3].startswith(endpoint):
    assert len(a) == 4 and a[3][len(endpoint):].isdigit()
    release_id = int(a[3][len(endpoint):])
    # In this fixture the old Release is gone at DELETE, and its former tag
    # now denotes a different Release with a different numeric ID.
    if mode in ('old-replaced', 'old-replaced-after-read'):
        if release_id == 1000000: (root/'deleted-replacement').write_text(str(release_id))
        if release_id == 2: print('HTTP 404', file=sys.stderr); sys.exit(1)
    if mode == 'delete': sys.exit(1)
    rows = [row for page in json.loads((root/'rows').read_text()) for row in page]
    removed = next(row for row in rows if row['id'] == release_id)
    rows.remove(removed)
    if release_id == 2 and mode in ('post-replacement', 'post-draft', 'post-prerelease'):
        rows.append(dict(removed, id=1000000, draft=mode == 'post-draft',
                         prerelease=mode == 'post-prerelease',
                         published_at=None if mode == 'post-draft' else removed['published_at']))
    (root/'rows').write_text(json.dumps([rows[i:i+100] for i in range(0, len(rows), 100)]))
    (root/'last-deleted').write_text(str(release_id))
    sys.exit(0)
if a[:2] == ['release','delete']:
    if mode in ('old-replaced', 'old-replaced-after-read') and a[2] == old_tag:
        (root/'deleted-replacement').write_text(a[2])
raise SystemExit('unexpected gh invocation: '+repr(a))
'''
GIT_STUB = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
with (Path(os.environ['STUB_ROOT'])/'calls').open('a') as stream:
    stream.write(json.dumps(['git', *sys.argv[1:]])+'\n')
assert sys.argv[1] == 'push'
sys.exit(27 if os.environ['CASE'] == 'lease-refused' and 'refs/tags/MX4200-' in sys.argv[-1] else 0)
'''


def release_delete(release_id):
    return ['api', '--method', 'DELETE', RELEASE_ENDPOINT + str(release_id)]


def tag_read(tag):
    return ['api', REF_ENDPOINT + tag, '--jq', '.object.sha']


def tag_delete(tag):
    ref = 'refs/tags/' + tag
    sha = hashlib.sha1(tag.encode()).hexdigest()
    return ['git', 'push', '--no-follow-tags', f'--force-with-lease={ref}:{sha}', 'origin', ':' + ref]


def paired_deletes(*pairs):
    return [call for release_id, tag in pairs for call in (release_delete(release_id), tag_delete(tag))]


def is_delete(call):
    # Include unsafe release-by-tag and Git-ref deletion in negative assertions.
    return (call[:2] == ['release', 'delete'] or call[:3] == ['api', '--method', 'DELETE']
            or call[:2] == ['git', 'push'])


def row(tag, id, **kwargs):
    for group, device in GROUPS.items():
        if tag == device + TAG_SUFFIX:
            id = RELEASE_IDS[group]
            break
    return dict(tag_name=tag, id=id, draft=False, prerelease=False,
                published_at='2026-11-24T00:01:00Z' if tag.endswith(TAG_SUFFIX)
                else '2026-11-23T00:00:00Z') | kwargs


def full_page(rows):
    """Pad a nonfinal API page with unique, unrelated Releases."""
    return [*rows, *(row(f'Unrelated-{i}', 1000 + i) for i in range(100 - len(rows)))]


def profile_fixture(base):
    """Use the production nine-image contract, with harmless local scripts."""
    shutil.copytree(ROOT/'scripts', base/'scripts')
    directory = base/'user/default'
    directory.mkdir(parents=True)
    shutil.copyfile(ROOT/'user/default/build.json', directory/'build.json')



def official_record(data=b'fixture image'):
    version = '25.12.2'
    source = INITRAMFS.replace('immortalwrt-', f'immortalwrt-{version}-', 1)
    return dict(version=version, name=INITRAMFS, source_name=source, target='qualcommax/ipq807x',
                group='mx4300-homewrk', size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                url=f'https://downloads.immortalwrt.org/releases/{version}/targets/qualcommax/ipq807x/{source}')


def staged_fixture(base):
    """Minimal valid stage tree used only at the publication boundary."""
    profile_fixture(base)
    profile = json.loads((ROOT/'user/default/build.json').read_text())
    rows = []
    for group, device in GROUPS.items():
        directory = base/'firmware'/group
        directory.mkdir(parents=True)
        for name in profile['release_groups'][group]['images']:
            (directory/name).write_bytes(b'fixture image')

        tag = device + TAG_SUFFIX
        (directory/'version.txt').write_text(tag)
        (directory/'title.txt').write_text(tag)
        (directory/'release-notes.md').write_text('fixture notes')
        position = len(rows) + 1
        rows.extend([row(tag, position), row(OLD_MX4200 if group == 'mx4200' else OLD_MX4300, position + 1)])
    record = base/'build-record'
    record.mkdir()
    (record/'official-initramfs.json').write_text(json.dumps(official_record()))
    images = [dict(name=p.name, size=p.stat().st_size,
                   digest='sha256:' + hashlib.sha256(p.read_bytes()).hexdigest())
              for p in (base/'firmware').glob('*/*') if p.suffix in ('.bin', '.ubi')]
    (record/'build.json').write_text(json.dumps(dict(images=images)))
    metadata = record/'targets/qualcommax/ipq807x/profiles.json'
    metadata.parent.mkdir(parents=True)
    metadata.write_text(json.dumps(dict(target='qualcommax/ipq807x', version_number='SNAPSHOT', version_code='r123-abcdef', profiles={
        board: dict(images=[dict(name=row['name'], size=row['size'],
                                 sha256=row['digest'].removeprefix('sha256:'),
                                 filesystem='squashfs')
                            for row in images if '-' + board + '-' in row['name']])
        for group in profile['release_groups'].values() for board in group['profiles']
    })))

    return [rows]


def replay(base, pages, mode='fresh'):
    for name, stub in [('gh', STUB), ('git', GIT_STUB)]:
        (base/name).write_text(stub); (base/name).chmod(0o755)
    (base/'rows').write_text(json.dumps(pages))
    result = subprocess.run(['bash','-e','-c',step('Publish firmware and prune releases')['run']],
        cwd=base, env=dict(os.environ, PATH=str(base)+':'+os.environ['PATH'], STUB_ROOT=str(base),
                          CASE=mode, GITHUB_SHA='a'*40, GITHUB_REPOSITORY='fixture/repo', GH_TOKEN='fixture-release-token',
                          FIXTURE_RELEASE_IDS=json.dumps(RELEASE_IDS), FIXTURE_OLD_MX4200=OLD_MX4200),
        text=True, capture_output=True)
    calls = [json.loads(line) for line in (base/'calls').read_text().splitlines()]
    return result, calls


class DualPublicationTests(unittest.TestCase):
    def test_readback_uses_preupload_bytes_not_the_current_local_files(self):
        for mode in ('local-unavailable-after-upload', 'changed-at-upload'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                if mode == 'changed-at-upload':
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn('Release asset digest mismatch', result.stderr)
                    self.assertFalse(any(map(is_delete, calls)))
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual([a for a in calls if is_delete(a)],
                                     paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)))

    def test_upload_uses_frozen_inventory_instead_of_globbing_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); pages = staged_fixture(base)
            result, calls = replay(base, pages, 'late-extra')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((base/'firmware/mx4300-homewrk/extra.itb').is_file())
            creates = [a for a in calls if a[:2] == ['release','create']]
            self.assertEqual(len(creates), 2)
            self.assertNotIn('firmware/mx4300-homewrk/extra.itb', creates[1])
            self.assertEqual([a for a in calls if is_delete(a)], paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)))

    def test_streamed_readback_remains_required_without_remote_digest(self):
        for mode in ('no-digest', 'download-corrupt', 'download-failed'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                downloads = [a for a in calls if a[0] == 'api' and '/releases/assets/' in a[1]]
                if mode == 'no-digest':
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(downloads), 9)
                    self.assertEqual([a for a in calls if is_delete(a)],
                                     paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)))
                else:
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn('Release asset download mismatch', result.stderr)
                    self.assertTrue(downloads)
                    self.assertFalse(any(map(is_delete, calls)))

    def test_old_release_replacement_under_same_tag_is_not_deleted(self):
        for mode, ids, diagnostic in (
                ('old-replaced', [4], 'could not be reverified'),
                ('old-replaced-after-read', [2, 4], 'Failed to delete release')):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse((base/'deleted-replacement').exists(), calls)
                self.assertIn(['api', RELEASE_ENDPOINT + '2'], calls)
                self.assertEqual([a for a in calls if is_delete(a)],
                                 list(map(release_delete, ids)) + [tag_delete(OLD_MX4300)])
                self.assertEqual(calls.count(tag_read(OLD_MX4200)), int(2 in ids))
                self.assertEqual(calls.count(LIST_RELEASES), 2)
                self.assertIn(diagnostic, result.stdout)

    def test_changed_or_unreadable_old_release_is_not_deleted(self):
        for mode in ('old-unavailable', 'old-malformed', 'old-wrong-id', 'old-string-id',
                     'old-tag-changed', 'old-draft', 'old-prerelease', 'old-bad-state',
                     'old-republished', 'old-missing-publication'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(['api', RELEASE_ENDPOINT + '2'], calls)
                self.assertEqual([a for a in calls if is_delete(a)], paired_deletes((4, OLD_MX4300)))
                self.assertNotIn(tag_read(OLD_MX4200), calls)
                self.assertIn(f'{OLD_MX4200} (ID 2) could not be reverified', result.stdout)

    def test_native_images_are_bound_to_collected_build_record_before_publication(self):
        for fault in ('missing-record', 'malformed-record', 'missing-row', 'duplicate-row',
                      'extra-row', 'wrong-size', 'wrong-digest', 'same-size-corrupt',
                      'second-group-same-size-corrupt'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                path = base/'build-record/build.json'
                record = json.loads(path.read_text())
                if fault == 'missing-row': record['images'].pop()
                if fault == 'duplicate-row': record['images'].append(record['images'][0])
                if fault == 'extra-row': record['images'].append(dict(record['images'][0], name='unexpected.bin'))
                if fault == 'wrong-size': record['images'][0]['size'] += 1
                if fault == 'wrong-digest': record['images'][0]['digest'] = 'sha256:' + '0'*64
                path.write_text('{' if fault == 'malformed-record' else json.dumps(record))
                if fault == 'missing-record': path.unlink()
                if fault.endswith('same-size-corrupt'):
                    group = 'mx4300-homewrk' if fault.startswith('second-group-') else 'mx4200'
                    image = next((base/'firmware'/group).glob('*factory.*'))
                    image.write_bytes(b'x' * image.stat().st_size)
                result, calls = replay(base, pages)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any(a[0] == 'release' for a in calls), calls)
                if fault.endswith('same-size-corrupt'):
                    self.assertIn('Staged image differs from build record', result.stderr)

    def test_native_metadata_failures_block_both_publications(self):
        for fault in ('missing', 'malformed', 'wrong-version', 'missing-row', 'duplicate-row',
                      'wrong-size', 'wrong-digest', 'missing-digest'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                pages = staged_fixture(base)
                path = base/'build-record/targets/qualcommax/ipq807x/profiles.json'
                data = json.loads(path.read_text())
                images = next(iter(data['profiles'].values()))['images']
                if fault == 'missing-row': images.pop()
                if fault == 'duplicate-row': images.append(dict(images[0]))
                if fault == 'wrong-size': images[0]['size'] += 1
                if fault == 'wrong-digest': images[0]['sha256'] = '0' * 64
                if fault == 'missing-digest': images[0].pop('sha256')
                if fault == 'wrong-version': data['version_number'] = '25.12.3'
                path.write_text('{' if fault == 'malformed' else json.dumps(data))
                if fault == 'missing': path.unlink()
                result, calls = replay(base, pages)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any(a[0] == 'release' for a in calls))

    def test_native_metadata_digest_mismatch_blocks_both_publications(self):
        for group in GROUPS:
            with self.subTest(group=group), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                pages = staged_fixture(base)
                image = next((base/'firmware'/group).glob('*factory.*'))
                image.write_bytes(b'x' * image.stat().st_size)
                record = base/'build-record/build.json'
                data = json.loads(record.read_text())
                for row in data['images']:
                    if row['name'] == image.name:
                        row['digest'] = 'sha256:' + hashlib.sha256(image.read_bytes()).hexdigest()
                record.write_text(json.dumps(data))
                result, calls = replay(base, pages)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn('Native image differs from profiles metadata', result.stderr)
                self.assertFalse(any(a[0] == 'release' for a in calls))

    def test_official_attachment_failure_blocks_both_publications(self):
        for mode in ('missing', 'empty', 'same-size-corrupt', 'symlink', 'wrong-group'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                image = base/'firmware/mx4300-homewrk'/INITRAMFS
                if mode == 'missing': image.unlink()
                if mode == 'empty': image.write_bytes(b'')
                if mode == 'same-size-corrupt': image.write_bytes(b'x' * image.stat().st_size)
                if mode == 'symlink':
                    image.rename(image.parent/'payload'); image.symlink_to('payload')
                if mode == 'wrong-group': image.rename(base/'firmware/mx4200'/image.name)
                result, calls = replay(base, pages)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any(a[0] == 'release' for a in calls))
                if mode == 'same-size-corrupt':
                    self.assertIn('SHA-256 mismatch', result.stderr)

    def test_official_record_failure_blocks_both_publications(self):
        for fault in ('missing', 'malformed', 'wrong-name', 'wrong-size', 'wrong-digest',
                      'wrong-version', 'wrong-url', 'wrong-group', 'wrong-target'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                evidence = base/'build-record/official-initramfs.json'
                data = json.loads(evidence.read_text())
                if fault == 'wrong-name': data['name'] = 'other.itb'
                if fault == 'wrong-size': data['size'] += 1
                if fault == 'wrong-digest': data['sha256'] = '0'*64
                if fault == 'wrong-version': data['version'] = 'SNAPSHOT'
                if fault == 'wrong-url': data['url'] = 'https://example.invalid/image.itb'
                if fault == 'wrong-group': data['group'] = 'mx4200'
                if fault == 'wrong-target': data['target'] = 'other/target'
                evidence.write_text('{' if fault == 'malformed' else json.dumps(data))
                if fault == 'missing': evidence.unlink()
                result, calls = replay(base, pages)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse(any(a[0] == 'release' for a in calls))

                self.assertNotIn('ModuleNotFoundError', result.stderr)

    def test_unexpected_initramfs_rejected_before_any_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); pages = staged_fixture(base)
            (base/'firmware/mx4300-homewrk/unexpected.itb').write_bytes(b'wrong model')
            result, calls = replay(base, pages)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertFalse(any(a[0] == 'release' for a in calls))

    def test_exact_group_assets_explicit_latest_and_verify_before_any_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); pages = staged_fixture(base)
            for group in GROUPS:
                (base/'firmware'/group/'build.json').write_text('private metadata')
            result, calls = replay(base, pages)
            self.assertEqual(result.returncode, 0, result.stderr)
            creates = [a for a in calls if a[:2] == ['release','create']]
            self.assertEqual(len(creates), 2)
            profile = json.loads((ROOT/'user/default/build.json').read_text())
            for index, (group, device) in enumerate(GROUPS.items()):
                call = creates[index]
                self.assertEqual(call[2], device + TAG_SUFFIX)
                expected = set(profile['release_groups'][group]['images'])

                self.assertEqual({Path(p).name for p in call[3:call.index('--target')]},
                                 expected)
                self.assertEqual(call[call.index('--target')+1], 'a'*40)
                self.assertEqual(call[call.index('--title')+1], call[2])
                self.assertEqual(call[call.index('--notes-file')+1], f'firmware/{group}/release-notes.md')
                self.assertIn('--latest='+('true' if index == 0 else 'false'), call)
                self.assertIn('--draft=false', call); self.assertIn('--prerelease=false', call)
            first_delete = next(i for i,a in enumerate(calls) if is_delete(a))
            for device in GROUPS.values():
                tag = device + TAG_SUFFIX
                self.assertLess(calls.index(['api', RELEASE_ENDPOINT + 'tags/' + tag]), first_delete)
                self.assertLess(calls.index(['api', REF_ENDPOINT + tag]), first_delete)
            self.assertEqual([a for a in calls if is_delete(a)],
                             paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)))

    def test_group_retention_is_disjoint_across_paginated_inventory(self):
        first = full_page([
            row(OLD_MX4200, 1), row(OLD_MX4300, 2), row(OLD_HOMEWRK, 3),
            row(OLD_UNDERSCORE, 4), row('Other-keep', 5),
            row('MX4300-HomeWRK-ImmortalWrt-r97-26.11.20_00.00.00', 6, draft=True, published_at=None),
            row('MX4300-HomeWRK-ImmortalWrt-r98-26.11.20_00.00.00', 7, prerelease=True),
            row('MX4200-ImmortalWrt-r150-26.11.25_00.00.00', 8),
        ])
        pages = [first, [row('MX4200' + TAG_SUFFIX, 9), row('MX4300' + TAG_SUFFIX, 10),
                         row('MX4300-ImmortalWrt-r96-26.11.20_00.00.00', 11, prerelease=True)]]
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); staged_fixture(base)
            result,calls=replay(base,pages)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(calls.count(LIST_RELEASES), 5)
            pairs = list(enumerate((OLD_MX4200, OLD_MX4300, OLD_HOMEWRK, OLD_UNDERSCORE), 1))
            self.assertEqual([a for a in calls if is_delete(a)], paired_deletes(*pairs))
            for release_id, tag in pairs:
                delete_index = calls.index(release_delete(release_id))
                self.assertGreater(delete_index, calls.index(LIST_RELEASES))
                self.assertEqual(calls[delete_index-3:delete_index+4],
                                 [['api', RELEASE_ENDPOINT + str(release_id)], tag_read(tag), MAIN,
                                  release_delete(release_id), LIST_RELEASES, MAIN, tag_delete(tag)])

    def test_missing_current_inventory_protects_both_groups(self):
        for missing in GROUPS:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp); pages=staged_fixture(base)
                pages[0]=[r for r in pages[0] if r['tag_name'] != GROUPS[missing] + TAG_SUFFIX]
                result,calls=replay(base,pages)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertFalse(any(map(is_delete, calls)))
                self.assertIn('retaining both groups', result.stdout)

    def test_main_advance_during_cleanup_stops_remaining_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); pages = staged_fixture(base)
            result, calls = replay(base, pages, 'between-deletions')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('Obsolete build', result.stdout)
            self.assertEqual([a for a in calls if is_delete(a)], paired_deletes((2, OLD_MX4200)))

    def test_ref_probe_failure_preserves_only_the_tag_and_delete_failure_skips_tag_pruning(self):
        for mode in ('old-ref-error', 'old-bad-ref', 'delete'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls.count(tag_read(OLD_MX4200)), 1)
                wanted = [release_delete(2), release_delete(4)]
                if mode != 'delete':
                    wanted.append(tag_delete(OLD_MX4300))
                    self.assertIn(f'Could not read the Git ref for {OLD_MX4200}', result.stdout)
                else:
                    self.assertIn('Failed to delete release', result.stdout)
                self.assertEqual([a for a in calls if is_delete(a)], wanted)
                self.assertEqual(calls.count(LIST_RELEASES), 1 if mode == 'delete' else 2)

    def test_fresh_inventory_protects_reused_tag_or_invalid_snapshot(self):
        for mode, diagnostic in (
                ('post-replacement', ''), ('post-draft', ''), ('post-prerelease', ''),
                ('post-list-error', ''), ('post-list-malformed', 'Expecting property name'),
                ('post-list-invalid-page', 'Inconsistent Release inventory page sizes'),
                ('post-list-invalid-row', 'Invalid Release inventory entry'),
                ('post-list-peer-replaced', 'Current publication replaced in inventory')):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                # Any replacement injected by the stub lands on the final page.
                pages = [full_page(pages[0]), [row('Other-final', 3000)]]
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([a for a in calls if is_delete(a)],
                                 [release_delete(2), *paired_deletes((4, OLD_MX4300))])
                self.assertEqual(calls[calls.index(release_delete(2)) + 1], LIST_RELEASES)
                self.assertIn(f'still uses {OLD_MX4200}; retaining tag', result.stdout)
                if diagnostic:
                    self.assertIn(diagnostic, result.stderr)

    def test_main_is_rechecked_after_fresh_inventory_before_tag_deletion(self):
        for mode in ('before-tag-delete', 'tag-main-error'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, int(mode == 'tag-main-error'), result.stderr)
                self.assertEqual([a for a in calls if is_delete(a)], [release_delete(2)])
                self.assertEqual(calls[-3:], [release_delete(2), LIST_RELEASES, MAIN])
                if mode == 'before-tag-delete':
                    self.assertIn('Obsolete build', result.stdout)

    def test_lease_refusal_warns_and_other_group_can_still_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); pages = staged_fixture(base)
            result, calls = replay(base, pages, 'lease-refused')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f'Failed to delete Git tag {OLD_MX4200} with lease', result.stdout)
            self.assertEqual([a for a in calls if is_delete(a)], paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)))

    def test_second_group_failures_protect_both_release_histories(self):
        for mode in ('second-create-error','second-verify-error','between-groups'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode == 0, mode == 'between-groups', result.stderr)
                self.assertEqual(len([a for a in calls if a[:2] == ['release','create']]),
                                 1 if mode == 'between-groups' else 2)
                self.assertFalse(any(map(is_delete, calls)))

    def test_both_local_sets_preflight_before_any_mutation(self):
        for group, device in GROUPS.items():
            for mode in ('missing','empty','symlink','extra','title','version'):
                with self.subTest(group=group, mode=mode), tempfile.TemporaryDirectory() as tmp:
                    base = Path(tmp); pages = staged_fixture(base)
                    directory = base/'firmware'/group
                    image = next(directory.glob('*factory.*'))
                    if mode == 'missing': image.unlink()
                    if mode == 'empty': image.write_bytes(b'')
                    if mode == 'symlink':
                        image.rename(directory/'payload'); image.symlink_to('payload')
                    if mode == 'extra': (directory/'extra.bin').write_bytes(b'x')
                    if mode == 'title': (directory/'title.txt').write_text('wrong')
                    if mode == 'version':
                        for name in ('version.txt','title.txt'):
                            (directory/name).write_text(device+'-ImmortalWrt-other')
                    result, calls = replay(base, pages)
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertFalse(any(a[0] == 'release' for a in calls))
