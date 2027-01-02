"""Exercise the real source importer using only a temporary local Git remote."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://github.com/yahuisme/packages.git'


class HomeProxySource(unittest.TestCase):
    def test_import_replaces_only_selected_links_and_records_source(self):
        for fault in ('', 'missing-recipe', 'clone', 'curl-drift'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                donor = root / 'donor'
                subprocess.run(['git', 'init', '-qb', 'main', donor], check=True)
                build = root / 'build'
                (build / 'package/feeds/luci').mkdir(parents=True)
                (build / 'package/feeds/packages').mkdir()
                curl = build / 'feeds/packages/net/curl/Makefile'
                curl.parent.mkdir(parents=True)
                deps = '+libgnutls +libidn2 +zlib'
                original = """define Package/libcurl-gnutls
  $(call Package/curl/Default)
  SECTION:=libs
  CATEGORY:=Libraries
  DEPENDS:=+libgnutls +libidn2 +zlib
  TITLE+= library (GnuTLS)
  ABI_VERSION:=$(PKG_ABI_VERSION)
  VARIANT:=gnutls
endef
"""
                if fault == 'curl-drift':
                    original = original.replace(deps, '+other')
                curl.write_text(original)
                sources = [('luci-app-easymesh', 'luci', 'luci-app-easymesh'),
                           ('prplmesh-easymesh', 'packages', 'prplmesh-easymesh'),
                           ('luci-app-homeproxy', 'luci', 'luci-app-homeproxy'),
                           ('sing-box', 'packages', 'sing-box-tiny')]
                for official, feed, custom in sources:
                    recipe = build / 'feeds' / feed / official
                    recipe.mkdir(parents=True)
                    (recipe / 'Makefile').write_text('official recipe\n')
                    (build / 'package/feeds' / feed / official).symlink_to(recipe)
                    if not (fault == 'missing-recipe' and custom == 'sing-box-tiny'):
                        (donor / custom).mkdir()
                        (donor / custom / 'Makefile').write_text('custom ' + custom + '\n')
                legacy = build / 'package/sing-box'
                legacy.mkdir()
                (legacy / 'Makefile').write_text('legacy custom recipe\n')
                keep = build / 'package/feeds/packages/other'
                keep.symlink_to('../other')
                subprocess.run(['git', '-C', donor, 'add', '.'], check=True)
                subprocess.run(['git', '-C', donor, '-c', 'user.name=Fixture', '-c',
                                'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
                sha = subprocess.check_output(['git', '-C', donor, 'rev-parse', 'HEAD'], text=True).strip()
                config = root / 'gitconfig'
                url = (root / 'absent' if fault == 'clone' else donor).as_uri()
                subprocess.run(['git', 'config', '--file', config, f'url.{url}.insteadOf', URL], check=True)
                env = dict(os.environ, GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM='1',
                           GIT_ALLOW_PROTOCOL='file', TMPDIR=tmp)
                provenance = build / '.custom-revisions.tsv'
                provenance.write_text('stale\n')
                for _ in range(1 if fault else 2):
                    result = subprocess.run(['bash', ROOT / 'scripts/packages.sh', build],
                                            env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, not fault, result.stderr)
                    if fault:
                        self.assertIn({'missing-recipe': 'missing sing-box-tiny/Makefile',
                                       'clone': 'Could not read from remote repository',
                                       'curl-drift': 'net/curl/Makefile'}[fault], result.stderr)
                        self.assertEqual(curl.read_text(), original)
                        self.assertFalse(provenance.exists())
                    else:
                        scoped = deps.replace('+', '+PACKAGE_libcurl-gnutls:')
                        self.assertEqual(curl.read_text(), original.replace(deps, scoped))
                        self.assertEqual(provenance.read_text(), f'yahuisme/packages\t{URL}\t{sha}\n')
                    self.assertEqual(legacy.is_dir(), bool(fault))
                    for official, feed, custom in sources:
                        self.assertEqual((build / 'feeds' / feed / official / 'Makefile').read_text(), 'official recipe\n')
                        self.assertEqual((build / 'package/feeds' / feed / official).is_symlink(), bool(fault))
                        recipe = build / 'package' / custom / 'Makefile'
                        if fault:
                            self.assertFalse(recipe.exists())
                        else:
                            self.assertEqual(recipe.read_bytes(), (donor / custom / 'Makefile').read_bytes())
                    self.assertTrue(keep.is_symlink())
                    self.assertFalse(list(root.glob('mx4200-packages.*')))
