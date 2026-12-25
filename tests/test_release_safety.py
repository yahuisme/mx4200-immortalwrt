"""Exercise the real nine-image stage and own-main publication gates."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from revision_fixture import git
from test_cache_workflow import ROOT, step
from test_dual_publish import INITRAMFS, official_record, profile_fixture

OFFICIAL_DOWNLOAD_BOUNDARY = r'''
official_download() {
    command python3 - "$@" <<'PY'
import io, json, os, sys
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from scripts import official_initramfs as official

record = json.loads(Path('fixture-official.json').read_text())
base = record['url'].removesuffix(record['source_name'])
pages = {official.RELEASES: f'<a href="25.12.1/">older</a><a href="{record["version"]}/">latest</a>'.encode(),
         base + 'profiles.json': json.dumps(dict(target=record['target'], version_number=record['version'],
             profiles={'linksys_homewrk': {'images': [dict(type='kernel', filesystem='initramfs',
                 name=record['source_name'], size=record['size'], sha256=record['sha256'])]}})).encode(),
         base + 'sha256sums': f'{record["sha256"]} *{record["source_name"]}\n'.encode(),
         record['url']: b'fixture image'}

def fetch(url, **kwargs):
    with Path('official-download-calls').open('a') as calls:
        calls.write(url + '\n')
    if url == record['url'] and os.environ.get('FAULT') == 'official-download':
        raise HTTPError(url, 404, 'fixture download unavailable', None, None)
    return io.BytesIO(pages[url])

sys.argv = sys.argv[1:]
with patch('urllib.request.urlopen', side_effect=fetch):
    official.main()
PY
}

python3() {
    if [ "${1:-}" = scripts/official_initramfs.py ]; then official_download "$@";
    else command python3 "$@"; fi
}
'''

class ReleaseTests(unittest.TestCase):
    def test_use_official_ram_without_building_it(self):
        from test_cache_workflow import STEPS
        workflow = '\n'.join(item.get('run', '') for item in STEPS)
        self.assertNotIn('build_ramboot.sh', workflow)
        self.assertNotIn('stage_ramboot.py', workflow)
        self.assertLess(STEPS.index(step('download')), STEPS.index(step('Compile firmware')))
        self.assertIn('scripts/official_initramfs.py', step('download')['run'])
        body = step('Validate and stage firmware')['run']
        self.assertIn('--verify --record "$official/official-initramfs.json"', body)
        self.assertIn('refs/heads/master', body)

    def fixture(self, base):
        profile_fixture(base)
        (base/'user/default/config.diff').write_text((ROOT/'user/default/config.diff').read_text())
        output=base/'openwrt_bin/targets/qualcommax/ipq807x'
        output.mkdir(parents=True)
        config=(ROOT/'user/default/config.diff').read_text()
        (base/'.config').write_text(config+'\nCONFIG_MODULE_DEFAULT_fixture-driver=y\nCONFIG_PACKAGE_fixture-driver=m\n')
        (base/'tmp').mkdir()
        (base/'tmp/.packageinfo').write_text('')
        (base/'build-record').mkdir()
        (base/'build-record/source-ref.txt').write_text('refs/heads/master\n')
        git(base, 'init', '-q')
        git(base, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            'commit', '--allow-empty', '-qm', 'official snapshot fixture')
        sha = git(base, 'rev-parse', 'HEAD')
        revision = 'r123-' + sha[:10]
        (base/'build-record/source-sha.txt').write_text(sha + '\n')
        (base/'build-record/source-revision.txt').write_text(revision + '\n')
        (base/'fixture-official.json').write_text(json.dumps(official_record()))
        data={'target':'qualcommax/ipq807x','version_number':'SNAPSHOT','version_code':revision,
              'git_commit':sha, 'profiles': {}}
        for device in ('mx4200v1','mx4200v2','mx4300','homewrk'):
            images = []
            for kind in ('factory','sysupgrade'):
                suffix = 'ubi' if device == 'homewrk' and kind == 'factory' else 'bin'
                image = output/f'immortalwrt-qualcommax-ipq807x-linksys_{device}-squashfs-{kind}.{suffix}'
                image.write_bytes(b'fixture-not-firmware')
                images.append(dict(name=image.name, type=kind, filesystem='squashfs',
                                   size=image.stat().st_size,
                                   sha256=hashlib.sha256(image.read_bytes()).hexdigest()))
            data['profiles']['linksys_'+device] = {'images': images}
        (output/'profiles.json').write_text(json.dumps(data))
        return output,data

    def fetch(self, base, fault='none'):
        block = OFFICIAL_DOWNLOAD_BOUNDARY + 'docker_exec() { :; }\n' + step('download')['run']
        return subprocess.run(['bash', '-e', '-c', block], cwd=base,
                              env=dict(os.environ, RUNNER_TEMP=str(base), FAULT=fault,
                                       RESTORED_DL_KEY='', GITHUB_OUTPUT=str(base / 'download-output')),
                              text=True, capture_output=True)

    def stage(self,base):
        prefix=OFFICIAL_DOWNLOAD_BOUNDARY + '''
sudo() { "$@"; }
docker_exec() { shift; "$@"; }
'''
        return subprocess.run(['bash','-e','-c',prefix+step('Validate and stage firmware')['run']],
                              cwd=base,env=dict(os.environ,DK_OPENWRT=str(base),DK_BIN=str(base/'openwrt_bin'),RUNNER_TEMP=str(base),
                                                GITHUB_REPOSITORY='fixture/repo', GITHUB_RUN_ID='123', GITHUB_SHA='a'*40),
                              text=True,capture_output=True)

    def test_complete_stage_and_bad_image_configuration_matrix(self):
        cases=('valid','missing','empty','extra','wrong-device','wrong-prefix','symlink',
               'wrong-target','wrong-profile','wrong-version','missing-app','excluded-module','missing-default')
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp); out,data=self.fixture(base)
                image=out/'immortalwrt-qualcommax-ipq807x-linksys_mx4200v1-squashfs-factory.bin'
                if case=='missing': image.unlink()
                if case=='empty': image.write_bytes(b'')
                if case=='extra': (out/'other-sysupgrade.bin').write_bytes(b'x')
                if case=='wrong-device': image.rename(out/image.name.replace('mx4200v1','mx9999'))
                if case=='wrong-prefix': image.rename(out/image.name.replace('immortalwrt-','openwrt-'))
                if case=='symlink':
                    image.rename(out/'payload'); image.symlink_to('payload')
                if case=='wrong-target': data['target']='airoha/an7581'
                if case=='wrong-profile': data['profiles']['other']=data['profiles'].pop('linksys_mx4200v1')
                if case=='wrong-version': data['version_code']='SNAPSHOT'
                config=(base/'.config').read_text()
                if case=='missing-app': config=config.replace('CONFIG_PACKAGE_luci-app-ttyd=y','')
                if case=='excluded-module':
                    config += '\nCONFIG_PACKAGE_usteer=m\n'
                    self.assertNotEqual(config, (base/'.config').read_text())
                if case=='missing-default': config=config.replace('CONFIG_PACKAGE_fixture-driver=m','')
                (base/'.config').write_text(config)
                (out/'profiles.json').write_text(json.dumps(data))
                official = base/'official-homewrk/official-initramfs.json'
                record_bytes = None
                if case == 'valid':
                    fetched = self.fetch(base)
                    self.assertEqual(fetched.returncode, 0, fetched.stderr)
                    record_bytes = official.read_bytes()
                result=self.stage(base)
                self.assertEqual(result.returncode==0,case=='valid',result.stderr)
                if case=='valid':
                    from test_dual_publish import GROUPS
                    profile=json.loads((ROOT/'user/default/build.json').read_text())
                    suffixes=[]
                    for group,device in GROUPS.items():
                        directory=base/'firmware'/group
                        self.assertEqual({p.name for p in directory.iterdir() if p.suffix in ('.bin','.ubi','.itb')},
                                         set(profile['release_groups'][group]['images']))
                        tag=(directory/'version.txt').read_text().strip()
                        self.assertRegex(tag,rf'^{device}-ImmortalWrt-r123-\d\d\.\d\d\.\d\d_\d\d\.\d\d\.\d\d$')
                        self.assertFalse((directory/'title.txt').exists())
                        suffixes.append(tag.removeprefix(device+'-ImmortalWrt-'))
                        notes=(directory/'release-notes.md').read_text()
                        self.assertIn('https://github.com/fixture/repo/actions/runs/123', notes)
                        timestamp = datetime.datetime.strptime(tag.rsplit('-', 1)[1], '%y.%m.%d_%H.%M.%S')
                        self.assertIn(timestamp.strftime('- 构建时间：%Y-%m-%d %H:%M:%S HKT'), notes)
                        for text in ('构建时间：',
                                     '[ImmortalWrt Snapshot](https://github.com/immortalwrt/immortalwrt/tree/' + git(base, 'rev-parse', 'HEAD') + ')',
                                     '- 日常升级：在 LuCI 刷入对应机型和硬件版本的 `sysupgrade.bin`。',
                                     f'[首次刷机](https://github.com/fixture/repo/blob/{"a"*40}/linksys-first-flash.md) · '
                                     f'[默认设置](https://github.com/fixture/repo/blob/{"a"*40}/README.md#默认设置)'):
                            self.assertIn(text,notes)
                        for text in ('UBI2','首次刷机教程','#固件下载',
                                     '- 机型：','- 定制：','官方 snapshot'):
                            self.assertNotIn(text,notes)
                        self.assertEqual(sum(line.startswith('- ') for line in notes.splitlines()),4)
                    self.assertEqual(suffixes[0],suffixes[1])
                    notes=(base/'firmware/mx4300-homewrk/release-notes.md').read_text()
                    self.assertNotIn('`factory.ubi`',notes)
                    self.assertIn('- 首次安装：MX4300 在原厂后台刷 `factory.bin`，再用 LuCI 刷 `sysupgrade.bin`，第二步默认写入另一槽。'
                                  'HomeWRK 拆机接 TTL，从 U 盘或 TFTP 启动官方 ImmortalWrt 25.12.2 稳定版的 `initramfs-uImage.itb`，再用 LuCI 刷 `sysupgrade.bin`。',
                                  notes.splitlines())
                    from scripts.official_initramfs import load_record, verify
                    record = load_record(official)
                    self.assertEqual(record, official_record())
                    self.assertEqual(official.read_bytes(), record_bytes)
                    self.assertFalse((base/'build-record/official-initramfs.json').exists())
                    verify(base/'firmware/mx4300-homewrk'/INITRAMFS, record)
                    self.assertFalse((out/INITRAMFS).exists())
                    source_dir = record['url'].removesuffix(record['source_name'])
                    self.assertEqual((base/'official-download-calls').read_text().splitlines(),
                                     ['https://downloads.immortalwrt.org/releases/', source_dir + 'profiles.json',
                                      source_dir + 'sha256sums', record['url']])
                    notes=(base/'firmware/mx4200/release-notes.md').read_text()
                    self.assertIn('- 首次安装：原厂后台刷 `factory.bin`，再用 LuCI 刷 `sysupgrade.bin`，第二步默认写入另一槽。', notes.splitlines())
                    self.assertNotIn('`factory.ubi`',notes)
                    self.assertNotIn('not found',result.stderr)
                else:
                    self.assertFalse((base/'firmware').exists(),result.stdout+result.stderr)

    def test_new_model_failure_rejects_entire_single_build_before_staging(self):
        for case in ('missing-homewrk-ubi','missing-mx4300-profile','extra-ubi','legacy-only'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp); output,data=self.fixture(base)
                if case=='missing-homewrk-ubi':
                    (output/'immortalwrt-qualcommax-ipq807x-linksys_homewrk-squashfs-factory.ubi').unlink()
                if case=='missing-mx4300-profile': data['profiles'].pop('linksys_mx4300')
                if case=='extra-ubi':
                    elsewhere=base/'openwrt_bin/targets/other'; elsewhere.mkdir()
                    (elsewhere/'unexpected-factory.ubi').write_bytes(b'x')
                if case=='legacy-only':
                    for device in ('mx4300','homewrk'):
                        data['profiles'].pop('linksys_'+device)
                        for path in output.glob('*linksys_'+device+'-*'): path.unlink()
                (output/'profiles.json').write_text(json.dumps(data))
                result=self.stage(base)
                self.assertNotEqual(result.returncode,0,result.stderr)
                self.assertFalse((base/'firmware').exists())

    def test_snapshot_identity_failure_blocks_staging_and_release(self):
        for fault in ('profile-version', 'profile-commit', 'source-ref', 'source-sha', 'other-commit', 'wrong-revision-suffix'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                output, data = self.fixture(base)
                if fault == 'profile-version':
                    data['version_number'] = '26.01.0'
                    (output / 'profiles.json').write_text(json.dumps(data))
                elif fault == 'profile-commit':
                    fetched = self.fetch(base)
                    self.assertEqual(fetched.returncode, 0, fetched.stderr)
                    sha = data['git_commit']
                    data['git_commit'] = sha[:-1] + ('1' if sha[-1] == '0' else '0')
                    (output / 'profiles.json').write_text(json.dumps(data))
                elif fault == 'source-ref':
                    (base / 'build-record/source-ref.txt').write_text('refs/tags/v26.01.0\n')
                elif fault == 'source-sha':
                    (base / 'build-record/source-sha.txt').write_text('not-a-sha\n')
                elif fault == 'other-commit':
                    sha = git(base, 'rev-parse', 'HEAD')
                    other = ('1' if sha[0] == '0' else '0') + sha[1:]
                    (base / 'build-record/source-sha.txt').write_text(other + '\n')
                    # Both records agree with each other but not the real checkout.
                    data['version_code'] = 'r123-' + other[:10]
                else:
                    sha = git(base, 'rev-parse', 'HEAD')
                    other = ('1' if sha[0] == '0' else '0') + sha[1:]
                    data['version_code'] = 'r123-' + other[:10]
                if fault in ('other-commit', 'wrong-revision-suffix'):
                    (base / 'build-record/source-revision.txt').write_text(data['version_code'] + '\n')
                    (output / 'profiles.json').write_text(json.dumps(data))
                result = self.stage(base)
                self.assertNotEqual(result.returncode, 0)
                if fault == 'profile-commit':
                    self.assertIn('Snapshot profiles commit', result.stdout)
                if fault == 'other-commit':
                    self.assertIn('Snapshot source SHA does not match checkout', result.stdout)
                if fault == 'wrong-revision-suffix':
                    self.assertIn('Snapshot revision does not match source SHA', result.stdout)
                if fault != 'profile-commit':
                    self.assertFalse((base/'official-download-calls').exists())
                self.assertFalse((base / 'firmware').exists())

    def test_official_download_failure_leaves_no_frozen_image_or_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fixture(base)
            result = self.fetch(base, 'official-download')
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn('fixture download unavailable', result.stderr)
            self.assertFalse((base/'official-homewrk'/INITRAMFS).exists())
            self.assertFalse((base/'official-homewrk/official-initramfs.json').exists())
            self.assertFalse((base/'build-record/official-initramfs.json').exists())

    def test_stage_rejects_modified_frozen_bytes_without_refetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fixture(base)
            fetched = self.fetch(base)
            self.assertEqual(fetched.returncode, 0, fetched.stderr)
            calls = (base/'official-download-calls').read_bytes()
            fit = base/'official-homewrk'/INITRAMFS
            fit.write_bytes(b'x' * fit.stat().st_size)
            result = self.stage(base)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Official image SHA-256 mismatch', result.stderr)
            self.assertEqual((base/'official-download-calls').read_bytes(), calls)
            self.assertFalse(list((base/'firmware').glob('*/version.txt')))

    def test_stage_ignores_coherently_relabeled_writable_record_without_refetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fixture(base)
            fetched = self.fetch(base)
            self.assertEqual(fetched.returncode, 0, fetched.stderr)
            calls = (base/'official-download-calls').read_bytes()
            relabeled = json.dumps(official_record(version='25.12.1'))
            (base/'build-record/official-initramfs.json').write_text(relabeled)
            result = self.stage(base)
            self.assertEqual(result.returncode, 0, result.stderr)
            notes = (base/'firmware/mx4300-homewrk/release-notes.md').read_text()
            self.assertIn('ImmortalWrt 25.12.2 稳定版', notes)
            self.assertNotIn('25.12.1', notes)
            self.assertEqual((base/'official-download-calls').read_bytes(), calls)

    def test_zero_or_mismatched_metadata_revision_never_gets_release_identity(self):
        for case in ('zero', 'mismatched', 'missing-record'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                base = Path(directory)
                output, data = self.fixture(base)
                if case == 'zero':
                    data['version_code'] = 'r0-abcdef'
                    (base / 'build-record/source-revision.txt').write_text('r0-abcdef\n')
                elif case == 'mismatched':
                    (base / 'build-record/source-revision.txt').write_text('r124-abcdef\n')
                else:
                    (base / 'build-record/source-revision.txt').unlink()
                (output / 'profiles.json').write_text(json.dumps(data))
                result = self.stage(base)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(list((base / 'firmware').glob('*/version.txt')))

    def test_own_main_freshness_before_create_and_prune(self):
        from test_dual_publish import OLD_MX4200, OLD_MX4300, is_delete, paired_deletes, replay, staged_fixture
        cases=('fresh','annotated','stale','error','empty','malformed','advance','recheck-error',
               'create-error','verify-error','title-error','tag-error','tag-ref-error')
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp); pages=staged_fixture(base)
                result,calls=replay(base,pages,case)
                gates=[a for a in calls if a[0]=='api' and a[1].endswith('/git/ref/heads/main')]
                creates=[a for a in calls if a[:2]==['release','create']]
                publishes=[a for a in calls if a[:3]==['api','--method','PATCH']]
                deletes=[a for a in calls if is_delete(a)]
                self.assertEqual(result.returncode==0,case in ('fresh','annotated','stale','advance'),result.stderr)
                self.assertEqual(len(creates), 0 if case in ('stale','error','empty','malformed','tag-error','tag-ref-error')
                                 else 1 if case == 'create-error' else 2)
                self.assertEqual(len(publishes), 2 if case in ('fresh','annotated','advance','recheck-error') else 0)
                self.assertEqual(calls[0], gates[0])
                for mutation in creates + publishes + deletes:
                    self.assertIn(calls[calls.index(mutation) - 1], gates)
                self.assertEqual(deletes,
                                 paired_deletes((2, OLD_MX4200), (4, OLD_MX4300))
                                 if case in ('fresh','annotated') else [])
                self.assertTrue(all('immortalwrt/immortalwrt' not in ' '.join(a) for a in calls))
