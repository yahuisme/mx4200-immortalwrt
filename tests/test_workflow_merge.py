"""Execute both complete merged steps; no Docker, network or host writes."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_cache_workflow import STEPS, step, render


ENV_STUB = r'''
record() { printf '%s\n' "$1" >> "$LOG"; [ "$FAIL" != "$1" ]; }
tar() { record "extract:$3"; }
sudo() {
    case "$1" in
        python3) record snapshot && printf 'matched-key=\n';;
        *) return 99;;
    esac
}
docker() {
    record "$1" || return 19
    case "$1" in
        image) printf 'sha256:%064d\n' 1;;
        exec) printf '%064d\n' 2;;
        run) [[ "${*: -3}" = "sha256:$(printf '%064d' 1) sleep infinity" ]];;
        *) return 99;;
    esac
}
install() { record install; command cat > "$RUNNER_TEMP/docker_exec"; }
'''
CACHE_STUB = r'''
record() { printf '%s\n' "$1" >> "$LOG"; [ "$FAIL" != "$1" ]; }
docker_exec() { record "$4"; }
sudo() { if [ "$1" = python3 ]; then echo save=false; else [ "$1" = chown ] && record chown; fi; }
python3() {
    record admit || return 1
    [ "$#" = 5 ] && [ "$1" = scripts/cache_helper.py ] && [ "$2" = admit ] &&
    [ "$3" = cc-v1-mx4200-arm64. ] && [ "$4" = ccarchive/ccache.tar.zst ] &&
    [ "$5" = cc-v1-mx4200-arm64.new ] || return 1
    if [ "$ADMIT" = true ]; then printf 'before-ids=[7]\n' >> "$GITHUB_OUTPUT" || return 1; fi
    printf 'save=%s\n' "$ADMIT" >> "$GITHUB_OUTPUT"
}
'''


class WorkflowMergeTests(unittest.TestCase):
    def test_step_boundaries_and_failure_policy(self):
        self.assertEqual(len({s['name'] for s in STEPS}), len(STEPS))
        for name in ('Prepare build environment', 'Prepare build caches'):
            merged = step(name)
            self.assertNotIn('if', merged)
            self.assertFalse(merged.get('continue-on-error', False))
        self.assertEqual(step('Prepare build caches')['id'], 'cc_budget')
        self.assertEqual(STEPS.index(step('Prepare build caches')) + 1,
                         STEPS.index(step('Save compiler cache')))
        for name in ('Compile firmware', 'Validate and stage firmware',
                     'Publish firmware and prune releases'):
            self.assertIn(step(name), STEPS)

    def test_complete_environment_success_and_early_failures(self):
        expected = ['snapshot', 'image', 'run', 'exec', 'install']
        for fail in ['', *expected, 'missing-config']:
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                for name in ('ccarchive/ccache.tar.zst', 'dlarchive/dl.tar.zst',
                             'user/default/config.diff'):
                    p = base / name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.touch()
                if fail == 'missing-config':
                    (base / 'user/default/config.diff').unlink()
                env = dict(os.environ, FAIL=fail, LOG=str(base/'calls'), RUNNER_TEMP=tmp,
                           GITHUB_ENV=str(base/'env'), GITHUB_OUTPUT=str(base/'output'),
                           DK_USER='/bld/user', DK_BIN='/bld/bin')
                env.pop('IMAGE_ID', None)
                env.pop('BUILDER_FINGERPRINT', None)
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c',
                                         ENV_STUB + step('Prepare build environment')['run']],
                                        cwd=base, env=env, text=True, capture_output=True)
                calls = (base/'calls').read_text().splitlines()
                want = expected if not fail else expected[:1] if fail == 'missing-config' else expected[:expected.index(fail)+1]
                self.assertEqual(calls, want, result.stderr)
                self.assertEqual(result.returncode == 0, not fail, result.stderr)
                if not fail:
                    self.assertEqual((base/'output').read_text(), 'matched-key=\n')
                    self.assertEqual((base/'env').read_text(),
                                     f'IMAGE_ID=sha256:{1:064d}\nBUILDER_FINGERPRINT={2:064d}\n')
                    self.assertIn('exec docker exec', (base/'docker_exec').read_text())

    def test_cache_save_reuses_archive_admission(self):
        for item in STEPS:
            if item.get('uses') == 'actions/cache/save@v6':
                self.assertNotIn('hashFiles(', item['if'], item['name'])
                self.assertIn("outputs.save == 'true'", item['if'], item['name'])
        self.assertNotIn('hashFiles(', step('tb_budget')['if'])

    def test_cache_stub_rejects_wrong_admission_arguments(self):
        arguments = ['scripts/cache_helper.py', 'admit', 'cc-v1-mx4200-arm64.',
                     'ccarchive/ccache.tar.zst', 'cc-v1-mx4200-arm64.new']
        cases = [('valid', arguments, '')]
        for index in range(len(arguments)):
            wrong = arguments.copy()
            wrong[index] = 'unexpected'
            cases.append((f'argument-{index}', wrong, ''))
        cases += [('missing', arguments[:-1], ''), ('extra', arguments + ['extra'], ''),
                  ('record-failure', arguments, 'admit')]
        for name, actual, failure in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                # Conditional callers suppress errexit inside functions.
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', CACHE_STUB +
                                         '\nstatus=0; python3 "$@" || status=$?; exit "$status"',
                                         'fixture', *actual], cwd=base, capture_output=True, text=True,
                                        env=dict(os.environ, FAIL=failure, ADMIT='true',
                                                 LOG=str(base / 'calls'), GITHUB_OUTPUT=str(base / 'output')))
                self.assertEqual(result.returncode == 0, name == 'valid', result.stderr)
                self.assertEqual((base / 'output').exists(), name == 'valid')

    def test_complete_cache_success_denial_and_early_failures(self):
        for warm in (False, True):
            expected = ['ccache'] + ([] if warm else ['toolchain']) + ['chown', 'admit']
            for fail, admit in [('', 'true'), ('', 'false')] + [(p, 'true') for p in expected]:
                with self.subTest(warm=warm, fail=fail, admit=admit), tempfile.TemporaryDirectory() as tmp:
                    base = Path(tmp)
                    values = {'steps.tc_repair.outputs.save': 'true', 'steps.tc_restore.outputs.hit': str(warm).lower(),
                              'steps.inputs.outputs.key': 'tc-v1-mx4200-arm64-new',
                              'steps.gh.outputs.cache-primary-key': 'cc-v1-mx4200-arm64.new'}
                    block = render(step('dl_changed')['run'], values) + render(step('cc_budget')['run'], values)
                    result = subprocess.run(['bash', '-eo', 'pipefail', '-c', CACHE_STUB + block],
                                            cwd=base, env=dict(os.environ, FAIL=fail, ADMIT=admit,
                                            DK_OPENWRT='/build', LOG=str(base/'calls'), GITHUB_OUTPUT=str(base/'output')),
                                            text=True, capture_output=True)
                    self.assertEqual(result.returncode == 0, not fail, result.stderr)
                    calls = (base/'calls').read_text().splitlines()
                    packers = expected[:-2]
                    self.assertCountEqual(calls[:len(packers)], packers)
                    tail = [] if fail in packers else ['chown'] if fail == 'chown' else ['chown', 'admit']
                    self.assertEqual(calls[len(packers):], tail)
                    output = base / 'output'
                    proof = 'save=false\n' if fail not in packers else ''
                    if not fail:
                        if admit == 'true':
                            proof += 'before-ids=[7]\n'
                        proof += f'save={admit}\n'
                    self.assertEqual(output.read_text() if output.exists() else '', proof)
