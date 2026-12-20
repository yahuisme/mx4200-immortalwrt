"""Replay official uci_apply_defaults in ash with private native UCI configs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / 'user/default/files'
BOOT = ROOT / 'tests/fixtures/mx4200-native-boot.sh'
UCI = Path(os.environ.get('MX_TEST_UCI', '/opt/test-tools/openwrt/bin/uci')).resolve()


class DefaultsFixture:
    def __init__(self, root, script):
        self.root = root
        self.cfg = root / 'etc/config'
        self.cfg.mkdir(parents=True)
        self.delta = root / 'shared-deltas'
        self.delta.mkdir()
        (root / 'tmp/sysinfo').mkdir(parents=True)
        self.board = root / 'tmp/sysinfo/board_name'
        self.board.write_text('linksys,mx4200v2\n')
        self.set_files({'system': "config system\n option hostname 'ImmortalWrt'\n option timezone 'GMT0'\n option zonename 'UTC'\n",
                        'network': "config interface 'lan'\n option ipaddr '192.168.10.1'\n",
                        'aurora': "config aurora 'theme'\n option nav_type 'mega-menu'\n option struct_radius_base '0.5rem'\n option config_version '7'\n option light_brand '#0086bf'\n"})
        self.wifi()
        defaults = root / 'etc/uci-defaults'
        defaults.mkdir()
        self.script = defaults / script
        helper = '/lib/functions/mx4200-defaults.sh'
        (root / 'defaults-helper').write_text((FILES / helper[1:]).read_text()
                                             .replace('/etc/', str(root / 'etc') + '/')
                                             .replace('/tmp/.uci', str(self.delta)))
        text = (FILES / 'etc/uci-defaults' / script).read_text()
        for name in (helper, '/sysupgrade.tgz', '/tmp/sysupgrade.tar', '/tmp/sysinfo/board_name', '/tmp/sysinfo/model'):
            target = root / (name[1:] if name != helper else 'defaults-helper')
            text = text.replace(name, str(target))
        self.script.write_text(text)
        # Extract the official function verbatim except private data paths and
        # the unneeded system.sh import; never run boot(), sync or services.
        boot = BOOT.read_text().split('\nboot() {', 1)[0]
        self.shell = boot.replace('\t. /lib/functions/system.sh', '\t:')
        self.shell = self.shell.replace('/etc/uci-defaults', str(defaults))

    def set_files(self, configs):
        for name, data in configs.items():
            (self.cfg / name).write_text(data)

    def wifi(self, missing=-1, bands=('5g', '2g', '5g'), channels=(36, 1, 100), path_indices=('', '+1', '+2'), wrong_iface=False, extra=False, ssid='MX4200'):
        records = []
        for i in range(3):
            if i == missing:
                continue
            records.append(f"""config wifi-device 'radio{i}'
 option type 'mac80211'
 option path 'platform/soc@0/c000000.wifi{path_indices[i]}'
 option band '{bands[i]}'
 option channel '{channels[i]}'
 option htmode '{'HE80' if i == 0 else 'HE20'}'
config wifi-iface 'default_radio{i}'
 option device 'radio{2 if wrong_iface else i}'
 option mode 'ap'
 option network 'lan'
 option ssid '{ssid}'
 option key '12345678'
""")
        if extra:
            records.append("config wifi-device 'extra'\n option band '6g'\n")
        self.set_files({'wireless': '\n'.join(records)})

    def uci(self, *args):
        return subprocess.check_output([str(UCI), '-q', '-c', str(self.cfg), '-C', '', '-t', str(self.delta), *args],
                                       text=True).strip()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.cfg.iterdir() if p.is_file()}

    def boot(self, fail='', fail_commit='', fail_publish='', corrupt_commit='', fail_restore='',
             short_system_commit=False, late_delta=False, fail_consume='', lose_delta='', interrupt=''):
        # Wrapper intercepts only injected operations. Explicit -t/-c keeps
        # even native commit confined; no host changes or service calls.
        boundary = '''
uci() {
    case " $* " in
        *" set $FAIL="*) [ -z "$FAIL" ] || return 72 ;;
        *" commit $FAIL_COMMIT "*) [ -z "$FAIL_COMMIT" ] || return 73 ;;
    esac
    printf '%s\\n' "$*" >> "$LOG"
    case " $* " in
        *' -t '*)
            # The host binary's compiled-in delta path is not our private
            # shared dir; emulate the target's default read-path precedence.
            "$NATIVE_UCI" -c "$CONFIG_DIR" -C '' -p "$DELTA_DIR" "$@" || return $? ;;
        *) "$NATIVE_UCI" -c "$CONFIG_DIR" -C '' -t "$DELTA_DIR" "$@" || return $? ;;
    esac
    case " $* " in
        *" set $LOSE_DELTA="*)
            : > "$mx_stage/delta/${LOSE_DELTA%%.*}"
            echo 'injected lost delta' >> "$LOG" ;;
    esac
    if [ "$SHORT_SYSTEM" = True ]; then
        case "$*" in
            '-q commit system') target="$CONFIG_DIR/system" ;;
            *'/next '*" commit system") target="$mx_stage/next/system" ;;
            *) target= ;;
        esac
        if [ -n "$target" ]; then
            printf '%s\\n' 'config system' " option hostname 'ImmortalWrt'" > "$target"
            echo 'injected short system commit' >> "$LOG"
        fi
    fi
    case " $* " in
        *" commit $CORRUPT_COMMIT "*)
            [ -z "$CORRUPT_COMMIT" ] || printf '%s\\n' "config wifi-device 'radio0'" > "$CONFIG_DIR"/.mx4200-*/next/"$CORRUPT_COMMIT" ;;
    esac
}
mv() {
    if [ "$2" = "$DELTA_DIR/$FAIL_CONSUME" ]; then
        echo 'injected delta move failure' >&2
        return 76
    fi
    case "$2" in
        */next/wireless) if [ "$LATE_DELTA" = True ]; then
            "$NATIVE_UCI" -c "$CONFIG_DIR" -C '' -t "$DELTA_DIR" set wireless.default_radio0.ssid=Later
        fi ;;
    esac
    case "$2" in
        */next/*) [ "${2##*/}" != "$FAIL_PUBLISH" ] || return 74 ;;
        *".mx4200-"*"/$FAIL_RESTORE") [ -z "$FAIL_RESTORE" ] || return 75 ;;
    esac
    command mv "$@" || return $?
    case "$INTERRUPT:$2" in
        consume:"$DELTA_DIR/system"|publish:*/next/system)
            echo 'interrupted after rename' >&2
            /usr/bin/busybox ash -c 'kill -TERM "$PPID"' ;;
    esac
}
sync() { :; }
'''
        return subprocess.run(['/usr/bin/busybox', 'ash', '-ec', boundary + self.shell + '\nuci_apply_defaults\n'],
                              cwd=self.root, env=dict(os.environ, NATIVE_UCI=str(UCI), CONFIG_DIR=str(self.cfg),
                                                      DELTA_DIR=str(self.delta), LOG=str(self.root / 'calls'),
                                                      FAIL=fail, FAIL_COMMIT=fail_commit, FAIL_PUBLISH=fail_publish,
                                                      CORRUPT_COMMIT=corrupt_commit, FAIL_RESTORE=fail_restore,
                                                      SHORT_SYSTEM=str(short_system_commit), LATE_DELTA=str(late_delta),
                                                      FAIL_CONSUME=fail_consume, LOSE_DELTA=lose_delta, INTERRUPT=interrupt),
                              capture_output=True, text=True, check=True)


class RuntimeDefaultsTests(unittest.TestCase):
    def test_native_generator_names_new_aps_on_first_boot_and_when_phys_arrive_late(self):
        from test_settings import SettingsScriptTests

        settings = SettingsScriptTests
        source = os.environ.get('SETTINGS_PRISTINE_SOURCE', str(settings.fixture))
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp) / 'build'
            shutil.copytree(source, build)
            subprocess.run(['bash', str(ROOT/'scripts/settings.sh')], cwd=build, env=settings.env, check=True)
            code = (build / settings.wifi_path).read_text()
            for board, ssid, initial in (
                    ('linksys,mx4200v1', 'MX4200', 3), ('linksys,mx4200v2', 'MX4200', 2),
                    ('linksys,mx4300', 'MX4300', 2), ('linksys,homewrk', 'MX4300', 0),
                    ('linksys,homewrk', 'MX4300', 3), ('other,homewrk', 'MX4200', 2)):
                with self.subTest(board=board, initial=initial), tempfile.TemporaryDirectory(dir=tmp) as root:
                    root = Path(root)
                    fixture = DefaultsFixture(root, '99-mx4200-defaults')
                    fixture.board.write_text(board + '\n')
                    (fixture.cfg/'wireless').unlink()
                    base_path = 'platform/soc@0/c000000.wifi'
                    wlan = {}
                    for i, (band, chan, width) in enumerate((('5G', 36, 80), ('2G', 1, 20), ('5G', 100, 80))):
                        phy = f'phy{i}'
                        wlan[phy] = dict(path=base_path + (f'+{i}' if i else ''),
                                         info={'bands': {band: dict(default_channel=chan, max_width=width, he=True)}})
                        (root/phy).mkdir()
                        (root/phy/'macaddress').write_text(f'02:00:00:00:00:0{i}\n')
                    board_json = root/'board.json'
                    cursor = root/'uci.uc'
                    wifi_utils = root/'wifi-utils.uc'
                    wifi_utils.write_text('import { readfile } from "fs";\n'
                                          f'export function board_wlan() {{ return json(readfile({json.dumps(str(board_json))})).wlan; }}\n')
                    generator = root/'generator.uc'
                    generator.write_text(code.replace("from 'uci'", f"from '{cursor}'")
                                         .replace("from 'wifi.utils'", f"from '{wifi_utils}'")
                                         .replace('/etc/board.json', str(board_json))
                                         .replace('/tmp/sysinfo/board_name', str(fixture.board))
                                         .replace('/sys/class/ieee80211/', str(root) + '/'))

                    def generate(count):
                        sections = {}
                        if (fixture.cfg/'wireless').exists():
                            for line in fixture.uci('show', 'wireless').splitlines():
                                key, value = line.split('=', 1)
                                _, section, *option = key.split('.')
                                sections.setdefault(section, {})[option[0] if option else '.type'] = value.strip("'")
                        cursor.write_text('const sections = ' + json.dumps(sections) + ';\n'
                                          'export function cursor() { return { get_all: () => sections }; }\n')
                        board_json.write_text(json.dumps({'wlan': dict(list(wlan.items())[:count])}))
                        batch = subprocess.check_output(['ucode', str(generator)], cwd=root, text=True)
                        (fixture.cfg/'wireless').touch(exist_ok=True)  # Native wifi_config creates it before UCI batch.
                        subprocess.run([str(UCI), '-q', '-c', str(fixture.cfg), '-C', '', '-t', str(fixture.delta), 'batch'],
                                       input=batch, text=True, check=True)
                        return batch

                    generate(initial)
                    fixture.boot()
                    self.assertFalse(fixture.script.exists())
                    for i in range(initial):
                        self.assertEqual(fixture.uci('get', f'wireless.default_radio{i}.ssid'), ssid)
                    if initial:
                        fixture.uci('set', 'wireless.default_radio0.ssid=Personal')
                        fixture.uci('commit', 'wireless')
                    batch = generate(3)
                    for i in range(initial):
                        self.assertNotIn(f'wireless.default_radio{i}', batch)
                    for i in range(initial, 3):
                        self.assertEqual(fixture.uci('get', f'wireless.default_radio{i}.ssid'), ssid)
                    if initial:
                        self.assertEqual(fixture.uci('get', 'wireless.default_radio0.ssid'), 'Personal')
                    if initial < 3:
                        self.assertEqual(fixture.uci('get', 'wireless.radio2.channel'), '100')
                        self.assertNotIn('wireless.radio2.txpower=', fixture.uci('show', 'wireless'))
                    self.assertEqual(generate(3), '')

                    # An upgrade can retain an AP even if its old radio section
                    # was removed. A new PHY must not reuse that section name.
                    fixture.uci('delete', 'wireless.radio2')
                    fixture.uci('set', 'wireless.default_radio2.ssid=Saved')
                    fixture.uci('commit', 'wireless')
                    batch = generate(3)
                    self.assertNotIn('wireless.default_radio2', batch)
                    self.assertEqual(fixture.uci('get', 'wireless.default_radio2.ssid'), 'Saved')
                    self.assertEqual(fixture.uci('get', 'wireless.default_radio3.ssid'), ssid)

    def test_complete_native_boot_and_all_models(self):
        for model, host in (('mx4200v1', 'MX4200v1'), ('mx4200v2', 'MX4200v2'), ('mx4300', 'MX4300'), ('homewrk', 'HomeWRK')):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as tmp:
                fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
                fixture.board.write_text(f'linksys,{model}')
                ssid = 'MX4300' if model in ('mx4300', 'homewrk') else 'MX4200'
                fixture.wifi(ssid=ssid)
                fixture.uci('add_list', 'system.@system[0].extra=earlier-boot-default')
                fixture.boot()
                self.assertFalse(fixture.script.exists())
                self.assertEqual(fixture.uci('get', 'system.@system[0].hostname'), host)
                self.assertEqual(fixture.uci('get', 'system.@system[0].extra'), 'earlier-boot-default')
                self.assertEqual(fixture.uci('get', 'system.@system[0].zonename'), 'Asia/Hong_Kong')
                self.assertEqual(fixture.uci('get', 'wireless.radio2.htmode'), 'HE80')
                for i, (chan, power, disabled) in enumerate(((48, 25, 1), (11, 23, 0), (149, 25, 0))):
                    for opt, val in dict(channel=chan, txpower=power, disabled=disabled, country='US').items():
                        self.assertEqual(fixture.uci('get', f'wireless.radio{i}.{opt}'), str(val))
                    self.assertEqual(fixture.uci('get', f'wireless.default_radio{i}.ssid'), ssid)
                calls = (fixture.root/'calls').read_text().splitlines()
                self.assertEqual(sum(' show wireless' in line for line in calls), 1)
                self.assertFalse(any('.ssid' in line for line in calls))

    def test_partial_set_commit_or_publish_failure_is_not_globally_committed(self):
        for opts in ({'fail': 'wireless.radio2.txpower'}, {'fail_commit': 'wireless'}, {'fail_publish': 'wireless'},
                     {'corrupt_commit': 'wireless'}):
            with self.subTest(opts=opts), tempfile.TemporaryDirectory() as tmp:
                fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
                previous = fixture.snapshot()
                fixture.boot(**opts)
                self.assertTrue(fixture.script.exists())
                self.assertEqual(fixture.snapshot(), previous)
                self.assertFalse(list(fixture.cfg.glob('.mx4200-*')))
                self.assertEqual(fixture.uci('changes'), '')

    def test_successful_set_with_lost_delta_never_publishes(self):
        for script, key in (('defaults', 'wireless.radio2.txpower'), ('aurora', 'aurora.theme.nav_type')):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                fixture = DefaultsFixture(Path(tmp), '99-mx4200-' + script)
                previous = fixture.snapshot()
                fixture.boot(lose_delta=key)
                self.assertIn('injected lost delta', (fixture.root / 'calls').read_text())
                self.assertTrue(fixture.script.exists())
                self.assertEqual(fixture.snapshot(), previous)
                self.assertFalse(list(fixture.cfg.glob('.mx4200-*')))

    def test_prior_native_deltas_survive_failure_and_are_not_replayed_on_success(self):
        for opts in ({}, {'short_system_commit': True}, {'fail_commit': 'system'},
                     {'fail_publish': 'wireless'}, {'late_delta': True}, {'fail_consume': 'wireless'},
                     {'fail_publish': 'wireless', 'late_delta': True},
                     {'interrupt': 'consume'}, {'interrupt': 'publish'}):
            with self.subTest(opts=opts), tempfile.TemporaryDirectory() as tmp:
                fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
                fixture.uci('add_list', 'system.@system[0].extra=earlier-system')
                fixture.uci('add_list', 'wireless.default_radio0.extra=earlier-wireless')
                failed = bool(opts.keys() - {'late_delta'})
                expected_ssid = 'Later' if opts.get('late_delta') else 'MX4200'
                result = fixture.boot(**opts)
                if opts.get('short_system_commit'):
                    self.assertIn('injected short system commit', (fixture.root / 'calls').read_text())
                    self.assertIn('committed system differs', result.stderr)
                if opts.get('fail_consume'):
                    self.assertIn('injected delta move failure', result.stderr)
                if opts.get('interrupt'):
                    self.assertIn('interrupted after rename', result.stderr)
                self.assertEqual(fixture.script.exists(), failed)
                for name, key in (('system', 'system.@system[0]'), ('wireless', 'wireless.default_radio0')):
                    self.assertEqual(fixture.uci('get', key + '.extra'), 'earlier-' + name)
                self.assertEqual(fixture.uci('changes'), '')
                self.assertEqual(fixture.uci('get', 'system.@system[0].hostname'),
                                 'ImmortalWrt' if failed else 'MX4200v2')
                self.assertEqual(fixture.uci('get', 'wireless.radio0.channel'), '36' if failed else '48')
                self.assertEqual(fixture.uci('get', 'wireless.default_radio0.ssid'), expected_ssid)

    def test_missing_or_drifted_radios_apply_independent_defaults_without_retry(self):
        variants: tuple[dict[str, Any], ...] = (dict(missing=1), dict(bands=('5g', '5g', '2g')), dict(extra=True),
                     dict(path_indices=('', '+2', '+1')), dict(channels=(149, 1, 36)), dict(wrong_iface=True))
        for wifi in variants:
            with self.subTest(wifi=wifi), tempfile.TemporaryDirectory() as tmp:
                fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
                fixture.board.write_text('linksys,homewrk')
                fixture.wifi(**wifi)
                initializer = fixture.script.read_text()
                previous = fixture.snapshot()
                fixture.boot()
                self.assertFalse(fixture.script.exists())
                self.assertEqual(fixture.uci('get', 'system.@system[0].hostname'), 'HomeWRK')
                self.assertEqual(fixture.uci('get', 'system.@system[0].zonename'), 'Asia/Hong_Kong')
                self.assertEqual(fixture.uci('get', 'system.@system[0].timezone'), 'HKT-8')
                self.assertEqual(fixture.snapshot()['network'], previous['network'])
                self.assertEqual(fixture.snapshot()['wireless'], previous['wireless'])
                fixture.wifi()
                fixture.uci('set', 'wireless.default_radio0.ssid=Personal')
                fixture.uci('set', 'system.@system[0].hostname=Personal')
                fixture.uci('set', 'network.lan.ipaddr=192.168.50.1')
                fixture.uci('commit')
                previous = fixture.snapshot()
                # Force the same initializer to be present again; the attempt
                # marker, not just native script removal, must prevent writes.
                fixture.script.write_text(initializer)
                fixture.boot()
                self.assertEqual(fixture.snapshot(), previous)
                self.assertFalse(fixture.script.exists())

    def test_no_wireless_config_does_not_block_hostname_or_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
            wireless = fixture.cfg / 'wireless'
            wireless.unlink()
            fixture.boot()
            self.assertFalse(fixture.script.exists())
            self.assertFalse(wireless.exists())
            self.assertEqual(fixture.uci('get', 'system.@system[0].hostname'), 'MX4200v2')
            self.assertEqual(fixture.uci('get', 'system.@system[0].timezone'), 'HKT-8')

    def test_failed_restore_keeps_the_original_and_never_retries_the_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
            original = fixture.snapshot()
            result = fixture.boot(fail_publish='wireless', fail_restore='system')
            self.assertIn('failed to restore system', result.stderr)
            self.assertTrue(fixture.script.exists())
            self.assertNotEqual((fixture.cfg / 'system').read_bytes(), original['system'])
            self.assertEqual((fixture.cfg / 'wireless').read_bytes(), original['wireless'])
            backups = list(fixture.cfg.glob('.mx4200-*/system'))
            self.assertEqual([p.read_bytes() for p in backups], [original['system']])
            self.assertIn(str(backups[0]), result.stderr)
            current = fixture.snapshot()
            fixture.boot()
            self.assertFalse(fixture.script.exists())
            self.assertEqual(fixture.snapshot(), current)
            self.assertEqual(backups[0].read_bytes(), original['system'])

    def test_system_retained_config(self):
        for archive in ('sysupgrade.tgz', 'tmp/sysupgrade.tar'):
            with self.subTest(archive=archive), tempfile.TemporaryDirectory() as tmp:
                fixture = DefaultsFixture(Path(tmp), '99-mx4200-defaults')
                fixture.board.write_text('linksys,homewrk')
                fixture.wifi(missing=1)
                (fixture.root / archive).touch()
                previous = fixture.snapshot()
                fixture.boot()
                self.assertEqual(fixture.snapshot(), previous)
                self.assertFalse(fixture.script.exists())
                self.assertFalse(list((fixture.root / 'etc').glob('.mx4200-*')))
