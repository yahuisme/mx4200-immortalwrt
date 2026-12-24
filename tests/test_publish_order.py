"""Per-step failure and cancellation replay of the actual publication tail."""
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_cache_workflow import STEPS, step, render, render_env
import test_release_safety as release
from test_cache_workflow import ROOT
from test_cache_helper import GH, entry
from test_dual_publish import is_delete, official_record
from release_inventory_fixture import GRAPHQL_STUB
from test_record_collection import prepare, write_device_manifests_fixture
class CachePublicationIntegrationTests(unittest.TestCase):
    def test_stage_status_gate_after_complete_cache_tail(self):
        publish = step('Publish firmware and prune releases')
        self.assertEqual(step('Validate and stage firmware').get('id'), 'stage')
        self.assertEqual(publish.get('if'), "${{ !cancelled() && github.ref == 'refs/heads/main' && steps.stage.outcome == 'success' && steps.record.outcome == 'success' && steps.record_upload.outcome == 'success' }}")
        self.assertEqual(publish['env'], {'GH_TOKEN': '${{ github.token }}'})
        self.assertEqual(STEPS[-1], publish)
        self.assertLess(STEPS.index(step('Prune old download caches')), STEPS.index(publish))
        for item in STEPS[STEPS.index(step('Prepare build caches')):STEPS.index(step('Prune old download caches')) + 1]:
            self.assertNotRegex(item.get('if', ''), r'\b(always|failure|cancelled)\(')
            self.assertFalse(item.get('continue-on-error', False))

    def replay(self, fault, tc_hit='false', tb_hit='false', repair='true', *, check_official_record=False):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            output, profiles = release.ReleaseTests().fixture(base)
            (base / "bin").symlink_to(base / "openwrt_bin")
            prepare(base)
            manifests = write_device_manifests_fixture(base)
            if fault == 'device-manifest':
                (manifests / 'linksys_homewrk.manifest').unlink()
            sha = subprocess.check_output(['git', '-C', str(base), 'rev-parse', '--verify', 'HEAD'], text=True)
            (base / 'build-record/source-sha.txt').write_text(sha)
            profiles['git_commit'] = sha.strip()
            profiles['version_code'] = 'r123-' + sha.strip()[:10]
            (base / 'build-record/source-revision.txt').write_text(profiles['version_code'] + '\n')
            (output / 'profiles.json').write_text(json.dumps(profiles))
            if check_official_record:
                (base / 'relabeled-official.json').write_text(json.dumps(official_record(version='25.12.1')))
            if fault == 'metadata':
                (base / '.external-packages/provenance.json').unlink()
            if fault == 'validation':
                (base / '.config').write_text('CONFIG_TARGET_wrong=y\n')
            cc = base / 'staging_dir/host/bin/ccache'
            cc.parent.mkdir(parents=True)
            cc.write_text('#!/bin/sh\nexit 0\n')
            cc.chmod(0o755)
            for directory in ('ccarchive', 'tcarchive', 'dlarchive', 'dlcache', 'tbarchive'):
                (base / directory).mkdir()
            state = base / 'state.json'
            old = [entry(1, 'cc-v1-mx4200-arm64.old'), entry(2, 'tc-v1-mx4200-arm64-old'), entry(3, 'dl-v1-mx4200-arm64.old')]
            if fault == 'cache-conflict':
                old.append(entry(4, 'cc-v1-mx4200-arm64.new'))
            state.write_text(json.dumps(dict(entries=old, calls=[], reads=0,
                                             fail_reads=[2] if fault == 'readback' else [8] if fault == 'bootstrap_readback' else [])))
            gh = GH.replace("if a == ['api', '--paginate'", GRAPHQL_STUB + r"""
if a[:2] == ['api', 'repos/fixture/repo/git/ref/heads/main']:
    p.write_text(json.dumps(s)); print(os.environ['GITHUB_SHA']); sys.exit(0)
elif a[0] == 'api' and '/releases/tags/' in a[1]:
    if a[2:] == ['--include']:
        print('HTTP/2.0 200 OK\r\n\r\n', end='')
    slug = a[1].rsplit('/', 1)[1]
    row = next(row for row in s['release_rows'] if (
        row['html_url'].rsplit('/', 1)[1] if row['draft'] else row['tag_name']) == slug)
    p.write_text(json.dumps(s)); print(json.dumps(row)); sys.exit(0)
elif a[:3] == ['api', '--method', 'PATCH']:
    row = next(row for row in s['release_rows'] if row['id'] == int(a[3].rsplit('/', 1)[1]))
    latest = 'true' if row['tag_name'].startswith('MX4200-') else 'false'
    assert a[4:] == ['-F', 'draft=false', '-f', 'make_latest=' + latest, '--silent'] and row['draft']
    row.update(draft=False, published_at='2026-01-01T00:00:00Z')
    p.write_text(json.dumps(s))
    sys.exit(0)
elif a[0] == 'api' and a[1].startswith('repos/fixture/repo/releases/') and a[1].rsplit('/', 1)[1].isdigit():
    row = next(row for row in s['release_rows'] if row['id'] == int(a[1].rsplit('/', 1)[1]))
    p.write_text(json.dumps(s)); print(json.dumps(row)); sys.exit(0)
elif a[0] == 'api' and '/git/ref/tags/' in a[1]:
    tag = a[1].split('/git/ref/tags/')[1]
    assert a[2:] in ([], ['--include'])
    if a[2:]:
        print('HTTP/2.0 200 OK\nContent-Type: application/json\r\n\r\n', end='')
    ref = dict(ref='refs/tags/' + tag, object=dict(type='commit', sha=os.environ['GITHUB_SHA']))
    p.write_text(json.dumps(s)); print(json.dumps(ref)); sys.exit(0)
elif a[:2] == ['release', 'create']:
    assert '--draft' in a and '--verify-tag' in a
    if os.environ['FAULT'] == 'publish':
        p.write_text(json.dumps(s)); sys.exit(19)
    import hashlib
    tag = a[2]
    rows = s.setdefault('release_rows', [])
    draft_id = len(rows) + 1
    url = f'https://github.com/fixture/repo/releases/tag/untagged-{draft_id}'
    assets = []
    for path in map(Path, a[3:a.index('--target')]):
        body = path.read_bytes()
        assets.append(dict(name=path.name, size=len(body), state='uploaded', digest='sha256:' + hashlib.sha256(body).hexdigest()))
    rows.append(dict(id=draft_id, tag_name=tag, name=tag, html_url=url, draft=True, prerelease=False,
                     body=Path(a[a.index('--notes-file') + 1]).read_text(), assets=assets))
    p.write_text(json.dumps(s)); print(url); sys.exit(0)
elif a == GRAPHQL_API:
    p.write_text(json.dumps(s)); print_inventory([s['release_rows']]); sys.exit(0)
elif a == ['api', '--paginate'""")
            (base / 'gh').write_text(gh)
            (base / 'gh').chmod(0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'],
                       MOCK_STATE=str(state), GITHUB_REF='refs/heads/main',
                       GITHUB_SHA='a'*40, GITHUB_REPOSITORY='fixture/repo',
                       GITHUB_OUTPUT=str(base / 'output'), RUNNER_TEMP=tmp,
                       DK_OPENWRT=tmp, DK_BIN=str(base/'openwrt_bin'), FAULT=fault,
                       IMAGE_ID='sha256:'+'a'*64, BUILDER_FINGERPRINT='b'*64)
            # Real nested compile shell and stage; compiler, Docker and archive
            # compressor are external boundaries. No firmware build/network occurs.
            prefix = release.OFFICIAL_DOWNLOAD_BOUNDARY + '''
make() { printf 'make %s\n' "$*" >> "$RUNNER_TEMP/bootstrap-calls"; if [ "$1" = download ]; then [ "$FAULT" != download ]; else [ "$FAULT" != compile ]; fi; }
git() { [ "$*" = 'config --global tar.umask 0022' ]; }
python3() {
    if [ "${1:-}" = /cache-scripts/bootstrap_cache.py ]; then
        printf 'bootstrap pack\n' >> "$RUNNER_TEMP/bootstrap-calls"
        [ "$FAULT" != bootstrap_pack ] || return 29
        truncate -s 100 tbarchive/bootstrap.tar.gz
    else
        if [ "${1:-}" = scripts/official_initramfs.py ]; then official_download "$@";
        else command python3 "$@"; fi
    fi
}
docker_exec() {
    shift
    if [ "$1" = git ]; then
        command "$@"
    elif [ "$1" = python3 ] && [ "$2" = /cache-scripts/build_record.py ]; then
        if [ -f relabeled-official.json ]; then
            cp relabeled-official.json build-record/official-initramfs.json
        fi
        python3 scripts/build_record.py "$DK_OPENWRT" build-record "${@:5}"
    elif [ "$1" = python3 ] && [ "$2" = /cache-scripts/cache.py ]; then
        [ "$FAULT" != package ] || return 17
        if [ "$FAULT" = download_pack ] && [ "$3" = dl ]; then
            truncate -s 100 dlarchive/dl.tar.zst
            return 17
        fi
        mkdir -p "${5#/}"
        case "$3" in
            toolchain|ccache|dl) truncate -s 100 "${5#/}/$3.tar.zst";;
            *) return 99;;
        esac
    else
        "$@"
    fi
}
docker() {
    [ "$*" = 'stop DK' ] || return 98
    [ "$FAULT" != builder-stop ] || { echo 'fixture: builder did not stop' >&2; return 27; }
    if [ -f relabeled-official.json ]; then
        cmp -s relabeled-official.json build-record/official-initramfs.json || return 97
    fi
    touch "$RUNNER_TEMP/builder-stopped"
}
sudo() {
    "$@"
}
export -f make docker_exec docker sudo python3 git official_download
'''
            subprocess.run(['python3', str(ROOT/'scripts/dlcache.py'), 'snapshot',
                            str(base/'dlcache'), str(base/'dlcache-before.json')], check=True,
                           capture_output=True)
            (base/'dlcache/new-download').write_bytes(b'fixture download')
            if fault == 'fingerprint':
                (base/'dlcache/unsupported-entry').symlink_to('new-download')
            values = {'steps.tc_repair.outputs.save': repair, 'steps.tb_repair.outputs.save': repair,
                      # A raw action hit can be rejected during extraction.
                      'steps.tc.outputs.cache-hit': 'true', 'steps.tb.outputs.cache-hit': 'true',
                      'steps.tc_restore.outputs.hit': tc_hit,
                      'steps.environment.outcome': 'failure' if fault == 'environment' else 'success',
                      'steps.tb_restore.outputs.hit': tb_hit,
                      'steps.tb_inputs.outputs.key': 'tb-v1-mx4200-arm64-new',
                      'github.token': 'fixture-token',
                      'steps.inputs.outputs.key': 'tc-v1-mx4200-arm64-new',
                      'steps.gh.outputs.cache-primary-key': 'cc-v1-mx4200-arm64.new',
                      'steps.dl.outputs.cache-primary-key': 'dl-v1-mx4200-arm64.new',
                      'steps.environment.outputs.matched-key': 'dl-v1-mx4200-arm64.old' if fault == 'fingerprint' else '',
                      'steps.stage.outcome': 'skipped'}
            successful, cancelled = fault != 'environment', False
            outcomes, executed, logs = {}, [], []
            def condition(expr):
                expression = expr.removeprefix('${{').removesuffix('}}').strip()
                status = re.search(r'\b(success|failure|cancelled|always)\(', expression)
                if not status and (not successful or cancelled):
                    return False  # Actions implicit success(), not just expression truth.
                for token, value in [('!cancelled()', not cancelled), ('cancelled()', cancelled),
                                     ('success()', successful), ('failure()', not successful), ('always()', True)]:
                    expression = expression.replace(token, repr(value))
                expression = re.sub(r"hashFiles\('([^']+)'\)",
                                    lambda m: repr('present' if (base/m[1]).exists() else ''), expression)
                expression = expression.replace('github.ref', repr('refs/heads/main'))
                expression = re.sub(r'steps\.[\w.-]+', lambda m: repr(values.get(m[0], '')), expression)
                # Only trusted repository comparisons and repr-quoted local
                # fixture values are evaluated, never external/event input.
                return eval(expression.replace('&&', ' and '), {'__builtins__': {}})
            for item in STEPS[STEPS.index(step('Download sources')):]:
                name = item['name']
                if fault == 'cancel' and name == 'Prepare build caches':
                    cancelled = True
                if not condition(item.get('if', 'True')):
                    outcomes[name] = 'skipped'
                    if item.get('id'):
                        values[f"steps.{item['id']}.outcome"] = 'skipped'
                    continue
                executed.append(name)
                if 'run' in item:
                    if fault == 'official-collection-fit' and name == 'Collect build record':
                        fit = base / 'official-homewrk' / release.INITRAMFS
                        fit.write_bytes(b'x' * fit.stat().st_size)
                    result = subprocess.run(['bash', '-e', '-c', prefix + render(item['run'], values)],
                                            cwd=base, env=dict(env, **render_env(item, values)), text=True, capture_output=True)
                    rc = result.returncode
                    logs.append(name + '\n' + result.stdout + result.stderr)
                else:
                    self.assertIn(item['uses'], ('actions/cache/save@v6', 'actions/upload-artifact@v7'))
                    rc = 23 if ((fault == 'save' and item['uses'] == 'actions/cache/save@v6') or
                                   (fault == 'bootstrap_save' and item.get('with', {}).get('path') == 'tbarchive') or
                                   (fault == 'upload' and item['uses'] == 'actions/upload-artifact@v7')) else 0
                    if not rc and item['uses'] == 'actions/cache/save@v6' and fault not in ('cache-conflict', 'cache-no-write'):
                        inventory = json.loads(state.read_text())
                        inventory['entries'].append(entry(100+len(executed), render(item['with']['key'], values)))
                        state.write_text(json.dumps(inventory))
                    if check_official_record and not rc and item['uses'] == 'actions/upload-artifact@v7':
                        self.assertTrue((base / 'builder-stopped').is_file(), '\n'.join(logs))
                        copy = base / 'build-record/official-initramfs.json'
                        authoritative = base / 'official-homewrk/official-initramfs.json'
                        if fault == 'official-download':
                            self.assertFalse(copy.exists())
                            self.assertFalse(authoritative.exists())
                        elif fault == 'official-collection-fit':
                            self.assertFalse(copy.exists())
                            self.assertTrue(authoritative.exists())
                        else:
                            self.assertTrue(copy.is_file(), '\n'.join(logs))
                            self.assertEqual(json.loads(copy.read_bytes()), official_record())
                            self.assertEqual(copy.read_bytes(), authoritative.read_bytes())
                outcome = 'success' if rc == 0 else 'failure'
                outcomes[name] = outcome
                if item.get('id'):
                    values[f"steps.{item['id']}.outcome"] = outcome
                    output = base/'output'
                    if output.exists():
                        for line in output.read_text().splitlines():
                            k, v = line.split('=', 1)
                            values[f"steps.{item['id']}.outputs.{k}"] = v
                        output.unlink()
                successful = successful and (rc == 0 or item.get('continue-on-error', False))
            calls = (base / 'bootstrap-calls').read_text() if (base / 'bootstrap-calls').exists() else ''
            if check_official_record:
                record = official_record()
                url = str(record['url'])
                source_dir = url.removesuffix(str(record['source_name']))
                self.assertEqual((base/'official-download-calls').read_text().splitlines(),
                                 ['https://downloads.immortalwrt.org/releases/', source_dir + 'profiles.json',
                                  source_dir + 'sha256sums', url])
            outcomes['job'] = 'cancelled' if cancelled else 'success' if successful else 'failure'
            return outcomes, executed, json.loads(state.read_text()), '\n'.join(logs) + '\n' + calls

    def test_required_record_failures_fail_job_without_publication(self):
        for fault, collect, upload, publish, job in (
            ('none', 'success', 'success', 'success', 'success'),
            ('metadata', 'failure', 'success', 'skipped', 'failure'),
            ('device-manifest', 'failure', 'success', 'skipped', 'failure'),
            ('upload', 'success', 'failure', 'skipped', 'failure'),
        ):
            with self.subTest(fault=fault):
                outcomes, _, _, log = self.replay(fault)
                self.assertEqual(outcomes['Collect build record'], collect, log)
                self.assertEqual(outcomes['Upload build record'], upload, log)
                self.assertEqual(outcomes['Publish firmware and prune releases'], publish, log)
                self.assertEqual(outcomes['job'], job, log)
                if fault == 'device-manifest':
                    self.assertIn('Missing device manifest: linksys_homewrk', log)

    def test_compile_cache_state_branches_use_production_env(self):
        for tc, tb, want_make, want_pack in (('false', 'false', True, True),
                                             ('false', 'true', True, False),
                                             ('true', '', False, False)):
            with self.subTest(tc=tc, tb=tb):
                outcomes, _, _, log = self.replay('none', tc_hit=tc, tb_hit=tb)
                calls = [line for line in log.splitlines() if line.startswith('make ')]
                self.assertEqual(any(line.startswith('make tools/ccache/compile') for line in calls), want_make, log)
                self.assertEqual('bootstrap pack' in log, want_pack, log)
                self.assertEqual(outcomes['Publish firmware and prune releases'], 'success', log)

    def test_early_failure_and_cancellation_skip_empty_diagnostics(self):
        for fault in ('environment', 'cancel', 'compile', 'metadata'):
            with self.subTest(fault=fault):
                outcomes, _, _, log = self.replay(fault)
                wanted = fault not in ('environment', 'cancel')
                for name in ('Collect build record', 'Upload build record'):
                    self.assertEqual(outcomes[name] != 'skipped', wanted, log)
                self.assertEqual(outcomes['Publish firmware and prune releases'], 'skipped', log)

    def test_no_exact_save_still_compiles_and_publishes(self):
        outcomes, executed, inventory, log = self.replay('none', repair='false')
        self.assertIn('make tools/ccache/compile', log)
        self.assertNotIn('bootstrap pack', log)
        for name in ('Check toolchain cache budget', 'Save toolchain cache',
                     'Check bootstrap cache budget', 'Save compiler bootstrap'):
            self.assertEqual(outcomes[name], 'skipped', log)
        self.assertIn('tc-v1-mx4200-arm64-old', {e['key'] for e in inventory['entries']})
        self.assertEqual(outcomes['Publish firmware and prune releases'], 'success', log)

    def test_uploaded_official_record_is_copied_after_docker_even_on_failure(self):
        for fault in ('none', 'compile', 'metadata', 'official-download', 'official-collection-fit'):
            with self.subTest(fault=fault):
                outcomes, _, _, log = self.replay(fault, repair='false', check_official_record=True)
                self.assertEqual(outcomes['Upload build record'], 'success', log)
                self.assertEqual(outcomes['Publish firmware and prune releases'],
                                 'success' if fault == 'none' else 'skipped', log)
                if fault == 'official-collection-fit':
                    self.assertEqual(outcomes['Collect build record'], 'failure', log)
                    self.assertIn('Official image SHA-256 mismatch', log)

    def test_unstopped_builder_cannot_upload_or_publish(self):
        outcomes, _, inventory, log = self.replay('builder-stop', repair='false', check_official_record=True)
        self.assertEqual(outcomes['Collect build record'], 'failure', log)
        self.assertIn('fixture: builder did not stop', log)
        self.assertEqual(outcomes['Upload build record'], 'skipped', log)
        self.assertEqual(outcomes['Publish firmware and prune releases'], 'skipped', log)
        self.assertFalse(any(call[:2] == ['release', 'create'] for call in inventory['calls']), log)

    def test_download_failure_never_compiles_stages_or_publishes(self):
        for tc, tb in (('true', ''), ('false', 'true'), ('false', 'false')):
            with self.subTest(tc=tc, tb=tb):
                outcomes, _, inventory, log = self.replay('download', tc_hit=tc, tb_hit=tb)
                self.assertEqual(outcomes['Download sources'], 'failure', log)
                for name in ('Compile firmware', 'Validate and stage firmware',
                             'Publish firmware and prune releases'):
                    self.assertEqual(outcomes[name], 'skipped', log)
                self.assertFalse(any(call[:2] == ['release', 'create']
                                     for call in inventory['calls']), log)

    def test_download_cache_fingerprint_failure_disables_only_download_saves(self):
        outcomes, executed, inventory, log = self.replay('fingerprint')
        self.assertLess(executed.index('Validate and stage firmware'),
                        executed.index('Pack compiler cache and check downloads'))
        self.assertEqual(outcomes['Compile firmware'], 'success', log)
        self.assertEqual(outcomes['Validate and stage firmware'], 'success', log)
        self.assertEqual(outcomes['Pack compiler cache and check downloads'], 'success', log)
        self.assertIn('unsupported linked download', log)
        self.assertIn('::warning::Download cache comparison failed; skipping its save.', log)
        for name in ('Check download cache budget', 'Save download cache', 'Prune old download caches'):
            self.assertEqual(outcomes[name], 'skipped', log)
        for name in ('Save compiler cache', 'Save toolchain cache', 'Save compiler bootstrap',
                     'Collect build record', 'Upload build record'):
            self.assertEqual(outcomes[name], 'success', log)
        self.assertEqual(outcomes['Publish firmware and prune releases'], 'success', log)
        self.assertEqual(outcomes['job'], 'success', log)
        self.assertEqual({item['key'] for item in inventory['entries']},
                         {'cc-v1-mx4200-arm64.new', 'tc-v1-mx4200-arm64-new',
                          'tb-v1-mx4200-arm64-new', 'dl-v1-mx4200-arm64.old'}, log)
        self.assertEqual(len([c for c in inventory['calls'] if c[:2] == ['release', 'create']]), 2)

    def test_failed_download_pack_preserves_publication_and_old_seed(self):
        outcomes, _, inventory, log = self.replay('download_pack')
        self.assertEqual(outcomes['Pack compiler cache and check downloads'], 'success', log)
        self.assertEqual(outcomes['Prepare build caches'], 'success', log)
        self.assertEqual(outcomes['Publish firmware and prune releases'], 'success', log)
        self.assertEqual(outcomes['Save download cache'], 'skipped', log)
        self.assertEqual(outcomes['Prune old download caches'], 'skipped', log)
        self.assertIn(3, {item['id'] for item in inventory['entries']}, log)
        self.assertIn('Download cache archive unavailable', log)

    def test_cache_conflict_or_warning_only_save_keeps_seed_and_allows_publication(self):
        for fault in ('cache-conflict', 'cache-no-write'):
            with self.subTest(fault=fault):
                outcomes, _, inventory, log = self.replay(fault)
                conflict = fault == 'cache-conflict'
                self.assertEqual(outcomes['Save compiler cache'], 'skipped' if conflict else 'success', log)
                self.assertEqual(outcomes['Prune old compiler caches'], 'skipped' if conflict else 'failure', log)
                self.assertIn('candidate key already exists on the current ref' if conflict else
                              'no new positive-size cache ID', log)
                self.assertIn(1, {row['id'] for row in inventory['entries']}, log)
                self.assertNotIn(['cache', 'delete', '1'], inventory['calls'], log)
                for name in ('Validate and stage firmware', 'Collect build record', 'Upload build record',
                             'Publish firmware and prune releases'):
                    self.assertEqual(outcomes[name], 'success', log)
                self.assertEqual(sum(call[:2] == ['release', 'create'] for call in inventory['calls']), 2, log)

    def test_full_compile_stage_cache_publish_failure_matrix(self):
        for fault in ('none', 'download', 'compile', 'validation', 'official-download', 'cancel', 'package', 'save', 'readback', 'publish', 'metadata', 'upload', 'bootstrap_pack', 'bootstrap_save', 'bootstrap_readback'):
            with self.subTest(fault=fault):
                outcomes, executed, inventory, log = self.replay(fault)
                published = fault not in ('download', 'compile', 'validation', 'official-download', 'cancel', 'metadata', 'upload')
                if fault == 'download':
                    self.assertEqual(outcomes['Download sources'], 'failure', log)
                    self.assertEqual(outcomes['Compile firmware'], 'skipped', log)
                    self.assertEqual(outcomes['Validate and stage firmware'], 'skipped', log)
                creates = [call for call in inventory['calls'] if call[:2] == ['release', 'create']]
                self.assertEqual(len(creates),0 if not published else 1 if fault=='publish' else 2,log)
                if fault=='metadata':
                    self.assertIn('Upload build record',executed)
                    self.assertEqual(outcomes['Upload build record'],'success',log)
                self.assertEqual(outcomes['Publish firmware and prune releases'],
                                 'failure' if fault == 'publish' else 'success' if published else 'skipped', log)
                if fault == 'official-download':
                    self.assertEqual(outcomes['Compile firmware'], 'skipped', log)
                    self.assertEqual(outcomes['Validate and stage firmware'], 'skipped', log)
                    self.assertEqual(outcomes['Fetch official HomeWRK FIT'], 'failure', log)
                    self.assertNotIn('Build timing: world=', log)
                    self.assertIn('fixture download unavailable', log)
                    self.assertFalse(any(map(is_delete, inventory['calls'])), log)
                    self.assertNotIn('ModuleNotFoundError', log)
                if fault in ('none', 'publish', 'metadata', 'upload'):
                    self.assertEqual({item['key'] for item in inventory['entries']},
                                     {'cc-v1-mx4200-arm64.new', 'tc-v1-mx4200-arm64-new',
                                      'tb-v1-mx4200-arm64-new', 'dl-v1-mx4200-arm64.new'}, log)
                    if published:
                        self.assertLess(executed.index('Prune old download caches'),
                                        executed.index('Publish firmware and prune releases'))
                elif fault == 'bootstrap_pack':
                    self.assertEqual({item['key'] for item in inventory['entries']},
                                     {'cc-v1-mx4200-arm64.new', 'tc-v1-mx4200-arm64-new',
                                      'dl-v1-mx4200-arm64.new'}, log)
                    self.assertEqual(outcomes['Check bootstrap cache budget'], 'success', log)
                    self.assertEqual(outcomes['Save compiler bootstrap'], 'skipped', log)
                elif fault in ('bootstrap_save', 'bootstrap_readback'):
                    self.assertEqual(outcomes['Save toolchain cache'], 'success', log)
                    self.assertEqual(outcomes['Save compiler bootstrap'], 'failure' if fault == 'bootstrap_save' else 'success', log)
                    self.assertEqual(outcomes['Prune old bootstrap caches'], 'skipped' if fault == 'bootstrap_save' else 'failure', log)
                    self.assertEqual(outcomes['Check download cache budget'], 'skipped', log)
                    self.assertIn(3, {item['id'] for item in inventory['entries']}, log)
                    self.assertEqual(outcomes['Publish firmware and prune releases'], 'success', log)
                else:
                    self.assertTrue({1, 2, 3} <= {item['id'] for item in inventory['entries']}, log)
                if fault in ('save', 'readback'):
                    self.assertEqual(outcomes['Check toolchain cache budget'], 'skipped', log)
