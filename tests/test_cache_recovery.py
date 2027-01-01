"""Recovery exercises native tar and production CLIs, never firmware compilation."""
import gzip
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zlib

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'scripts/cache_recovery.py'


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'root'
        self.archive = self.base / 'archive'
        self.root.mkdir()
        self.archive.mkdir()

    def cli(self, kind, restored='matched', outcome='success', expected='matched'):
        return subprocess.run([sys.executable, str(SCRIPT), 'restore', kind,
                               str(self.root), str(self.archive), expected,
                               '--restored', restored, '--outcome', outcome],
                              text=True, capture_output=True)

    def test_exact_rejected_and_missing_archives_are_effective_misses(self):
        for kind in ('toolchain', 'bootstrap'):
            for failure in ('truncated', 'key', 'missing', 'action'):
                with self.subTest(kind=kind, failure=failure):
                    for name in ('build_dir/host', 'staging_dir/host'):
                        p = self.root / name
                        p.mkdir(parents=True, exist_ok=True)
                        (p / 'stale').write_text('old')
                    self.truncated(kind)
                    (self.archive / 'key').write_text('wrong\n' if failure == 'key' else 'matched\n')
                    if failure == 'missing':
                        (self.archive / (kind + '.tar.gz')).unlink()
                    result = self.cli(kind, outcome='failure' if failure == 'action' else 'success')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('hit=false\n', result.stdout)
                    state = 'unknown' if failure in ('missing', 'action') else 'rejected'
                    self.assertIn(f'state={state}\n', result.stdout)
                    self.assertFalse((self.root / 'build_dir/host').exists())
                    self.assertFalse((self.root / 'staging_dir/host').exists())
                    self.assertEqual(list(self.archive.iterdir()), [])

    def test_bootstrap_disappearing_at_restore_is_not_an_effective_hit(self):
        from contextlib import redirect_stderr, redirect_stdout
        from unittest.mock import patch
        from scripts import bootstrap_cache, cache_recovery

        snapshot = self.truncated('bootstrap')
        (self.archive / 'key').write_text('matched\n')
        restore = bootstrap_cache.restore

        def archive_disappeared(*args):
            snapshot.unlink()
            return restore(*args)

        outputs, diagnostics = io.StringIO(), io.StringIO()
        with patch.object(bootstrap_cache, 'restore', side_effect=archive_disappeared) as owner, \
                redirect_stdout(outputs), redirect_stderr(diagnostics):
            cache_recovery.restore('bootstrap', self.root, self.archive, 'matched', 'matched', 'success')
        owner.assert_called_once()
        self.assertEqual(outputs.getvalue(), 'hit=false\nmatched-key=\nstate=unknown\n')
        self.assertIn('Cache restore unverified; cold bootstrap', diagnostics.getvalue())
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(list(self.archive.iterdir()), [])

    def target_gcc(self):
        gcc = self.root / 'staging_dir/toolchain-test/bin/aarch64-openwrt-linux-musl-gcc'
        gcc.parent.mkdir(exist_ok=True)
        gcc.write_bytes(b'fixture')
        gcc.chmod(0o755)

    def test_exact_valid_archives_report_healthy_and_miss_cannot_reuse_leftovers(self):
        for kind in ('toolchain', 'bootstrap'):
            with self.subTest(kind=kind):
                for tool in ('ccache', 'cmake'):
                    p = self.root / 'build_dir/host' / (tool + '-1')
                    p.mkdir(parents=True, exist_ok=True)
                    (p / '.built').touch()
                    p = self.root / 'staging_dir/host/stamp' / ('.' + tool + '_installed')
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.touch()
                exe = self.root / 'staging_dir/host/bin/ccache'
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_text('#!/bin/sh\nexit 0\n')
                exe.chmod(0o755)
                for name in ('build_dir/toolchain-test', 'staging_dir/toolchain-test'):
                    (self.root / name).mkdir(parents=True, exist_ok=True)
                    (self.root / name / 'keep').write_text('toolchain')
                self.target_gcc()
                script = 'cache.py' if kind == 'toolchain' else 'bootstrap_cache.py'
                mode = 'toolchain' if kind == 'toolchain' else 'pack'
                packed = subprocess.run([sys.executable, str(REPO / 'scripts' / script), mode,
                                         str(self.root), str(self.archive), 'matched'], capture_output=True, text=True)
                self.assertEqual(packed.returncode, 0, packed.stderr)
                result = self.cli(kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=true\n', result.stdout)
                self.assertIn('state=hit\n', result.stdout)
                self.assertTrue((self.root / 'staging_dir/toolchain-test/keep').exists())
                self.assertEqual(list(self.archive.iterdir()), [])
                result = self.cli(kind, restored='')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=false\n', result.stdout)
                self.assertFalse((self.root / 'staging_dir/host').exists())

    def test_exact_empty_executable_ccache_is_cold(self):
        for kind in ('toolchain', 'bootstrap'):
            with self.subTest(kind=kind):
                archive = self.archive / (kind + '.tar.gz')
                with tarfile.open(archive, 'w:gz') as tf:
                    roots = ['build_dir/host', 'staging_dir/host']
                    if kind == 'toolchain':
                        roots += ['build_dir/toolchain-test', 'staging_dir/toolchain-test']
                    for name in roots:
                        entry = tarfile.TarInfo(name)
                        entry.type = tarfile.DIRTYPE
                        tf.addfile(entry)
                    for tool in ('ccache', 'cmake'):
                        tf.addfile(tarfile.TarInfo('build_dir/host/' + tool + '-1/.built'))
                        tf.addfile(tarfile.TarInfo('staging_dir/host/stamp/.' + tool + '_installed'))
                    if kind == 'toolchain':
                        tf.addfile(tarfile.TarInfo('build_dir/toolchain-test/.built'))
                        gcc = tarfile.TarInfo('staging_dir/toolchain-test/bin/aarch64-openwrt-linux-musl-gcc')
                        gcc.mode, gcc.size = 0o755, 1
                        tf.addfile(gcc, io.BytesIO(b'x'))
                    entry = tarfile.TarInfo('staging_dir/host/bin/ccache')
                    entry.mode = 0o755
                    tf.addfile(entry)
                (self.archive / 'key').write_text('matched\n')
                result = self.cli(kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, 'hit=false\nmatched-key=\nstate=rejected\n')
                self.assertIn('ccache', result.stderr)
                self.assertFalse((self.root / 'staging_dir/host').exists())
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_toolchain_pack_never_offers_archive_with_unusable_ccache(self):
        for name in ('build_dir/host', 'staging_dir/host/bin',
                     'build_dir/toolchain-test', 'staging_dir/toolchain-test'):
            (self.root / name).mkdir(parents=True)
            (self.root / name / 'fixture').touch()
        self.target_gcc()
        binary = self.root / 'staging_dir/host/bin/ccache'
        binary.write_bytes(b'not run by structural validation')
        binary.chmod(0o755)
        pack = [sys.executable, str(REPO / 'scripts/cache.py'), 'toolchain',
                str(self.root), str(self.archive), 'matched']
        result = subprocess.run(pack, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cli('toolchain').stdout, 'hit=true\nmatched-key=matched\nstate=hit\n')

        for bad in ('empty', 'nonexecutable', 'missing', 'directory', 'symlink'):
            with self.subTest(bad=bad):
                binary.parent.mkdir(parents=True, exist_ok=True)
                if bad == 'empty':
                    binary.write_bytes(b'')
                    binary.chmod(0o755)
                elif bad == 'nonexecutable':
                    binary.write_bytes(b'nonexecutable')
                    binary.chmod(0o644)
                else:
                    binary.unlink(missing_ok=True)
                    if bad == 'directory':
                        binary.mkdir()
                    elif bad == 'symlink':
                        binary.symlink_to('/bin/sh')
                result = subprocess.run(pack, text=True, capture_output=True)
                if bad == 'directory':
                    binary.rmdir()
                self.assertEqual(result.returncode, 42, result.stderr)
                self.assertIn('missing nonempty executable host ccache', result.stderr)
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_failed_pack_clears_candidate(self):
        import shutil
        tar = shutil.which('tar')
        assert tar is not None
        bindir = self.base / 'bin'
        bindir.mkdir()
        shim = bindir / 'tar'
        shim.write_text('#!/bin/sh\n"$REAL_TAR" "$@" || exit "$?"\nexit 1\n')
        shim.chmod(0o755)
        env = dict(os.environ, REAL_TAR=tar, PATH=str(bindir) + os.pathsep + os.environ['PATH'])
        (self.root / 'download').write_text('fixture')
        for kind in ('ccache', 'dl', 'toolchain'):
            with self.subTest(kind=kind):
                if kind == 'toolchain':
                    for name in ('build_dir/host', 'staging_dir/host/bin',
                                 'build_dir/toolchain-test', 'staging_dir/toolchain-test'):
                        (self.root / name).mkdir(parents=True)
                        (self.root / name / 'fixture').touch()
                    self.target_gcc()
                    binary = self.root / 'staging_dir/host/bin/ccache'
                    binary.write_bytes(b'nonempty')
                    binary.chmod(0o755)
                    (self.archive / 'key').write_text('old\n')
                (self.archive / (kind + '.tar.gz')).write_bytes(b'old')
                result = subprocess.run([sys.executable, str(REPO / 'scripts/cache.py'), kind,
                                         str(self.root), str(self.archive), 'matched'],
                                        env=env, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn('returned non-zero exit status 1', result.stderr)
                self.assertFalse(list(self.archive.iterdir()))

    def fake_gh(self, entries, failure=''):
        bindir = self.base / 'bin'
        bindir.mkdir(exist_ok=True)
        state = self.base / 'inventory.json'
        state.write_text(json.dumps(entries))
        gh = bindir / 'gh'
        gh.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
p = pathlib.Path(os.environ['INVENTORY'])
e = json.loads(p.read_text())
if sys.argv[1] == 'api':
    total = len(e) + (1 if os.environ.get('FAILURE') == 'incomplete' else 0)
    print(json.dumps([{'total_count': total, 'actions_caches': e}]))
elif sys.argv[1:3] == ['cache', 'delete']:
    with open(os.environ['DELETE_LOG'], 'a') as f: f.write(sys.argv[3] + '\\n')
    sys.exit(1)  # Any delete attempt is unexpected and is never forwarded.
else: sys.exit(99)
''')
        gh.chmod(0o755)
        return dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ['PATH'],
                    INVENTORY=str(state), FAILURE=failure, DELETE_LOG=str(self.base / 'deleted'),
                    GITHUB_REF='refs/heads/main')


    def test_workflow_consumers_use_health_not_raw_action_hits(self):
        from test_cache_workflow import STEPS as steps
        by_id = {s['id']: s for s in steps if 'id' in s}
        for tier in ('gh', 'dl', 'tc', 'tb'):
            self.assertTrue(by_id[tier].get('continue-on-error'), tier)
        for name in ('Extract rolling caches and check builder', 'Extract toolchain cache', 'Extract compiler bootstrap'):
            step = next(s for s in steps if s['name'] == name)
            self.assertIn('cache_recovery.py restore', step['run'])
        self.assertIn('steps.tc_restore.outputs.hit', by_id['tb_inputs']['if'])
        compile_step = next(s for s in steps if s['name'] == 'Compile firmware')
        self.assertIn('steps.tc_restore.outputs.hit', compile_step['env']['BOOTSTRAP_RECHECK'])
        self.assertIn('steps.tb_restore.outputs.hit', compile_step['env']['BOOTSTRAP_SAVE'])
        self.assertIn('steps.tb_repair.outputs.save', compile_step['env']['BOOTSTRAP_SAVE'])
        self.assertIn('steps.tc_repair.outputs.save', by_id['tc_budget']['if'])
        self.assertIn('steps.tb_repair.outputs.save', by_id['tb_budget']['if'])

    def test_rolling_extraction_joins_both_workers_and_only_exports_download(self):
        from test_cache_workflow import STEPS, render, step
        start = step('Start container build')
        self.assertLess(STEPS.index(start), STEPS.index(step('gh')))
        self.assertLess(STEPS.index(step('dl')), STEPS.index(step('dl_restore')))
        block = render(step('dl_restore')['run'], {})
        # Separate Actions shells. The builder cannot finish before both restores start.
        stub = """
        docker() {
            [ "$*" = 'build --platform linux/arm64 -t mx4200-builder:local docker' ] || return 99
            read -r < builder
            touch image
            echo build-log
            if [ "$FAIL" = lost ]; then exit 23; fi
            [ "$FAIL" != image ] || return 17
        }
        python3() {
            mkdir -p "$4"
            touch "$3"
            if [ "$3" = ccache ]; then read -r < sync; else echo ready > builder; echo ready > sync; fi
            echo "matched-key=$3"
            [ "$FAIL" != "$3" ] || return 17
        }
        """
        for fail in ('', 'ccache', 'dl', 'image', 'lost'):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                os.mkfifo(base / 'sync')
                os.mkfifo(base / 'builder')
                output = base / 'output'
                env = dict(os.environ, FAIL=fail, GITHUB_OUTPUT=str(output), RUNNER_TEMP=tmp,
                           BUILDER_IMAGE='mx4200-builder:local')
                subprocess.run(['bash', '-e', '-c', stub + start['run']], cwd=base, env=env,
                               capture_output=True, text=True, timeout=5, check=True)
                result = subprocess.run(['bash', '-e', '-c', stub + block], cwd=base, env=env,
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1 if fail == 'lost' else 17 if fail else 0, result.stderr)
                self.assertIn('build-log', result.stdout)
                self.assertTrue(all((base / kind).exists() for kind in ('ccache', 'dl', 'image')))
                if not fail:
                    self.assertEqual(output.read_text(), 'matched-key=dl\n')

    def test_production_unpack_blocks_emit_only_effective_outputs(self):
        import yaml
        from test_cache_workflow import render, render_env
        steps = yaml.safe_load((REPO / '.github/workflows/MX4200.yml').read_text())['jobs']['build']['steps']
        for kind, name in (('dl', 'Extract rolling caches and check builder'),
                           ('toolchain', 'Extract toolchain cache'), ('bootstrap', 'Extract compiler bootstrap')):
            with self.subTest(kind=kind):
                destination = {'ccache': 'compiler', 'dl': 'dlcache', 'toolchain': 'source', 'bootstrap': 'source'}[kind]
                cachedir = {'ccache': 'ccarchive', 'dl': 'dlarchive', 'toolchain': 'tcarchive', 'bootstrap': 'tbarchive'}[kind]
                root = self.base / destination
                root.mkdir(exist_ok=True)
                self.truncated(kind).replace(self.base / (kind + '.tar.gz'))
                archive = self.base / cachedir
                archive.mkdir(exist_ok=True)
                (self.base / (kind + '.tar.gz')).replace(archive / (kind + '.tar.gz'))
                if kind == 'dl':
                    (self.base / 'builder.status').write_text('0\n')
                    (self.base / 'builder.log').touch()
                    (self.base / 'ccarchive').mkdir()
                    self.truncated('ccache').replace(self.base / 'ccarchive/ccache.tar.gz')
                (archive / 'key').write_text('matched\n')
                output = self.base / 'output'
                output.unlink(missing_ok=True)
                values = {f'steps.{tier}.outputs.cache-matched-key': 'matched' for tier in ('gh', 'dl', 'tc', 'tb')}
                values.update({f'steps.{tier}.outcome': 'success' for tier in ('gh', 'dl', 'tc', 'tb')})
                values.update({'steps.inputs.outputs.key': 'matched', 'steps.tb_inputs.outputs.key': 'matched'})
                item = next(s for s in steps if s['name'] == name)
                block = render(item['run'], values).replace('/cache-scripts/cache_recovery.py', str(SCRIPT))
                block = block.replace('python3 scripts/cache_recovery.py', 'python3 ' + str(SCRIPT))
                block = block.replace('/' + cachedir, str(archive))
                # Only relocate container/checkout paths; execute the real CLI/tar.
                prefix = 'docker() { :; }; docker_exec() { shift; "$@"; };\n'
                env = dict(os.environ, **render_env(item, values), RUNNER_TEMP=str(self.base), DK_OPENWRT=str(root),
                           DK_PROFILE='/bld/user/default', GITHUB_OUTPUT=str(output))
                result = subprocess.run(['bash', '-e', '-c', prefix + block], cwd=self.base,
                                        env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                fields = dict(line.split('=', 1) for line in output.read_text().splitlines())
                self.assertEqual(fields['hit'], 'false')
                self.assertEqual(fields['matched-key'], '')
                if kind == 'dl':
                    self.assertEqual(list((self.base / 'compiler').iterdir()), [])
                    self.assertEqual(list((self.base / 'ccarchive').iterdir()), [])

    def test_production_exact_restore_only_allows_saves_on_inventory_confirmed_miss(self):
        from test_cache_workflow import render, render_env, step

        sample = json.loads((REPO / 'tests/fixtures/download-cache-inventory.json').read_text())
        first, second, fallback = sample['snapshots']['openwrt'][0]['actions_caches']
        self.assertNotEqual(first['version'], second['version'])
        for tier, kind, dirname, key_producer in (
                ('tc', 'toolchain', 'tcarchive', 'inputs'), ('tb', 'bootstrap', 'tbarchive', 'tb_inputs')):
            for case in ('failed', 'failed-with-key', 'occupied-miss', 'unexpected-key', 'missing-archive',
                         'inventory-error', 'cold', 'rejected-sole', 'rejected-multiple', 'rejected-fallback'):
                with self.subTest(tier=tier, case=case):
                    prefix = f'{tier}-v1-mx4200-arm64-'
                    key = prefix + 'exact'
                    ref = 'refs/heads/topic'
                    entries = [dict(id=2, key=key + '-other', ref=ref, size_in_bytes=100),
                               dict(fallback, key=key, ref='refs/heads/main')]
                    if case not in ('cold', 'inventory-error', 'rejected-fallback'):
                        entries.append(dict(first, key=key, ref=ref))
                    if case == 'rejected-multiple':
                        entries.append(dict(second, key=key, ref=ref))
                    env = self.fake_gh(entries, failure='incomplete' if case == 'inventory-error' else '')
                    env['GITHUB_REF'] = ref
                    output = self.base / 'output'
                    deleted = self.base / 'deleted'
                    deleted.unlink(missing_ok=True)
                    archive = self.base / dirname
                    archive.mkdir(exist_ok=True)
                    rejected = case.startswith('rejected-')
                    if rejected:
                        self.truncated(kind).replace(archive / (kind + '.tar.gz'))
                        (archive / 'key').write_text(key + '\n')
                    matched = key if rejected else {'failed-with-key': key, 'unexpected-key': key + '-other',
                                                     'missing-archive': key}.get(case, '')
                    outcome = {'failed': 'failure', 'failed-with-key': 'failure'}.get(case, 'success')
                    values = {f'steps.{key_producer}.outputs.key': key,
                              f'steps.{tier}.outputs.cache-matched-key': matched,
                              f'steps.{tier}.outcome': outcome}
                    env.update(DK_OPENWRT=str(self.root), GITHUB_OUTPUT=str(output))
                    for phase in ('restore', 'repair'):
                        item = step(f'{tier}_{phase}')
                        block = render(item['run'], values).replace('/cache-scripts/cache_recovery.py', str(SCRIPT))
                        block = block.replace('python3 scripts/cache_recovery.py', 'python3 ' + str(SCRIPT))
                        block = block.replace('/' + dirname, str(archive))
                        output.unlink(missing_ok=True)
                        result = subprocess.run(['bash', '-e', '-c', 'docker_exec() { shift; "$@"; };\n' + block],
                                                cwd=self.base, env=env | render_env(item, values),
                                                capture_output=True, text=True)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        fields = dict(line.split('=', 1) for line in output.read_text().splitlines())
                        values.update({f'steps.{item["id"]}.outputs.{k}': v for k, v in fields.items()})
                        if phase == 'restore':
                            self.assertEqual((fields['hit'], fields['matched-key']), ('false', ''))
                            self.assertEqual(list(archive.iterdir()), [])
                            if rejected:
                                self.assertIn(f'Cache restore rejected; cold {kind}', result.stderr)
                    self.assertFalse(deleted.exists(), deleted.read_text() if deleted.exists() else '')
                    self.assertEqual(json.loads(Path(env['INVENTORY']).read_text()), entries)
                    self.assertEqual(fields['save'], str(case == 'cold').lower())

    def test_cold_cleanup_preserves_archive_mount_directory(self):
        for kind in ('toolchain', 'bootstrap'):
            with self.subTest(kind=kind):
                self.truncated(kind)
                (self.archive / 'key').write_text('matched\n')
                fd = os.open(self.archive, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    result = self.cli(kind)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    # Container tcarchive/tbarchive are bind mounts; unlinking
                    # their directory fails with EBUSY even after files vanish.
                    self.assertGreater(os.fstat(fd).st_nlink, 0)
                    self.assertEqual(list(self.archive.iterdir()), [])
                finally:
                    os.close(fd)

    def test_toolchain_incomplete_archive_cannot_claim_health(self):
        (self.archive / 'key').write_text('matched\n')
        with tarfile.open(self.archive / 'toolchain.tar.gz', 'w:gz') as tf:
            entry = tarfile.TarInfo('build_dir/host/sentinel')
            entry.size = 7
            tf.addfile(entry, io.BytesIO(b'partial'))
        result = self.cli('toolchain')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('hit=false\n', result.stdout)
        self.assertFalse((self.root / 'build_dir').exists())

    def test_container_script_import_uses_mounted_profile(self):
        import shutil
        scripts = self.base / 'cache-scripts'
        shutil.copytree(REPO / 'scripts', scripts)
        profile = self.base / 'mounted-profile'
        shutil.copytree(REPO / 'user/default', profile)
        result = subprocess.run([sys.executable, str(scripts / 'cache_recovery.py'),
                                 'restore', 'toolchain', str(self.root), str(self.archive),
                                 'matched'], env=dict(os.environ, DK_PROFILE=str(profile)),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(dict(line.split('=', 1) for line in result.stdout.splitlines())['hit'], 'false')

    def test_unknown_and_cleanup_errors_still_fail_closed(self):
        import importlib.util
        from unittest.mock import patch
        sys.path.insert(0, str(REPO / 'scripts'))
        self.addCleanup(lambda: sys.path.remove(str(REPO / 'scripts')))
        spec = importlib.util.spec_from_file_location('recovery', SCRIPT)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.truncated('toolchain')
        (self.archive / 'key').write_text('matched\n')
        with patch.object(module.toolchain, 'restore', side_effect=RuntimeError('bug')):
            with self.assertRaisesRegex(RuntimeError, 'bug'):
                module.restore('toolchain', self.root, self.archive, 'matched', 'matched', 'success')
        with patch.object(module, 'clear_restored', side_effect=PermissionError('cleanup')):
            with self.assertRaises(PermissionError):
                module.restore('toolchain', self.root, self.archive, 'matched', 'matched', 'success')

    def test_invalid_gzip_and_missing_key_are_cold(self):
        for kind in ('ccache', 'dl', 'toolchain', 'bootstrap'):
            with self.subTest(kind=kind):
                (self.archive / (kind + '.tar.gz')).write_bytes(b'not gzip')
                result = self.cli(kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=false\n', result.stdout)
                self.assertEqual(list(self.archive.iterdir()), [])


    def test_tc_partial_tar_really_extracts_sentinel_before_failure(self):
        archive = self.truncated('toolchain')
        raw = self.base / 'native-extract'
        raw.mkdir()
        result = subprocess.run(['tar', '--gzip', '-xf', str(archive), '-C', str(raw)], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((raw / 'build_dir/host/sentinel').read_bytes(), b'partial')
        (self.archive / 'key').write_text('matched\n')
        result = self.cli('toolchain')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'build_dir').exists())

    def test_corrupt_bootstrap_deflate_stream_is_cold(self):
        (self.archive / 'key').write_text('matched\n')
        (self.archive / 'bootstrap.tar.gz').write_bytes(bytes.fromhex('1f8b0800000000000003') + b'\xff' * 100)
        result = self.cli('bootstrap')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('hit=false\n', result.stdout)

    def test_bootstrap_damaged_gzip_trailer_is_cold(self):
        (self.archive / 'key').write_text('matched\n')
        archive = self.archive / 'bootstrap.tar.gz'
        with tarfile.open(archive, 'w:gz') as tf:
            for name in ('build_dir/host', 'staging_dir/host'):
                entry = tarfile.TarInfo(name)
                entry.type = tarfile.DIRTYPE
                tf.addfile(entry)
            for tool in ('ccache', 'cmake'):
                tf.addfile(tarfile.TarInfo(f'build_dir/host/{tool}-1/.built'))
                tf.addfile(tarfile.TarInfo(f'staging_dir/host/stamp/.{tool}_installed'))
            binary = b'#!/bin/sh\nexit 0\n'
            entry = tarfile.TarInfo('staging_dir/host/bin/ccache')
            entry.mode, entry.size = 0o755, len(binary)
            tf.addfile(entry, io.BytesIO(binary))
        # Keep the gzip trailer beyond the native tar reader's read-ahead.
        raw = gzip.compress(gzip.decompress(archive.read_bytes()) + bytes(128 * 1024))
        archive.write_bytes(raw)
        clean = self.cli('bootstrap')
        self.assertIn('hit=true\n', clean.stdout, clean.stderr)
        (self.archive / 'key').write_text('matched\n')
        archive.write_bytes(raw[:-8] + bytes([raw[-8] ^ 1]) + raw[-7:])
        result = self.cli('bootstrap')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hit=false\nmatched-key=\nstate=rejected\n')
        self.assertFalse((self.root / 'staging_dir/host').exists())

    def test_late_corrupt_bootstrap_deflate_stream_is_cold(self):
        (self.archive / 'key').write_text('matched\n')
        entry = tarfile.TarInfo('build_dir/host/large')
        entry.size = 200000
        # Stored DEFLATE blocks keep corruption beyond gzip's initial read-ahead.
        # SYNC_FLUSH ends on a byte boundary; 0x07 starts an invalid BTYPE=3 block.
        compressor = zlib.compressobj(level=0, wbits=31)
        good = compressor.compress(entry.tobuf() + b'x' * 50000)
        good += compressor.flush(zlib.Z_SYNC_FLUSH)
        archive = self.archive / 'bootstrap.tar.gz'
        archive.write_bytes(good + b'\x07')
        with tarfile.open(archive, 'r:gz') as tf:
            self.assertEqual(next(iter(tf)).name, entry.name)
            with self.assertRaisesRegex(zlib.error, 'invalid block type'):
                tf.next()
        for name in ('build_dir/host', 'staging_dir/host'):
            stale = self.root / name / 'stale'
            stale.parent.mkdir(parents=True)
            stale.write_text('old')
        result = self.cli('bootstrap')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hit=false\nmatched-key=\nstate=rejected\n')
        self.assertIn('invalid block type', result.stderr)
        self.assertFalse((self.root / 'build_dir/host').exists())
        self.assertFalse((self.root / 'staging_dir/host').exists())
        self.assertEqual(list(self.archive.iterdir()), [])

    def truncated(self, kind):
        # A complete first member is extracted BEFORE the second member fails.
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode='w') as tf:
            prefix = 'build_dir/host/' if kind in ('toolchain', 'bootstrap') else ''
            for name, data in [(prefix + 'sentinel', b'partial'), (prefix + 'large', os.urandom(200000))]:
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                tf.addfile(entry, io.BytesIO(data))
        raw = payload.getvalue()[:50000]
        path = self.archive / (kind + '.tar.gz')
        path.write_bytes(gzip.compress(raw))
        return path

    def test_rolling_migration_from_gzip_and_mixed_or_damaged_archives(self):
        for kind in ('ccache', 'dl'):
            with self.subTest(kind=kind):
                self.check_rolling_migration(kind)

    def check_rolling_migration(self, kind):
        legacy = self.archive / f'{kind}.tar.gz'
        current = self.archive / f'{kind}.tar.zst'
        entry = self.root / 'cached'
        entry.write_bytes(os.urandom(65536))
        with tarfile.open(legacy, 'w:gz') as stream:
            stream.add(entry, 'cached')
        original = entry.read_bytes()
        old = legacy.read_bytes()
        self.assertIn('hit=true', self.cli(kind).stdout)
        if kind == 'ccache':
            entry = self.root / 'ccache/cached'
        self.assertEqual(entry.read_bytes(), original)
        subprocess.run([sys.executable, str(REPO / 'scripts/cache.py'), kind,
                        str(self.root), str(self.archive), 'unused'], check=True)
        self.assertEqual(list(self.archive.iterdir()), [current])
        packed = current.read_bytes()
        self.assertTrue(packed.startswith(bytes.fromhex('28b52ffd')))
        self.assertIn('hit=true', self.cli(kind).stdout)
        self.assertEqual(entry.read_bytes(), original)
        self.assertEqual(list(self.archive.iterdir()), [])
        current.write_bytes(packed)
        legacy.write_bytes(old)
        for fault in ('mixed', 'truncated'):
            with self.subTest(fault=fault):
                if fault == 'truncated':
                    current.write_bytes(packed[:len(packed) // 2])
                result = self.cli(kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=false', result.stdout)
                self.assertFalse(list(self.root.iterdir()))
                self.assertFalse(list(self.archive.iterdir()))

    def test_old_compiler_cache_promoted_once_then_round_trips_with_go(self):
        from scripts import cache
        entry = self.root / 'a/object'
        entry.parent.mkdir()
        entry.write_bytes(b'cc')
        cache.pack(self.root, self.archive, 'ccache', 'unused')
        self.assertIn('hit=true', self.cli('ccache').stdout)
        self.assertEqual(list(self.root.iterdir()), [self.root / 'ccache'])
        files = {'ccache/a/object': b'cc', 'go-build/toolchain': b'tc\n',
                 'go-build/object': b'go', 'go-host/key': b'key digest', 'go-host/bin/go': b'host'}
        for name, value in files.items():
            if not name.startswith('ccache/'):
                path = self.root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(value)
        cache.pack(self.root, self.archive, 'ccache', 'unused')
        self.assertIn('hit=true', self.cli('ccache').stdout)
        self.assertEqual({str(p.relative_to(self.root)): p.read_bytes()
                          for p in self.root.rglob('*') if p.is_file()}, files)

    def test_mixed_compiler_layout_and_unsafe_metadata_are_cold(self):
        for member, kind in [('a', tarfile.DIRTYPE), ('go-build', tarfile.SYMTYPE),
                             ('go-host', tarfile.SYMTYPE), ('ccache/tmp', tarfile.REGTYPE),
                             ('ccache/ccache.conf', tarfile.FIFOTYPE), ('ccache/0/stats', tarfile.FIFOTYPE),
                             ('ccache/a/f/stats', tarfile.FIFOTYPE), ('ccache/a/f', tarfile.SYMTYPE),
                             ('go-build/trim.txt', tarfile.FIFOTYPE),
                             ('go-build/toolchain', tarfile.FIFOTYPE), ('go-host/key', tarfile.FIFOTYPE),
                             ('go-host/key', tarfile.SYMTYPE), ('go-build/toolchain', tarfile.SYMTYPE)]:
            with self.subTest(member=member, kind=kind):
                with tarfile.open(self.archive / 'ccache.tar.gz', 'w:gz') as stream:
                    stream.addfile(tarfile.TarInfo('ccache/0/object'))
                    entry = tarfile.TarInfo(member)
                    entry.type = kind
                    if kind == tarfile.SYMTYPE:
                        entry.linkname = 'other'
                    stream.addfile(entry)
                result = self.cli('ccache')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), ['hit=false', 'matched-key=', 'state=rejected'])
                self.assertIn('invalid compiler cache', result.stderr)
                self.assertFalse(list(self.root.iterdir()))
                self.assertFalse(list(self.archive.iterdir()))

    def test_invalid_compiler_cache_layout_starts_clean(self):
        for name in ('ccache', 'go-build', 'go-host', 'ccache/0', 'go-build/toolchain', 'go-host/key'):
            with self.subTest(name=name):
                with tarfile.open(self.archive / 'ccache.tar.gz', 'w:gz') as stream:
                    stream.addfile(tarfile.TarInfo('stale'))
                    entry = tarfile.TarInfo(name)
                    if name.endswith(('/toolchain', '/key')):
                        entry.type = tarfile.FIFOTYPE
                    stream.addfile(entry)
                result = self.cli('ccache')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=false', result.stdout)
                self.assertIn('invalid compiler cache', result.stderr)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_hits_leave_only_extracted_data_for_the_next_pack(self):
        for kind in ('dl', 'ccache'):
            with self.subTest(kind=kind):
                (self.root / 'data').write_bytes(b'payload')
                with tarfile.open(self.archive / (kind + '.tar.gz'), 'w:gz') as stream:
                    stream.add(self.root / 'data', 'data')
                (self.archive / 'leftover').write_bytes(b'not part of the next upload')
                result = self.cli(kind)
                self.assertIn('hit=true\n', result.stdout, result.stderr)
                target = self.root / 'ccache' if kind == 'ccache' else self.root
                self.assertEqual((target / 'data').read_bytes(), b'payload')
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_rolling_decoder_must_finish_after_tar_end_marker(self):
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode='w') as tf:
            tf.addfile(tarfile.TarInfo('sentinel'))
        # More zero padding than tar and the pipe can read ahead.
        raw = payload.getvalue() + bytes(2**21)
        for kind, codec, suffix in (('dl', 'gzip', 'gz'), ('dl', 'zstd', 'zst'), ('ccache', 'zstd', 'zst')):
            with self.subTest(kind=kind, codec=codec):
                path = self.archive / f'{kind}.tar.{suffix}'
                packed = subprocess.check_output([codec, '-c'], input=raw)
                path.write_bytes(packed)
                self.assertIn('hit=true\n', self.cli(kind).stdout)
                target = self.root / 'ccache' if kind == 'ccache' else self.root
                self.assertTrue((target / 'sentinel').is_file())
                path.write_bytes(packed[:-2])
                result = self.cli(kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=false\nmatched-key=\n', result.stdout)
                self.assertFalse(list(self.root.iterdir()))
                self.assertFalse(list(self.archive.iterdir()))

    def test_rolling_partial_extraction_is_removed_and_reported_cold(self):
        for kind in ('ccache', 'dl'):
            with self.subTest(kind=kind):
                archive = self.truncated(kind)
                (self.root / 'stale').write_text('old')
                result = self.cli(kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=false\n', result.stdout)
                self.assertIn('matched-key=\n', result.stdout)
                self.assertEqual(list(self.root.iterdir()), [])
                self.assertFalse(archive.exists())


if __name__ == '__main__':
    unittest.main()
