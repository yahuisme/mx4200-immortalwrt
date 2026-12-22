"""Runner and container profile paths must not cross the execution boundary."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class ProfileBoundaryTests(unittest.TestCase):
    def expected(self):
        data = json.loads((ROOT / 'user/default/build.json').read_text())
        return dict(data, images=[name for row in data['release_groups'].values() for name in row['images']])

    def loader(self):
        spec = importlib.util.spec_from_file_location('boundary_profile', ROOT / 'scripts/build_profile.py')
        assert spec is not None and spec.loader is not None
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        return helper

    def test_explicit_runner_path_ignores_container_environment(self):
        expected = self.expected()
        with patch.dict(os.environ, DK_PROFILE='/bld/user/default'):
            self.assertEqual(self.loader().load(ROOT / 'user/default'), expected)

    def test_explicit_path_is_not_replaced_by_another_valid_profile(self):
        expected = self.expected()
        with tempfile.TemporaryDirectory() as directory:
            other = dict(expected, retired_cache_prefix=['old-'])
            (Path(directory) / 'build.json').write_text(json.dumps({k: v for k, v in other.items() if k != 'images'}))
            with patch.dict(os.environ, DK_PROFILE=directory):
                self.assertEqual(self.loader().load(ROOT / 'user/default'), expected)
                self.assertEqual(self.loader().load(), other)

    def test_container_only_mount_is_used_when_checkout_is_absent(self):
        helper = self.loader()
        expected = self.expected()
        with tempfile.TemporaryDirectory() as directory:
            mount = Path(directory) / 'mounted-profile'
            mount.mkdir()
            (mount / 'build.json').write_text((ROOT / 'user/default/build.json').read_text())
            absent = Path(directory) / 'container-user/default'
            with patch.dict(os.environ, DK_PROFILE=str(mount)):
                self.assertEqual(helper.load(absent), expected)

    def test_missing_mount_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, DK_PROFILE=str(Path(directory) / 'missing-mount')):
                with self.assertRaises(FileNotFoundError):
                    self.loader().load(Path(directory) / 'missing-checkout')

    def test_runner_cache_helper_imports_with_workflow_environment(self):
        code = "import runpy; m=runpy.run_path('scripts/cache_helper.py',run_name='boundary'); print(sorted(m['SLOTS']))"
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                                env=dict(os.environ, DK_PROFILE='/bld/user/default'),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for prefix in json.loads((ROOT / 'user/default/build.json').read_text())['cache_prefix'].values():
            self.assertIn(prefix, result.stdout)

    def test_runner_verifier_reaches_asset_readback(self):
        code = '''import importlib.util,tempfile
from pathlib import Path
from unittest.mock import patch
from test_record_contract import frozen_inventory
spec=importlib.util.spec_from_file_location('verify', 'scripts/verify_release.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory() as directory:
 inventory=frozen_inventory(Path(directory),'fixture-tag')
 with patch.object(m.subprocess,'check_output',side_effect=RuntimeError('asset-readback-reached')):
  try: m.verify('fixture-tag',inventory,'mx4200')
  except RuntimeError as exc: assert str(exc)=='asset-readback-reached'
  else: raise AssertionError('asset readback not reached')
'''
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                                env=dict(os.environ, PYTHONPATH=f'{ROOT}:{ROOT / "tests"}',
                                         DK_PROFILE='/bld/user/default', GITHUB_REPOSITORY='fixture/repo', GITHUB_SHA='a'*40),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
