"""Signed Aurora/native offline APK tests; no compilation.

Integration inputs are reusable, external fixtures: MX_APK_SOURCE_FIXTURE holds
four untouched official assembly/version files; MX_APK_RUNTIME_FIXTURE contains a native
apk-wrapper, a signed mirror per repository and both public keys; MX_APK_ROOT_FIXTURE
is an isolated installed APK root with the native dependencies but without the old proxy packages.
Missing integration inputs skip explicitly, never substitute a fake verifier.
Synthetic root metadata below tests only verify_root failure handling, not APK
trust, source package compilation, sing-box execution or target runtime.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PROXY_APKS = ('luci-app-homeproxy', 'luci-i18n-homeproxy-zh-cn', 'sing-box-tiny')
PROXY_KMODS = ('kmod-inet-diag', 'kmod-nft-tproxy', 'kmod-tun')
CPU_PACKAGES = ('luci-app-cpufreq', 'luci-i18n-cpufreq-zh-cn')
CPU_FILES = ('www/luci-static/resources/view/cpufreq.js',
             'usr/share/rpcd/acl.d/luci-app-cpufreq.json',
             'usr/share/luci/menu.d/luci-app-cpufreq.json',
             'usr/lib/lua/luci/i18n/cpufreq.zh-cn.lmo')
RUNTIME_FILES = ('etc/config/homeproxy', 'usr/share/luci/menu.d/luci-app-homeproxy.json',
                 'usr/lib/lua/luci/i18n/homeproxy.zh-cn.lmo')
# v25.12.2 paths and modes observed in formal sysupgrade roots.
NATIVE_PAYLOAD = {
    'curl': ('usr/bin/curl', 0o755),
    'luci-base': ('www/cgi-bin/luci', 0o755),
    'luci-i18n-base-zh-cn': ('usr/lib/lua/luci/i18n/base.zh-cn.lmo', 0o644),
    'luci-mod-system': ('www/luci-static/resources/view/system/flash.js', 0o644),
}


def helper():
    spec = importlib.util.spec_from_file_location('external_packages', ROOT / 'scripts/external_packages.py')
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(test, name):
    value = os.environ.get(name)
    if not value and name == 'MX_APK_SOURCE_FIXTURE':
        value = str(ROOT / 'tests/fixtures/snapshot-source')
    if not value:
        test.skipTest('set ' + name + ' to an isolated real fixture; no verification substitute')
    assert value is not None
    path = Path(value)
    test.assertTrue(path.is_dir(), str(path))
    return path


def initialize(root, source):
    shutil.copytree(source, root, dirs_exist_ok=True)
    (root / '.config').write_text('CONFIG_USE_APK=y\nCONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n')
    helper().prepare(root)


def local_repositories(module, directory):
    return {tag: dict(repo, url=(directory / (tag + '-mirror')).as_uri(),
                      key=(directory / 'keys' / module.key_filename(tag, repo)).as_uri())
            for tag, repo in module.REPOSITORIES.items()}


class ExternalPackageTests(unittest.TestCase):
    def copy_source(self, root):
        shutil.copytree(ROOT / 'tests/fixtures/stable-apk-source', root, dirs_exist_ok=True)

    def tree(self, root):
        return {str(p.relative_to(root)): ('link', os.readlink(p)) if p.is_symlink()
                else ('file', p.read_bytes()) if p.is_file() else ('directory',)
                for p in root.rglob('*')}

    def test_bundled_stable_fixture_matches_recorded_native_bytes(self):
        source = ROOT / 'tests/fixtures/stable-apk-source'
        record = json.loads((source / 'provenance.json').read_text())
        self.assertEqual(record['tag'], 'v25.12.2')
        self.assertEqual(record['commit'], '4fc16f2985a358bd43bb522e43f05395fcbd6ed5')
        self.assertEqual({row['path'] for row in record['files']},
                         {'include/rootfs.mk', 'include/image.mk', 'include/version.mk', 'package/Makefile'})
        for row in record['files']:
            with self.subTest(path=row['path']):
                self.assertEqual(hashlib.sha256((source / row['path']).read_bytes()).hexdigest(), row['sha256'])
                self.assertEqual(row['url'], record['repository'].replace(
                    'https://github.com/', 'https://raw.githubusercontent.com/') +
                    '/' + record['commit'] + '/' + row['path'])

    def test_duplicate_native_or_patched_boundary_rejected_without_writes(self):
        for prepared in (False, True):
            for relative, marker in (('include/rootfs.mk', 'apk = '),
                                     ('package/Makefile', '\t$(call apk,$(TARGET_DIR)) add')):
                with self.subTest(prepared=prepared, path=relative), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    self.copy_source(root)
                    if prepared:
                        helper().prepare(root)
                    path = root / relative
                    text = path.read_text()
                    line = next(line for line in text.splitlines(True) if line.startswith(marker))
                    path.write_text(text + line)
                    before = self.tree(root)
                    with self.assertRaisesRegex(ValueError, 'Unsupported upstream assembly boundary'):
                        helper().prepare(root)
                    self.assertEqual(before, self.tree(root))

    def test_prepare_rejects_nonstable_or_malformed_version_without_any_writes(self):
        versions = ('SNAPSHOTgarbage', '25.12.2-rc1', '25.12.2beta1', 'v25.12.2', '25.12',
                    '25.12.2garbage', 'prefix25.12.2)', '$(unreviewed,25.12.2)')
        assignments = ['VERSION_NUMBER:=' + value + '\n' for value in versions]
        assignments += ['# missing version assignment\n',
                        'VERSION_NUMBER:=25.12.2\nVERSION_NUMBER:=26.01.0\n',
                        'VERSION_NUMBER:=25.12.2\nVERSION_NUMBER+=suffix\n',
                        'VERSION_NUMBER:=$(if $(VERSION_NUMBER),$(VERSION_NUMBER),26.01.0)\n']
        for version in assignments:
            with self.subTest(version=version), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.copy_source(root)
                (root / 'include/version.mk').write_text(version)
                (root / '.external-packages.mk').write_text('existing inputs\n')
                before = self.tree(root)
                with self.assertRaisesRegex(ValueError, 'require numeric ImmortalWrt stable'):
                    helper().prepare(root)
                self.assertEqual(before, self.tree(root))

    def test_version_override_is_checked_before_prepare_writes(self):
        configs = ['CONFIG_VERSION_NUMBER=' + value + '\n' for value in
                   ('"26.01.0"', '"SNAPSHOT"', '"25.12.2-rc1"', '25.12.2', '"25.12.3"')]
        configs += ['CONFIG_VERSION_NUMBER=""\nCONFIG_VERSION_NUMBER=""\n']
        for config in configs:
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.copy_source(root)
                (root / 'include/version.mk').write_text('VERSION_NUMBER:=25.12.2\n')
                (root / '.config').write_text(config)
                before = self.tree(root)
                with self.assertRaisesRegex(ValueError, 'without version override'):
                    helper().prepare(root)
                self.assertEqual(before, self.tree(root))

    def test_supported_versions_prepare_idempotently_without_defconfig(self):
        # Numeric future versions are compatibility probes, not claimed releases.
        for number in ('25.12.2', '25.12.10', '26.01.0', '30.12.123'):
            for version in ('VERSION_NUMBER:=' + number + '\n',
                            'VERSION_NUMBER:=$(call qstrip,$(CONFIG_VERSION_NUMBER))\n'
                            'VERSION_NUMBER:=$(if $(VERSION_NUMBER),$(VERSION_NUMBER),' + number + ')\n'):
                for override in ('', 'CONFIG_VERSION_NUMBER=""\n',
                                 'CONFIG_VERSION_NUMBER="' + number + '"\n'):
                    with self.subTest(number=number, version=version, override=override), tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        self.copy_source(root)
                        (root / 'include/version.mk').write_text(version)
                        (root / '.config').write_text(override)
                        helper().prepare(root)
                        before = self.tree(root)
                        helper().prepare(root)
                        self.assertEqual(before, self.tree(root))

    def test_pristine_source_boundary_failure_cannot_leave_partial_preparation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_source(root)
            path = root / 'include/rootfs.mk'
            path.write_text(path.read_text().replace('$(call mklibs,$(1))', '$(call unsupported,$(1))'))
            (root / '.external-packages.mk').write_text('preserve existing generated inputs\n')
            before = self.tree(root)
            with self.assertRaisesRegex(ValueError, 'Unsupported upstream assembly boundary'):
                helper().prepare(root)
            self.assertEqual(before, self.tree(root))

    def test_assembly_drift_rejected_by_preflight_prepare_and_snapshot_without_writes(self):
        mutations = (
            ('package/Makefile', '$(curdir)/install:', '$(curdir)/unreviewed-install:'),
            ('package/Makefile', '$$(cat $(TMP_DIR)/apk_install_list)', '$$(cat $(TMP_DIR)/changed_list)'),
            ('include/rootfs.mk', '--keys-dir', '--changed-keys-dir'),
            ('include/rootfs.mk', '$(call mklibs,$(1))', '$(call changed_mklibs,$(1))'),
            ('package/Makefile', '$(curdir)/index: FORCE', 'define rootfs_cache_key\nendef\n$(curdir)/index: FORCE'),
            ('package/Makefile', '"kernel=$(shell cat $(STAGING_DIR)/kernel.version)"', '"kernel=changed"'),
            ('include/image.mk', '$(call apk,$(mkfs_cur_target_dir)) --no-scripts', '$(call changed_apk,$(mkfs_cur_target_dir)) --no-scripts'),
            ('include/image.mk', 'ROOTFS_ID/$(1) :=', 'UNREVIEWED_ROOTFS_ID/$(1) :='),
        )
        for name, old, new in mutations:
            for operation in ('preflight', 'prepare', 'snapshot'):
                with self.subTest(name=name, old=old, operation=operation), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    self.copy_source(root)
                    helper().prepare(root)
                    path = root / name
                    path.write_text(path.read_text().replace(old, new))
                    (root / '.config').write_text('CONFIG_USE_APK=y\nCONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n')
                    (root / '.external-packages').mkdir()
                    (root / '.external-packages/provenance.json').write_text('existing evidence\n')
                    (root / 'sentinel-link').symlink_to('include/rootfs.mk')
                    before = self.tree(root)
                    with self.assertRaisesRegex(ValueError, 'Unsupported upstream assembly boundary'):
                        if operation == 'preflight':
                            helper().preflight(root)
                        elif operation == 'prepare':
                            helper().prepare(root)
                        else:
                            helper().snapshot(root, root / 'must-not-execute-apk')
                    self.assertEqual(before, self.tree(root))

    def test_snapshot_rejects_wrong_or_duplicate_package_manager_config_without_writes(self):
        valid = 'CONFIG_USE_APK=y\nCONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n'
        for config in (valid.replace('CONFIG_USE_APK=y', '# CONFIG_USE_APK=y'),
                       valid.replace('CONFIG_USE_APK=y', 'CONFIG_USE_APK=yes'),
                       valid + 'CONFIG_USE_APK=n\n',
                       valid.replace('aarch64_cortex-a53', 'aarch64_generic'),
                       valid + 'CONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n'):
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.copy_source(root)
                (root / '.config').write_text(config)
                (root / '.external-packages').mkdir()
                (root / '.external-packages/provenance.json').write_text('existing evidence\n')
                before = self.tree(root)
                with self.assertRaisesRegex(ValueError, 'require APK and aarch64_cortex-a53'):
                    helper().snapshot(root, root / 'must-not-execute-apk')
                self.assertEqual(before, self.tree(root))

    def test_snapshot_rechecks_changed_version_without_any_writes(self):
        for version, config in (('SNAPSHOTgarbage', ''), ('25.12.2-rc1', ''),
                                ('25.12.2', 'CONFIG_VERSION_NUMBER="26.01.0"\n')):
            with self.subTest(version=version, config=config), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.copy_source(root)
                helper().prepare(root)
                (root / 'include/version.mk').write_text('VERSION_NUMBER:=' + version + '\n')
                (root / '.config').write_text('CONFIG_USE_APK=y\nCONFIG_TARGET_ARCH_PACKAGES="aarch64_cortex-a53"\n' + config)
                (root / '.external-packages').mkdir()
                (root / '.external-packages/provenance.json').write_text('existing evidence\n')
                before = self.tree(root)
                with self.assertRaisesRegex(ValueError, 'require numeric ImmortalWrt stable'):
                    helper().snapshot(root, root / 'must-not-execute-apk')
                self.assertEqual(before, self.tree(root))

    def test_real_assembly_hooks_cover_common_and_device_rootfs(self):
        source = ROOT / 'tests/fixtures/stable-apk-source'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(source, root, dirs_exist_ok=True)
            helper().prepare(root)
            common = (root / 'package/Makefile').read_text()
            self.assertNotIn('rootfs_cache', common)
            self.assertIn('external_packages.py snapshot $(TOPDIR) $(STAGING_DIR_HOST)/bin/apk\n\t$(call apk,$(TARGET_DIR)) add', common)
            self.assertIn('$$(cat $(TMP_DIR)/apk_install_list) $(MX_EXTERNAL_PACKAGES) \\\n', common)
            for name in ('base-files', 'libc', 'kernel'):
                self.assertIn('"' + name + '=$(shell cat $(STAGING_DIR)/' + name + '.version)"', common)
            self.assertLess(common.index('$(MX_EXTERNAL_PACKAGES)'), common.index('$(CP) $(TARGET_DIR) $(TARGET_DIR_ORIG)'))
            shared = (root / 'include/rootfs.mk').read_text()
            self.assertIn('--no-network $(MX_EXTERNAL_REPOSITORIES)', shared)
            self.assertIn('external_packages.py verify-root $(1)', shared)
            self.assertIn('include $(TOPDIR)/.external-packages.mk', shared)
            devices = (root / 'include/image.mk').read_text()
            self.assertIn('$(call apk,$(mkfs_cur_target_dir))', devices)
            self.assertIn('$(call prepare_rootfs,$(mkfs_cur_target_dir)', devices)
            gate = next(line for line in devices.splitlines(True) if 'verify-advanced-reboot' in line)
            self.assertEqual(devices.replace(gate, '', 1), (source / 'include/image.mk').read_text())
            self.assertNotIn('file://', (root / 'files/etc/apk/repositories.d/customfeeds.list').read_text())
            before = self.tree(root)
            helper().prepare(root)
            self.assertEqual(before, self.tree(root))

    def test_snapshot_preflight_prepare_are_read_only_and_idempotent_respectively(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(fixture(self, 'MX_APK_SOURCE_FIXTURE'), root, dirs_exist_ok=True)
            before = self.tree(root)
            helper().preflight(root)
            self.assertEqual(before, self.tree(root))
            helper().prepare(root)
            self.assertFalse((root / 'files/etc/apk/repositories.d/customfeeds.list').exists())
            self.assertTrue((root / '.external-packages/files/etc/apk/repositories.d/customfeeds.list').is_file())
            before = self.tree(root)
            helper().prepare(root)
            self.assertEqual(before, self.tree(root))

    def test_snapshot_boundary_drift_rejected_before_refresh_or_writes(self):
        mutations = (
            ('include/image.mk', '$(call prepare_rootfs,$(mkfs_cur_target_dir),$(TOPDIR)/files,,mx-external)'),
            ('include/image.mk', 'ROOTFS_ID/$(1) :='),
            ('include/image.mk', 'target-dir-$$(ROOTFS_ID/$(3))'),
            ('include/rootfs.mk', '--keys-dir $(if $(filter mx-external,$(2))'),
            ('package/Makefile', 'define rootfs_cache_key\n'),
            ('package/Makefile', '$(eval ROOTFS_KEY:='),
            ('package/Makefile', '$(TOPDIR)/.external-packages/provenance.json \\'),
            ('package/Makefile', '$$(cat $(TMP_DIR)/apk_install_list) $(MX_EXTERNAL_PACKAGES)'),
            ('package/Makefile', 'kernel=$(subst -rc,_rc,'),
        )
        module = helper()
        for name, marker in mutations:
            with self.subTest(name=name, marker=marker), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                initialize(root, fixture(self, 'MX_APK_SOURCE_FIXTURE'))
                (root / '.external-packages/provenance.json').write_text('previous evidence\n')
                path = root / name
                text = path.read_text()
                self.assertEqual(text.count(marker), 1)
                path.write_text(text.replace(marker, 'changed-boundary'))
                before = self.tree(root)
                for run in (module.preflight, module.prepare, lambda p: module.snapshot(p, p / 'not-apk')):
                    with self.assertRaisesRegex(ValueError, 'Unsupported upstream assembly boundary'):
                        run(root)
                    self.assertEqual(before, self.tree(root))

    def test_snapshot_requires_applied_assembly_before_refresh(self):
        module = helper()
        for source in (fixture(self, 'MX_APK_SOURCE_FIXTURE'), ROOT / 'tests/fixtures/stable-apk-source'):
            with self.subTest(source=source.name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                initialize(root, source)
                provenance = root / '.external-packages/provenance.json'
                provenance.parent.mkdir(exist_ok=True)
                provenance.write_text('previous evidence\n')
                # Restoring one native file leaves the Make refresh hook active
                # but removes the APK trust and repository wiring it relies on.
                recipe = root / 'include/rootfs.mk'
                recipe.write_bytes((source / 'include/rootfs.mk').read_bytes())
                before = self.tree(root)
                module.preflight(root)  # Recognized input can still be prepared.
                with patch.object(module, 'download', side_effect=AssertionError('refresh started')) as download:
                    with self.assertRaisesRegex(ValueError, 'External APK assembly is not prepared: include/rootfs.mk'):
                        module.snapshot(root, root / 'must-not-execute-apk')
                    download.assert_not_called()
                self.assertEqual(before, self.tree(root))

    def test_snapshot_validates_generated_make_fragment_before_refresh(self):
        module = helper()
        for source in (fixture(self, 'MX_APK_SOURCE_FIXTURE'), ROOT / 'tests/fixtures/stable-apk-source'):
            for fault in ('valid', 'empty', 'missing', 'different-bytes', 'symlink'):
                with self.subTest(source=source.name, fault=fault), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    initialize(root, source)
                    provenance = root / '.external-packages/provenance.json'
                    provenance.parent.mkdir(exist_ok=True)
                    provenance.write_text('previous evidence\n')
                    fragment = root / '.external-packages.mk'
                    if fault == 'empty':
                        fragment.write_bytes(b'')
                    elif fault == 'missing':
                        fragment.unlink()
                    elif fault == 'different-bytes':
                        fragment.write_bytes(fragment.read_bytes().replace(b'\n', b'\r\n'))
                    elif fault == 'symlink':
                        fragment.rename(root / 'fragment-copy')
                        fragment.symlink_to('fragment-copy')
                    before = self.tree(root)
                    module.preflight(root)  # The pristine/reprepare gate is not the refresh gate.
                    self.assertEqual(before, self.tree(root))

                    def stop_at_download(*args):
                        self.assertFalse(provenance.exists())
                        raise RuntimeError('reached refresh download')

                    with patch.object(module, 'download', side_effect=stop_at_download) as download:
                        if fault == 'valid':
                            with self.assertRaisesRegex(RuntimeError, 'reached refresh download'):
                                module.snapshot(root, root / 'must-not-execute-apk')
                            download.assert_called_once()
                        else:
                            with self.assertRaisesRegex(ValueError, r'\.external-packages\.mk'):
                                module.snapshot(root, root / 'must-not-execute-apk')
                            download.assert_not_called()
                            self.assertEqual(before, self.tree(root))

    def test_native_snapshot_make_cache_and_isolated_root(self):
        """Execute native install/key/copy rules with harmless APK boundaries."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            initialize(root, fixture(self, 'MX_APK_SOURCE_FIXTURE'))
            (root / 'include/feeds.mk').touch()
            for name in ('packages.adb', 'bin/tar', 'bin/gzip', '.build'):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text('native key input\n')
            (root / 'staging-root').mkdir()
            for name in ('base-files', 'libc', 'kernel'):
                (root / (name + '.version')).write_text('1-rc2\n')
            for name, body in (
                ('bin/apk', 'printf "<%s>\\n" "$@" >> args; echo apk >> events; '
                            'case " $* " in *" del "*) [ "${FAIL_DEL:-no}" = yes ] && exit 9; '
                            'rm -f device/lib/apk/db/installed; cp homewrk-db device/lib/apk/db/installed; '
                            'find device -name "*advanced-reboot*" -type f -delete;; '
                            '*" add native-extra "*) printf "\\nP:native-extra\\nV:2.0~new-r1\\n" >> device/lib/apk/db/installed;; esac'),
                ('hash', 'sha256sum | cut -d " " -f1'),
            ):
                path = root / name
                path.write_text('#!/bin/sh\n' + body + '\n')
                path.chmod(0o755)
            script = root / 'external.py'
            script.write_text('import os, shutil, sys\nfrom pathlib import Path\n'
                              'if sys.argv[1] == "snapshot":\n'
                              '    if os.environ.get("FAIL") == "yes": sys.exit(19)\n'
                              '    shutil.copyfile("next.json", ".external-packages/provenance.json")\n'
                              '    Path(".external-packages/files/etc/apk/keys").mkdir(exist_ok=True)\n'
                              '    Path(".external-packages/files/etc/apk/keys/eamonxg.pem").touch()\n'
                              '    with open("events", "a") as f: f.write("refresh\\n")\n'
                              'else:\n'
                              '    if sys.argv[1] == "verify-device":\n'
                              f'        sys.exit(__import__("subprocess").call([sys.executable, {str(ROOT / "scripts/external_packages.py")!r}, *sys.argv[1:]]))\n'
                              '    assert Path(sys.argv[2], "etc/apk/keys/eamonxg.pem").is_file()\n'
                              '    with open("events", "a") as f: f.write("verify\\n")\n')
            for relative in ('package/Makefile', 'include/rootfs.mk', 'include/image.mk'):
                path = root / relative
                text = path.read_text().replace('/cache-scripts/external_packages.py', str(script))
                if relative == 'include/rootfs.mk':
                    # Only native postinstall commands need runnable target hooks.
                    start = text.index('\t@( \\\n')
                    end = text.index('\n\n', start)
                    text = text[:start] + text[end:]
                path.write_text(text)
            image = (root / 'include/image.mk').read_text()
            device = image[image.index('apk_target = '):image.index('\n$(KDIR)/root.%:')]
            (root / 'harness.mk').write_text(
                f'TOPDIR:={root}\nINCLUDE_DIR:=$(TOPDIR)/include\nTMP_DIR:=$(TOPDIR)\n'
                'STAGING_DIR:=.\nSTAGING_DIR_HOST:=.\nSTAGING_DIR_ROOT:=staging-root\n'
                'PACKAGE_DIR_ALL:=.\nBUILD_KEY_APK_SEC:=private.pem\nBUILD_KEY_APK_PUB:=public.pem\n'
                'SOURCE_DATE_EPOCH:=1\nMKHASH:=./hash\nTARGET_ROOTFS_DIR:=.\nBOARD:=test\n'
                'TARGET_DIR:=common\nCONFIG_USE_APK:=y\nCONFIG_SIGNED_PACKAGES:=y\n'
                'CP:=cp -a\nXARGS:=xargs -r\nfile_copy = cp -a $(1) $(2)\n'
                'include package/Makefile\n'
                'mkfs_cur_target_dir:=device\nmkfs_packages_add:=native-extra\n'
                'ROOTFS_ID/linksys_mx4200v1:=test\nROOTFS_ID/linksys_mx4200v2:=test\n'
                'ROOTFS_ID/linksys_mx4300:=peer\nROOTFS_ID/linksys_homewrk:=homewrk-test\n'
                'ifeq ($(DEVICE_OVERRIDE),yes)\nROOTFS_ID/linksys_mx4200v1:=homewrk-test\nendif\n'
                'mkfs_packages_remove = $(if $(filter homewrk-test,$*),luci-app-advanced-reboot luci-i18n-advanced-reboot-zh-cn)\n'
                + device + '\nFORCE:\n'
                'ramboot:\n\tmkdir -p ram\n\t$(call apk,ram) add luci\n\t$(call prepare_rootfs,ram)\n'
                # All tool/index inputs are prebuilt for this make test.
                'package/merge package/merge-index: ; @:\n')
            def run(target, **overrides):
                return subprocess.run(['make', '--no-print-directory', '-sf', 'harness.mk', target,
                                       *[f'{k}={v}' for k, v in overrides.items()]],
                                      cwd=root, capture_output=True, text=True)

            for provenance, cache_hit in (('signed-A', False), ('signed-A', True), ('signed-B', False)):
                (root / 'next.json').write_text(provenance)
                (root / 'events').unlink(missing_ok=True)
                result = run('package/install')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((root / 'events').read_text().splitlines(),
                                 ['refresh', 'verify'] if cache_hit else ['refresh', 'apk', 'verify'])
            args = (root / 'args').read_text()
            for tag, repo in helper().REPOSITORIES.items():
                for name in repo['packages']:
                    self.assertIn(f'<{name}@{tag}>', args)
            self.assertIn('<kernel=1_rc2>', args)
            (root / 'events').unlink()
            result = run('package/install', FAIL='yes')
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / 'events').exists())
            self.assertTrue((root / 'common').is_dir(), 'failed prerequisite ran native rm')

            app = 'luci-app-advanced-reboot'
            advanced = (f'usr/share/luci/menu.d/{app}.json', f'usr/share/rpcd/acl.d/{app}.json',
                        'www/luci-static/resources/view/system/advanced-reboot.js',
                        'usr/lib/lua/luci/i18n/advanced-reboot.zh-cn.lmo')
            common = root / 'root.orig-test'
            db = common / 'lib/apk/db/installed'
            db.parent.mkdir(parents=True)
            (root / 'homewrk-db').write_text('P:base-files\nV:1\n')
            db.write_text(''.join(f'P:{p}\nV:1\n\n' for p in ('luci-i18n-advanced-reboot-zh-cn', app)) +
                          (root / 'homewrk-db').read_text())
            for name in advanced:
                path = common / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('native fixture\n')
            for target in ('target-dir-test', 'ramboot'):
                (root / 'args').unlink()
                (root / 'events').unlink(missing_ok=True)
                result = run(target)
                self.assertEqual(result.returncode, 0, result.stderr)
                formal = target == 'target-dir-test'
                args = (root / 'args').read_text()
                self.assertEqual('eamonxg' in args, formal)
                self.assertEqual('--no-network' in args, formal)
                self.assertEqual((root / 'events').read_text().splitlines(),
                                 ['apk', 'verify'] if formal else ['apk'])
                target_root = root / ('device' if formal else 'ram')
                for path in helper().runtime_feeds():
                    self.assertEqual((target_root / path).is_file(), formal)
                self.assertEqual((target_root / 'etc/apk/keys/eamonxg.pem').is_file(), formal)

            self.assertEqual(run('target-dir-homewrk-test').returncode, 0)
            self.assertEqual(run('target-dir-peer').returncode, 0)
            manifests = root / '.device-manifests'
            self.assertEqual({path.name for path in manifests.iterdir()},
                             {name + '.manifest' for name in ('linksys_homewrk', 'linksys_mx4200v1',
                                                              'linksys_mx4200v2', 'linksys_mx4300')})
            self.assertEqual((manifests / 'linksys_homewrk.manifest').read_text(),
                             'base-files - 1\nnative-extra - 2.0~new-r1\n')
            for board in ('linksys_mx4200v1', 'linksys_mx4200v2', 'linksys_mx4300'):
                self.assertEqual((manifests / (board + '.manifest')).read_text(),
                                 'base-files - 1\nluci-app-advanced-reboot - 1\n'
                                 'luci-i18n-advanced-reboot-zh-cn - 1\nnative-extra - 2.0~new-r1\n')
            for node in ('device', 'ram', 'root.orig-test', 'files'):
                self.assertFalse(list((root / node).rglob('*.manifest')))
            before = self.tree(manifests)
            result = run('target-dir-homewrk-test', DEVICE_OVERRIDE='yes')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Ambiguous HomeWRK device root', result.stderr)
            self.assertEqual(self.tree(manifests), before)
            result = run('target-dir-homewrk-test', FAIL_DEL='yes')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('HomeWRK Advanced Reboot residue', result.stderr)
            orphan = root / 'files' / advanced[0]
            orphan.parent.mkdir(parents=True)
            orphan.write_text('orphan menu from common overlay')
            result = run('target-dir-homewrk-test')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(advanced[0], result.stderr)
            orphan.unlink()
            orphan.with_name('renamed.json').write_text('{"admin/system/advanced-reboot": {"order": 91}}')
            result = run('target-dir-homewrk-test')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('HomeWRK Advanced Reboot menu route', result.stderr)
            orphan.with_name('renamed.json').unlink()
            original = db.read_text()
            for broken in ('P:duplicate\nV:1\n\nP:duplicate\nV:2\n\n', 'P:versionless\n\n'):
                db.write_text(broken + original)
                result = run('target-dir-test')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Invalid package identity in installed APK database', result.stderr)
                self.assertEqual(self.tree(manifests), before)
            db.write_text(original)
            result = run('target-dir-unknown')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unknown Advanced Reboot device scope', result.stderr)

    def test_native_stable_device_rule_verifies_the_final_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_source(root)
            helper().prepare(root)
            image = (root / 'include/image.mk').read_text().replace(
                '/cache-scripts/external_packages.py', str(ROOT / 'scripts/external_packages.py'))
            # Use native profile -> package hash -> target stem -> root path.
            mkfs = image[image.index('target_params = '):image.index('\nKDIR=')]
            device = image[image.index('mkfs_packages = '):image.index('\n$(KDIR)/root.%:')]
            mapping = image[image.index('define merge_packages\n'):image.index('\ndefine Device/Check\n')]
            apps = 'luci-app-advanced-reboot luci-i18n-advanced-reboot-zh-cn'
            menu = 'usr/share/luci/menu.d/luci-app-advanced-reboot.json'
            common = root / 'root.orig-test'
            module = helper()
            packages = [dict(name=pkg, version='1', repository=tag)
                        for tag, repo in module.REPOSITORIES.items() for pkg in repo['packages']]
            base_db = ''.join(f'P:{pkg}\nV:1\n\n' for pkg in (
                'base-files', *PROXY_KMODS, *CPU_PACKAGES, *NATIVE_PAYLOAD,
                *(row['name'] for row in packages)))
            (common / 'etc/apk').mkdir(parents=True)
            (common / 'etc/apk/world').write_text(''.join(
                f"{row['name']}@{row['repository']}\n" for row in packages))
            keys = []
            for tag, repo in module.REPOSITORIES.items():
                key = root / 'files/etc/apk/keys' / module.key_filename(tag, repo)
                key.parent.mkdir(parents=True, exist_ok=True)
                key.write_text('fixture, not a signing key\n')
                keys.append(dict(name=tag, key_sha256=hashlib.sha256(key.read_bytes()).hexdigest()))
            provenance = root / '.external-packages/provenance.json'
            provenance.parent.mkdir()
            provenance.write_text(json.dumps(dict(packages=packages, repositories=keys)))
            db = common / 'lib/apk/db/installed'
            db.parent.mkdir(parents=True)
            db.write_text(base_db + ''.join(f'P:{pkg}\nV:1\n\n' for pkg in apps.split()))
            (root / 'without-advanced').write_text(base_db)
            for name in (menu, 'usr/share/rpcd/acl.d/luci-app-advanced-reboot.json',
                         'www/luci-static/resources/view/system/advanced-reboot.js',
                         'usr/lib/lua/luci/i18n/advanced-reboot.zh-cn.lmo',
                         *RUNTIME_FILES, *CPU_FILES, 'usr/bin/sing-box',
                         *(name for name, _ in NATIVE_PAYLOAD.values())):
                path = common / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{}\n')
            (common / 'usr/bin/sing-box').chmod(0o755)
            for name, mode in NATIVE_PAYLOAD.values():
                (common / name).chmod(mode)
            apk = root / 'apk'
            apk.write_text('#!/bin/sh\n'
                           'case " $* " in\n'
                           '  *" del "*) echo del >> calls; [ "$FAIL_DEL" != yes ] || exit 9;\n'
                           '    cp without-advanced "$1/lib/apk/db/installed" &&\n'
                           '    find "$1" -name "*advanced-reboot*" -type f -delete;;\n'
                           '  *" add "*) echo add >> calls;\n'
                           '    if [ -n "$LOSE_PACKAGE" ]; then\n'
                           '      awk -v pkg="$LOSE_PACKAGE" \'BEGIN { RS=""; ORS="\\n\\n" } $1 != "P:" pkg\' \\\n'
                           '        "$1/lib/apk/db/installed" > after-add && mv after-add "$1/lib/apk/db/installed";\n'
                           '    fi;;\n'
                           '  *) exit 2;;\nesac\n')
            apk.chmod(0o755)
            native_rootfs = (root / 'include/rootfs.mk').read_text().replace(
                '/cache-scripts/external_packages.py', str(ROOT / 'scripts/external_packages.py'))
            start = native_rootfs.index('define prepare_rootfs\n')
            end = native_rootfs.index('\nendef', start)
            postinstall = native_rootfs.index('\t@( \\\n', start)
            # Retain native overlay and final checks; no target postinst scripts run.
            prepare_rootfs = native_rootfs[start:postinstall] + native_rootfs[native_rootfs.index('\n\n', postinstall):end]
            (root / 'harness.mk').write_text(
                f'TOPDIR:={root}\nKDIR:={root}\nTARGET_DIR_ORIG:=root.orig-test\n'
                'CONFIG_USE_APK:=y\nCP:=cp -a\nMKHASH:=./hash\nTARGET_PER_DEVICE_ROOTFS:=1\n'
                'file_copy = cp -a $(1) $(2)\napk = ./apk $(1)\nDEVICE_CHECK_PROFILE = y\n'
                'XARGS:=xargs -r\n' + prepare_rootfs + '\nendef\n' + mkfs + mapping + '\n'
                f'DEVICE_PACKAGES:=native-extra {" ".join("-" + pkg for pkg in apps.split())}\n'
                '$(eval $(call Device/Check/Common,linksys_homewrk))\n'
                'DEVICE_PACKAGES:=native-extra kmod-hci-uart\n'
                '$(foreach model,mx4200v1 mx4200v2,$(eval $(call Device/Check/Common,linksys_$(model))))\n'
                'DEVICE_PACKAGES:=native-extra\n'
                '$(eval $(call Device/Check/Common,linksys_mx4300))\n'
                'ifeq ($(DEVICE_OVERRIDE),yes)\nROOTFS_ID/linksys_mx4200v1:=$(ROOTFS_ID/linksys_homewrk)\nendif\n'
                'homewrk: target-dir-$(ROOTFS_ID/linksys_homewrk)\n'
                '$(foreach model,mx4200v1 mx4200v2 mx4300,$(eval $(model): target-dir-$(ROOTFS_ID/linksys_$(model))))\n'
                'unknown: target-dir-unmapped\n'
                'ambiguous: target-dir-$(ROOTFS_ID/linksys_homewrk)\n'
                + device + '\nFORCE:\n')
            hash_tool = root / 'hash'
            hash_tool.write_text('#!/bin/sh\nmd5sum | cut -d " " -f1\n')
            hash_tool.chmod(0o755)

            def run(target, *args, calls):
                (root / 'calls').unlink(missing_ok=True)
                result = subprocess.run(['make', '--no-print-directory', '-sf', 'harness.mk', target, *args],
                                        cwd=root, text=True, capture_output=True)
                log = root / 'calls'
                self.assertEqual(log.read_text().splitlines() if log.exists() else [], calls, result.stderr)
                return result

            for target in ('homewrk', 'mx4200v1', 'mx4200v2', 'mx4300'):
                calls = ['del', 'add'] if target == 'homewrk' else ['add']
                result = run(target, calls=calls)
                self.assertEqual(result.returncode, 0, result.stderr)
                for pkg in NATIVE_PAYLOAD:
                    with self.subTest(model=target, package=pkg):
                        result = run(target, 'LOSE_PACKAGE=' + pkg, calls=calls)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('Missing standard firmware package: ' + pkg, result.stderr)
                # A valid common root can lose a key file during the native overlay.
                for name, _ in NATIVE_PAYLOAD.values():
                    with self.subTest(model=target, file=name):
                        invalid = root / 'files' / name
                        invalid.parent.mkdir(parents=True, exist_ok=True)
                        invalid.touch()
                        result = run(target, calls=calls)
                        invalid.unlink()
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('Invalid standard firmware file: ' + name, result.stderr)
            result = run('homewrk', 'FAIL_DEL=yes', calls=['del', 'add'])
            self.assertNotEqual(result.returncode, 0, 'native Make ignored apk del failure and accepted residue')
            self.assertIn('HomeWRK Advanced Reboot residue', result.stderr)
            orphan = root / 'files' / menu
            orphan.parent.mkdir(parents=True)
            orphan.write_text('{}\n')
            result = run('homewrk', calls=['del', 'add'])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(menu, result.stderr)
            orphan.rename(orphan.with_name('renamed.json'))
            orphan.with_name('renamed.json').write_text('{"admin/system/advanced-reboot": {}}\n')
            result = run('homewrk', calls=['del', 'add'])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('HomeWRK Advanced Reboot menu route', result.stderr)
            # Unknown has no native package actions but must still run the gate.
            result = run('unknown', calls=[])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unknown Advanced Reboot device scope', result.stderr)
            result = run('ambiguous', 'DEVICE_OVERRIDE=yes', calls=['del', 'add'])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unknown Advanced Reboot device scope', result.stderr)

    def test_native_stable_recipe_stops_before_add_when_signed_refresh_fails(self):
        """Execute native add lines with a harmless APK boundary, no compilation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.copy_source(root)
            helper().prepare(root)
            text = (root / 'package/Makefile').read_text()
            start = text.index('\tpython3 /cache-scripts/external_packages.py snapshot')
            end = text.index('\n', text.index('"kernel=$(shell cat $(STAGING_DIR)/kernel.version)"', start))
            recipe = text[start:end]
            recipe = recipe.replace('python3 /cache-scripts/external_packages.py snapshot $(TOPDIR) $(STAGING_DIR_HOST)/bin/apk',
                                    'test "$(FAIL)" != yes && touch signed-refresh')
            (root / 'apk_install_list').write_text('native-package\n')
            for name in ('base-files', 'libc', 'kernel'):
                (root / (name + '.version')).write_text('native-version\n')
            (root / 'harness.mk').write_text(
                'TOPDIR:=' + str(root) + '\nTMP_DIR:=$(TOPDIR)\nSTAGING_DIR:=$(TOPDIR)\n'
                'TARGET_DIR:=unused-root\nARCH_PACKAGES:=aarch64_cortex-a53\n'
                'PACKAGE_DIR_ALL:=native-repository\nCONFIG_SIGNED_PACKAGES:=y\n'
                'include $(TOPDIR)/.external-packages.mk\n'
                'apk = printf "%s\\n"\n.PHONY: install\ninstall:\n' + recipe + ' >args\n')
            for fail in (False, True):
                for name in ('args', 'signed-refresh'):
                    (root / name).unlink(missing_ok=True)
                result = subprocess.run(['make', '--no-print-directory', '-sf', 'harness.mk', 'install',
                                         'FAIL=' + ('yes' if fail else 'no')], cwd=root, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, not fail, result.stderr)
                self.assertEqual((root / 'args').exists(), not fail)
                if not fail:
                    args = (root / 'args').read_text().splitlines()
                    self.assertIn('native-package', args)
                    for name in helper().REPOSITORIES['eamonxg']['packages']:
                        self.assertIn(name + '@eamonxg', args)
                    for name in ('base-files', 'libc', 'kernel'):
                        self.assertIn(name + '=native-version', args)
                    self.assertTrue((root / 'signed-refresh').exists())

    def test_signed_snapshot_preserves_official_bytes_and_rejects_tampering(self):
        runtime = fixture(self, 'MX_APK_RUNTIME_FIXTURE')
        module = helper()
        apk = runtime / 'apk-wrapper'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            initialize(root, fixture(self, 'MX_APK_SOURCE_FIXTURE'))
            for tag in module.REPOSITORIES:
                shutil.copytree(runtime / (tag + '-mirror'), root / (tag + '-mirror'))
            repositories = local_repositories(module, root)
            for tag, repo in repositories.items():
                repo['key'] = (runtime / 'keys' / module.key_filename(tag, repo)).as_uri()
            module.snapshot(root, apk, repositories)
            provenance = root / '.external-packages/provenance.json'
            key_path = 'etc/apk/keys/eamonxg.pem'
            self.assertFalse((root / 'files' / key_path).exists())
            self.assertEqual((root / '.external-packages/files' / key_path).read_bytes(),
                             (runtime / 'keys/eamonxg.pem').read_bytes())
            self.assertFalse((root / '.external-packages/files/etc/apk/keys/immortalwrt-snapshots.pem').exists())
            record = json.loads(provenance.read_text())
            self.assertEqual({p['name'] for p in record['packages']},
                             {p for repo in repositories.values() for p in repo['packages']})
            for tag in repositories:
                self.assertEqual((root / (tag + '-mirror/packages.adb')).read_bytes(),
                                 (root / '.external-packages' / tag / 'packages.adb').read_bytes())
            for row in record['packages']:
                self.assertEqual((root / (row['repository'] + '-mirror') / row['filename']).read_bytes(),
                                 (root / '.external-packages' / row['repository'] / row['filename']).read_bytes())
            tag = 'immortalwrt_luci'
            index = root / (tag + '-mirror/packages.adb')
            saved = index.read_bytes()
            index.write_bytes(saved[:-16] + b'x' * 16)
            with self.assertRaises(subprocess.CalledProcessError):
                module.snapshot(root, apk, repositories)
            self.assertFalse(provenance.exists())
            index.write_bytes(saved)
            # A different trusted feed cannot sign the official LuCI index.
            index.write_bytes((root / 'eamonxg-mirror/packages.adb').read_bytes())
            with self.assertRaises(subprocess.CalledProcessError):
                module.snapshot(root, apk, repositories)
            self.assertFalse(provenance.exists())
            index.write_bytes(saved)
            key = root / 'wrong-key.pem'
            key.write_text('not an upstream public key\n')
            repositories[tag]['key'] = key.as_uri()
            with self.assertRaisesRegex(ValueError, 'signing key changed'):
                module.snapshot(root, apk, repositories)
            self.assertFalse(provenance.exists())
            repositories[tag]['key'] = (runtime / 'keys/immortalwrt-snapshots.pem').as_uri()
            # Restore successful provenance before testing a failed package refresh.
            module.snapshot(root, apk, repositories)
            package = root / (tag + '-mirror') / next(
                row['filename'] for row in record['packages'] if row['name'] == 'luci-app-homeproxy')
            saved = package.read_bytes()
            package.write_bytes(saved[:-5] + b'xxxxx')
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                module.snapshot(root, apk, repositories)
            self.assertFalse(provenance.exists())

    def test_offline_add_and_per_device_recompute_keep_updatable_world(self):
        runtime = fixture(self, 'MX_APK_RUNTIME_FIXTURE')
        pristine = fixture(self, 'MX_APK_ROOT_FIXTURE')
        module = helper()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            initialize(root, fixture(self, 'MX_APK_SOURCE_FIXTURE'))
            repositories = local_repositories(module, runtime)
            module.snapshot(root, runtime / 'apk-wrapper', repositories)
            image = root / 'rootfs'
            shutil.copytree(pristine, image, symlinks=True,
                            ignore=shutil.ignore_patterns('dev', 'proc', 'sys'))
            command = [str(runtime / 'apk-wrapper'), '--root', str(image), '--keys-dir',
                       str(root / '.external-packages/keys'), '--arch', module.ARCH,
                       '--repositories-file', '/dev/null', '--no-scripts', '--no-logfile', '--no-network']
            for tag in repositories:
                command += ['--repository-config', '@' + tag + ' ' +
                            (root / '.external-packages' / tag / 'packages.adb').as_uri()]
            wanted = [p + '@' + tag for tag, repo in repositories.items() for p in repo['packages']]
            subprocess.run(command + ['add', *wanted], check=True, capture_output=True, text=True)
            shutil.copytree(root / '.external-packages/files', image, dirs_exist_ok=True)
            record = json.loads((root / '.external-packages/provenance.json').read_text())

            def assert_native_root(target, native):
                query_command = [arg for arg in native if arg != '--no-scripts']
                result = subprocess.run(query_command + ['query', '--fields', 'name,version', '--format', 'json',
                                                  '--installed', '*'], check=True, capture_output=True, text=True)
                rows = json.loads(result.stdout)
                if isinstance(rows, dict):
                    rows = rows['packages']
                installed = {row['name']: row['version'] for row in rows}
                self.assertEqual(module.installed_packages(target, strict=True), installed)
                self.assertNotIn('sing-box', installed)
                self.assertTrue(all(name in installed for name in PROXY_KMODS))
                world = (target / 'etc/apk/world').read_text().splitlines()
                for row in record['packages']:
                    self.assertEqual(installed[row['name']], row['version'])
                    self.assertIn(row['name'] + '@' + row['repository'], world)
                # An uncustomized fixture can lack project-specific packages.
                if 'luci-app-cpufreq' in installed:
                    module.verify_root(target, root / '.external-packages/provenance.json')
                else:
                    with self.assertRaisesRegex(ValueError, 'Missing CPU performance package'):
                        module.verify_root(target, root / '.external-packages/provenance.json')

            assert_native_root(image, command)
            for device in ('mx4200v1', 'mx4200v2', 'mx4300', 'homewrk'):
                target = root / ('device-' + device)
                shutil.copytree(image, target, symlinks=True)
                device_command = [str(target) if arg == str(image) else arg for arg in command]
                subprocess.run(device_command + ['del', 'luci-i18n-aurora-config-zh-cn'],
                               check=True, capture_output=True, text=True)
                missing = subprocess.run([arg for arg in device_command if arg != '--no-scripts'] +
                                         ['query', '--format', 'json', '--installed', 'luci-i18n-aurora-config-zh-cn'],
                                         capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(missing.stdout), [])
                subprocess.run(device_command + ['add', 'luci-i18n-aurora-config-zh-cn@eamonxg'],
                               check=True, capture_output=True, text=True)
                assert_native_root(target, device_command)
            # Use the generated runtime repository file for LuCI's query and
            # upgrade path, relocating only download URLs to the frozen mirrors.
            generated = module.runtime_feeds()
            for path, expected in generated.items():
                self.assertEqual((image / path).read_text(), expected)
            # A retained sysupgrade may restore the editable Aurora file from
            # an older image. It must not replace the official proxy tags.
            custom = image / module.RUNTIME_FEEDS
            custom.write_text('@eamonxg ' + module.REPOSITORIES['eamonxg']['url'] + '/packages.adb\n'
                              '# retained local configuration\n')
            feed_text = ''.join((image / path).read_text() for path in generated)
            for tag, repo in module.REPOSITORIES.items():
                feed_text = feed_text.replace(repo['url'], repositories[tag]['url'])
            fixture_feed = root / 'runtime-repositories.list'
            fixture_feed.write_text(feed_text)
            query = [str(runtime / 'apk-wrapper'), '--root', str(image), '--arch', module.ARCH,
                     '--keys-dir', str(image / 'etc/apk/keys'), '--repositories-file', str(fixture_feed),
                     '--no-network', '--no-logfile']
            for args in (['query', '--fields', 'all', '--format', 'json', '--installed', '--from', 'system', '*'],
                         ['query', '--fields', 'all', '--format', 'json', '--available', '*']):
                result = subprocess.run(query + args, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                for name in (name for repo in repositories.values() for name in repo['packages']):
                    self.assertIn(name, result.stdout)
            subprocess.run(query + ['--no-scripts', 'upgrade', '--simulate', *(row['name'] for row in record['packages'])],
                           check=True, capture_output=True, text=True)
            aurora = json.loads((image / 'usr/share/luci/menu.d/luci-app-aurora.json').read_text())
            self.assertTrue(aurora)
            self.assertTrue(all(not path.startswith('admin/services/') for path in aurora))

    def test_theme_feed_and_source_package_contract(self):
        module = helper()
        self.assertEqual(set(module.REPOSITORIES), {'eamonxg', 'immortalwrt_luci', 'immortalwrt_packages'})
        self.assertEqual(module.REPOSITORIES['eamonxg']['packages'],
                         ['luci-theme-aurora', 'luci-app-aurora-config', 'luci-i18n-aurora-config-zh-cn'])
        self.assertEqual(module.REPOSITORIES['eamonxg']['url'], 'https://openwrt.eamonxg.fun/snapshots/apk')
        recipe = (ROOT / 'user/default/config.diff').read_text()
        for name in (*PROXY_APKS, 'sing-box'):
            self.assertIn('CONFIG_PACKAGE_' + name + '=n', recipe)
        for name in PROXY_KMODS:
            self.assertIn('CONFIG_PACKAGE_' + name + '=y', recipe)

    def test_root_verifier_failure_injection_with_transparent_metadata_stubs(self):
        # Deliberately synthetic records/files for unit failure injection ONLY.
        # Real signed-index/package verification is exercised in the test above.
        module = helper()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            packages = [dict(name=name, version='fixture-version', repository=tag)
                        for tag, repo in module.REPOSITORIES.items() for name in repo['packages']]
            installed = {name: 'fixture-version' for name in (*PROXY_KMODS, *CPU_PACKAGES, *NATIVE_PAYLOAD)}
            installed.update({row['name']: row['version'] for row in packages})
            def write_installed():
                (root / 'lib/apk/db/installed').write_text(''.join(
                    'P:' + name + '\nV:' + version + '\n\n' for name, version in installed.items()))
            def put(name, data=b'unit metadata stub\n'):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                return path
            put('lib/apk/db/installed')
            write_installed()
            world = put('etc/apk/world', ''.join(
                row['name'] + '@' + row['repository'] + '\n' for row in packages).encode())
            feed_files = {path: put(path, text.encode()) for path, text in module.runtime_feeds().items()}
            feeds = feed_files[module.RUNTIME_FEEDS]
            official_feeds = feed_files[module.OFFICIAL_RUNTIME_FEEDS]
            keys = []
            for tag, repo in module.REPOSITORIES.items():
                key = put('etc/apk/keys/' + module.key_filename(tag, repo), b'unit key, not a signature fixture\n')
                keys.append(dict(name=tag, key_sha256=hashlib.sha256(key.read_bytes()).hexdigest()))
            for name in RUNTIME_FILES + CPU_FILES:
                put(name)
            for name, mode in NATIVE_PAYLOAD.values():
                put(name).chmod(mode)
            core = put('usr/bin/sing-box', b'not a compiled core; never executed\n')
            core.chmod(0o755)
            provenance = put('provenance.json', json.dumps(dict(packages=packages, repositories=keys)).encode())
            self.assertEqual(module.verify_root(root, provenance), installed)
            for name, mode in NATIVE_PAYLOAD.values():
                path = root / name
                with self.subTest(missing=name):
                    path.unlink()
                    try:
                        with self.assertRaisesRegex(ValueError, 'Invalid standard firmware file: ' + name):
                            module.verify_root(root, provenance)
                    finally:
                        put(name).chmod(mode)
                if mode & 0o111:
                    with self.subTest(nonexecutable=name):
                        path.chmod(0o644)
                        try:
                            with self.assertRaisesRegex(ValueError, 'Invalid standard firmware file: ' + name):
                                module.verify_root(root, provenance)
                        finally:
                            path.chmod(mode)
            for name in CPU_PACKAGES:
                with self.subTest(cpu_package=name):
                    version = installed.pop(name)
                    write_installed()
                    with self.assertRaisesRegex(ValueError, 'Missing CPU performance package'):
                        module.verify_root(root, provenance)
                    installed[name] = version
                    write_installed()
            for name in CPU_FILES:
                path = root / name
                saved = path.read_bytes()
                path.unlink()
                with self.subTest(cpu_payload=name), self.assertRaisesRegex(ValueError, 'Missing CPU performance runtime file'):
                    module.verify_root(root, provenance)
                path.write_bytes(saved)
            for name in (*PROXY_APKS, *PROXY_KMODS):
                with self.subTest(package=name):
                    version = installed.pop(name)
                    write_installed()
                    diagnostic = 'Missing or wrong official APK version' if name in PROXY_APKS else 'Missing native proxy kernel package'
                    with self.assertRaisesRegex(ValueError, diagnostic + ': ' + name):
                        module.verify_root(root, provenance)
                    installed[name] = version
                    write_installed()
            installed['sing-box'] = 'unexpected'
            write_installed()
            with self.assertRaisesRegex(ValueError, 'Unexpected full sing-box package'):
                module.verify_root(root, provenance)
            del installed['sing-box']
            write_installed()
            for name in RUNTIME_FILES:
                path = root / name
                saved = path.read_bytes()
                for state in ('empty', 'missing'):
                    with self.subTest(file=name, state=state):
                        path.write_bytes(b'') if state == 'empty' else path.unlink()
                        with self.assertRaisesRegex(ValueError, 'Missing HomeProxy runtime file'):
                            module.verify_root(root, provenance)
                        path.write_bytes(saved)
            core_bytes = core.read_bytes()
            for state in ('nonexecutable', 'missing', 'empty', 'directory', 'symlink'):
                with self.subTest(core=state):
                    if state == 'nonexecutable':
                        core.chmod(0o644)
                    elif state == 'missing':
                        core.unlink()
                    elif state == 'empty':
                        core.write_bytes(b'')
                    elif state == 'directory':
                        core.unlink()
                        core.mkdir()
                    else:
                        core.unlink()
                        target = core.with_name('foreign-core')
                        target.write_bytes(core_bytes)
                        target.chmod(0o755)
                        core.symlink_to(target.name)
                    try:
                        with self.assertRaisesRegex(ValueError, 'Missing executable sing-box core'):
                            module.verify_root(root, provenance)
                    finally:
                        if core.is_dir():
                            core.rmdir()
                        if core.is_symlink():
                            core.unlink()
                        core.with_name('foreign-core').unlink(missing_ok=True)
                        core.write_bytes(core_bytes)
                        core.chmod(0o755)
            package = packages[0]
            installed[package['name']] = 'wrong-version'
            write_installed()
            with self.assertRaisesRegex(ValueError, 'wrong official APK version'):
                module.verify_root(root, provenance)
            installed[package['name']] = package['version']
            write_installed()
            for path, replacement, error in ((world, b'', 'tagged world'),
                    (feeds, b'file:///build-only/packages.adb\n', 'Build-only repository'),
                    (feeds, b'', 'Missing runtime repository'),
                    (feeds, b'# ' + feeds.read_bytes(), 'Missing runtime repository'),
                    (feeds, b'  ' + feeds.read_bytes(), 'Missing runtime repository'),
                    (feeds, b'  ' + feeds.read_bytes() * 2, 'Missing runtime repository'),
                    (feeds, feeds.read_bytes() * 2, 'Missing runtime repository'),
                    (feeds, feeds.read_bytes().replace(b'\n', b'\r\n'), 'Missing runtime repository'),
                    (feeds, feeds.read_bytes().rstrip() + b'.other\n', 'Missing runtime repository'),
                    (feeds, feeds.read_bytes().rstrip() + b'#other\n', 'Missing runtime repository'),
                    (official_feeds, b'', 'Missing runtime repository'),
                    (root / 'etc/apk/keys/eamonxg.pem', b'changed key', 'runtime signing key'),
                    (root / 'etc/apk/keys/immortalwrt-snapshots.pem', b'changed key', 'runtime signing key')):
                with self.subTest(error=error):
                    saved = path.read_bytes()
                    path.write_bytes(replacement)
                    with self.assertRaisesRegex(ValueError, error):
                        module.verify_root(root, provenance)
                    path.write_bytes(saved)
            saved = provenance.read_bytes()
            for invalid in (dict(packages=[], repositories=keys),
                            dict(packages=packages[1:] + [packages[-1]], repositories=keys),
                            dict(packages=packages, repositories=[])):
                with self.subTest(provenance=invalid):
                    provenance.write_text(json.dumps(invalid))
                    with self.assertRaisesRegex(ValueError, 'Incomplete or ambiguous external APK provenance'):
                        module.verify_root(root, provenance)
            provenance.write_bytes(saved)
            self.assertEqual(module.verify_root(root, provenance), installed)


if __name__ == '__main__':
    unittest.main()
