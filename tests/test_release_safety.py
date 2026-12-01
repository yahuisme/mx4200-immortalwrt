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
    [ "${FAULT:-}" != official-download ] || { echo 'fixture download unavailable' >&2; return 31; }
    command python3 - "$@" <<'PY'
import json, sys
from pathlib import Path
assert sys.argv[1:] == ['scripts/official_initramfs.py', 'firmware/mx4300-homewrk', '--record', 'build-record/official-initramfs.json']
destination = Path(sys.argv[2])
assert len(list(Path('firmware/mx4200').glob('*.bin'))) == 4
assert len([p for p in destination.iterdir() if p.suffix in ('.bin', '.ubi')]) == 4
record = Path('fixture-official.json').read_bytes()
(destination / json.loads(record)['name']).write_bytes(b'fixture image')
Path(sys.argv[4]).write_bytes(record)
with Path('official-download-calls').open('a') as calls:
    calls.write('download\n')
PY
}
'''

class ReleaseTests(unittest.TestCase):
    def test_use_official_ram_without_building_it(self):
        from test_cache_workflow import STEPS
        workflow = '\n'.join(item.get('run', '') for item in STEPS)
        self.assertNotIn('build_ramboot.sh', workflow)
        self.assertNotIn('stage_ramboot.py', workflow)
        body = step('Validate and stage firmware')['run']
        download = ('python3 scripts/official_initramfs.py firmware/mx4300-homewrk '
                    '--record build-record/official-initramfs.json')
        self.assertLess(body.index('release_images.py stage'), body.index(download))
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
        data={'target':'qualcommax/ipq807x','version_number':'SNAPSHOT','version_code':revision, 'profiles': {}}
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

    def stage(self,base,fault='none'):
        prefix=OFFICIAL_DOWNLOAD_BOUNDARY + '''
sudo() { "$@"; }
docker_exec() { shift; "$@"; }
python3() {
    if [ "${1:-}" = scripts/official_initramfs.py ]; then official_download "$@";
    else command python3 "$@"; fi
}
'''
        return subprocess.run(['bash','-e','-c',prefix+step('Validate and stage firmware')['run']],
                              cwd=base,env=dict(os.environ,DK_OPENWRT=str(base),DK_BIN=str(base/'openwrt_bin'),FAULT=fault),text=True,capture_output=True)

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
                        title=(directory/'title.txt').read_text().strip()
                        self.assertRegex(tag,rf'^{device}-ImmortalWrt-r123-\d\d\.\d\d\.\d\d_\d\d\.\d\d\.\d\d$')
                        self.assertEqual(title,tag)
                        suffixes.append(tag.removeprefix(device+'-ImmortalWrt-'))
                        notes=(directory/'release-notes.md').read_text()
                        timestamp = datetime.datetime.strptime(tag.rsplit('-', 1)[1], '%y.%m.%d_%H.%M.%S')
                        self.assertIn(timestamp.strftime('- 构建时间：%Y-%m-%d %H:%M:%S HKT'), notes)
                        for text in ('构建时间：',
                                     '[ImmortalWrt Snapshot](https://github.com/immortalwrt/immortalwrt/tree/' + git(base, 'rev-parse', 'HEAD') + ')',
                                     '- 日常升级：在 LuCI 刷入对应机型和硬件版本的 `sysupgrade.bin`。',
                                     '[刷机教程与默认设置](https://github.com/yahuisme/mx4200-immortalwrt#固件下载)'):
                            self.assertIn(text,notes)
                        for text in ('UBI2','首次刷机教程','linksys-first-flash.md',
                                     '- 机型：','- 定制：','官方 snapshot'):
                            self.assertNotIn(text,notes)
                        self.assertEqual(sum(line.startswith('- ') for line in notes.splitlines()),4)
                    self.assertEqual(suffixes[0],suffixes[1])
                    notes=(base/'firmware/mx4300-homewrk/release-notes.md').read_text()
                    self.assertNotIn('`factory.ubi`',notes)
                    self.assertIn('- 首次安装：MX4300 在原厂后台刷 `factory.bin`；HomeWRK 拆机接 TTL，'
                                  '从 U 盘启动官方 ImmortalWrt 25.12.2 稳定版的 `initramfs-uImage.itb`。两者再用 LuCI 刷 `sysupgrade.bin`。',
                                  notes.splitlines())
                    from scripts.official_initramfs import load_record, verify
                    record = load_record(base/'build-record/official-initramfs.json')
                    self.assertEqual(record, official_record())
                    verify(base/'firmware/mx4300-homewrk'/INITRAMFS, record)
                    self.assertFalse((out/INITRAMFS).exists())
                    self.assertEqual((base/'official-download-calls').read_text().splitlines(), ['download'])
                    notes=(base/'firmware/mx4200/release-notes.md').read_text()
                    self.assertIn('- 首次安装：原厂后台刷 `factory.bin`，再用 LuCI 刷 `sysupgrade.bin`。', notes.splitlines())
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

    def test_snapshot_identity_failure_blocks_download_and_release(self):
        for fault in ('profile-version', 'source-ref', 'source-sha', 'other-commit', 'wrong-revision-suffix'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                output, data = self.fixture(base)
                if fault == 'profile-version':
                    data['version_number'] = '26.01.0'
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
                if fault == 'other-commit':
                    self.assertIn('Snapshot source SHA does not match checkout', result.stdout)
                if fault == 'wrong-revision-suffix':
                    self.assertIn('Snapshot revision does not match source SHA', result.stdout)
                self.assertFalse((base/'official-download-calls').exists())
                self.assertFalse(list((base / 'firmware').glob('*/version.txt')))

    def test_official_download_failure_blocks_release_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fixture(base)
            result = self.stage(base, 'official-download')
            self.assertEqual(result.returncode, 31, result.stdout + result.stderr)
            self.assertIn('fixture download unavailable', result.stderr)
            self.assertFalse((base/'firmware/mx4300-homewrk'/INITRAMFS).exists())
            self.assertFalse((base/'build-record/official-initramfs.json').exists())
            self.assertFalse(list((base/'firmware').glob('*/version.txt')))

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
                self.assertFalse(list((base / 'firmware').glob('*/title.txt')))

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
                deletes=[a for a in calls if is_delete(a)]
                self.assertEqual(result.returncode==0,case in ('fresh','annotated','stale','advance'),result.stderr)
                self.assertEqual(len(creates),2 if case in ('fresh','annotated','advance','recheck-error') else
                                 0 if case in ('stale','error','empty','malformed') else 1)
                self.assertEqual(len(gates),8 if case in ('fresh','annotated') else
                                 4 if case in ('advance','recheck-error') else
                                 1 if case in ('stale','error','empty','malformed') else 2)
                tag_refs=[a for a in calls if a[0]=='api' and '/git/ref/tags/' in a[1]]
                self.assertEqual(len(tag_refs),4 if case in ('fresh','annotated') else
                                 2 if case in ('advance','recheck-error') else
                                 1 if case in ('tag-error','tag-ref-error') else 0)
                self.assertEqual(deletes,
                                 paired_deletes((2, OLD_MX4200), (4, OLD_MX4300))
                                 if case in ('fresh','annotated') else [])
                self.assertTrue(all('immortalwrt/immortalwrt' not in ' '.join(a) for a in calls))
