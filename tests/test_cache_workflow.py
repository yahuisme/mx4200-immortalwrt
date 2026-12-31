#!/usr/bin/env python3
"""Local-only workflow tests: no Docker, GitHub API, or remote writes."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/MX4200.yml'


def resolve_prefixes(text):
    prefixes = json.loads((ROOT / 'user/default/build.json').read_text())['cache_prefix']
    for tier, value in prefixes.items():
        text = text.replace('${{ env.MX_' + tier.upper() + '_PREFIX }}', value)
    return text


def expand_caches(steps):
    """Replay the real composite with the caller's output bindings."""
    call, = (s for s in steps if s.get('uses') == './.github/actions/maintain-caches')
    source = (ROOT / call['uses'] / 'action.yml').read_text()
    for key, expression in call['env'].items():
        output = re.fullmatch(r'\$\{\{ (steps\.[\w.-]+) \}\}', expression)[1]
        source = re.sub(r'\benv\.' + key + r'\b', output, source)
    runs = yaml.safe_load(resolve_prefixes(source))['runs']
    assert runs['using'] == 'composite'
    assert all(s['shell'] == 'bash -e {0}' for s in runs['steps'] if 'run' in s)
    index = steps.index(call)
    return steps[:index] + runs['steps'] + steps[index + 1:]


STEPS = expand_caches(yaml.safe_load(resolve_prefixes(WORKFLOW.read_text()))['jobs']['build']['steps'])


def step(name):
    return next(s for s in STEPS if s.get('name') == name or s.get('id') == name)


def render(text, values):
    return re.sub(r'\$\{\{\s*(.*?)\s*\}\}', lambda m: values.get(m[1], 'fixture'), text)


def render_env(item, values):
    """Render this workflow's trusted boolean/string env expressions only."""
    def value(match):
        expression = match[1].strip()
        if expression in values:
            return values[expression]
        expression = re.sub(r'steps\.[\w.-]+', lambda m: repr(values.get(m[0], '')), expression)
        result = eval(expression.replace('&&', ' and '), {'__builtins__': {}})
        if not isinstance(result, bool):
            raise ValueError('unsupported workflow environment expression')
        return str(result).lower()
    return {name: re.sub(r'\$\{\{\s*(.*?)\s*\}\}', value, text)
            for name, text in item.get('env', {}).items()}


class WorkflowTests(unittest.TestCase):
    def test_firmware_summary(self):
        job = yaml.safe_load(WORKFLOW.read_text())['jobs']['build']
        self.assertEqual(job['name'], 'Firmware')
        steps = job['steps']
        record, = (s for s in steps if s['name'] == 'Upload build record')
        self.assertEqual(record['with']['name'], 'build-record-${{ github.run_attempt }}')
        self.assertEqual(record['with']['retention-days'], 30)
        cache, = (s for s in steps if s.get('uses') == './.github/actions/maintain-caches')
        self.assertEqual(set(cache), {'name', 'uses', 'env'})
        self.assertLess(steps.index(cache), steps.index(record))

    def test_production_bootstrap_environment_for_all_cache_states(self):
        for tc, tb, recheck, save in (('false', 'false', 'true', 'true'),
                                     ('false', 'true', 'true', 'false'),
                                     ('true', '', 'false', 'false')):
            values = {'steps.tb_repair.outputs.save': 'true', 'steps.tc_restore.outputs.hit': tc, 'steps.tb_restore.outputs.hit': tb,
                      'steps.inputs.outputs.key': 'tc', 'steps.tb_inputs.outputs.key': 'tb-fixture'}
            actual = render_env(step('Compile firmware'), values)
            self.assertEqual(actual, {'TC_KEY': 'tc', 'BOOTSTRAP_KEY': 'tb-fixture',
                                     'BOOTSTRAP_RECHECK': recheck, 'BOOTSTRAP_SAVE': save})

    def test_compile_nested_block(self):
        block = step('Compile firmware')['run']
        for case, hot, pre, main, fallback, stats, expected in (
            ('cold', False, 0, 0, 0, 0, 0), ('hot', True, 0, 0, 0, 0, 0),
            ('partial_key', True, 0, 0, 0, 0, 0),
            ('precompile_failure', False, 17, 0, 0, 0, 17),
            ('fallback_success', False, 0, 1, 0, 0, 0),
            ('final_failure', True, 0, 1, 23, 0, 23),
            ('stats_failure', True, 0, 0, 0, 31, 0),
            ('final_and_stats_failure', True, 0, 1, 23, 31, 23),
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                objects = base / 'compiler/go-build'
                objects.mkdir(parents=True)
                marker = 'tc\n' if hot else 'old\n'
                (objects / 'toolchain').write_text('tc\x00\n' if case == 'partial_key' else marker)
                (objects / 'entry').touch()
                cc = base / 'staging_dir/host/bin/ccache'
                cc.parent.mkdir(parents=True)
                stub = base / 'ccache-stub'
                stub.write_text('#!/bin/bash\nprintf "ccache %s\\n" "$*" >> "$LOG"\n[[ "$*" != *-sz ]] || exit "$STATS"\n')
                stub.chmod(0o755)
                if hot:
                    cc.write_bytes(stub.read_bytes())
                    cc.chmod(0o755)
                env = dict(os.environ, DK_OPENWRT=tmp, LOG=str(base / 'calls'),
                           PRE=str(pre), MAIN=str(main), FALLBACK=str(fallback),
                           STATS=str(stats), STUB=str(stub),
                           **render_env(step('Compile firmware'), {
                               'steps.tc_restore.outputs.hit': 'true' if hot else 'false',
                               'steps.tb_restore.outputs.hit': 'true',
                               'steps.inputs.outputs.key': 'tc', 'steps.tb_inputs.outputs.key': 'tb-fixture'}))
                prefix = '''
                docker_exec() { shift; "$@"; }
                nproc() { printf '4\\n'; }
                make() {
                  printf 'make %s\\n' "$*" >> "$LOG"
                  [ "$CCACHE_MAXSIZE" = 3G ] || { printf 'Expected CCACHE_MAXSIZE=3G, got %s\\n' "$CCACHE_MAXSIZE" >&2; return 98; }
                  if [[ "$*" == tools/ccache/compile* ]]; then
                    [ "$PRE" = 0 ] || return "$PRE"
                    cp "$STUB" staging_dir/host/bin/ccache
                    return 0
                  fi
                  if [[ "$1" == -j1 ]]; then return "$FALLBACK"; fi
                  return "$MAIN"
                }
                export -f docker_exec make nproc
                '''
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', prefix + block.replace('/compiler/', tmp + '/compiler/')], env=env, capture_output=True, text=True)
                calls = (base / 'calls').read_text().splitlines()
                want = [] if hot else ['make tools/ccache/compile -j5']
                if not pre:
                    self.assertEqual((objects / 'entry').exists(), hot and case != 'partial_key')
                    self.assertEqual((objects / 'toolchain').read_text().strip(), 'tc')
                    want += ['ccache -d /ghcache --zero-stats', f'make -j5 GO_BUILD_CACHE_DIR={objects}']
                    if main:
                        want += [f'make -j1 V=s GO_BUILD_CACHE_DIR={objects}']
                    want += ['ccache -d /ghcache -sz']
                self.assertEqual(calls, want)
                self.assertEqual(result.returncode, expected, result.stderr)
                print(f'{case}: exit={result.returncode}; ' + ' -> '.join(calls))

    def test_all_run_shell_syntax(self):
        for s in STEPS:
            if 'run' in s:
                result = subprocess.run(['bash', '-n'], input=render(s['run'], {}), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, (s.get('name'), result.stderr))

    def test_pack_overlaps_download_check_and_joins_before_output(self):
        # Each worker must see the other start. A sequential implementation times out.
        stub = r"""
        exec 3<>start 4<>finish
        docker_exec() {
            if [[ "$*" == 'DK python3 /cache-scripts/cache.py dl /dlcache /dlarchive unused' ]]; then
                printf 'done\n' >&4
                return
            fi
            [[ "$*" == 'DK python3 /cache-scripts/cache.py ccache /compiler /ccarchive unused' ]] || return 42
            printf 'ready\n' >&3
            read -rt 3 <&4 || return 43
            return "$STATUS"
        }
        sudo() {
            read -rt 3 <&3 || return 44
            printf 'save=true\n'
        }
        """
        for status in (0, 23):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                for name in ('start', 'finish'):
                    os.mkfifo(Path(tmp) / name)
                output = Path(tmp) / 'output'
                result = subprocess.run(['bash', '-e', '-c', stub + step('dl_changed')['run']],
                                        cwd=tmp, env=dict(os.environ, GITHUB_OUTPUT=str(output), STATUS=str(status)),
                                        timeout=6, capture_output=True, text=True)
                self.assertEqual(result.returncode, status, result.stderr)
                if status:
                    self.assertFalse(output.exists())
                else:
                    self.assertEqual(output.read_text(), 'save=true\n')

    def test_cold_toolchain_overlaps_compiler_and_joins_before_admission(self):
        stub = r"""
        exec 3<>started 4<>ready
        sudo() { printf 'save=false\n'; }
        docker_exec() {
            case "$4" in
                ccache) printf 'start\n' >&3; read -rt 2 <&4 || return 81 ;;
                toolchain) read -rt 2 <&3 || return 82; printf 'ready\n' >&4 ;;
                *) return 83 ;;
            esac
            touch "$4.finished"
            [ "$FAIL" != "$4" ] || return 17
        }
        """
        values = {'steps.tc_restore.outputs.hit': 'false', 'steps.tc_repair.outputs.save': 'true'}
        for fail in ('', 'ccache', 'toolchain'):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp:
                for name in ('started', 'ready'):
                    os.mkfifo(Path(tmp) / name)
                output = Path(tmp) / 'output'
                result = subprocess.run(['bash', '-e', '-c', stub + render(step('dl_changed')['run'], values)],
                                        cwd=tmp, env=dict(os.environ, FAIL=fail, GITHUB_OUTPUT=str(output)),
                                        timeout=6, capture_output=True, text=True)
                self.assertEqual(result.returncode, 17 if fail else 0, result.stderr)
                for name in ('ccache', 'toolchain'):
                    self.assertTrue((Path(tmp) / (name + '.finished')).is_file())
                self.assertEqual(output.exists(), not fail)

    def test_download_gates_and_pack(self):
        snapshot = step('Prepare build environment')
        check = step('Pack compiler cache and check downloads')

        self.assertLess(STEPS.index(snapshot), STEPS.index(step('Prepare source and cache key')))
        self.assertLess(STEPS.index(step('Compile firmware')), STEPS.index(check))
        self.assertIn('--restored', check['run'])
        admit = step('dl_budget')
        save = next(s for s in STEPS if s.get('uses') == 'actions/cache/save@v6' and s['with']['path'] == 'dlarchive')
        self.assertEqual(save['if'], "steps.dl_budget.outputs.save == 'true'")
        for changed in ('true', 'false', ''):
            for admitted in ('true', 'false', ''):
                if admitted and changed != 'true':
                    continue  # A skipped admission never emits an output.
                values = {'steps.dl_changed.outputs.save': changed,
                          'steps.dl_budget.outputs.save': admitted}
                for s, expected in (
                    (check, True),
                    (admit, changed == 'true'),
                    (save, changed == 'true' and admitted == 'true'),
                ):
                    condition = s.get('if', 'True')
                    for key in sorted(values, key=len, reverse=True):
                        condition = condition.replace(key, repr(values[key]))
                    # Only trusted local workflow comparisons and fixture literals;
                    # no event input, network data, or builtins are evaluated.
                    self.assertEqual(eval(condition.replace('&&', ' and '), {'__builtins__': {}}), expected)
            stub = r"""
            docker_exec() { echo "$*"; }
            sudo() { echo "save=$CHANGED"; }
            """
            result = subprocess.run(['bash', '-e', '-c', stub + check['run']], capture_output=True, text=True,
                                    env=dict(os.environ, CHANGED=changed, GITHUB_OUTPUT=os.devnull))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual('cache.py dl /dlcache' in result.stdout, changed == 'true')
            self.assertIn('cache.py ccache /compiler', result.stdout)

    def test_only_clean_toolchain_rejections_are_optional(self):
        block = render(step('dl_changed')['run'], {
            'steps.tc_restore.outputs.hit': 'false', 'steps.tc_repair.outputs.save': 'true'})
        stub = '''
        docker_exec() { if [ "$4" = toolchain ]; then return "$RC"; fi; }
        sudo() { if [ "$1" = rm ]; then "$@"; else echo save=false; fi; }
        '''
        for code in (42, 125):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / 'tcarchive'
                out.mkdir()
                for name in ('toolchain.tar.zst', 'toolchain.tar.gz', 'key'):
                    (out / name).write_bytes(b'stale')
                proc = subprocess.run(['bash', '-e', '-c', stub + block], cwd=tmp,
                                      env=dict(os.environ, RC=str(code), GITHUB_OUTPUT=os.devnull), text=True, capture_output=True)
                self.assertEqual(proc.returncode, 0 if code == 42 else code, proc.stderr)
                if code == 42:
                    self.assertIn('::warning::', proc.stdout)
                    self.assertFalse(list(out.iterdir()))

    def test_snapshot_and_post_compile_check_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'scripts').symlink_to(ROOT / 'scripts', target_is_directory=True)
            dl = base / 'dlcache'
            dl.mkdir()
            source = dl / 'restored.tar'
            source.write_bytes(b'restored')
            output = base / 'output'
            env = dict(os.environ, RUNNER_TEMP=tmp, GITHUB_OUTPUT=str(output))
            def run(name):
                item = step(name)
                values = {'steps.dl_restore.outputs.matched-key': 'dl-v1-mx4200-arm64.old',
                      'steps.download.outputs.matched-key': 'dl-v1-mx4200-arm64.old'}
                block = render(item['run'], values)
                if name == 'Prepare build environment':
                    block = block.split('[ -f "user/default/config.diff" ]', 1)[0]
                result = subprocess.run(['bash', '-e', '-c', 'sudo() { "$@"; }; docker_exec() { :; };\n' + block],
                                        cwd=base, env=dict(env, **render_env(item, values)), capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            run('Prepare build environment')
            run('Pack compiler cache and check downloads')
            self.assertEqual(output.read_text(), 'matched-key=dl-v1-mx4200-arm64.old\nsave=false\n')
            module = dl / 'go-mod-cache/module.zip'
            module.parent.mkdir()
            module.write_bytes(b'added during compile')
            run('Pack compiler cache and check downloads')
            self.assertEqual(output.read_text(), 'matched-key=dl-v1-mx4200-arm64.old\nsave=false\nsave=true\n')

    def test_workflow_exports_validated_checkout_prefixes_before_restore(self):
        load = step('Load cache prefixes')
        self.assertLess(STEPS.index(load), min(STEPS.index(step(k)) for k in ('dl', 'gh')))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'env'
            subprocess.run(['bash', '-e', '-c', load['run']], check=True, cwd=ROOT,
                           env=dict(os.environ, GITHUB_ENV=str(out), DK_PROFILE='/bld/user/default'))
            prefixes = json.loads((ROOT / 'user/default/build.json').read_text())['cache_prefix']
            self.assertCountEqual(out.read_text().splitlines(),
                                  [f'MX_{k.upper()}_PREFIX={v}' for k, v in prefixes.items()])

    def test_cache_restore_contract(self):
        tc = step('tc')
        self.assertNotIn('restore-keys', tc['with'])
        self.assertEqual(tc['with']['path'], 'tcarchive')
        self.assertIn('steps.inputs.outputs.key', tc['with']['key'])
        for name, path, prefix in [('gh', 'ccarchive', 'cc-v1-mx4200-arm64.'), ('dl', 'dlarchive', 'dl-v1-mx4200-arm64.')]:
            restore = step(name)
            self.assertEqual(restore['with']['path'], path)
            self.assertTrue(restore['with']['restore-keys'].startswith(prefix))
            self.assertIn('github.run_id', restore['with']['key'])
            self.assertIn('github.run_attempt', restore['with']['key'])

    def test_clear_step_names_and_source_key_grouping(self):
        names = [s.get('name', '') for s in STEPS]
        self.assertTrue(all(names))
        self.assertEqual(len(names), len(set(names)))
        source = step('inputs')
        self.assertEqual(source['name'], 'Prepare source and cache key')
        self.assertNotIn('make download', source['run'])
        self.assertLess(source['run'].index('make defconfig'), source['run'].index('KEY=$(docker_exec'))
        self.assertEqual(STEPS.index(step('tc')), STEPS.index(source) + 1)

    def test_source_key_success_and_failure(self):
        block = render(step('inputs')['run'], {})
        stub = '''docker_exec() {
            if [ "$2" = bash ]; then
                printf 'source\n' >> "$LOG"
                return "$SOURCE_STATUS"
            fi
            printf 'key\n' >> "$LOG"
            [ "$KEY_STATUS" = 0 ] || return "$KEY_STATUS"
            printf 'fixture-key\n'
        }
'''
        for source_status, key_status in ((0, 0), (17, 0), (0, 23)):
            with self.subTest(source=source_status, key=key_status), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                output = base / 'output'
                env = dict(os.environ, LOG=str(base / 'calls'), GITHUB_OUTPUT=str(output),
                           SOURCE_STATUS=str(source_status), KEY_STATUS=str(key_status),
                           DK_OPENWRT='/build', BUILDER_FINGERPRINT='fixture-builder')
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', stub + block],
                                        env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, source_status or key_status, result.stderr)
                self.assertEqual((base / 'calls').read_text().splitlines(),
                                 ['source'] if source_status else ['source', 'key'])
                if source_status or key_status:
                    self.assertFalse(output.exists())
                else:
                    self.assertEqual(output.read_text(), 'key=tc-v1-mx4200-arm64-fixture-key\n')

    def test_single_profile_config_matches_staged_profile(self):
        workflow = yaml.safe_load(WORKFLOW.read_text())
        self.assertEqual(workflow['jobs']['build']['env']['DK_PROFILE'], '/bld/user/default')
        block = step('inputs')['run']
        start = block.index('cp $DK_PROFILE/config.diff .config')
        end = block.index('cp -r', start)
        with tempfile.TemporaryDirectory() as tmp:
            profile = ROOT / 'user/default'
            original = (profile / 'config.diff').read_bytes()
            result = subprocess.run(['bash', '-e', '-c', block[start:end]], cwd=tmp,
                                    env=dict(os.environ, DK_PROFILE=str(profile)),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((Path(tmp) / '.config').read_bytes(),
                             original + b'CONFIG_CCACHE_DIR="/ghcache"\n')
            self.assertEqual((profile / 'config.diff').read_bytes(), original)
            result = subprocess.run(['bash', '-e', '-c', block[start:end]], cwd=tmp,
                                    env=dict(os.environ, DK_PROFILE=tmp),
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)

    def test_environment_recovers_semantic_download_corruption_before_source(self):
        import json
        for corrupt in (False, True):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                (base / 'scripts').symlink_to(ROOT / 'scripts', target_is_directory=True)
                dl = base / 'dlcache'
                dl.mkdir()
                (dl / 'restored.tar').write_bytes(b'valid input')
                if corrupt:
                    (dl / 'linked').symlink_to('restored.tar')
                env = dict(os.environ, RUNNER_TEMP=tmp, GITHUB_OUTPUT=str(base / 'output'))
                # Native tar succeeds on semantic corruption; execute the real
                # workflow restore before the environment's prepare boundary.
                import tarfile
                archive = base / 'dlarchive'
                archive.mkdir()
                with tarfile.open(archive / 'dl.tar.gz', 'w:gz') as tf:
                    tf.add(dl, arcname='.')
                (base / 'builder.status').write_text('0\n')
                (base / 'builder.log').touch()
                extract = render(step('dl_restore')['run'], {
                    'steps.dl.outputs.cache-matched-key': 'dl-v1-mx4200-arm64.previous',
                    'steps.dl.outcome': 'success'})
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', 'docker() { :; };\n' + extract], cwd=base,
                                        env=dict(env, GITHUB_OUTPUT=str(base / 'restore-output')),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('hit=true\n', (base / 'restore-output').read_text())
                environment = step('Prepare build environment')
                block = environment['run'].split('[ -f "user/default/config.diff" ]', 1)[0]
                key = 'dl-v1-mx4200-arm64.previous'
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', 'sudo() { "$@"; }; docker_exec() { :; };\n' + block],
                                        cwd=base, env=dict(env, **render_env(environment, {
                                            'steps.dl_restore.outputs.matched-key': key})),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                before = json.loads((base / 'dlcache-before.json').read_text())
                self.assertEqual(before['files'], 0 if corrupt else 1)
                self.assertEqual(len(list(dl.iterdir())), 0 if corrupt else 1)
                if corrupt:
                    self.assertIn('unsupported linked download', result.stderr)
                output = base / 'output'
                matched = output.read_text() if output.exists() else ''
                effective_key = '' if corrupt else key
                self.assertEqual(matched, f'matched-key={effective_key}\n')
                download_env = render_env(step('Download sources'), {
                    'steps.dl_restore.outputs.matched-key': key,
                    'steps.environment.outputs.matched-key': effective_key})
                self.assertEqual(download_env['RESTORED_DL_KEY'], effective_key)
                # A freshly downloaded replacement must reseed a rejected tree.
                if corrupt:
                    (dl / 'restored.tar').write_bytes(b'valid input')
                item = step('Pack compiler cache and check downloads')
                values = {'steps.download.outputs.matched-key': download_env['RESTORED_DL_KEY']}
                check = render(item['run'], values)
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', 'sudo() { "$@"; }; docker_exec() { :; };\n' + check],
                                        cwd=base, env=dict(env, **render_env(item, values)), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(output.read_text(), matched + f'save={str(corrupt).lower()}\n')

    def test_unpack_creates_download_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            block = render(step('Prepare build environment')['run'], {})
            block = block.split('[ -f "user/default/config.diff" ]', 1)[0]
            stub = 'sudo() { printf "%s\\n" "$*"; };\n'
            result = subprocess.run(['bash', '-e', '-c', stub + block], cwd=tmp,
                                    env=dict(os.environ, GITHUB_OUTPUT=str(Path(tmp) / 'output')),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('dlcache.py prepare', (Path(tmp) / 'output').read_text())

    def test_cache_save_cleanup_order_and_failure_gates(self):
        workflow = yaml.safe_load(WORKFLOW.read_text())
        self.assertEqual(workflow['concurrency'], {'group': 'mx4200-build', 'cancel-in-progress': False})
        self.assertNotIn('strategy', workflow['jobs']['build'])
        previous = -1
        for kind, path in [('cc', 'ccarchive'), ('tc', 'tcarchive'), ('tb', 'tbarchive'), ('dl', 'dlarchive')]:
            admission = step(kind + '_budget')
            save = next(s for s in STEPS if s.get('uses') == 'actions/cache/save@v6'
                        and s['with']['path'] == path)
            cleanup = step('Prune old ' + {'tc': 'toolchain', 'cc': 'compiler', 'tb': 'bootstrap', 'dl': 'download'}[kind] + ' caches')
            self.assertLess(previous, STEPS.index(admission))
            self.assertEqual(STEPS.index(save), STEPS.index(admission) + 1)
            self.assertEqual(STEPS.index(cleanup), STEPS.index(save) + 1)
            previous = STEPS.index(cleanup)
            self.assertIn('cache_helper.py admit', admission['run'])
            self.assertIn('cache_helper.py cleanup', cleanup['run'])
            self.assertEqual(cleanup['env']['CACHE_BEFORE_IDS'], '${{ steps.' + kind + '_budget.outputs.before-ids }}')
            self.assertTrue(cleanup['run'].endswith(' "$CACHE_BEFORE_IDS"'))
            self.assertEqual(cleanup['if'], f"steps.{kind}_budget.outputs.save == 'true'")
            for s in (admission, save, cleanup):
                # Without a status function GitHub supplies success(): failed
                # upload skips cleanup and all subsequent saves. Warning-only
                # uploads reach the helper, which requires a new cache ID.
                self.assertNotRegex(s.get('if', ''), r'\b(always|failure|cancelled)\(')
                self.assertFalse(s.get('continue-on-error', False))


if __name__ == '__main__':
    unittest.main(verbosity=2)
