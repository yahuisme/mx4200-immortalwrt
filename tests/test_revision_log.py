"""Source/feed revision logging and fail-closed preparation."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_cache_workflow import render, step
from revision_fixture import history, commit, git, revision
from test_fetch_failure import resolver_boundary, stable_history, STABLE_REVISION

class RevisionLogTests(unittest.TestCase):
    def test_nested_prepare_logs_and_failures(self):
        block = render(step('inputs')['run'], {})
        for phase in ('', 'resolver', 'fetch', 'git-access', 'feed-revision', 'feed-root', 'link-bin', 'link-dl', 'update', 'install', 'custom', 'go-floor', 'defconfig', 'defaults'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                source = base / 'source'
                (source / 'scripts').mkdir(parents=True)
                (base / 'build-record').mkdir()
                profile = base / 'profile'
                (profile / 'tree').mkdir(parents=True)
                (profile / 'files').mkdir()
                stable_history(source)
                feed = base / 'official-feed'
                history(feed)
                driver = Path('target/linux/qualcommax/files/drivers/net/ethernet/qualcomm')
                (source / driver).mkdir(parents=True)
                native_edma = {'qca_edma.c': b'/* native driver fixture */\n',
                               'qca_edma.h': b'#define EDMA_RX_RING_SIZE\t2048\n'}
                for name, content in native_edma.items():
                    (source / driver / name).write_bytes(content)
                (source / 'feeds.conf.default').write_text('# fixture\n')
                (profile / 'config.diff').write_text('CONFIG_TEST=y\n')
                (profile / 'custom.sh').write_text('[ "$FAIL" != custom ] || exit 19\n')
                feeds = source / 'scripts/feeds'
                feeds.write_text('#!/bin/bash\nprintf "feeds %s\\n" "$*" >> "$LOG"\n'
                                 '[ "$1" != "$FAIL" ] || exit 19\n'
                                 'if [ "$1" = update ]; then\n'
                                 '  mkdir -p feeds\n'
                                 '  if [ "$FAIL" = feed-root ]; then mkdir -p feeds/luci/.git;\n'
                                 '  else command git clone -q "$FEED_REMOTE" feeds/luci; fi\n'
                                 'fi\n')
                feeds.chmod(0o755)
                commit(source, 'prepared stable fixture')
                git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'tag', '-am', 'Stable release', 'v25.12.2')
                remote = base / 'remote'
                source.rename(remote)
                (profile / 'settings.ini').write_text('REPO_URL=https://github.com/immortalwrt/immortalwrt.git\nREPO_REF=latest-release\n')
                subprocess.run(['git', 'clone', '-q', str(remote), str(source)], check=True)
                source_sha = git(source, 'rev-parse', 'HEAD')
                feed_sha = git(feed, 'rev-parse', 'HEAD')
                env = dict(resolver_boundary(base), GIT_CONFIG_GLOBAL=str(base / 'gitconfig'),
                           RESOLVER_FAIL='1' if phase == 'resolver' else '',
                           GIT_CONFIG_NOSYSTEM='1',
                           FEED_REMOTE=str(feed), DK_OPENWRT=str(source), DK_BIN=str(base / 'bin'),
                           DK_PROFILE=str(profile), GITHUB_OUTPUT=str(base / 'output'),
                           BUILDER_FINGERPRINT='fixture-builder', LOG=str(base / 'calls'), FAIL=phase,
                           SOURCE_SHA=source_sha, FEED_SHA=feed_sha)
                subprocess.run(['git', 'config', '--file', str(base / 'gitconfig'),
                                'url.' + remote.as_uri() + '.insteadOf',
                                'https://github.com/immortalwrt/immortalwrt.git'], check=True)
                stub = '''
                docker_exec() { shift; "$@"; }
                git() {
                  printf 'git %s\\n' "$*" >> "$LOG"
                  [ "$1" != "$FAIL" ] || return 19
                  if [ "$*" = 'rev-parse --verify HEAD' ]; then
                    [ "$FAIL" != git-access ] || return 19
                  fi
                  if [ "$1" = -C ]; then
                    [ "$FAIL" != feed-revision ] || return 19
                  fi
                  command git "$@"
                }
                mountpoint() { :; }
                ln() {
                  printf 'link-%s\\n' "$3" >> "$LOG"
                  [ "link-$3" != "$FAIL" ] || return 19
                  command ln "$@"
                }
                make() { [ "$1" != "$FAIL" ] || return 19; }
                python3() {
                  case "$1" in
                    */official_release.py) command python3 "$@";;
                    */check_go.py) [ "$FAIL" != go-floor ] || return 19;;
                    */check_defaults.py) [ "$FAIL" != defaults ] || return 19;;
                    */cache.py) printf 'key\\n' >> "$LOG"; printf 'fixture-key\\n';;
                    *) printf 'Unexpected Python helper: %s\\n' "$1" >&2; return 99;;
                  esac
                }
                export -f git mountpoint ln make python3
                '''
                phase_block = block.replace('/build-record/', str(base / 'build-record') + '/')
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', stub + phase_block],
                                        cwd=base, env=env, text=True, capture_output=True)
                expected = 23 if phase == 'resolver' else (1 if phase in ('update', 'install', 'feed-root') else (19 if phase else 0))
                self.assertEqual(result.returncode, expected, result.stderr)
                if phase == 'feed-root':
                    self.assertIn('Invalid feed checkout: feeds/luci', result.stdout)
                calls = (base / 'calls').read_text()
                if phase.startswith('link-'):
                    self.assertNotIn('feeds update', calls)
                    self.assertEqual('link-dl' in calls, phase == 'link-dl')
                if phase:
                    self.assertNotIn('\nkey\n', '\n' + calls)
                    self.assertFalse((base / 'output').exists())
                else:
                    self.assertIn(env['SOURCE_SHA'], result.stdout)
                    for name, content in native_edma.items():
                        self.assertEqual((source / driver / name).read_bytes(), content)
                    self.assertEqual((base / 'build-record/source-revision.txt').read_text().strip(), STABLE_REVISION)
                    self.assertEqual(revision(source), STABLE_REVISION)
                    self.assertEqual((base / 'build-record/source-ref.txt').read_text().strip(), 'refs/tags/v25.12.2')
                    self.assertEqual((base / 'build-record/source-sha.txt').read_text().strip(), source_sha)
                    self.assertEqual(git(source, 'rev-parse', '--abbrev-ref', 'HEAD'), 'HEAD')
                    self.assertRegex(revision(source), r'^r[1-9][0-9]*-[0-9a-f]+$')
                    self.assertIn('Feed luci: ' + env['FEED_SHA'], result.stdout)
                    self.assertEqual((source / '.config').read_text(), 'CONFIG_TEST=y\nCONFIG_CCACHE_DIR="/ghcache"\n')
                    self.assertEqual((profile / 'config.diff').read_text(), 'CONFIG_TEST=y\n')
                    self.assertEqual((base / 'output').read_text(), 'key=tc-v1-mx4200-arm64-fixture-key\n')

    def test_actual_checkout_revisions(self):
        block = step('Prepare source and cache key')['run']
        self.assertIn('# Log actual source/feed revisions', block)
        block = block.split('# Log actual source/feed revisions', 1)[1].split('\n', 1)[1].split('make defconfig', 1)[0]
        paths = ['.', 'feeds/luci', 'feeds/packages']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = {}
            for index, path in enumerate(paths):
                local = root / (path.lstrip('/') if path.startswith('/') else path)
                local.mkdir(parents=True, exist_ok=True)
                def git(*args):
                    return subprocess.check_output(['git', '-C', str(local), *args], stderr=subprocess.DEVNULL, text=True).strip()
                git('init')
                git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '--allow-empty', '-m', f'input {index}')
                expected[path] = git('rev-parse', 'HEAD')
            block = block.replace('/tmp/yahuisme-packages', str(root / 'tmp/yahuisme-packages'))
            result = subprocess.run(['bash', '-e', '-c', render(block, {})], cwd=root,
                                    env=dict(os.environ, SOURCE_TAG='v25.12.2', REPO_URL='fixture-url'), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for sha in expected.values():
                self.assertEqual(result.stdout.count(sha), 1, result.stdout)
            self.assertIn('Source fixture-url/v25.12.2:', result.stdout)
            self.assertNotIn('Donor ', result.stdout)
            self.assertEqual(len(result.stdout.splitlines()), len(paths))
            self.assertFalse((root / 'source-revisions.txt').exists())
            # Production provenance reads the actual Git trees, never a duplicate log file.
            import json
            from test_record_contract import RecordContract
            record_root = root / 'record-fixture'
            fixture = RecordContract()
            fixture.fixture(record_root)
            result = fixture.run_record(record_root)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads((record_root / 'record/build.json').read_text())
            for item, path in [(record['source'], record_root),
                               (record['feeds'][0], record_root / 'feeds/packages')]:
                actual = subprocess.check_output(['git', '-C', str(path), 'rev-parse', '--verify', 'HEAD'], text=True).strip()
                self.assertEqual(item['sha'], actual)
            self.assertFalse((record_root / 'source-revisions.txt').exists())
            self.assertEqual(list(root.glob('*.lock')), [])
