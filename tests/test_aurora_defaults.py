"""Exercise local preferences after the signed package's Aurora initialization."""
from pathlib import Path
import tempfile
import unittest

from test_runtime_defaults import DefaultsFixture

FONT = 'aurora.theme.struct_font_sans'
SANS = ('"Noto Sans SC", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", '
        'Roboto, "PingFang SC", "Microsoft YaHei", sans-serif')


class AuroraDefaultsTests(unittest.TestCase):
    def test_local_font_is_selectable_without_a_webfont(self):
        fonts = Path(__file__).resolve().parents[1] / 'user/default/files/www/luci-static/aurora/fonts/custom'
        entry = fonts / 'sans-noto-sans-sc-local.meta'
        self.assertEqual(entry.read_text().splitlines(), [f'Noto Sans SC|{SANS}|source=local'])
        self.assertFalse(entry.with_suffix('.woff2').exists())
        self.assertFalse(entry.with_suffix('.face').exists())

    def fixture(self, tmp):
        fixture = DefaultsFixture(Path(tmp), '99-mx4200-aurora')
        self.assertGreater(fixture.script.name, '80_aurora')
        return fixture

    def test_only_project_preferences_change_in_native_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = self.fixture(tmp)
            fixture.uci('add_list', 'aurora.theme.extra=from-80-aurora')
            before = fixture.uci('show', 'aurora')
            fixture.boot()
            self.assertFalse(fixture.script.exists())
            expected = before.replace("'mega-menu'", "'sidebar'").replace("'0.5rem'", "'0.125rem'")
            self.assertEqual(fixture.uci('show', 'aurora'), expected + f"\n{FONT}='{SANS}'")
            self.assertEqual(fixture.uci('changes'), '')

    def test_sparse_v7_defaults_get_radius_and_local_font(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = self.fixture(tmp)
            # Aurora Config 1.3.0 omits struct_* options on first install.
            fixture.set_files({'aurora': "config aurora 'theme'\n option nav_type 'sidebar'\n"
                                         " option active_preset 'default'\n option config_version '7'\n"})
            before = fixture.uci('show', 'aurora')
            fixture.boot()
            expected = before + f"\naurora.theme.struct_radius_base='0.125rem'\n{FONT}='{SANS}'"
            self.assertEqual(fixture.uci('show', 'aurora'), expected)
            self.assertFalse(fixture.script.exists())
            self.assertEqual(fixture.uci('changes'), '')

    def test_retained_upgrade_is_untouched(self):
        for retained in ('sysupgrade.tgz', 'tmp/sysupgrade.tar'):
            with self.subTest(retained=retained), tempfile.TemporaryDirectory() as tmp:
                fixture = self.fixture(tmp)
                (fixture.root / retained).touch()
                before = fixture.snapshot()
                fixture.boot()
                self.assertEqual(fixture.snapshot(), before)
                self.assertFalse(fixture.script.exists())
                self.assertEqual((fixture.root / 'calls').read_text().splitlines(), ['commit'])

    def test_missing_or_unknown_schema_and_failed_writes_never_change_later_config(self):
        cases = (("config unknown 'theme'\n", {}), ("config aurora 'theme'\n", {}),
                 ("config aurora 'theme'\n option nav_type 'sidebar'\n option config_version '99'\n", {}),
                 ('', {}), (None, {'fail': 'aurora.theme.nav_type'}),
                 (None, {'fail': 'aurora.theme.struct_radius_base'}), (None, {'fail': FONT}),
                 (None, {'fail_commit': 'aurora'}),
                 (None, {'fail_publish': 'aurora'}))
        for config, fault in cases:
            with self.subTest(config=config, fault=fault), tempfile.TemporaryDirectory() as tmp:
                fixture = self.fixture(tmp)
                known = (fixture.cfg / 'aurora').read_text()
                if config is not None:
                    fixture.set_files({'aurora': config})
                before = fixture.snapshot()
                fixture.boot(**fault)
                self.assertTrue(fixture.script.exists())
                self.assertEqual(fixture.snapshot(), before)
                fixture.set_files({'aurora': known.replace('mega-menu', 'personal')})
                before = fixture.snapshot()
                fixture.boot()
                self.assertFalse(fixture.script.exists())
                self.assertEqual(fixture.snapshot(), before)
