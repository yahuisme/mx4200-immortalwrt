"""Per-device defaults must be available, including virtual providers."""
import os
from pathlib import Path
import re
import unittest
from scripts.check_defaults import check


class DefaultPackageTests(unittest.TestCase):
    def test_homeproxy_tiny_and_tun_are_required(self):
        recipe = (Path(__file__).resolve().parents[1] / 'user/default/config.diff').read_text()
        for package in ('luci-app-homeproxy', 'luci-i18n-homeproxy-zh-cn', 'sing-box-tiny', 'kmod-tun', 'ip-full'):
            self.assertEqual(re.findall(rf'(?m)^CONFIG_PACKAGE_{package}=(.*)$', recipe), ['y'], package)
        self.assertIn('CONFIG_PACKAGE_sing-box=n', recipe.splitlines())

    def test_easymesh_is_built_in(self):
        recipe = (Path(__file__).resolve().parents[1] / 'user/default/config.diff').read_text()
        config = 'CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=y\n' + recipe
        check(config, '', recipe)
        for package in ('luci-app-easymesh', 'luci-i18n-easymesh-zh-cn', 'prplmesh-easymesh'):
            symbol = 'CONFIG_PACKAGE_' + package
            self.assertEqual(recipe.splitlines().count(symbol + '=y'), 1, package)
            for invalid in ('', symbol + '=n', symbol + '=m'):
                with self.subTest(package=package, invalid=invalid), self.assertRaisesRegex(ValueError, package):
                    check(config.replace(symbol + '=y', invalid), '', recipe)

    def test_missing_and_disabled_defaults_fail(self):
        for value in ('', 'CONFIG_PACKAGE_kmod-hci-uart=n\n', '# CONFIG_PACKAGE_kmod-hci-uart is not set\n'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'kmod-hci-uart'):
                check('CONFIG_MODULE_DEFAULT_kmod-hci-uart=y\n' + value, '')

    def test_y_and_m_satisfy_defaults(self):
        for value in ('y', 'm'):
            self.assertEqual(check('CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=' + value, ''), ['driver'])

    def test_virtual_default_requires_selected_provider(self):
        metadata = 'Package: nftables-json\nProvides: @nftables-json-any nftables\n'
        config = 'CONFIG_MODULE_DEFAULT_nftables=y\n'
        with self.assertRaisesRegex(ValueError, 'nftables'):
            check(config, metadata)
        self.assertEqual(check(config + 'CONFIG_PACKAGE_nftables-json=y\n', metadata), ['nftables'])

    def test_native_at_provides_requires_the_selected_package(self):
        metadata = 'Package: uclient-fetch\nProvides: @wget-any\nPackage: other\nProvides: @unused\n'
        config = 'CONFIG_MODULE_DEFAULT_wget-any=y\nCONFIG_PACKAGE_uclient-fetch=m\n'
        self.assertEqual(check(config, metadata), ['wget-any'])
        with self.assertRaisesRegex(ValueError, 'unavailable device default packages: unused'):
            check(config + 'CONFIG_MODULE_DEFAULT_unused=y\n', metadata)

    def test_virtual_name_does_not_select_another_provider(self):
        first = 'Package: implementation\nProvides: alternative\n'
        second = 'Package: alternative\nProvides: device-default\n'
        config = 'CONFIG_MODULE_DEFAULT_device-default=y\nCONFIG_PACKAGE_implementation=y\n'
        for metadata in (first + second, second + first):
            with self.subTest(metadata=metadata):
                with self.assertRaisesRegex(ValueError, 'unavailable device default packages: device-default'):
                    check(config, metadata)
                self.assertEqual(check(config + 'CONFIG_PACKAGE_alternative=m\n', metadata), ['device-default'])

    def test_explicit_recipe_packages_and_exclusions(self):
        requested = (Path(__file__).resolve().parents[1] / 'user/default/config.diff').read_text()
        config = 'CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n' + requested
        check(config, '', requested)
        for package, wanted in re.findall(r'^CONFIG_PACKAGE_([^=]+)=([yn])$', requested, re.M):
            for actual in ('m', 'n', '') if wanted == 'y' else ('y', 'm'):
                with self.subTest(package=package, actual=actual):
                    broken = config.replace(f'CONFIG_PACKAGE_{package}={wanted}',
                                            f'CONFIG_PACKAGE_{package}={actual}' if actual else '')
                    with self.assertRaisesRegex(ValueError, re.escape(package)):
                        check(broken, '', requested)
        disabled = re.sub(r'^CONFIG_PACKAGE_([^=]+)=n$', r'# CONFIG_PACKAGE_\1 is not set', config, flags=re.M)
        check(disabled, '', requested)
        absent = re.sub(r'^CONFIG_PACKAGE_([^=]+)=n$', '', config, flags=re.M)
        check(absent, '', requested)

    def test_explicit_non_package_recipe_symbols_survive_defconfig(self):
        requested = (Path(__file__).resolve().parents[1] / 'user/default/config.diff').read_text()
        config = 'CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n' + requested
        check(config, '', requested)
        rows = re.findall(r'^CONFIG_(?!PACKAGE_)([^=]+)=(.*)$', requested, re.M)
        rows += [(symbol, 'n') for symbol in re.findall(
            r'^# CONFIG_(?!PACKAGE_)(\S+) is not set$', requested, re.M)]
        for symbol, wanted in rows:
            original = (f'# CONFIG_{symbol} is not set' if
                        f'# CONFIG_{symbol} is not set' in requested else f'CONFIG_{symbol}={wanted}')
            for actual in (('m', 'n', '') if wanted == 'y' else
                           ('y', 'm') if wanted == 'n' else ('"wrong"', '')):
                with self.subTest(symbol=symbol, wanted=wanted, actual=actual):
                    broken = config.replace(original, f'CONFIG_{symbol}={actual}' if actual else '')
                    with self.assertRaisesRegex(ValueError, re.escape(symbol)):
                        check(broken, '', requested)
            if wanted == 'n':
                check(config.replace(original, f'# CONFIG_{symbol} is not set'), '', requested)
                check(config.replace(original, ''), '', requested)

    def test_requested_module_and_commented_package_exclusion(self):
        config = ('CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n'
                  'CONFIG_PACKAGE_optional=m\n')
        requested = 'CONFIG_PACKAGE_optional=m\n# CONFIG_PACKAGE_excluded is not set\n'
        check(config, '', requested)
        for actual in ('y', 'n', ''):
            with self.subTest(actual=actual), self.assertRaisesRegex(ValueError, 'optional'):
                check(config.replace('CONFIG_PACKAGE_optional=m',
                                     f'CONFIG_PACKAGE_optional={actual}' if actual else ''), '', requested)
        with self.assertRaisesRegex(ValueError, 'excluded'):
            check(config + 'CONFIG_PACKAGE_excluded=m\n', '', requested)

    def test_duplicate_assignments_do_not_mask_the_effective_config(self):
        defaults = 'CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n'
        requested = 'CONFIG_PACKAGE_curl=y\n'
        check(defaults + requested, '', requested)
        for fragment in ('CONFIG_PACKAGE_curl=y\n', '# CONFIG_PACKAGE_curl is not set\n'):
            with self.subTest(fragment=fragment):
                with self.assertRaisesRegex(ValueError, 'duplicate final config symbol: PACKAGE_curl'):
                    check(defaults + requested + fragment, '', requested)
                with self.assertRaisesRegex(ValueError, 'duplicate requested config symbol: PACKAGE_curl'):
                    check(defaults + requested, '', requested + fragment)

    def test_usteer_is_rejected_without_recipe_exclusions(self):
        # Package policy is checked on the resolved config, not on optional
        # historical '=n' lines in config.diff. Both built-in and module fail.
        for package in ('usteer', 'luci-app-usteer', 'luci-i18n-usteer-zh-cn'):
            for value in ('y', 'm'):
                with self.subTest(package=package, value=value):
                    config = ('CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n'
                              f'CONFIG_PACKAGE_{package}={value}\n')
                    with self.assertRaisesRegex(ValueError, re.escape(package)):
                        check(config, '', '')
        check('CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n', '', '')

    def test_formal_workflow_runs_gate_with_recipe(self):
        import subprocess
        import tempfile
        import yaml
        root = Path(__file__).resolve().parents[1]
        steps = yaml.safe_load((root / '.github/workflows/MX4200.yml').read_text())['jobs']['build']['steps']
        code = next(s['run'] for s in steps if s['name'] == 'Prepare source and cache key')
        command = next(line for line in code.splitlines() if '/cache-scripts/check_defaults.py' in line)
        self.assertLess(code.index('make defconfig'), code.index(command))
        self.assertLess(code.index(command), code.index('/cache-scripts/cache.py'))
        command = command.replace('/cache-scripts/', str(root / 'scripts') + '/')
        requested = (root / 'user/default/config.diff').read_text()
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / 'tmp').mkdir()
            (build / 'tmp/.packageinfo').write_text('')
            config = 'CONFIG_MODULE_DEFAULT_driver=y\nCONFIG_PACKAGE_driver=m\n' + requested
            for fault in ('', 'missing-app', 'missing-curl', 'excluded-module', 'missing-v2',
                          'missing-rootfs', 'missing-homeproxy', 'missing-tiny', 'missing-translation',
                          'missing-cpu-ui', 'missing-tun', 'missing-ip-full', 'full-core'):
                broken = config
                if fault == 'missing-app':
                    broken = broken.replace('CONFIG_PACKAGE_luci-app-ttyd=y', '')
                if fault == 'excluded-module':
                    broken += '\nCONFIG_PACKAGE_usteer=m\n'
                    self.assertNotEqual(broken, config)
                for name, symbol in (
                        ('missing-curl', 'PACKAGE_curl'),
                        ('missing-v2', 'TARGET_DEVICE_qualcommax_ipq807x_DEVICE_linksys_mx4200v2'),
                        ('missing-rootfs', 'TARGET_PER_DEVICE_ROOTFS'),
                        ('missing-cpu-ui', 'PACKAGE_luci-app-cpufreq'),
                        ('missing-homeproxy', 'PACKAGE_luci-app-homeproxy'),
                        ('missing-tiny', 'PACKAGE_sing-box-tiny'),
                        ('missing-translation', 'PACKAGE_luci-i18n-homeproxy-zh-cn'),
                        ('missing-tun', 'PACKAGE_kmod-tun'),
                        ('missing-ip-full', 'PACKAGE_ip-full')):
                    if fault == name:
                        broken = broken.replace(f'CONFIG_{symbol}=y', '')
                        self.assertNotEqual(broken, config)
                if fault == 'full-core':
                    broken = broken.replace('CONFIG_PACKAGE_sing-box=n', 'CONFIG_PACKAGE_sing-box=y')
                    self.assertNotEqual(broken, config)
                (build / '.config').write_text(broken)
                result = subprocess.run(['bash', '-ec', command], cwd=build,
                                        env=dict(os.environ, DK_PROFILE=str(root / 'user/default')),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, not fault, f'{fault}: {result.stderr}')

    def test_empty_config_fails(self):
        with self.assertRaisesRegex(ValueError, 'no enabled MODULE_DEFAULT'):
            check('', '')

    @unittest.skipUnless(os.environ.get('MX4200_PREPARED_SOURCE'), 'set MX4200_PREPARED_SOURCE')
    def test_real_both_device_defaults_and_dependency_regression(self):
        source = Path(os.environ['MX4200_PREPARED_SOURCE'])
        config = (source / '.config').read_text()
        metadata = (source / 'tmp/.packageinfo').read_text()
        defaults = set(check(config, metadata, (Path(__file__).resolve().parents[1] / 'user/default/config.diff').read_text()))
        targets = (source / 'tmp/.config-target.in').read_text()
        for device in ('mx4200v1', 'mx4200v2'):
            symbol = 'TARGET_DEVICE_qualcommax_ipq807x_DEVICE_linksys_' + device
            self.assertIn('CONFIG_' + symbol + '=y', config)
            match = re.search(r'^(?:menu)?config ' + symbol + r'\n(.*?)(?=^(?:menu)?config |\Z)', targets, re.M | re.S)
            assert match is not None, symbol
            block = match.group(1)
            required = set(re.findall(r'select MODULE_DEFAULT_(\S+)', block))
            self.assertTrue(required)
            self.assertLessEqual(required, defaults)
        for package in ('kmod-hci-uart', 'kmod-bluetooth', 'kmod-hid', 'kmod-input-core', 'kmod-input-evdev'):
            self.assertRegex(config, r'(?m)^CONFIG_PACKAGE_' + package + r'=[ym]$')
        broken = re.sub(r'^CONFIG_PACKAGE_kmod-hci-uart=[ym]$', '# CONFIG_PACKAGE_kmod-hci-uart is not set', config, flags=re.M)
        with self.assertRaisesRegex(ValueError, 'kmod-hci-uart'):
            check(broken, metadata)
