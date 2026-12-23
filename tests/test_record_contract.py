"""Shared record/publication contract; no network, Docker or compilation."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def external_provenance_fixture():
    """Synthetic metadata only: these hashes/versions do not attest real APKs."""
    packages = {
        'eamonxg': ['luci-theme-aurora', 'luci-app-aurora-config',
                    'luci-i18n-aurora-config-zh-cn'],
    }
    return {
        'version': 1,
        'architecture': 'aarch64_cortex-a53',
        'repositories': [dict(name=name, url='https://openwrt.eamonxg.fun/snapshots/apk',
                              index_sha256='a' * 64,
                              key_sha256='b1ca40fd0362f7975e67d328d20a06e5e33a83bfa397cd3dc66251c05bef9354')
                         for name in packages],
        'packages': [dict(name=name, version='1.0-fixture-r1',
                          arch='noarch',
                          repository=repository, filename=f'{name}-1.0-fixture-r1.apk',
                          sha256='c' * 64)
                     for repository, names in packages.items() for name in names],
    }


def frozen_inventory(base, tag):
    profile = json.loads((ROOT / 'user/default/build.json').read_text())
    payload = b'fixture image'
    entry = dict(size=len(payload), digest='sha256:' + hashlib.sha256(payload).hexdigest())
    path = base / 'inventory.json'
    path.write_text(json.dumps({group: dict(tag=tag, body='notes\n', assets=dict.fromkeys(row['images'], entry))
                                for group, row in profile['release_groups'].items()}))
    return path


CUSTOM_SOURCE = dict(name='custom/yahuisme/packages', url='https://github.com/yahuisme/packages.git',
                     sha='a' * 40)


def write_custom_fixture(base):
    path = base / '.custom-revisions.tsv'
    path.write_text(f"yahuisme/packages\t{CUSTOM_SOURCE['url']}\t{CUSTOM_SOURCE['sha']}\n")
    return path


def write_external_fixture(base):
    path = base / '.external-packages/provenance.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(external_provenance_fixture()) + '\n')
    return path


class RecordContract(unittest.TestCase):
    def fixture(self, base):
        profile = module('build_profile').load(ROOT / 'user/default')
        for path in (base, base / 'feeds/packages'):
            path.mkdir(parents=True, exist_ok=True)
            subprocess.run(['git', 'init', '-q', str(path)], check=True)
            subprocess.run(['git', '-C', str(path), '-c', 'user.name=Fixture', '-c',
                            'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture', '--allow-empty'], check=True)
            subprocess.run(['git', '-C', str(path), 'remote', 'add', 'origin', 'https://example.invalid/local'], check=True)
        (base / '.config').write_text('CONFIG_FIXTURE=y\n')
        write_external_fixture(base)
        write_custom_fixture(base)
        target = base / 'bin/targets' / profile['target']
        target.mkdir(parents=True)
        (target / 'fixture.manifest').write_text('fixture - 1\n')
        (target / 'profiles.json').write_text('{}\n')
        paths = [target / name for name in profile['images']
                 if name not in profile.get('external_images', [])]
        for path in paths:
            path.write_bytes(b'fixture image')
        return profile, paths

    def run_record(self, base):
        return subprocess.run(['python3', str(ROOT / 'scripts/build_record.py'), str(base),
                               str(base / 'record')], capture_output=True, text=True)

    def test_versioned_record_uses_signed_apk_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            profile, paths = self.fixture(base)
            (base / 'record').mkdir()
            environment = dict(repository='fixture/recipe', workflow_sha='b' * 40, run_id='1', run_attempt='2',
                               runner_os='Linux', runner_arch='ARM64', image_id='sha256:' + 'c' * 64,
                               builder_fingerprint='d' * 64)
            (base / 'record/environment.txt').write_text(''.join(f'{k}={v}\n' for k, v in environment.items()))
            result = self.run_record(base)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads((base / 'record/build.json').read_text())
            revisions = json.loads((base / 'record/revisions.json').read_text())
            self.assertEqual(record['version'], 1)
            self.assertEqual(record['recipe']['workflow_sha'], 'b' * 40)
            self.assertEqual(record['builder']['image_id'], environment['image_id'])
            self.assertEqual(record['source'], revisions[0])
            self.assertEqual(record['feeds'], [r for r in revisions if r['name'].startswith('feed/')])
            self.assertEqual(record['custom_sources'], [CUSTOM_SOURCE])
            self.assertEqual(record['external_packages'], external_provenance_fixture())
            self.assertEqual((base / 'record/external-packages.json').read_bytes(),
                             (base / '.external-packages/provenance.json').read_bytes())
            self.assertEqual({row['name'] for row in revisions}, {'source', 'feed/packages', CUSTOM_SOURCE['name']})
            self.assertEqual((base / 'record/custom-revisions.tsv').read_bytes(),
                             (base / '.custom-revisions.tsv').read_bytes())
            self.assertEqual(record['target'], profile['target'])
            self.assertEqual(record['config']['digest'], 'sha256:' + hashlib.sha256((base / '.config').read_bytes()).hexdigest())
            self.assertEqual({e['name'] for e in record['images']}, {p.name for p in paths})
            self.assertEqual(len(record['images']), 8)
            self.assertTrue(set(profile['external_images']).isdisjoint(e['name'] for e in record['images']))
            self.assertEqual(json.loads((base / 'record/diagnostics.json').read_text()), dict(errors=[], warnings=[]))
            self.assertFalse((base / 'record/images.json').exists())
            self.assertFalse((base / 'record/source-revisions.txt').exists())

    def test_partial_failures_keep_config_revisions_and_diagnostics(self):
        for fault in ('empty', 'symlink', 'extra', 'wrong-name', 'missing', 'profiles', 'external', 'git'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                profile, paths = self.fixture(base)
                image = paths[0]
                if fault == 'empty': image.write_bytes(b'')
                if fault == 'symlink':
                    image.rename(image.parent / 'payload')
                    image.symlink_to('payload')
                if fault == 'extra': (image.parent / ('extra-' + image.name)).write_bytes(b'extra')
                if fault == 'wrong-name': image.rename(image.parent / ('wrong-' + image.name))
                if fault == 'missing': image.unlink()
                if fault == 'profiles': (image.parent / 'profiles.json').unlink()
                if fault == 'external': (base / '.external-packages/provenance.json').write_text('\n')
                if fault == 'git': (base / '.git').rename(base / 'hidden-git')
                result = self.run_record(base)
                self.assertNotEqual(result.returncode, 0)
                record = json.loads((base / 'record/build.json').read_text())
                self.assertIsNotNone(record['config'])
                self.assertTrue(json.loads((base / 'record/diagnostics.json').read_text())['errors'])
                self.assertTrue((base / 'record/revisions.json').exists())

    def test_explicit_profile_and_missing_profile_fail_closed(self):
        helper = module('build_profile')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, DK_PROFILE=tmp):
            with self.assertRaises(OSError): helper.load()
            data = json.loads((ROOT / 'user/default/build.json').read_text())
            (Path(tmp) / 'build.json').write_text(json.dumps(data))
            self.assertEqual(helper.load(), helper.load(ROOT / 'user/default'))

    def test_readback_contract(self):
        helper = module('verify_release')
        for fault in ('ok', 'missing', 'extra', 'duplicate', 'name', 'size', 'state', 'digest',
                      'tag', 'title', 'missing-title', 'trimmed-notes', 'missing-id', 'invalid-id', 'draft', 'prerelease',
                      'download', 'download-wrong', 'download-failure', 'download-invalid-id'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                group = 'mx4300-homewrk'
                inventory = frozen_inventory(base, 'tag/a')
                expected = json.loads(inventory.read_text())[group]['assets']
                assets = [dict(id=i, name=name, state='uploaded', **row)
                          for i, (name, row) in enumerate(expected.items(), 1)]
                release = dict(id=41, tag_name='tag/a', name='tag/a', body='notes\n', draft=False, prerelease=False, assets=assets)
                if fault == 'missing': assets.pop()
                if fault == 'extra': assets.append(dict(assets[0], name='extra'))
                if fault == 'duplicate': assets.append(dict(assets[0]))
                if fault == 'name': assets[0]['name'] = 'wrong'
                if fault == 'size': assets[0]['size'] += 1
                if fault == 'state': assets[0]['state'] = 'new'
                if fault == 'digest': assets[0]['digest'] = 'sha256:' + '0' * 64
                if fault == 'tag': release['tag_name'] = 'wrong'
                if fault == 'title': release['name'] = 'wrong'
                if fault == 'missing-title': release.pop('name')
                if fault == 'trimmed-notes': release['body'] = release['body'].rstrip()
                if fault == 'missing-id': release.pop('id')
                if fault == 'invalid-id': release['id'] = True
                if fault in ('draft', 'prerelease'): release[fault] = True
                if fault.startswith('download'):
                    for asset in assets: asset.pop('digest')
                if fault == 'download-invalid-id': assets[0]['id'] = '1'
                class Download:
                    stdout = io.BytesIO(b'wrong' if fault == 'download-wrong' else b'fixture image')
                    def __enter__(self):
                        self.stdout = io.BytesIO(b'wrong' if fault == 'download-wrong' else b'fixture image')
                        return self
                    def __exit__(self, *args): self.stdout.close()
                    def wait(self): return 17 if fault == 'download-failure' else 0
                def response(args, *, timeout):
                    self.assertEqual(timeout, helper.API_TIMEOUT)
                    endpoint = args[-1]
                    if endpoint == 'repos/fixture/repo/releases/tags/tag%2Fa':
                        return json.dumps(release).encode()
                    if endpoint == 'repos/fixture/repo/git/ref/tags/tag%2Fa':
                        return json.dumps(dict(ref='refs/tags/tag/a', object=dict(type='commit', sha='a' * 40))).encode()
                    raise AssertionError('Unexpected API call: ' + repr(args))
                with patch.dict(os.environ, GITHUB_REPOSITORY='fixture/repo', GITHUB_SHA='a' * 40), \
                     patch.object(helper.subprocess, 'check_output', side_effect=response) as api, \
                     patch.object(helper.subprocess, 'Popen', side_effect=lambda *a, **k: Download()) as download, \
                     contextlib.redirect_stdout(io.StringIO()):
                    if fault in ('ok', 'download'):
                        self.assertEqual(helper.verify('tag/a', inventory, group), 41)
                        self.assertIn('repos/fixture/repo/releases/tags/tag%2Fa',
                                      [call.args[0][-1] for call in api.call_args_list])
                        self.assertEqual(download.call_count, len(expected) if fault == 'download' else 0)
                    else:
                        with self.assertRaises(ValueError): helper.verify('tag/a', inventory, group)
                        if fault == 'download-invalid-id': download.assert_not_called()

    def test_actual_tag_commit_must_match_workflow_sha(self):
        helper = module('verify_release')
        with tempfile.TemporaryDirectory() as tmp:
            group = 'mx4200'
            inventory = frozen_inventory(Path(tmp), 'tag/a')
            release = dict(id=41, tag_name='tag/a', name='tag/a', body='notes\n', target_commitish='a' * 40,
                           draft=False, prerelease=False, assets=[
                               dict(name=name, state='uploaded', **row)
                               for name, row in json.loads(inventory.read_text())[group]['assets'].items()])
            for actual in ('a' * 40, 'b' * 40, None, ''):
                with self.subTest(actual=actual):
                    responses = {
                        'repos/fixture/repo/releases/tags/tag%2Fa': release,
                        'repos/fixture/repo/git/ref/tags/tag%2Fa':
                            dict(ref='refs/tags/tag/a', object=dict(type='commit', sha=actual)),
                    }
                    with patch.dict(os.environ, GITHUB_REPOSITORY='fixture/repo', GITHUB_SHA='a' * 40), \
                         patch.object(helper.subprocess, 'check_output', side_effect=
                                      lambda args, *, timeout: json.dumps(responses[args[-1]]).encode()) as api, \
                         contextlib.redirect_stdout(io.StringIO()):
                        if actual == 'a' * 40:
                            helper.verify('tag/a', inventory, group)
                            self.assertIn('repos/fixture/repo/git/ref/tags/tag%2Fa',
                                          [call.args[0][-1] for call in api.call_args_list])
                        else:
                            with self.assertRaises(ValueError): helper.verify('tag/a', inventory, group)

    def test_annotated_tags_resolve_to_workflow_commit(self):
        helper = module('verify_release')
        with tempfile.TemporaryDirectory() as tmp:
            group = 'mx4200'
            inventory = frozen_inventory(Path(tmp), 'tag/a')
            release = dict(id=41, tag_name='tag/a', name='tag/a', body='notes\n', target_commitish='main',
                           draft=False, prerelease=False, assets=[
                               dict(name=name, state='uploaded', **row)
                               for name, row in json.loads(inventory.read_text())[group]['assets'].items()])
            for fault in ('ok', 'mismatch', 'cycle', 'too-deep', 'missing', 'tree',
                          'malformed-sha', 'numeric-sha'):
                with self.subTest(fault=fault):
                    first, second = 'b' * 40, 'c' * 40
                    targets: dict = {
                        first: dict(object=dict(type='tag', sha=second)),
                        second: dict(object=dict(type='commit', sha='a' * 40)),
                    }
                    if fault == 'mismatch': targets[second]['object']['sha'] = 'd' * 40
                    if fault == 'cycle': targets[second]['object'] = dict(type='tag', sha=first)
                    if fault == 'missing': targets[second] = {}
                    if fault == 'tree': targets[second]['object']['type'] = 'tree'
                    if fault == 'malformed-sha': targets[first]['object']['sha'] = '../not-a-sha'
                    if fault == 'numeric-sha': targets[first] = dict(object=dict(type='tag', sha=int('1' * 40)))
                    def response(args, *, timeout):
                        self.assertEqual(timeout, helper.API_TIMEOUT)
                        endpoint = args[-1]
                        if endpoint == 'repos/fixture/repo/releases/tags/tag%2Fa':
                            return json.dumps(release).encode()
                        if endpoint == 'repos/fixture/repo/git/ref/tags/tag%2Fa':
                            return json.dumps(dict(ref='refs/tags/tag/a', object=dict(type='tag', sha=first))).encode()
                        prefix = 'repos/fixture/repo/git/tags/'
                        if endpoint.startswith(prefix):
                            sha = endpoint[len(prefix):]
                            if fault == 'too-deep':
                                # Distinct valid objects never reaching a commit must stop.
                                self.assertLess(api.call_count, 20)
                                value = dict(object=dict(type='tag', sha=f'{int(sha, 16) + 1:040x}'))
                            else:
                                value = targets[sha]
                            return json.dumps(value).encode()
                        raise AssertionError('Unexpected API call: ' + repr(args))
                    with patch.dict(os.environ, GITHUB_REPOSITORY='fixture/repo', GITHUB_SHA='a' * 40), \
                         patch.object(helper.subprocess, 'check_output', side_effect=response) as api, \
                         contextlib.redirect_stdout(io.StringIO()):
                        if fault == 'ok':
                            helper.verify('tag/a', inventory, group)
                            self.assertEqual(api.call_count, 4)
                        else:
                            with self.assertRaises(ValueError): helper.verify('tag/a', inventory, group)

    def test_workflow_sha_is_explicit_full_hex_before_api(self):
        helper = module('verify_release')
        with tempfile.TemporaryDirectory() as tmp:
            group = 'mx4200'
            inventory = frozen_inventory(Path(tmp), 'tag/a')
            for sha in (None, '', 'main', 'a' * 39, 'a' * 41, 'g' * 40, 'a' * 40 + '\n'):
                with self.subTest(sha=sha), patch.dict(os.environ, GITHUB_REPOSITORY='fixture/repo'), \
                     patch.object(helper.subprocess, 'check_output',
                                  side_effect=AssertionError('API called before SHA validation')) as api:
                    if sha is None:
                        os.environ.pop('GITHUB_SHA', None)
                    else:
                        os.environ['GITHUB_SHA'] = sha
                    with self.assertRaises(ValueError): helper.verify('tag/a', inventory, group)
                    api.assert_not_called()

    def test_invalid_frozen_inventory_rejected_before_api(self):
        helper = module('verify_release')
        for fault in ('empty', 'missing-group', 'empty-notes', 'missing-asset', 'wrong-asset', 'invalid-size', 'invalid-digest', 'wrong-tag'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                inventory = frozen_inventory(Path(tmp), 'tag/a')
                proof = json.loads(inventory.read_text())
                assets = proof['mx4300-homewrk']['assets']  # Also validate the peer group.
                name = next(iter(assets))
                if fault == 'empty': proof.clear()
                if fault == 'missing-group': proof.pop('mx4300-homewrk')
                if fault == 'empty-notes': proof['mx4300-homewrk']['body'] = '  '
                if fault == 'missing-asset': assets.pop(name)
                if fault == 'wrong-asset': assets['other.itb'] = assets.pop(name)
                if fault == 'invalid-size': assets[name]['size'] = True
                if fault == 'invalid-digest': assets[name]['digest'] = 'sha256:bad'
                if fault == 'wrong-tag': proof['mx4200']['tag'] = 'tag/b'
                inventory.write_text(json.dumps(proof))
                with patch.dict(os.environ, GITHUB_SHA='a' * 40, GITHUB_REPOSITORY='fixture/repo'), \
                     patch.object(helper.subprocess, 'check_output') as api:
                    with self.assertRaisesRegex(ValueError, r'[Ff]rozen release'):
                        helper.verify('tag/a', inventory, 'mx4200')
                    api.assert_not_called()
