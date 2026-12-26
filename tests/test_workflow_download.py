"""Download after exact restores: real YAML shells, no Docker or compilation."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_cache_workflow import ROOT, STEPS, step, render, render_env


PREFIX = r'''
umask 077
docker_exec() {
    shift
    if [ "$1" = python3 ]; then
        case "$2:$3:$4" in
            */cache_recovery.py:restore:toolchain)
                printf 'restore-tc\n' >> "$LOG"
                rm -rf "$DK_OPENWRT/build_dir" "$DK_OPENWRT/staging_dir"
                if [ "$TC" = true ]; then install_cc; fi;;
            */cache_recovery.py:restore:bootstrap)
                printf 'restore-tb\n' >> "$LOG"
                rm -rf "$DK_OPENWRT/build_dir/host" "$DK_OPENWRT/staging_dir/host"
                if [ "$TB" = true ]; then install_cc; fi;;
            *) return 99;;
        esac
    else
        "$@"
    fi
}
install_cc() {
    mkdir -p "$DK_OPENWRT/staging_dir/host/bin"
    printf '#!/bin/sh\nexit 0\n' > "$DK_OPENWRT/staging_dir/host/bin/ccache"
    chmod +x "$DK_OPENWRT/staging_dir/host/bin/ccache"
}
make() {
    case "$1" in
        download)
            [ "$#" = 5 ] && [ "$1 $2 $3" = 'download -j8 V=s' ] &&
                [ "$4" = '--eval=$(if $(filter 0,$(MAKELEVEL)),download: private .SHELLFLAGS := -ec)' ] &&
                [[ "$5" == --eval=* ]] || return 97
            [ "$(umask)" = "$EXPECTED_UMASK" ] || return 96
            if [ "$EXPECTED_UMASK" = 0022 ]; then [ -f "$DK_OPENWRT/tar-umask" ] || return 95; fi
            printf 'download\n' >> "$LOG"
            if [ "$FAIL_DOWNLOAD" = true ]; then return 19; fi
            if [ -f dl/bad.tar ]; then
                rm dl/bad.tar
                printf 'Hash of the local file bad.tar does not match (file: deadbeef, requested: abcdef00) - deleting download.\n' >&2
                return 19
            fi
            [ "$FAIL_DOWNLOAD" != retry ] || return 23
            mkdir -p build_dir/host staging_dir/host/bin dl
            touch build_dir/host/download-stamp
            printf 'downloaded\n' > dl/fixture.tar;;
        tools/ccache/compile)
            printf 'bootstrap\n' >> "$LOG"
            [ -f build_dir/host/download-stamp ] || return 98
            install_cc;;
        *)
            printf 'world\n' >> "$LOG"
            [ -f build_dir/host/download-stamp ] || return 98;;
    esac
}
python3() {
    if [ "$1" = scripts/official_initramfs.py ]; then return 0; fi
    printf 'snapshot\n' >> "$LOG"
}
git() { [ "$*" = 'config --global tar.umask 0022' ] && touch "$DK_OPENWRT/tar-umask"; }
export -f docker_exec install_cc make python3 git
'''


class DownloadWorkflowTests(unittest.TestCase):
    def test_fit_and_sources_overlap_and_both_gate_download(self):
        # Rendezvous in both directions; serial execution cannot pass.
        stub = r'''
python3() {
    [ "$1" = scripts/official_initramfs.py ] || return 99
    echo ready > fit
    read -r < sources
    return "$FIT_RC"
}
docker_exec() {
    read -r < fit
    echo ready > sources
    return "$SOURCE_RC"
}
'''
        for fit, source in ((0, 0), (17, 0), (0, 19), (17, 19)):
            with self.subTest(fit=fit, source=source), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name in ('fit', 'sources'):
                    os.mkfifo(root / name)
                out = root / 'output'
                env = dict(os.environ, RUNNER_TEMP=tmp, GITHUB_OUTPUT=str(out), RESTORED_DL_KEY='seed',
                           FIT_RC=str(fit), SOURCE_RC=str(source))
                result = subprocess.run(['bash', '-e', '-c', stub + step('download')['run']],
                                        env=env, cwd=root, capture_output=True, text=True, timeout=6)
                self.assertEqual(result.returncode, source or fit, result.stderr)
                self.assertEqual(out.read_text() if out.exists() else '',
                                 '' if fit or source else 'matched-key=seed\n')

    def test_real_recursive_make_failure_and_hash_retry(self):
        # Native top-level recipe from ImmortalWrt 3fa0682 include/toplevel.mk.
        recipe = '\t@+$(foreach dir,$(DOWNLOAD_DIRS),$(SUBMAKE) $(dir);)\n'
        item = step('Download sources')
        for fault, key, visits, status, matched in (
            ('none', 'seed', 1, 0, 'matched-key=seed\n'),
            ('transport', 'seed', 1, 2, ''),
            ('corrupt', 'seed', 2, 0, 'matched-key=\n'),
            ('corrupt', '', 1, 2, ''),
            ('repeat', 'seed', 2, 2, ''),
        ):
            with self.subTest(fault=fault, key=key), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'Makefile').write_text(
                    'SUBMAKE = umask 022; $(MAKE) -f child.mk\n'
                    'DOWNLOAD_DIRS = tools/download toolchain/download package/download target/download\n'
                    'download: prerequisite\n' + recipe +
                    'prerequisite:\n\t@false; echo prerequisite >> calls\n')
                (root / 'child.mk').write_text(r'''%/download:
	@$(MAKE) -f child.mk download SECTION="$@"
download:
	@false; echo "$(SECTION)" >> calls
	@if [ "$(SECTION)" = toolchain/download ] && [ -f broken ]; then \
	   if [ "$$FAULT" != transport ]; then \
	      if [ "$$FAULT" != repeat ]; then rm broken; fi; \
	      [ '$(V)' != s ] || echo 'Hash of the local file fixture.tar does not match (file: aa, requested: bb) - deleting download.' >&2; \
	   fi; exit 19; fi
''')
                if fault != 'none':
                    (root / 'broken').touch()
                env = dict(os.environ, DK_OPENWRT=tmp, RESTORED_DL_KEY=key,
                           GITHUB_OUTPUT=str(root / 'output'), FAULT=fault)
                result = subprocess.run(['bash', '-e', '-c',
                                         'docker_exec() { shift; "$@"; }; git() { :; }; export -f git; python3() { :; }\n' + item['run']],
                                        cwd=root, env=env, text=True, capture_output=True, timeout=15)
                calls = (root / 'calls').read_text().splitlines()
                output = root / 'output'
                self.assertEqual(result.returncode, status, (calls, result.stdout, result.stderr))
                self.assertEqual(calls.count('toolchain/download'), visits)
                self.assertEqual(calls.count('prerequisite'), visits)
                self.assertEqual(calls.count('target/download'), int(status == 0))
                self.assertEqual(output.read_text() if output.exists() else '', matched)

    def test_slow_mirror_policy_only_reaches_kernel_archives(self):
        block = step('Download sources')['run']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'Makefile').write_text('download:\n\t@$(MAKE) -f child.mk download\n')
            (root / 'child.mk').write_text(
                'LINUX_SOURCE := linux-6.18.68.tar.xz\n'
                'download: $(CURDIR)/dl/$(LINUX_SOURCE) $(CURDIR)/dl/linux-firmware-20261124.tar.xz\n'
                '$(CURDIR)/dl/%:\n\t@echo "$$CURL_OPTIONS" > $(@F).opts\n')
            env = dict(os.environ, DK_OPENWRT=tmp, GITHUB_OUTPUT=str(root / 'output'),
                       RESTORED_DL_KEY='', CURL_OPTIONS='--silent')
            stubs = 'docker_exec() { shift; "$@"; }; git() { :; }; export -f git; python3() { :; }\n'
            result = subprocess.run(['bash', '-e', '-c', stubs + block], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / 'linux-firmware-20261124.tar.xz.opts').read_text().strip(), '--silent')
            self.assertEqual((root / 'linux-6.18.68.tar.xz.opts').read_text().split(),
                             '--silent --speed-limit 262144 --speed-time 30 --retry-max-time 25'.split())

    def test_download_is_after_all_restores_before_compile(self):
        source = step('inputs')
        self.assertNotIn('make download', source['run'])
        self.assertIn('CONFIG_USE_LLVM_HOST=y', source['run'])
        self.assertLess(STEPS.index(source), STEPS.index(step('Extract toolchain cache')))
        self.assertLess(source['run'].index('make defconfig'), source['run'].index('KEY=$(docker_exec'))
        download = step('Download sources')
        for name in ('Extract toolchain cache', 'Extract compiler bootstrap'):
            self.assertLess(STEPS.index(step(name)), STEPS.index(download))
        self.assertLess(STEPS.index(download), STEPS.index(step('Compile firmware')))
        self.assertNotIn('if', download)  # implicit success(), including restore failures
        self.assertFalse(download.get('continue-on-error', False))
        self.assertIn('docker_exec DK bash -e -c', download['run'])

    def replay(self, tc, tb, failure=False, *, restored='', corrupt=False, retry_failure=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.config').write_text('CONFIG_CCACHE=y\n')
            (root / 'dl').mkdir()
            (root / 'dl/good.tar').write_bytes(b'keep the other cached download')
            if corrupt:
                (root / 'dl/bad.tar').write_bytes(b'wrong cached bytes')
            values = {'steps.tb_repair.outputs.save': 'true', 'steps.tc_restore.outputs.hit': tc, 'steps.tb_restore.outputs.hit': tb,
                      'steps.environment.outputs.matched-key': restored,
                      'steps.inputs.outputs.key': 'tc-fixture', 'steps.tb_inputs.outputs.key': 'tb-fixture'}
            env = dict(os.environ, DK_OPENWRT=tmp, TC=tc, TB=tb, LOG=str(root / 'calls'),
                       GITHUB_OUTPUT=str(root / 'output'),
                       FAIL_DOWNLOAD='retry' if retry_failure else str(failure).lower(), EXPECTED_UMASK='0022')
            executed = []
            status = 0
            for item in STEPS[STEPS.index(step('Extract toolchain cache')):STEPS.index(step('Compile firmware')) + 1]:
                # Native recovery/invalidation is exercised by test_cache_recovery;
                # this replay starts from its effective health/save outputs.
                if 'run' not in item or item.get('id') in ('tb_inputs', 'tc_repair', 'tb_repair'):
                    continue
                if item.get('if') and tc == 'true':
                    continue
                if status:
                    continue
                executed.append(item['name'])
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', PREFIX + render(item['run'], values).replace('/compiler/', tmp + '/compiler/')],
                                        cwd=root, env=dict(env, **render_env(item, values)),
                                        text=True, capture_output=True)
                status = result.returncode
                self.assertNotIn('command not found', result.stderr)
            self.assertEqual((root / 'dl/good.tar').read_bytes(), b'keep the other cached download')
            output = root / 'output'
            return status, executed, (root / 'calls').read_text().splitlines(), output.read_text() if output.exists() else ''

    def test_tc_tb_cold_restore_download_compile_lifecycle(self):
        for tc, tb, expected in (
            ('true', '', ['restore-tc', 'download', 'world']),
            ('false', 'true', ['restore-tc', 'restore-tb', 'download', 'bootstrap', 'world']),
            ('false', 'false', ['restore-tc', 'restore-tb', 'download', 'bootstrap', 'snapshot', 'world']),
        ):
            with self.subTest(tc=tc, tb=tb):
                status, _, calls, _ = self.replay(tc, tb)
                self.assertEqual(status, 0, calls)
                self.assertEqual(calls, expected)

    def test_download_failure_stops_compile_in_all_cache_states(self):
        for tc, tb in (('true', ''), ('false', 'true'), ('false', 'false')):
            with self.subTest(tc=tc, tb=tb):
                status, executed, calls, _ = self.replay(tc, tb, failure=True)
                self.assertNotEqual(status, 0)
                self.assertNotIn('Compile firmware', executed)
                self.assertEqual(calls[-1], 'download')

    def test_only_a_restored_local_hash_mismatch_retries_once(self):
        key = 'dl-v1-mx4200-arm64.fixture'
        for restored, corrupt, failure, retry_failure, count, successful, output in (
                (key, True, False, False, 2, True, 'matched-key=\n'),
                (key, True, False, True, 2, False, ''),
                ('', True, False, False, 1, False, ''),
                (key, False, True, False, 1, False, ''),
                (key, False, False, False, 1, True, f'matched-key={key}\n')):
            with self.subTest(restored=restored, corrupt=corrupt, failure=failure, retry_failure=retry_failure):
                status, steps, calls, actual = self.replay('true', '', failure, restored=restored,
                                                            corrupt=corrupt, retry_failure=retry_failure)
                self.assertEqual(calls.count('download'), count, calls)
                self.assertEqual(status == 0, successful, calls)
                self.assertEqual('Compile firmware' in steps, successful)
                self.assertEqual(actual, output)

    def test_download_preserves_profile_config_and_cache_key_inputs(self):
        def module(name):
            spec = importlib.util.spec_from_file_location(name, ROOT / ('scripts/' + name + '.py'))
            assert spec is not None and spec.loader is not None
            result = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(result)
            return result
        tc, tb = module('cache'), module('bootstrap_cache')
        profile = ROOT / 'user/default/config.diff'
        original = profile.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in tc.INPUTS:
                p = root / name
                if name in ('.config', 'rules.mk', 'Makefile', 'Config.in'):
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(original if name == '.config' else b'# fixture\n')
                else:
                    p.mkdir(parents=True, exist_ok=True)
                    (p / 'fixture').write_text('# fixture\n')
            for name in tb.FIXED_INPUTS:
                p = root / name
                if not p.exists():
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text('# fixture\n')
            subprocess.run(['git', 'init', '-q', tmp], check=True)
            def keys():
                with contextlib.redirect_stderr(io.StringIO()):
                    toolchain = tc.key(root, 'fixture-builder')
                    return toolchain, tb.key(root, 'fixture-builder', toolchain)
            before = keys()
            protected = {p.relative_to(root): p.read_bytes() for p in root.rglob('*')
                         if p.is_file() and '.git' not in p.parts}
            env = dict(os.environ, DK_OPENWRT=tmp, LOG=str(root / 'calls'), FAIL_DOWNLOAD='false',
                       EXPECTED_UMASK='0022', GITHUB_OUTPUT=str(root / 'output'))
            item = step('Download sources')
            values = {'steps.environment.outputs.matched-key': ''}
            result = subprocess.run(['bash', '-e', '-c', PREFIX + item['run']],
                                    cwd=root, env=dict(env, **render_env(item, values)), text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(before, keys())
            self.assertEqual(protected, {name: (root / name).read_bytes() for name in protected})
            self.assertEqual(profile.read_bytes(), original)
