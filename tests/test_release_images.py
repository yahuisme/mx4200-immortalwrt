"""Local image staging must validate inputs without hashing disposable output."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('release_images', ROOT / 'scripts/release_images.py')
assert spec is not None and spec.loader is not None
release_images = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_images)


class ImageStageTests(unittest.TestCase):
    def fixture(self, root):
        targets = root / 'targets'
        directory = targets / 'qualcommax/ipq807x'
        directory.mkdir(parents=True)
        # GROUP selects output only; every fixture supplies all four native profiles.
        profiles = {}
        for device in ('mx4200v1', 'mx4200v2', 'mx4300', 'homewrk'):
            images = []
            for kind in ('factory', 'sysupgrade'):
                suffix = 'ubi' if device == 'homewrk' and kind == 'factory' else 'bin'
                name = f'immortalwrt-qualcommax-ipq807x-linksys_{device}-squashfs-{kind}.{suffix}'
                (directory / name).write_bytes(name.encode())
                images.append(dict(name=name, type=kind, filesystem='squashfs', size=len(name.encode())))
            profiles['linksys_' + device] = dict(images=images)
        data: dict = dict(target='qualcommax/ipq807x', version_code='r123-abcdef', profiles=profiles)
        (directory / 'profiles.json').write_text(json.dumps(data))
        return targets, directory, data

    def test_stage_copies_exact_images_without_unused_digest_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, directory, _ = self.fixture(root)
            (directory / 'auxiliary.bin').write_bytes(b'not a release image')
            output = root / 'firmware'
            with patch.object(hashlib, 'file_digest', side_effect=AssertionError('unused staging hash')):
                self.assertIsNone(release_images.stage(targets, output, "mx4200"))
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()},
                             {p.name: p.read_bytes() for p in directory.glob('*linksys_mx4200*-*.bin')})
            self.assertEqual(len(list(output.iterdir())), 4)

    def test_unreadable_sibling_cannot_hide_an_extra_image(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            targets, _, _ = self.fixture(root)
            other = targets / 'other'
            other.mkdir()
            (other / 'extra-factory.bin').write_bytes(b'unexpected')
            # pathlib can cache scandir, so inject the real scan error in a child.
            result = subprocess.run([sys.executable, '-c', """
import sys
from pathlib import Path
from scripts.release_images import stage
targets = Path(sys.argv[1])
def interrupt(event, args):
    if event == 'os.scandir' and Path(args[0]) == targets / 'other':
        raise OSError('incomplete scan')
sys.addaudithook(interrupt)
stage(targets, targets.parent / 'firmware')
""", targets], cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('OSError: incomplete scan', result.stderr)
            self.assertFalse((root / 'firmware').exists())

    def test_rejects_invalid_image_sets_across_all_targets_before_copy(self):
        for case in ('missing', 'empty', 'directory', 'symlink', 'wrong-name',
                     'extra-factory', 'extra-sysupgrade', 'extra-other-target', 'wrong-parent'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                targets, directory, _ = self.fixture(root)
                image = next(directory.glob('*factory.bin'))
                if case in ('missing', 'directory', 'symlink'):
                    image.unlink()
                if case == 'empty': image.write_bytes(b'')
                if case == 'directory': image.mkdir()
                if case == 'symlink':
                    (directory / 'payload').write_bytes(b'image')
                    image.symlink_to('payload')
                if case == 'wrong-name': image.rename(directory / 'other-factory.bin')
                if case.startswith('extra-'):
                    parent = targets / 'other/target' if case == 'extra-other-target' else directory
                    parent.mkdir(parents=True, exist_ok=True)
                    kind = 'sysupgrade' if case == 'extra-sysupgrade' else 'factory'
                    (parent / f'other-{kind}.bin').write_bytes(b'image')
                if case == 'wrong-parent':
                    parent = targets / 'other/target'
                    parent.mkdir(parents=True)
                    image.rename(parent / image.name)
                output = root / 'firmware'
                with self.assertRaises(ValueError):
                    release_images.stage(targets, output, "mx4200")
                self.assertFalse(output.exists())

    def test_rejects_invalid_profiles_before_copy(self):
        for case in ('target', 'missing-device', 'extra-device', 'revision', 'malformed'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                targets, directory, data = self.fixture(root)
                if case == 'target': data['target'] = 'airoha/an7581'
                if case == 'missing-device': data['profiles'].pop('linksys_mx4200v2')
                if case == 'extra-device': data['profiles']['other'] = {}
                if case == 'revision': data['version_code'] = 'SNAPSHOT'
                (directory / 'profiles.json').write_text('{' if case == 'malformed' else json.dumps(data))
                output = root / 'firmware'
                with self.assertRaises(ValueError):
                    release_images.stage(targets, output, "mx4200")
                self.assertFalse(output.exists())

    def test_rejects_mismatched_image_metadata_before_copy(self):
        for case in ('missing', 'duplicate', 'name', 'type', 'filesystem', 'size', 'device', 'truncated'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                targets, directory, data = self.fixture(root)
                images = data['profiles']['linksys_mx4200v1']['images']
                if case == 'missing': images.pop()
                if case == 'duplicate': images.append(dict(images[0]))
                if case == 'name': images[0]['name'] = 'other-factory.bin'
                if case == 'type': images[0]['type'] = 'sysupgrade'
                if case == 'filesystem': images[0]['filesystem'] = 'ext4'
                if case == 'size': images[0]['size'] += 1
                if case == 'device':
                    other = data['profiles']['linksys_mx4200v2']['images']
                    data['profiles']['linksys_mx4200v2']['images'], images[:] = images[:], other
                if case == 'truncated': (directory / images[0]['name']).write_bytes(b'truncated')
                (directory / 'profiles.json').write_text(json.dumps(data))
                output = root / 'firmware'
                with self.assertRaises(ValueError):
                    release_images.stage(targets, output, "mx4200")
                self.assertFalse(output.exists())

    def test_staged_output_still_requires_nonempty_regular_nonsymlink_images(self):
        for case in ('empty', 'truncated', 'directory', 'symlink'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                targets, _, _ = self.fixture(root)
                def bad_copy(source, destination):
                    if case == 'empty': destination.touch()
                    if case == 'truncated': destination.write_bytes(source.read_bytes()[:-1])
                    if case == 'directory': destination.mkdir()
                    if case == 'symlink': destination.symlink_to(source)
                with patch.object(release_images.shutil, 'copyfile', side_effect=bad_copy):
                    with self.assertRaises(ValueError):
                        release_images.stage(targets, root / 'firmware', 'mx4200')
