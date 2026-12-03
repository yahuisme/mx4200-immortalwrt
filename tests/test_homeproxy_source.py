"""Exercise the real source importer using only a temporary local Git remote."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://github.com/yahuisme/packages.git'


class HomeProxySource(unittest.TestCase):
    def test_import_replaces_only_proxy_links_and_records_source(self):
        for fault in ('', 'missing-recipe', 'clone'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                donor = root / 'donor'
                subprocess.run(['git', 'init', '-qb', 'main', donor], check=True)
                build = root / 'build'
                (build / 'package/feeds/luci').mkdir(parents=True)
                (build / 'package/feeds/packages').mkdir()
                for name, feed in [('luci-app-homeproxy', 'luci'), ('sing-box', 'packages')]:
                    recipe = build / 'feeds' / feed / name
                    recipe.mkdir(parents=True)
                    (recipe / 'Makefile').write_text('official recipe\n')
                    (build / 'package/feeds' / feed / name).symlink_to(recipe)
                    if not (fault == 'missing-recipe' and name == 'sing-box'):
                        (donor / name).mkdir()
                        (donor / name / 'Makefile').write_text('custom ' + name + '\n')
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
                        self.assertIn('missing sing-box/Makefile' if fault == 'missing-recipe'
                                      else 'Could not read from remote repository', result.stderr)
                        self.assertFalse(provenance.exists())
                    else:
                        self.assertEqual(provenance.read_text(), f'yahuisme/packages\t{URL}\t{sha}\n')
                    for name, feed in [('luci-app-homeproxy', 'luci'), ('sing-box', 'packages')]:
                        self.assertEqual((build / 'feeds' / feed / name / 'Makefile').read_text(), 'official recipe\n')
                        self.assertEqual((build / 'package/feeds' / feed / name).is_symlink(), bool(fault))
                        recipe = build / 'package' / name / 'Makefile'
                        if fault:
                            self.assertFalse(recipe.exists())
                        else:
                            self.assertEqual(recipe.read_bytes(), (donor / name / 'Makefile').read_bytes())
                    self.assertTrue(keep.is_symlink())
                    self.assertFalse(list(root.glob('mx4200-packages.*')))
