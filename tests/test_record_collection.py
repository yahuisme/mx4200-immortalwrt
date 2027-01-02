"""Actual metadata helper and publish shell; Git/gh remain entirely local."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.build_profile import load
from test_cache_workflow import ROOT, step
from test_record_contract import (CUSTOM_SOURCE, external_provenance_fixture,
                                  write_custom_fixture, write_external_fixture)
class safety:
    class ReleaseTests:
        def fixture(self, base):
            output = base / 'bin/targets/qualcommax/ipq807x'
            output.mkdir(parents=True)
            (base / '.config').write_text('CONFIG_FIXTURE=y\n')
            for name in load(ROOT / 'user/default')['images']:
                (output / name).write_bytes(b'fixture-not-firmware')
            return output, {}
IMAGE = 'immortalwrt-qualcommax-ipq807x-linksys_mx4200v1-squashfs-factory.bin'
BOARDS = ('linksys_homewrk', 'linksys_mx4200v1', 'linksys_mx4200v2', 'linksys_mx4300')


def write_device_manifests_fixture(base):
    """Standalone collector fixtures; assembly tests exercise the actual producer."""
    directory = base / '.device-manifests'
    directory.mkdir()
    for board in BOARDS:
        rows = ['base-files - 1.0-r1\n', 'curl - 8.1-r1\n',
                *(f"{row['name']} - {row['version']}\n" for row in external_provenance_fixture()['packages']),
                *(f'{name} - 1-r1\n' for name in ('ip-full', 'kmod-inet-diag', 'kmod-nft-tproxy', 'kmod-tcp-bbr', 'kmod-tun',
                                                    'luci-base', 'luci-i18n-base-zh-cn', 'luci-mod-system',
                                                    'cpufreq', 'etherwake', 'ttyd', 'luci-app-cpufreq',
                                                    'luci-app-wol', 'luci-app-ttyd',
                                                    'luci-app-homeproxy', 'luci-i18n-homeproxy-zh-cn',
                                                    'sing-box-tiny', 'luci-app-easymesh',
                                                    'luci-i18n-easymesh-zh-cn', 'prplmesh-easymesh'))]
        if board != 'linksys_homewrk':
            rows.extend(('luci-app-advanced-reboot - 1-r1\n',
                         'luci-i18n-advanced-reboot-zh-cn - 1-r1\n'))
        (directory / (board + '.manifest')).write_text(''.join(sorted(rows)))
    return directory


def prepare(base):
    for path in [base, base/'feeds/packages']:
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', 'init', '-q', str(path)], check=True)
        subprocess.run(['git', '-C', str(path), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--allow-empty', '-qm', 'fixture'], check=True)
        subprocess.run(['git', '-C', str(path), 'remote', 'add', 'origin', 'https://example.invalid/local'], check=True)
    profiles = base/'bin/targets/qualcommax/ipq807x/profiles.json'
    if not profiles.exists():
        profiles.write_text('{}\n')
    (base/'bin/targets/qualcommax/ipq807x/fixture.manifest').write_text('fixture - 1\n')
    write_external_fixture(base)
    write_custom_fixture(base)



class BuildRecordTests(unittest.TestCase):
    def test_strict_device_manifests_are_bound_to_the_eight_image_bytes(self):
        # Run the actual Actions step, relocating only the Docker mount paths.
        shell = '''
docker_exec() {
    [ "$1" = DK ] && [ "$2" = python3 ] && [ "$3" = /cache-scripts/build_record.py ] && [ "$5" = /build-record ] || return 2
    python3 "$RECORD_HELPER" "$4" build-record "${@:6}"
}
docker() { [ "$*" = 'stop DK' ]; }
''' + step('Collect build record')['run']
        for fault, diagnostic in (
                ('ok', None), ('common-only', 'Missing device manifest'),
                ('missing', 'Missing device manifest: linksys_homewrk'),
                ('extra', 'Unexpected device manifest: linksys_unknown.manifest'),
                ('malformed', 'Invalid device manifest: linksys_homewrk'),
                ('symlink', 'Invalid device manifest: linksys_homewrk'),
                ('wrong-board', 'Invalid device manifest: linksys_homewrk'),
                ('image-missing', 'Firmware images invalid:'),
                ('missing-luci-theme-aurora', 'external APK mismatch: luci-theme-aurora'),
                ('wrong-version', 'external APK mismatch: luci-app-aurora-config'),
                ('missing-curl', 'missing standard packages: curl'),
                ('missing-kmod-tcp-bbr', 'missing standard packages: kmod-tcp-bbr'),
                ('missing-luci-mod-system', 'missing standard packages: luci-mod-system'),
                ('missing-ttyd', 'missing standard packages: ttyd'),
                ('missing-luci-app-wol', 'missing standard packages: luci-app-wol'),
                ('missing-luci-app-easymesh', 'missing standard packages: luci-app-easymesh'),
                ('missing-luci-i18n-easymesh-zh-cn', 'missing standard packages: luci-i18n-easymesh-zh-cn'),
                ('missing-prplmesh-easymesh', 'missing standard packages: prplmesh-easymesh'),
                ('missing-cpufreq', 'missing standard packages: cpufreq'),
                ('usteer', 'forbidden packages: usteer'),
                ('missing-ip-full', 'missing native proxy packages: ip-full'),
                ('missing-kmod-tun', 'missing native proxy packages: kmod-tun'),
                ('missing-sing-box-tiny', 'missing native proxy packages: sing-box-tiny'),
                ('full-core', 'unexpected full sing-box package')):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                output, _ = safety.ReleaseTests().fixture(base)
                prepare(base)
                record = base / 'build-record'
                for image in output.iterdir():
                    if image.suffix in ('.bin', '.ubi'):
                        image.write_bytes(image.name.encode())  # Distinct image hashes per board/type.
                if fault != 'common-only':
                    manifests = write_device_manifests_fixture(base)
                    home = manifests / 'linksys_homewrk.manifest'
                    if fault == 'missing':
                        home.unlink()
                    elif fault == 'extra':
                        (manifests / 'linksys_unknown.manifest').write_bytes(home.read_bytes())
                    elif fault == 'malformed':
                        home.write_text('curl - 1\ncurl - 2\n')
                    elif fault == 'symlink':
                        home.rename(base / 'loose.manifest')
                        home.symlink_to(base / 'loose.manifest')
                    elif fault == 'wrong-board':
                        home.write_bytes((manifests / 'linksys_mx4200v1.manifest').read_bytes())
                    elif fault == 'wrong-version':
                        home.write_text(home.read_text().replace('luci-app-aurora-config - ', 'luci-app-aurora-config - 9.'))
                    elif fault == 'image-missing':
                        (output / IMAGE).unlink()
                    elif fault.startswith('missing-'):
                        package = fault.removeprefix('missing-')
                        home.write_text(''.join(row for row in home.read_text().splitlines(keepends=True)
                                                if not row.startswith(package + ' - ')))
                    elif fault in ('full-core', 'usteer'):
                        package = 'sing-box' if fault == 'full-core' else 'usteer'
                        rows = home.read_text().splitlines(keepends=True) + [f'{package} - 1-r1\n']
                        home.write_text(''.join(sorted(rows)))
                result = subprocess.run(['bash', '-e', '-c', shell], cwd=base, capture_output=True, text=True,
                                        env=dict(os.environ, DK_OPENWRT=tmp, IMAGE_ID='sha256:' + 'a'*64,
                                                 BUILDER_FINGERPRINT='b'*64,
                                                 GITHUB_OUTPUT=str(base / 'output'), RUNNER_TEMP=tmp,
                                                 RECORD_HELPER=str(ROOT / 'scripts/build_record.py')))
                self.assertEqual(result.returncode == 0, diagnostic is None, result.stdout + result.stderr)
                self.assertTrue((record / 'diagnostics.json').is_file(), result.stderr)
                errors = json.loads((record / 'diagnostics.json').read_text())['errors']
                if diagnostic:
                    self.assertTrue(any(diagnostic in error for error in errors), errors)
                    self.assertIn(diagnostic, result.stdout)  # Failed collector logged through CI.
                else:
                    self.assertFalse(errors)
                data = json.loads((record / 'build.json').read_text())
                self.assertEqual(data['config'], {'path': 'final.config', 'digest': 'sha256:' +
                                 hashlib.sha256((record / 'final.config').read_bytes()).hexdigest()})
                package_manifests = data['package_manifests']
                self.assertEqual(package_manifests['common'], ['targets/qualcommax/ipq807x/fixture.manifest'])
                self.assertEqual((record / 'targets/qualcommax/ipq807x/fixture.manifest').read_text(),
                                 'fixture - 1\n')
                self.assertTrue((record / 'final.config').is_file())
                self.assertFalse(list(record.rglob('*.bin')) + list(record.rglob('*.ubi')) + list(record.rglob('*.itb')))
                devices = package_manifests['devices']
                if fault == 'common-only':
                    self.assertFalse(devices)
                    self.assertEqual(len(data['images']), 8)
                elif fault == 'image-missing':
                    self.assertEqual(set(devices), set(BOARDS))
                    self.assertTrue(all(not row['images'] for row in devices.values()))
                elif fault == 'ok':
                    self.assertEqual(set(devices), set(BOARDS))
                    self.assertEqual(len(data['images']), 8)
                    for board, row in devices.items():
                        manifest = record / row['path']
                        self.assertEqual(manifest.read_bytes(), (manifests / manifest.name).read_bytes())
                        self.assertEqual(row['digest'], 'sha256:' + hashlib.sha256(manifest.read_bytes()).hexdigest())
                        self.assertEqual(len(row['images']), 2)
                        self.assertEqual(row['images'], [image for image in data['images']
                                                         if '-' + board + '-' in image['name']])
                        for image in row['images']:
                            expected = (output / image['name']).read_bytes()
                            self.assertEqual(image['digest'], 'sha256:' + hashlib.sha256(expected).hexdigest())
                            self.assertEqual(image['size'], len(expected))
                elif fault != 'extra':
                    self.assertEqual(set(devices), set(BOARDS) - {'linksys_homewrk'})

    def test_actual_helper_success_and_missing_metadata(self):
        for missing in ('', '.config', '.external-packages/provenance.json', 'manifest', 'feed'):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                output, _ = safety.ReleaseTests().fixture(base)
                prepare(base)
                if missing == 'manifest':
                    (output / 'fixture.manifest').unlink()
                elif missing == 'feed':
                    (base / 'feeds/packages/.git').rename(base / 'feed-git-hidden')
                elif missing:
                    (base / missing).unlink()
                (output / IMAGE).chmod(0o600)
                result = subprocess.run(['python3', str(ROOT / 'scripts/build_record.py'), tmp,
                                         str(base / 'record')], capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, not missing, result.stderr)
                record = base / 'record'
                self.assertEqual(bool(json.loads((record / 'diagnostics.json').read_text())['errors']), bool(missing))
                self.assertIn(hashlib.sha256((output / IMAGE).read_bytes()).hexdigest(),
                              (record / 'sha256sums').read_text())
                self.assertFalse(list(record.glob('**/*.bin')))
                for path in record.rglob('*'):
                    if path.is_file():
                        self.assertEqual(path.stat().st_mode & 0o444, 0o444)
                if not missing:
                    revisions = json.loads((record / 'revisions.json').read_text())
                    self.assertEqual({r['name'] for r in revisions}, {'source', 'feed/packages', CUSTOM_SOURCE['name']})
                    self.assertEqual(json.loads((record / 'external-packages.json').read_text()),
                                     external_provenance_fixture())
                    self.assertEqual(json.loads((record / 'build.json').read_text())['custom_sources'], [CUSTOM_SOURCE])
                    self.assertEqual((record / 'custom-revisions.tsv').read_bytes(),
                                     (base / '.custom-revisions.tsv').read_bytes())
                    sha = subprocess.check_output(['git', '-C', tmp, 'rev-parse', 'HEAD'], text=True).strip()
                    self.assertEqual(revisions[0]['sha'], sha)
                else:
                    self.assertIsNotNone(json.loads((record / 'build.json').read_text())['source'])
                if missing == '.external-packages/provenance.json':
                    self.assertIsNone(json.loads((record / 'build.json').read_text())['external_packages'])

    def test_malformed_external_records_keep_partial_evidence(self):
        faults = {
            'null': lambda data: None,
            'list': lambda data: [],
            'version': lambda data: dict(data, version=2),
            'boolean-version': lambda data: dict(data, version=True),
            'architecture': lambda data: dict(data, architecture='x86_64'),
            'missing-repositories': lambda data: {k: v for k, v in data.items() if k != 'repositories'},
            'repositories-not-list': lambda data: dict(data, repositories={}),
            'missing-repository': lambda data: dict(data, repositories=data['repositories'][:-1]),
            'duplicate-repository': lambda data: dict(data, repositories=[data['repositories'][0]] * 2),
            'extra-repository': lambda data: dict(data, repositories=data['repositories'] + [dict(data['repositories'][0], name='other')]),
            'retired-repository': lambda data: dict(data, repositories=[dict(data['repositories'][0], name='other')]),
            'null-repository': lambda data: dict(data, repositories=[None]),
            'packages-not-list': lambda data: dict(data, packages={}),
            'missing-package': lambda data: dict(data, packages=data['packages'][:-1]),
            'duplicate-package': lambda data: dict(data, packages=[data['packages'][0]] + data['packages'][:-1]),
            'extra-package': lambda data: dict(data, packages=data['packages'] + [dict(data['packages'][0], name='other')]),
            'retired-package': lambda data: dict(data, packages=[dict(data['packages'][0], name='unselected-package', filename='unselected-package-1.0-fixture-r1.apk')] + data['packages'][1:]),
            'null-package': lambda data: dict(data, packages=[None] + data['packages'][1:]),
        }
        for field, value in (
                ('url', ''), ('url', 'http://example.invalid/repository'),
                ('url', 'https:///repository'), ('url', 'https://user:password@example.invalid/repo'),
                ('index_sha256', 'a' * 63), ('index_sha256', 'g' * 64),
                ('url', 'https://example.invalid/other'), ('key_sha256', 'a' * 64),
                ('key_sha256', None), ('key_sha256', 'b' * 65)):
            faults[f'repository-{field}-{value}'] = lambda data, field=field, value=value: dict(
                data, repositories=[dict(data['repositories'][0], **{field: value}), *data['repositories'][1:]])
        for field, value in (
                ('version', ''), ('version', '  '), ('version', 1),
                ('arch', 'x86_64'), ('repository', 'other'), ('repository', 'unselected'),
                ('sha256', 'short'), ('sha256', 'g' * 64), ('sha256', None),
                ('filename', ''), ('filename', '../theme.apk'), ('filename', 'different.apk')):
            faults[f'package-{field}-{value}'] = lambda data, field=field, value=value: dict(
                data, packages=[dict(data['packages'][0], **{field: value})] + data['packages'][1:])
        for fault in ('empty', 'invalid-json', *faults):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                safety.ReleaseTests().fixture(base)
                prepare(base)
                provenance = base / '.external-packages/provenance.json'
                if fault == 'empty': provenance.write_text('')
                elif fault == 'invalid-json': provenance.write_text('{')
                else: provenance.write_text(json.dumps(faults[fault](external_provenance_fixture())))
                # Source/feed identities are read from Git, not a duplicate text log.
                result = subprocess.run(['python3', str(ROOT / 'scripts/build_record.py'), tmp,
                                         str(base / 'record')], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(any('External package provenance invalid:' in error for error in
                                    json.loads((base / 'record/diagnostics.json').read_text())['errors']))
                self.assertTrue((base / 'record/sha256sums').read_text())
                self.assertEqual((base / 'record/final.config').read_bytes(), (base / '.config').read_bytes())
                record = json.loads((base / 'record/build.json').read_text())
                self.assertIsNone(record['external_packages'])
                self.assertEqual(record['custom_sources'], [CUSTOM_SOURCE])
                self.assertEqual({r['name'] for r in json.loads((base / 'record/revisions.json').read_text())},
                                 {'source', 'feed/packages', CUSTOM_SOURCE['name']})
                if fault != 'empty':
                    self.assertEqual((base / 'record/external-packages.json').read_bytes(), provenance.read_bytes())

    def test_copy_errors_retain_later_evidence(self):
        for collision in ('final.config', 'targets', 'external-packages.json'):
            with self.subTest(collision=collision), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                output, _ = safety.ReleaseTests().fixture(base)
                prepare(base)
                record = base / 'record'
                record.mkdir()
                if collision in ('final.config', 'external-packages.json'):
                    (record / collision).mkdir()
                else:
                    (record / collision).write_text('not a directory')
                result = subprocess.run(['python3', str(ROOT / 'scripts/build_record.py'),
                                         tmp, str(record)], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                errors = json.loads((record / 'diagnostics.json').read_text())['errors']
                self.assertTrue(any('Copy failed:' in error for error in errors))
                if collision != 'external-packages.json':
                    self.assertEqual((record / 'external-packages.json').read_bytes(),
                                     (base / '.external-packages/provenance.json').read_bytes())
                self.assertEqual(json.loads((record / 'build.json').read_text())['external_packages'],
                                 external_provenance_fixture())
                self.assertIn(hashlib.sha256((output / IMAGE).read_bytes()).hexdigest(),
                              (record / 'sha256sums').read_text())

    def test_dpkg_inventory_success_empty_and_failure(self):
        for mode in ('ok', 'empty', 'failure'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                safety.ReleaseTests().fixture(base)
                prepare(base)
                commands = base / 'commands'
                commands.mkdir()
                stub = commands / 'dpkg-query'
                stub.write_text('#!/bin/sh\n' + {
                    'ok': "printf 'z\\tarm64\\t2\\na\\tall\\t1\\n'\n",
                    'empty': 'exit 0\n', 'failure': 'exit 17\n'}[mode])
                stub.chmod(0o755)
                record = base / 'record'
                result = subprocess.run(['python3', str(ROOT / 'scripts/build_record.py'),
                    tmp, str(record)], capture_output=True, text=True,
                    env=dict(os.environ, PATH=str(commands)+':'+os.environ['PATH']))
                self.assertEqual(result.returncode == 0, mode == 'ok', result.stderr)
                self.assertEqual(bool(json.loads((record / 'diagnostics.json').read_text())['errors']), mode != 'ok')
                self.assertTrue((record / 'sha256sums').read_text())
                if mode == 'ok':
                    self.assertEqual((record / 'dpkg-packages.tsv').read_text(), 'a\tall\t1\nz\tarm64\t2\n')

    def test_feed_failures_keep_stderr(self):
        lines = [line.strip() for line in step('Prepare source and cache key')['run'].splitlines()
                 if './scripts/feeds ' in line]
        self.assertEqual(len(lines), 2)
        for line in lines:
            with self.subTest(line=line), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                (base / 'scripts').mkdir()
                feeds = base / 'scripts/feeds'
                feeds.write_text('#!/bin/sh\nprintf "feed diagnostic" >&2\nexit 17\n')
                feeds.chmod(0o755)
                result = subprocess.run(['bash', '-e', '-c', line], cwd=base,
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('feed diagnostic', result.stderr)

    def test_artifact_contract(self):
        collect, upload = step('Collect build record'), step('Upload build record')
        self.assertFalse(collect.get('continue-on-error', False))
        self.assertFalse(upload.get('continue-on-error', False))
        self.assertEqual(step('Prepare build environment')['id'], 'environment')
        self.assertEqual(collect['if'], "${{ !cancelled() && steps.environment.outcome == 'success' }}")
        self.assertEqual(upload['if'], "${{ !cancelled() && steps.record.outputs.builder_stopped == 'true' }}")
        self.assertEqual(upload['with']['retention-days'], 30)
        self.assertEqual(upload['with']['path'], 'build-record/')
        self.assertEqual(upload['with']['if-no-files-found'], 'error')
        self.assertEqual(step('Publish firmware and prune releases')['if'],
                         "${{ !cancelled() && github.ref == 'refs/heads/main' && steps.stage.outcome == 'success' && steps.record.outcome == 'success' && steps.record_upload.outcome == 'success' }}")
