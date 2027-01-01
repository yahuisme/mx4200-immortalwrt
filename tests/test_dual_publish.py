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
from release_inventory_fixture import GRAPHQL_API, GRAPHQL_STUB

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
LIST_RELEASES = GRAPHQL_API
STUB = r'''#!/usr/bin/env python3
import hashlib, json, os, subprocess, sys, time
from pathlib import Path
from urllib.parse import unquote
''' + GRAPHQL_STUB + r'''
root = Path(os.environ['STUB_ROOT']); a = sys.argv[1:]; mode = os.environ.get('CASE', 'fresh')
endpoint = 'repos/fixture/repo/releases/'
old_tag = os.environ['FIXTURE_OLD_MX4200']
release_ids = json.loads(os.environ['FIXTURE_RELEASE_IDS'])
tags = json.loads(os.environ['FIXTURE_TAGS'])
def draft_url(group):
    return f'https://github.com/fixture/repo/releases/tag/untagged-{release_ids[group]}'

def ref_response(status, data):
    if a[2:]:
        print(f'HTTP/2.0 {status}\nContent-Type: application/json\r\n\r\n', end='')
    print(json.dumps(data))

def remote_tag_sha(tag):
    result = subprocess.run([os.environ['FIXTURE_GIT'], '--git-dir', 'remote.git',
                             'rev-parse', '--verify', '--quiet', 'refs/tags/' + tag],
                            capture_output=True, text=True)
    assert result.returncode in (0, 1), result.stderr
    return result.stdout.strip()

assert os.environ['GH_TOKEN'] == 'fixture-release-token'
with (root/'calls').open('a') as stream: stream.write(json.dumps(a)+'\n')
if a[0] == 'api' and a[1].endswith('/git/ref/heads/main'):
    count = int((root/'checked').read_text())+1 if (root/'checked').exists() else 1
    (root/'checked').write_text(str(count))
    if mode == 'error' or (count >= 6 and mode == 'recheck-error') or (count == 8 and mode == 'tag-main-error'):
        sys.exit(17)
    if mode == 'empty': sys.exit(0)
    if mode == 'malformed': print('null'); sys.exit(0)
    stale = (mode == 'stale' or (count >= 6 and mode == 'advance')
             or (count >= 3 and mode == 'between-groups')
             or (count >= 9 and mode == 'between-deletions')
             or (count >= 8 and mode == 'before-tag-delete'))
    print('b'*40 if stale else os.environ['GITHUB_SHA']); sys.exit(0)
if a[:2] == ['release', 'create']:
    second = a[2].startswith('MX4300-ImmortalWrt-')
    if mode == 'late-extra' and not second:
        (root/'firmware/mx4300-homewrk/extra.itb').write_bytes(b'not preflighted')
    (root/(a[2] + '.md')).write_bytes(Path(a[a.index('--notes-file') + 1]).read_bytes())
    assets = []
    for i, filename in enumerate(a[3:a.index('--target')], 1):
        p = Path(filename)
        if mode == ('second-changed-at-upload' if second else 'changed-at-upload') and i == 1:
            p.write_bytes(b'x' * p.stat().st_size)
        payload = p.read_bytes()
        assets.append(dict(id=(100 if second else 0) + i, name=p.name, size=len(payload),
                           state='uploaded', digest='sha256:' + hashlib.sha256(payload).hexdigest()))
        (root/f'asset-{assets[-1]["id"]}').write_bytes(payload)
        if mode == 'local-unavailable-after-upload': p.unlink()
    (root/(a[2] + '.json')).write_text(json.dumps(assets))
    group = 'mx4300-homewrk' if second else 'mx4200'
    assert '--draft' in a and '--verify-tag' in a
    if 'FIXTURE_GIT' in os.environ:
        assert remote_tag_sha(a[2]) == os.environ['GITHUB_SHA']
    print(draft_url(group).replace('fixture/repo', 'fixture/other')
          if second and mode == 'draft-foreign-url' else draft_url(group))
    sys.exit(19 if mode == 'create-error' or (second and mode == 'second-create-error') else 0)
new_ids = {str(id): group for group, id in release_ids.items()}
if a[0] == 'api' and '/releases/tags/' in a[1]:
    slug = unquote(a[1].rsplit('/', 1)[1])
    draft_read = slug.startswith('untagged-')
    if draft_read:
        group = new_ids[slug.removeprefix('untagged-')]
        tag = tags[group]
        if mode == 'draft-lag' and not (root/'lag').exists():
            (root/'lag').touch()
            ref_response('404 Not Found', {'message': 'Not Found'})
            sys.exit(1)
    else:
        tag = slug
        group = 'mx4300-homewrk' if tag.startswith('MX4300-ImmortalWrt-') else 'mx4200'
        assert (root/f'public-{group}').exists()
    if mode == 'verify-error' or (group == 'mx4300-homewrk' and mode == 'second-verify-error'): sys.exit(23)
    assets = json.loads((root/(tag + '.json')).read_text())
    if mode == 'readback': sys.exit(8)
    if mode == 'bad-json': print('{'); sys.exit(0)
    if mode == 'missing': assets.pop()
    if mode == 'peer-lost-public-asset' and group == 'mx4200' and not draft_read and (root/'public-mx4300-homewrk').exists():
        assets.pop()
    if mode == 'extra': assets.append(dict(name='metadata.json'))
    if mode == 'name': assets[0]['name'] = 'unexpected.bin'
    if mode == 'duplicate': assets[0] = assets[1]
    if mode == 'size': assets[0]['size'] += 1
    if mode == 'state': assets[0]['state'] = 'new'
    if mode == 'digest': assets[0]['digest'] = 'sha256:wrong'
    if mode in ('no-digest', 'download-corrupt', 'download-failed', 'download-stalled'):
        for asset in assets: asset.pop('digest')
    if group == 'mx4200' and mode in ('replace-draft-download', 'replace-public-download'):
        assets[0].pop('digest')
        if (root/'replaced').exists(): assets[0]['id'] = 2_000
    release_id = release_ids[group]
    if not draft_read and mode == 'public-replacement': release_id += 1000
    url = draft_url(group)
    if draft_read and group == 'mx4300-homewrk':
        if mode == 'draft-url-replaced': url += '-replacement'
        if mode == 'draft-string-id': release_id = str(release_id)
        if mode == 'draft-reused-id': release_id = release_ids['mx4200']
    if draft_read: (root/f'draft-{group}').touch()
    ref_response('200 OK', dict(id=release_id, tag_name='wrong' if mode == 'tag' else tag,
                          name='wrong' if mode in ('title', 'title-error') or (group == 'mx4300-homewrk' and mode == (
                              'draft-title' if draft_read else 'public-title')) else tag,
                          html_url=url, body='wrong' if mode == ('draft-notes' if draft_read else 'public-notes')
                          else (root/(tag + '.md')).read_text(),
                          target_commitish=os.environ['GITHUB_SHA'], draft=draft_read and mode != 'draft',
                          prerelease=mode == 'prerelease', assets=assets)); sys.exit(0)
if a[:3] == ['api', '--method', 'PATCH']:
    group = new_ids[a[3][len(endpoint):]]
    assert a[3].startswith(endpoint) and a[4:] == [
        '-F', 'draft=false', '-f', 'make_latest=' + str(group == 'mx4200').lower(), '--silent']
    assert (root/f'draft-{group}').exists() and not (root/f'public-{group}').exists()
    if mode == 'patch-error': sys.exit(17)
    (root/f'public-{group}').touch()
    sys.exit(17 if mode == 'patch-lost' else 0)
if a[:4] == ['api', '--method', 'POST', 'repos/fixture/repo/git/refs']:
    # Job 142565029817: new-ref POST failed after both exact GETs returned 404.
    print('unexpected end of JSON input', file=sys.stderr)
    sys.exit(1)
if a[0] == 'api' and '/git/ref/tags/' in a[1]:
    if a[2:] == ['--jq', '.object.sha']:
        tag = a[1].split('/git/ref/tags/')[1]
        if tag == old_tag and mode == 'old-bad-ref': print('0'*39); sys.exit(0)
        print(hashlib.sha1(tag.encode()).hexdigest())
        sys.exit(31 if tag == old_tag and mode in ('old-ref-error', 'post-list-peer-replaced-no-ref',
                                                  'post-id-renamed-no-ref') else 0)
    tag = a[1].split('/git/ref/tags/')[1]
    assert a[2:] in ([], ['--include'])
    if mode in ('tag-ref','tag-ref-error'): sys.exit(29)
    if a[2:] and mode in ('ref-policy-error', 'ref-malformed'):
        status = {'ref-policy-error': '403 Forbidden', 'ref-malformed': '200 OK'}[mode]
        ref_response(status, None if mode == 'ref-malformed' else {'message': 'Not Found'})
        sys.exit(int(mode != 'ref-malformed'))
    annotated = mode in ('annotated', 'wrong-annotated-peer')
    mismatch = mode in ('tag-error', 'tag-sha') or (mode == 'wrong-lightweight-peer' and tag.startswith('MX4300'))
    if mode == 'peer-rebound-during-upload' and tag == tags['mx4300-homewrk'] and (root/(tag + '.json')).exists():
        mismatch = True
    if annotated:
        sha = ('c' if mode == 'annotated' or tag.startswith('MX4300') else 'd') * 40
    elif mismatch:
        sha = 'b' * 40
    elif 'FIXTURE_GIT' in os.environ:
        sha = remote_tag_sha(tag)
        if sha and tag == tags['mx4300-homewrk']:
            if mode == 'created-forbidden':
                ref_response('403 Forbidden', {'message': 'Not Found'})
                sys.exit(1)
            if mode == 'created-mismatch':
                sha = 'b' * 40
            stale = root/'stale-read'
            if mode == 'created-invisible' or (mode in ('pair-lag', 'peer-lag') and not stale.exists()):
                stale.touch()
                sha = ''
        if mode == 'existing-lost' and tag == tags['mx4200'] and remote_tag_sha(tags['mx4300-homewrk']):
            sha = ''
        if not sha:
            ref_response('404 Not Found', {'message': 'Not Found'})
            print('gh: Not Found (HTTP 404)', file=sys.stderr)
            sys.exit(1)
    else:
        sha = os.environ['GITHUB_SHA']
    ref_response('200 OK', dict(ref='refs/tags/' + tag, object=dict(type='tag' if annotated else 'commit', sha=sha)))
    sys.exit(0)
if a[0] == 'api' and '/git/tags/' in a[1]:
    sha = 'b'*40 if mode == 'wrong-annotated-peer' and a[1].endswith('/' + 'c'*40) else os.environ['GITHUB_SHA']
    print(json.dumps(dict(object=dict(type='commit', sha=sha)))); sys.exit(0)
if a[0] == 'api' and '/releases/assets/' in a[1]:
    assert a[2:] == ['-H','Accept: application/octet-stream']
    asset_id = int(a[1].rsplit('/', 1)[-1])
    sys.stdout.buffer.write(b'wrong content' if mode == 'download-corrupt' else (root/f'asset-{asset_id}').read_bytes())
    if mode == 'replace-draft-download' or (mode == 'replace-public-download' and (root/'public-mx4200').exists()):
        (root/'asset-2000').write_bytes((root/f'asset-{asset_id}').read_bytes())
        (root/'replaced').touch()
    if mode == 'download-stalled':
        sys.stdout.buffer.flush()
        (root/'started-asset-stream').touch()
        time.sleep(4)
    sys.exit(8 if mode == 'download-failed' else 0)
if a == REST_API and mode == 'rest-omits-current':
    pages = json.loads((root/'rows').read_text())
    print(json.dumps([[row for row in pages[0] if row['id'] not in release_ids.values()]]))
    sys.exit(0)
if a == GRAPHQL_API:
    if mode == 'deleted-id-reappears' and (root/'second-id-read').exists():
        pages = json.loads((root/'rows').read_text())
        pages[-1].append(dict(id=2, tag_name='Renamed-old-release', draft=True, prerelease=False, published_at=None))
        print_inventory(pages); sys.exit(0)
    if mode.startswith('pre-delete-') and (root/'old-id-read').exists():
        pages = json.loads((root/'rows').read_text())
        if mode == 'pre-delete-peer-replaced':
            next(row for page in pages for row in page if row['id'] == 100002)['id'] = 100003
        if mode == 'pre-delete-candidate-republished':
            next((row for page in pages for row in page if row['id'] == 2), {})['published_at'] = '2026-11-24T00:01:00Z'
        print_inventory(pages); sys.exit(0)
    if (root/'last-deleted').exists() and (root/'last-deleted').read_text() == '2':
        if mode == 'post-list-error': print_inventory_file(root/'rows'); sys.exit(17)
        if mode == 'post-list-malformed': print('{'); sys.exit(0)
        pages = json.loads((root/'rows').read_text())
        if mode == 'post-list-invalid-page': pages.append([])
        if mode == 'post-list-invalid-row': pages[-1][-1] = dict(tag_name='Other')
        if mode in ('post-list-peer-replaced', 'post-list-peer-replaced-no-ref'):
            next(row for page in pages for row in page if row['id'] == 100002)['id'] = 100003
        if mode == 'post-list-same-count-drift':
            marker = root/'first-post-list'
            if marker.exists():
                pages[0][0] = dict(id=1000000, tag_name=old_tag, draft=True, prerelease=False, published_at=None)
            marker.touch()
        print_inventory(pages); sys.exit(0)
    print_inventory_file(root/'rows'); sys.exit(1 if mode == 'list' else 0)
if a[0] == 'api' and a[1].startswith(endpoint) and a[1][len(endpoint):].isdigit():
    assert len(a) == 2
    release_id = int(a[1][len(endpoint):])
    row = next(row for page in json.loads((root/'rows').read_text()) for row in page if row['id'] == release_id)
    if release_id == 4: (root/'second-id-read').touch()
    if row['tag_name'] == old_tag:
        (root/'old-id-read').touch()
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
    if release_id == 2 and mode.startswith('post-id-'):
        # Simulate an inconsistent read after successful DELETE. The still-listed
        # ID is on the final page, even when its tag no longer fits either group.
        rows.append(dict(removed, tag_name=removed['tag_name'] if mode == 'post-id-same-tag'
                         else 'Renamed-old-release'))
    (root/'rows').write_text(json.dumps([rows[i:i+100] for i in range(0, len(rows), 100)]))
    (root/'last-deleted').write_text(str(release_id))
    sys.exit(0)
if a[:2] == ['release','delete']:
    if mode in ('old-replaced', 'old-replaced-after-read') and a[2] == old_tag:
        (root/'deleted-replacement').write_text(a[2])
raise SystemExit('unexpected gh invocation: '+repr(a))
'''
GIT_STUB = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
with (Path(os.environ['STUB_ROOT'])/'calls').open('a') as stream:
    stream.write(json.dumps(['git', *sys.argv[1:]])+'\n')
assert sys.argv[1] == 'push'
if '--atomic' in sys.argv:
    git = os.environ['FIXTURE_GIT']
    if os.environ['CASE'] == 'ref-create-race':
        tag = json.loads(os.environ['FIXTURE_TAGS'])['mx4300-homewrk']
        subprocess.run([git, '--git-dir', 'remote.git', 'update-ref', 'refs/tags/' + tag,
                        os.environ['FIXTURE_COMPETING_SHA']], check=True)
    os.execv(git, [git, *sys.argv[1:]])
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
            or (call[:2] == ['git', 'push'] and ('--delete' in call or '-d' in call
                or any(arg.startswith(':') for arg in call[2:]))))


def publishes(call):
    return call[:3] == ['api', '--method', 'PATCH'] or (
        call[:2] == ['release', 'create'] and '--draft' not in call)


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



def official_record(data=b'fixture image', *, version='25.12.2'):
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
        (directory/'release-notes.md').write_text('fixture notes')
        position = len(rows) + 1
        rows.extend([row(tag, position), row(OLD_MX4200 if group == 'mx4200' else OLD_MX4300, position + 1)])
    record = base/'build-record'
    record.mkdir()
    official = base/'official-homewrk'
    official.mkdir()
    evidence = json.dumps(official_record())
    (official/'official-initramfs.json').write_text(evidence)
    (record/'official-initramfs.json').write_text(evidence)
    images = [dict(name=p.name, size=p.stat().st_size,
                   digest='sha256:' + hashlib.sha256(p.read_bytes()).hexdigest())
              for p in (base/'firmware').glob('*/*') if p.suffix in ('.bin', '.ubi')]
    config = record/'final.config'
    config.write_text('CONFIG_PACKAGE_curl=y\n')
    config_hash = hashlib.sha256(config.read_bytes()).hexdigest()
    (record/'build.json').write_text(json.dumps(dict(images=images, source=dict(sha='a'*40),
        config=dict(path='final.config', digest='sha256:' + config_hash))))
    metadata = record/'targets/qualcommax/ipq807x/profiles.json'
    metadata.parent.mkdir(parents=True)
    metadata.write_text(json.dumps(dict(target='qualcommax/ipq807x', version_number='SNAPSHOT', version_code='r123-aaaaaaaaaa', profiles={
        board: dict(images=[dict(name=row['name'], size=row['size'],
                                 sha256=row['digest'].removeprefix('sha256:'),
                                 type='factory' if '-factory.' in row['name'] else 'sysupgrade',
                                 filesystem='squashfs')
                            for row in images if '-' + board + '-' in row['name']])
        for group in profile['release_groups'].values() for board in group['profiles']
    })))
    (base/'staged-native.txt').write_text('a'*40 + '\n' + config_hash + '  final.config\n' +
        hashlib.sha256(metadata.read_bytes()).hexdigest() + '  openwrt_bin/targets/qualcommax/ipq807x/profiles.json\n')

    return [rows]


def replay(base, pages, mode='fresh', *, sha='a'*40, git_env=None):
    for name, stub in [('gh', STUB), ('git', GIT_STUB)]:
        (base/name).write_text(stub); (base/name).chmod(0o755)
    if mode == 'download-stalled':
        # Keep GitHub stubbed; use the real timeout and a shorter test budget.
        timeout = shutil.which('timeout')
        assert timeout is not None
        (base/'timeout').write_text(f'#!/bin/bash\nexec "{timeout}" "$1" 0.5s "${{@:3}}"\n')
        (base/'timeout').chmod(0o755)
    (base/'rows').write_text(json.dumps(pages))
    # Skip wall-clock backoff only in the verifier. Keep the real download timeout.
    (base / 'sitecustomize.py').write_text(
        'import sys, time\n'
        'if sys.argv[0].endswith("/verify_release.py"):\n'
        '    sleep = time.sleep\n'
        '    def record(delay):\n'
        '        if sys._getframe(1).f_globals.get("__name__") != "__main__": return sleep(delay)\n'
        '        print("fixture backoff:", delay, file=sys.stderr)\n'
        '    time.sleep = record\n')
    pythonpath = str(base) + os.pathsep + os.environ.get('PYTHONPATH', '')
    result = subprocess.run(['bash','-e','-c',step('Publish firmware and prune releases')['run']],
        cwd=base, env=dict(os.environ, PATH=str(base)+':'+os.environ['PATH'], STUB_ROOT=str(base),
                          PYTHONPATH=pythonpath,
                          CASE=mode, GITHUB_SHA=sha, GITHUB_REPOSITORY='fixture/repo', GH_TOKEN='fixture-release-token',
                          RUNNER_TEMP=str(base),
                          FIXTURE_RELEASE_IDS=json.dumps(RELEASE_IDS), FIXTURE_OLD_MX4200=OLD_MX4200,
                          FIXTURE_TAGS=json.dumps({g: d + TAG_SUFFIX for g, d in GROUPS.items()}), **(git_env or {})),
        text=True, capture_output=True)
    calls = [json.loads(line) for line in (base/'calls').read_text().splitlines()]
    return result, calls


class DualPublicationTests(unittest.TestCase):
    def test_rest_list_omitting_verified_publications_does_not_block_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            result, calls = replay(base, staged_fixture(base), 'rest-omits-current')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(filter(is_delete, calls)), paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)), result.stderr)

    def test_delayed_draft_and_lost_publish_response(self):
        for mode in ('draft-lag', 'patch-lost', 'patch-error'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                result, calls = replay(base, staged_fixture(base), mode)
                failed = mode == 'patch-error'
                self.assertEqual(result.returncode != 0, failed, result.stderr)
                self.assertEqual(sum(a[:2] == ['release', 'create'] for a in calls), 2)
                self.assertEqual(len(list(filter(publishes, calls))), 1 if failed else 2)
                self.assertEqual(LIST_RELEASES in calls, not failed)

    def test_mismatched_peer_tag_blocks_both_release_creates(self):
        for mode in ('wrong-lightweight-peer', 'wrong-annotated-peer'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                result, calls = replay(base, staged_fixture(base), mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Release tag commit does not match GITHUB_SHA', result.stderr)
                self.assertTrue(any(a[0] == 'api' and a[1] == REF_ENDPOINT + 'MX4300' + TAG_SUFFIX
                                    for a in calls), calls)
                self.assertFalse(any(a[:2] == ['release', 'create'] or is_delete(a) for a in calls), calls)

    def test_absent_refs_are_created_before_drafts_and_conflict_never_moves_ref(self):
        git = shutil.which('git')
        if git is None:
            self.fail('Git is required for the tag-creation regression')
        failures = {'created-invisible': 'Created tag not visible',
                    'created-forbidden': 'Cannot read GitHub object',
                    'created-mismatch': 'Release tag commit does not match',
                    'existing-lost': 'returned non-zero'}
        for mode in ('absent-tags', 'one-absent-tag', 'ref-create-race', 'ref-policy-error', 'ref-malformed',
                     'pair-lag', 'peer-lag', *failures):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                pages = staged_fixture(base)
                def run_git(*args: str) -> str:
                    return subprocess.check_output([git, *args], cwd=base, text=True).strip()
                run_git('init', '-q', '-b', 'main')
                run_git('init', '-q', '--bare', 'remote.git')
                for message in ('competing', 'build'):
                    run_git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                            'commit', '--allow-empty', '-qm', message)
                run_git('remote', 'add', 'origin', str(base/'remote.git'))
                run_git('push', '-q', 'origin', 'HEAD:refs/heads/main')
                sha, competing = run_git('rev-parse', 'HEAD'), run_git('rev-parse', 'HEAD^')
                refs = [f'refs/tags/{device}{TAG_SUFFIX}' for device in GROUPS.values()]
                existing = mode in ('one-absent-tag', 'peer-lag', 'existing-lost')
                if existing:
                    run_git('--git-dir', 'remote.git', 'update-ref', refs[0], sha)
                result, calls = replay(base, pages, mode, sha=sha, git_env={
                    'FIXTURE_GIT': git, 'FIXTURE_COMPETING_SHA': competing,
                })
                published = mode in ('absent-tags', 'one-absent-tag', 'pair-lag', 'peer-lag')
                self.assertEqual(result.returncode == 0, published, result.stderr)
                self.assertFalse(any(a[:3] == ['api', '--method', 'POST'] for a in calls), calls)
                pushes = [a for a in calls if a[:2] == ['git', 'push'] and '--atomic' in a]
                creates = [a for a in calls if a[:2] == ['release', 'create']]
                remote_tags = run_git('--git-dir', 'remote.git', 'for-each-ref',
                                      '--format=%(refname) %(objectname)', 'refs/tags/').splitlines()
                if published or mode in failures or mode == 'ref-create-race':
                    missing = refs[1:] if existing else refs
                    self.assertEqual(pushes, [['git', 'push', '--atomic', '--no-follow-tags',
                                              *(f'--force-with-lease={ref}:' for ref in missing),
                                              'origin', *(f'{sha}:{ref}' for ref in missing)]])
                    self.assertEqual(calls[calls.index(pushes[0]) - 1], MAIN)
                else:
                    self.assertFalse(pushes)
                    self.assertIn('GitHub object', result.stderr)
                if published or mode in failures:
                    self.assertEqual(remote_tags, [f'{ref} {sha}' for ref in refs])
                    end = calls.index(creates[0]) if creates else len(calls)
                    checks = calls[calls.index(pushes[0]) + 1:end]
                    attempts = {'pair-lag': 2, 'peer-lag': 2, 'created-invisible': 5}.get(mode, 1)
                    self.assertEqual(result.stderr.count('fixture backoff:'), attempts - 1)
                    for ref in refs[:1] if mode == 'existing-lost' else refs:
                        read = ['api', REF_ENDPOINT + ref.removeprefix('refs/tags/')]
                        if ref in missing:
                            read.append('--include')
                        self.assertEqual(checks.count(read), attempts, checks)
                if published:
                    self.assertLess(calls.index(pushes[0]), calls.index(creates[0]))
                    self.assertEqual(len(list(filter(publishes, calls))), 2)
                else:
                    if mode in failures:
                        self.assertIn(failures[mode], result.stderr)
                    elif mode == 'ref-create-race':
                        self.assertEqual(remote_tags, [f'{refs[1]} {competing}'])
                        self.assertIn('stale info', result.stderr)
                    else:
                        self.assertEqual(remote_tags, [])
                    self.assertFalse(creates or any(publishes(a) or is_delete(a) for a in calls))

    def test_wrong_or_replaced_draft_blocks_publication_of_both_groups(self):
        for mode, diagnostic in (
            ('peer-rebound-during-upload', 'Release tag commit does not match GITHUB_SHA'),
            ('draft-url-replaced', 'Unexpected release identity/state'),
            ('draft-string-id', 'Unexpected release identity/state'),
            ('draft-title', 'Unexpected release identity/state'),
            ('draft-notes', 'Unexpected release identity/state'),
            ('draft-reused-id', 'Expected distinct draft release IDs'),
            ('draft-foreign-url', 'Unexpected uploaded draft URL'),
            ('second-verify-error', 'Cannot read GitHub object'),
        ):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                result, calls = replay(base, staged_fixture(base), mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(sum(a[:2] == ['release', 'create'] for a in calls), 2)
                self.assertFalse(any(publishes(a) or is_delete(a) for a in calls))
                self.assertIn(diagnostic, result.stderr)

    def test_public_readback_rejects_replacement_id_or_wrong_title(self):
        for mode, writes, diagnostic in (('public-replacement', 1, 'Unexpected release identity/state'),
                                         ('public-title', 2, 'Unexpected release identity/state'),
                                         ('public-notes', 1, 'Unexpected release identity/state'),
                                         ('peer-lost-public-asset', 2, 'Release asset count mismatch')):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                result, calls = replay(base, staged_fixture(base), mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(diagnostic, result.stderr)
                self.assertEqual(len(list(filter(publishes, calls))), writes)
                self.assertFalse(any(map(is_delete, calls)))

    def test_prior_deleted_id_reappearing_stops_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            result, calls = replay(base, staged_fixture(base), 'deleted-id-reappears')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(['api', RELEASE_ENDPOINT + '4'], calls)
            self.assertIn('Deleted Release ID still listed: 2', result.stderr)
            self.assertEqual(list(filter(is_delete, calls)), paired_deletes((2, OLD_MX4200)))

    def test_refresh_reselects_exact_tuple_before_delete(self):
        for mode in ('pre-delete-peer-replaced', 'pre-delete-candidate-republished'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                result, calls = replay(base, staged_fixture(base), mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(['api', RELEASE_ENDPOINT + '2'], calls)
                if mode == 'pre-delete-peer-replaced':
                    self.assertIn('Current publication replaced in inventory', result.stderr)
                    self.assertFalse(any(map(is_delete, calls)), calls)
                else:
                    self.assertIn('no longer eligible', result.stdout)
                    self.assertEqual([a for a in calls if is_delete(a)], paired_deletes((4, OLD_MX4300)))

    def test_readback_uses_preupload_bytes_not_the_current_local_files(self):
        for mode in ('local-unavailable-after-upload', 'changed-at-upload', 'second-changed-at-upload'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                if mode.endswith('changed-at-upload'):
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn('Release asset digest mismatch', result.stderr)
                    self.assertFalse(any(publishes(a) or is_delete(a) for a in calls))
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

    def test_replacement_during_download_stops_publication_or_cleanup(self):
        for mode in ('replace-draft-download', 'replace-public-download'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                result, calls = replay(base, staged_fixture(base), mode)
                self.assertTrue((base/'replaced').exists())
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Release assets changed during verification', result.stderr)
                self.assertEqual(sum(map(publishes, calls)), int(mode == 'replace-public-download'))
                self.assertFalse(any(map(is_delete, calls)))

    def test_streamed_readback_remains_required_without_remote_digest(self):
        for mode in ('no-digest', 'download-corrupt', 'download-failed', 'download-stalled'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                downloads = [a for a in calls if a[0] == 'api' and '/releases/assets/' in a[1]]
                if mode == 'no-digest':
                    self.assertEqual(result.returncode, 0, result.stderr)
                    # Nine assets as drafts and again as public Releases;
                    # the four MX4200 assets are reverified before retention.
                    self.assertEqual(len(downloads), 22)
                    self.assertEqual([a for a in calls if is_delete(a)],
                                     paired_deletes((2, OLD_MX4200), (4, OLD_MX4300)))
                else:
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    if mode == 'download-stalled':
                        self.assertTrue((base/'started-asset-stream').is_file())
                        self.assertIn('Release asset download timed out', result.stderr)
                    else:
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
                self.assertEqual(calls.count(LIST_RELEASES), 4 + int(2 in ids))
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

    def test_bound_metadata_still_uses_native_image_type_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pages = staged_fixture(base)
            path = base / 'build-record/targets/qualcommax/ipq807x/profiles.json'
            old = hashlib.sha256(path.read_bytes()).hexdigest()
            data = json.loads(path.read_text())
            next(iter(data['profiles'].values()))['images'][0]['type'] = 'kernel'
            path.write_text(json.dumps(data))
            proof = base / 'staged-native.txt'
            proof.write_text(proof.read_text().replace(old, hashlib.sha256(path.read_bytes()).hexdigest()))
            result, calls = replay(base, pages)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('invalid native image metadata', result.stderr)
            self.assertEqual(calls, [MAIN])

    def test_collector_inputs_must_match_stage_acceptance(self):
        for fault in ('config', 'profiles', 'source'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                pages = staged_fixture(base)
                directory = base/'build-record'
                path = directory/'build.json'
                record = json.loads(path.read_text())
                if fault == 'config':
                    changed = b'CONFIG_PACKAGE_curl=m\n'
                    (directory/'final.config').write_bytes(changed)
                    record['config']['digest'] = 'sha256:' + hashlib.sha256(changed).hexdigest()
                elif fault == 'profiles':
                    profiles = directory/'targets/qualcommax/ipq807x/profiles.json'
                    metadata = json.loads(profiles.read_text())
                    metadata['version_code'] = 'r123-bbbbbbbbbb'
                    profiles.write_text(json.dumps(metadata))
                else:
                    record['source']['sha'] = 'b'*40
                path.write_text(json.dumps(record))
                result, calls = replay(base, pages)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn('differs from staged', result.stderr)
                self.assertEqual(calls, [MAIN])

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

    def test_coherent_official_record_relabel_blocks_both_publications(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); pages = staged_fixture(base)
            (base/'build-record/official-initramfs.json').write_text(json.dumps(official_record(version='25.12.1')))
            result, calls = replay(base, pages)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('Official build-record copy differs from runner metadata', result.stderr)
            self.assertEqual(calls, [MAIN])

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
                self.assertIn('--verify-tag', call)
                self.assertIn('--draft', call); self.assertIn('--prerelease=false', call)
            public_edits = list(filter(publishes, calls))
            self.assertEqual(len(public_edits), 2)
            first_public = calls.index(public_edits[0])
            for index, (group, device) in enumerate(GROUPS.items()):
                id = RELEASE_IDS[group]
                self.assertEqual(public_edits[index][3:8], [RELEASE_ENDPOINT + str(id), '-F', 'draft=false',
                                                           '-f', 'make_latest=' + str(index == 0).lower()])
                self.assertLess(calls.index(['api', RELEASE_ENDPOINT + 'tags/untagged-' + str(id), '--include']), first_public)
                ref = ['api', REF_ENDPOINT + device + TAG_SUFFIX]
                self.assertLess(calls.index([*ref, '--include']), calls.index(creates[0]))
                self.assertIn(ref, calls[first_public-3:first_public])
            first_delete = next(i for i,a in enumerate(calls) if is_delete(a))
            self.assertGreater(calls.index(LIST_RELEASES), calls.index(public_edits[-1]))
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
            self.assertEqual(calls.count(LIST_RELEASES), 13)
            pairs = list(enumerate((OLD_MX4200, OLD_MX4300, OLD_HOMEWRK, OLD_UNDERSCORE), 1))
            self.assertEqual([a for a in calls if is_delete(a)], paired_deletes(*pairs))
            for release_id, tag in pairs:
                delete_index = calls.index(release_delete(release_id))
                self.assertGreater(delete_index, calls.index(LIST_RELEASES))
                self.assertEqual(calls[delete_index-4:delete_index+5],
                                 [['api', RELEASE_ENDPOINT + str(release_id)], tag_read(tag), LIST_RELEASES, MAIN,
                                  release_delete(release_id), LIST_RELEASES, LIST_RELEASES, MAIN, tag_delete(tag)])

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
                self.assertEqual(calls.count(LIST_RELEASES), 3 if mode == 'delete' else 6)

    def test_fresh_inventory_protects_reused_tag_or_invalid_snapshot(self):
        for mode, diagnostic in (
                ('post-replacement', ''), ('post-draft', ''), ('post-prerelease', ''),
                ('post-list-error', ''), ('post-list-malformed', 'Expecting property name'),
                ('post-list-invalid-page', 'Invalid or incomplete GraphQL Release inventory pagination'),
                ('post-list-invalid-row', 'Invalid Release inventory entry'),
                ('post-list-peer-replaced', 'Current publication replaced in inventory'),
                ('post-list-peer-replaced-no-ref', 'Current publication replaced in inventory')):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                # Any replacement injected by the stub lands on the final page.
                pages = [full_page(pages[0]), [row('Other-final', 3000)]]
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                others = [] if mode.startswith('post-list-') else paired_deletes((4, OLD_MX4300))
                self.assertEqual([a for a in calls if is_delete(a)], [release_delete(2), *others])
                self.assertEqual(calls[calls.index(release_delete(2)) + 1], LIST_RELEASES)
                self.assertIn(f'still uses {OLD_MX4200}; retaining tag' if others else
                              'stopping cleanup for both groups', result.stdout)
                if diagnostic:
                    self.assertIn(diagnostic, result.stderr)

    def test_deleted_id_still_listed_stops_both_groups_and_preserves_refs(self):
        for mode in ('post-id-same-tag', 'post-id-renamed', 'post-id-renamed-no-ref'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                pages = [full_page(pages[0]), [row('Other-final', 3000)]]
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([a for a in calls if is_delete(a)], [release_delete(2)])
                self.assertEqual(calls[-2:], [release_delete(2), LIST_RELEASES])
                self.assertIn('Deleted Release ID still listed: 2', result.stderr)
                self.assertIn('stopping cleanup for both groups', result.stdout)
                if mode.endswith('-no-ref'):
                    self.assertIn(f'Could not read the Git ref for {OLD_MX4200}', result.stdout)

    def test_same_count_post_delete_inventory_drift_keeps_tag_and_stops_both_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); current = staged_fixture(base)
            pages = [full_page([]), current[0]]
            result, calls = replay(base, pages, 'post-list-same-count-drift')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([a for a in calls if is_delete(a)], [release_delete(2)])
            self.assertIn('Release inventory changed before tag deletion', result.stdout)

    def test_main_is_rechecked_after_fresh_inventory_before_tag_deletion(self):
        for mode in ('before-tag-delete', 'tag-main-error'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp); pages = staged_fixture(base)
                result, calls = replay(base, pages, mode)
                self.assertEqual(result.returncode, int(mode == 'tag-main-error'), result.stderr)
                self.assertEqual([a for a in calls if is_delete(a)], [release_delete(2)])
                self.assertEqual(calls[-4:], [release_delete(2), LIST_RELEASES, LIST_RELEASES, MAIN])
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
            for mode in ('missing','empty','symlink','extra','version','timestamp'):
                with self.subTest(group=group, mode=mode), tempfile.TemporaryDirectory() as tmp:
                    base = Path(tmp); pages = staged_fixture(base)
                    directory = base/'firmware'/group
                    image = next(directory.glob('*factory.*'))
                    if mode == 'missing': image.unlink()
                    if mode == 'empty': image.write_bytes(b'')
                    if mode == 'symlink':
                        image.rename(directory/'payload'); image.symlink_to('payload')
                    if mode == 'extra': (directory/'extra.bin').write_bytes(b'x')
                    if mode == 'version':
                        (directory/'version.txt').write_text(device+'-ImmortalWrt-other')
                    if mode == 'timestamp':
                        (directory/'version.txt').write_text(device+'-ImmortalWrt-r123-26.01.02_00.00.00')
                    result, calls = replay(base, pages)
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    if mode == 'timestamp':
                        self.assertIn('Release groups must share revision and timestamp', result.stderr)
                    self.assertFalse(any(a[0] == 'release' for a in calls))
