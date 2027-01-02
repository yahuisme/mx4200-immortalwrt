"""Execute current customization without requiring an unselected TLS recipe."""
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CUSTOM = ROOT / 'user/default/custom.sh'


def tree_contents(root):
    """Include empty directories, symlinks, modes and bytes, not just files."""
    result = {}
    for path in root.rglob('*'):
        mode = path.lstat().st_mode
        data = (os.readlink(path) if stat.S_ISLNK(mode) else
                path.read_bytes() if stat.S_ISREG(mode) else None)
        result[str(path.relative_to(root))] = (mode, data)
    return result


class CustomScopeTests(unittest.TestCase):
    def test_actual_custom_rejects_unreviewed_version_before_any_tree_writes(self):
        # Execute the production customizer with only the container path relocated.
        cases = (
            ('unsupported', 'VERSION_NUMBER:=26.01.0-rc1\n', ''),
            ('reassigned', 'VERSION_NUMBER:=SNAPSHOT\noverride VERSION_NUMBER:=25.12.2\n', ''),
            ('malformed', 'VERSION_NUMBER:=SNAPSHOTgarbage\n', ''),
            ('stable', None, ''),
            ('override', 'VERSION_NUMBER:=SNAPSHOT\n', 'CONFIG_VERSION_NUMBER="26.01.0"\n'),
            ('assembly', 'VERSION_NUMBER:=SNAPSHOT\n', ''),
            ('opkg', 'VERSION_NUMBER:=SNAPSHOT\n', 'CONFIG_USE_APK=n\n'),
        )
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            hooks = base / 'hooks'
            hooks.mkdir()
            for name in ('external_packages.py', 'homewrk_dts.py', 'settings.sh'):
                (hooks / name).write_text((ROOT / 'scripts' / name).read_text().replace(
                    '/cache-scripts/', str(hooks) + '/'))
            custom = base / 'custom.sh'
            custom.write_text(CUSTOM.read_text().replace('/cache-scripts/', str(hooks) + '/'))
            for label, version, override in cases:
                with self.subTest(case=label):
                    root = base / label
                    for name in ('include', 'scripts', 'package', 'feeds/luci', 'feeds/packages',
                                 'tmp/info/empty', '.external-packages/empty'):
                        (root / name).mkdir(parents=True, exist_ok=True)
                    if label in ('assembly', 'opkg'):
                        import shutil
                        source = ROOT / 'tests/fixtures/snapshot-source'
                        for name in ('package/Makefile', 'include/rootfs.mk', 'include/image.mk'):
                            shutil.copyfile(source / name, root / name)
                        dts = root / 'target/linux/qualcommax/dts/ipq8174-homewrk.dts'
                        dts.parent.mkdir(parents=True)
                        dts.write_bytes((ROOT / 'tests/fixtures/homewrk/ipq8174-homewrk.dts').read_bytes())
                        caldata = root / 'package/base-files/files/lib/functions/caldata.sh'
                        caldata.parent.mkdir(parents=True)
                        caldata.write_bytes((ROOT / 'tests/fixtures/ath11k-caldata-helper.sh').read_bytes())
                        if label == 'assembly':
                            package = root / 'package/Makefile'
                            package.write_text(package.read_text().replace('$(curdir)/install:', 'changed/install:', 1))
                    if label == 'stable':
                        source = ROOT / 'tests/fixtures/stable-apk-source'
                        for name in ('package/Makefile', 'include/rootfs.mk', 'include/image.mk', 'include/version.mk'):
                            (root / name).write_bytes((source / name).read_bytes())
                    else:
                        (root / 'include/version.mk').write_text(version)
                    (root / '.config').write_text(override)
                    (root / 'scripts/projectsmirrors.json').write_text(
                        'https://mirror.cn/source\nhttps://keep.example/source\n')
                    (root / '.custom-revisions.tsv').write_text('existing Git provenance\n')
                    (root / '.external-packages/provenance.json').write_text('existing APK provenance\n')
                    (root / 'tmp/.packageinfo').write_text('existing index\n')
                    for name in ('luci-app-easyproxy', 'sing-box'):
                        path = root / 'package' / name / 'Makefile'
                        path.parent.mkdir()
                        path.write_text('existing ' + name + '\n')
                        (root / 'feeds/luci' / name).symlink_to(root / 'package' / name)
                    before = tree_contents(base)
                    result = subprocess.run(['bash', str(custom)], cwd=root, capture_output=True,
                                            text=True, env=dict(os.environ, DK_OPENWRT=str(root), TMPDIR=tmp))
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(before, tree_contents(base),
                                     'custom must reject before changing any fixture file/directory')
                    self.assertIn({'assembly': 'Unsupported upstream assembly boundary',
                                   'opkg': 'require APK and aarch64_cortex-a53'}.get(
                                       label, 'require reviewed ImmortalWrt Snapshot'), result.stderr)

    def test_homewrk_guard_failure_stops_all_downstream_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'package').mkdir()
            (root / 'scripts').mkdir()
            mirror = root / 'scripts/projectsmirrors.json'
            mirror.write_text('https://mirror.cn/source\n')
            dts = root / 'target/linux/qualcommax/dts/ipq8174-homewrk.dts'
            dts.parent.mkdir(parents=True)
            dts.write_text('unsupported upstream layout\n')
            custom = CUSTOM.read_text().replace('/cache-scripts/', str(ROOT / 'scripts') + '/')
            boundary = '''
python3() {
    if [ "$1" = "$REAL_EXTERNAL" ]; then return 0; fi
    command python3 "$@"
}
'''
            before = tree_contents(root)
            result = subprocess.run(['bash', '-euo', 'pipefail', '-c', boundary + custom],
                                    cwd=root, capture_output=True, text=True,
                                    env=dict(os.environ, DK_OPENWRT=tmp,
                                             REAL_EXTERNAL=str(ROOT / 'scripts/external_packages.py')))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('review MAC protection', result.stderr)
            self.assertEqual(before, tree_contents(root))

    def test_customization_preserves_native_bdf_and_temperature_and_patches_caldata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'package').mkdir()
            (root / 'include').mkdir()
            (root / 'include/version.mk').write_bytes(
                (ROOT / 'tests/fixtures/snapshot-apk-current/include/version.mk').read_bytes())
            for name in ('package/Makefile', 'include/rootfs.mk', 'include/image.mk'):
                (root / name).write_bytes((ROOT / 'tests/fixtures/snapshot-apk-current' / name).read_bytes())
            (root / 'tmp/info').mkdir(parents=True)
            (root / 'tmp/.packageinfo').write_text('old metadata')
            (root / 'tmp/info/.targetinfo-qualcommax').touch()
            (root / 'tmp/info/.scan-packageinfo.stamp').touch()
            dts = root / 'target/linux/qualcommax/dts/ipq8174-homewrk.dts'
            dts.parent.mkdir(parents=True)
            original_dts = (ROOT / 'tests/fixtures/homewrk/ipq8174-homewrk.dts').read_text()
            dts.write_text(original_dts)
            native_image = ('define Device/linksys_homewrk\n'
                            '\tDEVICE_PACKAGES += kmod-leds-pca963x ipq-wifi-linksys_homewrk\n'
                            'endef\nTARGET_DEVICES += linksys_homewrk\n\n'
                            'define Device/linksys_mx4x00\n'
                            '\tDEVICE_PACKAGES += ipq-wifi-linksys_mx4200\nendef\n')
            image = root / 'target/linux/qualcommax/image/ipq807x.mk'
            image.parent.mkdir(parents=True)
            image.write_text(native_image)
            tempinfo = root / 'package/emortal/autocore/files/tempinfo'
            tempinfo.parent.mkdir(parents=True)
            tempinfo.write_bytes((ROOT / 'tests/fixtures/tempinfo.sh').read_bytes())
            caldata = root / 'package/base-files/files/lib/functions/caldata.sh'
            caldata.parent.mkdir(parents=True)
            caldata.write_bytes((ROOT / 'tests/fixtures/ath11k-caldata-helper.sh').read_bytes())
            mirrors = root / 'scripts/projectsmirrors.json'
            mirrors.parent.mkdir()
            mirror_bytes = b'{"@GNU":[\n "https://mirrors.ustc.edu.cn/gnu",\n "https://ftp.gnu.org/gnu"\n]}\n'
            mirrors.write_bytes(mirror_bytes)
            ath = root / 'package/kernel/mac80211/ath.mk'
            ath.parent.mkdir(parents=True)
            ath.write_bytes((ROOT / 'tests/fixtures/ath-options.mk').read_bytes())
            ppe = root / 'target/linux/qualcommax/files/drivers/net/ethernet/qualcomm/qca_ppe_main.c'
            ppe.parent.mkdir(parents=True)
            ppe.write_bytes((ROOT / 'tests/fixtures/qca-ppe-setup.c').read_bytes())
            flow = ppe.with_name('qca_ppe_flow_offload.c')
            flow.write_bytes((ROOT / 'tests/fixtures/qca-ppe-flow.c').read_bytes())
            (root / 'package/system/rpcd').mkdir(parents=True)
            fw4 = root / 'package/network/config/firewall4'
            (fw4 / 'patches').mkdir(parents=True)
            (fw4 / 'Makefile').write_text('PKG_SOURCE_VERSION:=3722eadc088c3ab81389596ca9796112b436583a\n'
                                         'PKG_MIRROR_HASH:=a95c6cfe419c7d4e22bda5608aa6e46c67dadc9c7096879702d614cc498759d0\n')
            native = fw4 / 'patches/001-firewall4-add-support-for-fullcone-nat.patch'
            native.write_text('native fixture')
            radios = {'package/network/utils/iwinfo': 'iwinfo',
                      'feeds/luci/modules/luci-mod-network': 'luci'}
            status = 'feeds/luci/modules/luci-mod-status'
            for package in [*radios, status]:
                (root / package).mkdir(parents=True)
            env = dict(os.environ, DK_OPENWRT=tmp, DK_PROFILE=str(ROOT / 'user/default'), LOG=str(root / 'calls'),
                       HOMEWRK_HELPER=str(ROOT / 'scripts/homewrk_dts.py'),
                       REAL_EXTERNAL=str(ROOT / 'scripts/external_packages.py'))
            boundary = '''
sha256sum() {
    [ "$1" = "$DK_OPENWRT/package/network/config/firewall4/patches/001-firewall4-add-support-for-fullcone-nat.patch" ] || return 98
    printf 'ce720c5a15bcbf200b8706307c268157a550144d33424acf3680cd092aeb0111  %s\\n' "$1"
}
bash() {
    case "$1" in
        /cache-scripts/packages.sh) [ "$2" = "$DK_OPENWRT" ] && printf 'packages\\n' >> "$LOG";;
        /cache-scripts/settings.sh) printf 'settings\\n' >> "$LOG";;
        *) return 98;;
    esac
}
python3() {
    if [ "$1" = /cache-scripts/ath11k_backports.py ]; then
        [ "$#" = 2 ] && [ "$2" = "$DK_OPENWRT" ] || return 99
        printf 'ath11k\\n' >> "$LOG"
        return 0
    fi
    if [ "$1" = /cache-scripts/homewrk_dts.py ]; then
        printf 'homewrk\\n' >> "$LOG"
        shift
        command python3 "$HOMEWRK_HELPER" "$@"
        return "$?"
    fi
    if [ "$1" = /cache-scripts/external_packages.py ]; then
        [ "$3" = "$DK_OPENWRT" ] || return 99
        printf '%s\\n' "$2" >> "$LOG"
        shift
        command python3 "$REAL_EXTERNAL" "$@"
        return "$?"
    fi
    if [ "$1" = - ]; then command python3 "$@"; return "$?"; fi
    return 99
}
'''
            custom = CUSTOM.read_text().replace(
                '/cache-scripts/qca-ppe-', str(ROOT / 'scripts/qca-ppe-')).replace(
                '/cache-scripts/ath11k-options.patch', str(ROOT / 'scripts/ath11k-options.patch'))

            def customize():
                return subprocess.run(['bash', '-euo', 'pipefail', '-c', boundary + custom],
                                      cwd=root, env=env, text=True, capture_output=True)

            result = customize()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root / 'tmp/info/.targetinfo-qualcommax').is_file())
            self.assertFalse((root / 'tmp/info/.scan-packageinfo.stamp').exists())
            self.assertEqual((root / 'calls').read_text().splitlines(),
                             ['preflight', 'homewrk', 'ath11k', 'packages', 'prepare', 'settings'])
            self.assertEqual(native.read_bytes(), (ROOT / 'user/default/firewall4-fullcone.patch').read_bytes())
            for package, name in radios.items():
                installed = root / package / 'patches/999-txpower.patch'
                self.assertEqual(installed.read_bytes(), (ROOT / f'user/default/{name}-txpower.patch').read_bytes())
            for package, name in [('package/network/utils/iwinfo', 'iwinfo'),
                                  ('package/system/rpcd', 'rpcd'), (status, 'luci')]:
                installed = root / package / 'patches/998-scan.patch'
                self.assertEqual(installed.read_bytes(), (ROOT / f'user/default/{name}-scan.patch').read_bytes())
            self.assertIn('data->pppoe_valid && push ? PPPOE_SES_HLEN : 0', flow.read_text())
            self.assertIn('min_t(u32, eg_mtu, tuple->mtu)', flow.read_text())
            self.assertIn('min_t(u32, eg_mtu, ul->mtu);', flow.read_text())
            legacy, shared = ath.read_text().split('menu "Common Atheros wireless driver options"')
            self.assertIn('config PACKAGE_ATH_DFS', legacy)
            self.assertIn('config PACKAGE_ATH_DYNACK', legacy)
            self.assertIn('depends on PACKAGE_kmod-ath || PACKAGE_kmod-ath11k', shared)
            self.assertIn('config ATH_USER_REGD', shared)
            setup = ppe.read_text()
            self.assertIn('mode != PHY_INTERFACE_MODE_PSGMII', setup)
            self.assertIn('pcs->ops->pcs_config(', setup)
            self.assertIn('ret = ppe_shared_lane_init(ds);\n\tif (ret)\n\t\treturn ret;', setup)
            self.assertTrue((root / '.external-packages.mk').is_file())
            self.assertFalse((root / '.custom-revisions.tsv').exists())
            selector = r'qcom,(?:ath11k-)?calibration-variant\s*=\s*"[^"]+";'
            self.assertEqual(re.findall(selector, dts.read_text()),
                             re.findall(selector, original_dts))
            self.assertEqual(image.read_text(), native_image)
            self.assertIn('status = "disabled";', dts.read_text())
            self.assertEqual(caldata.read_text(),
                             (ROOT / 'tests/fixtures/ath11k-caldata-helper.sh').read_text().replace(
                                 '\tlocal target=$1\n',
                                 '\tlocal target=${1:-/lib/firmware/$FIRMWARE}\n', 1))
            self.assertEqual(tempinfo.read_bytes(),
                             (ROOT / 'tests/fixtures/tempinfo.sh').read_bytes())
            self.assertEqual(mirrors.read_bytes(), mirror_bytes)
            self.assertFalse((root / 'feeds/packages/libs/gnutls/Makefile').exists())

            # A call without its helper can still match both forward hunks.
            partial = setup[:setup.index('/* The PHY')] + setup[setup.index('static int qca_ppe_setup('):]
            ppe.write_text(partial)
            result = customize()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('partial shared lane backport', result.stderr)
            self.assertEqual(ppe.read_text(), partial)


if __name__ == '__main__':
    unittest.main()
