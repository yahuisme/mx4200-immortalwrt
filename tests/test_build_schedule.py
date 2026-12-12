"""Verify direct daily Hong Kong scheduling without a date gate."""
from datetime import datetime
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = next((ROOT / '.github/workflows').glob('*y*ml'))


class BuildScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load(WORKFLOW.read_text())

    def test_direct_daily_cron_at_0600_hong_kong_time(self):
        triggers = self.workflow.get('on', self.workflow.get(True))
        self.assertEqual(triggers['schedule'], [
            {'cron': '0 6 * * *', 'timezone': 'Asia/Hong_Kong'}])
        self.assertEqual(set(triggers), {'schedule', 'workflow_dispatch'})
        local = datetime(2026, 12, 1, 6, tzinfo=ZoneInfo(triggers['schedule'][0]['timezone']))
        self.assertEqual(local.astimezone(ZoneInfo('UTC')),
                         datetime(2026, 11, 30, 22, tzinfo=ZoneInfo('UTC')))

    def test_readme_describes_daily_builds_without_a_time(self):
        readme = (ROOT / 'README.md').read_text()
        link = 'https://github.com/yahuisme/mx4200-immortalwrt/actions/workflows/MX4200.yml'
        line, = (line for line in readme.splitlines() if link in line)
        self.assertTrue(line.startswith('每日构建'), line)
        self.assertNotRegex(line, r'\d{1,2}[:：]\d{2}')

    def test_build_has_no_daily_date_gate(self):
        self.assertEqual(set(self.workflow['jobs']), {'build'})
        build = self.workflow['jobs']['build']
        self.assertNotIn('needs', build)
        self.assertNotIn('if', build)
        self.assertFalse((ROOT / 'scripts/build_schedule.py').exists())

    def test_manual_dispatch_remains_available(self):
        triggers = self.workflow.get('on', self.workflow.get(True))
        self.assertIn('workflow_dispatch', triggers)
        self.assertIsNone(triggers['workflow_dispatch'])


if __name__ == '__main__':
    unittest.main()
