"""Execute the production compile block; no compiler or Docker invocation."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import yaml
from test_cache_workflow import render_env

ROOT = Path(__file__).resolve().parents[1]


class BuildTimingTests(unittest.TestCase):
    def test_only_native_timers_are_sampled(self):
        from scripts.build_timing import timers
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native = b'/usr/bin/perl\0/bld/openwrt/scripts/time.pl\0time: '
            for pid, cmd in enumerate((native + b'package/sing-box-tiny/compile\0make',
                                       native + b'target/linux/install\0make',
                                       native + b'feeds/packages/lang/golang/host-compile\0make',
                                       native + b'package/other/download\0make',
                                       b'bash\0-c\0' + native + b'package/false/compile\0',
                                       native + b'pkg/invalid\n/compile\0')):
                (root / str(pid)).mkdir()
                (root / str(pid) / 'cmdline').write_bytes(cmd)
            self.assertEqual(set(timers(root)), {'package/sing-box-tiny/compile', 'target/linux/install',
                                                 'feeds/packages/lang/golang/host-compile'})

    def test_timing_covers_bootstrap_world_and_failures(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/MX4200.yml').read_text())
        item = next(s for s in workflow['jobs']['build']['steps']
                    if s.get('name') == 'Compile firmware')
        block = item['run']
        for hot, pre, main, fallback, stats, reset in (
                (False, 0, 0, 0, 0, 0), (True, 0, 0, 0, 0, 0),
                (False, 17, 0, 0, 0, 0), (False, 0, 7, 0, 0, 0),
                (True, 0, 7, 23, 31, 31), (True, 0, 0, 0, 31, 0),
                (True, 0, 0, 0, 0, 31)):
            with self.subTest(hot=hot, pre=pre, main=main, fallback=fallback, stats=stats, reset=reset), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                cc = root / 'staging_dir/host/bin/ccache'
                cc.parent.mkdir(parents=True)
                stub = root / 'ccache-stub'
                stub.write_text('#!/bin/bash\ncase "$*" in\n'
                                '*--zero-stats) exit "$RESET";;\n*-sz) exit "$STATS";;\nesac\n')
                stub.chmod(0o755)
                if hot:
                    cc.write_bytes(stub.read_bytes())
                    cc.chmod(0o755)
                values = {'steps.tc_restore.outputs.hit': 'true' if hot else 'false',
                          'steps.inputs.outputs.key': 'tc', 'steps.tb_restore.outputs.hit': 'true',
                          'steps.tb_inputs.outputs.key': 'tb-fixture'}
                env = dict(os.environ, **render_env(item, values), DK_OPENWRT=tmp,
                           PRE=str(pre), MAIN=str(main), FALLBACK=str(fallback),
                           STATS=str(stats), RESET=str(reset), STUB=str(stub), CALLS=str(root/'calls'))
                prefix = '''
                docker_exec() { shift; "$@"; }
                nproc() { printf '4\n'; }
                make() {
                  printf '%s\n' "$*" >> "$CALLS"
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
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', prefix + block.replace('/compiler/', tmp + '/compiler/')],
                                        env=env, text=True, capture_output=True)
                expected = pre or (fallback if main else 0)
                self.assertEqual(result.returncode, expected, result.stderr)
                if reset:
                    self.assertIn('Unable to reset ccache statistics', result.stdout)
                calls = (root/'calls').read_text().splitlines()
                self.assertEqual(any(call.startswith('tools/ccache/compile') for call in calls), not hot)
                self.assertRegex(result.stdout, rf'Build timing: bootstrap=[0-9]+s status={pre}')
                if pre:
                    self.assertNotIn('Build timing: world=', result.stdout)
                else:
                    self.assertRegex(result.stdout, rf'Build timing: world=[0-9]+s status={expected}')


if __name__ == '__main__':
    unittest.main()
