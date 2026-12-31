"""Check the libiwinfo scan patch installed by custom.sh."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IwinfoScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = (ROOT / 'user/default/iwinfo-scan.patch').read_text().splitlines()
        cls.added = ' '.join(line[1:].strip() for line in lines if line.startswith('+') and line[1:].strip())
        cls.patched = ' '.join(line[1:].strip() for line in lines if line.startswith((' ', '+')) and line[1:].strip())

    def test_custom_radio_dispatch(self):
        # A wifi-device like "upstairs" must not require a radioX prefix.
        self.assertIn('if (!nl80211_is_ifname(ifname) && nl80211_phy_idx_from_phy(ifname) < 0 && '
                      'nl80211_phy_idx_from_uci(ifname) >= 0)', self.added)
        self.assertIn('nl80211_get_netdev_data(ifname, &data)', self.added)
        self.assertIn('nl80211_request(ifname, NL80211_CMD_GET_INTERFACE', self.added)

    def test_interleaved_scan_events(self):
        code = self.patched
        # Replay the callback's gates as a source contract (not native C).
        stop = 'cv->recv = gnlh->cmd; return NL_STOP;'
        self.assertIn(stop, code)
        before = code.split(stop)[0]
        local = 'if (rem || ifindex != cv->ifindex) return NL_SKIP;' in before
        start = 'if (gnlh->cmd == NL80211_CMD_TRIGGER_SCAN) cv->started = true;'
        gate = ('if (!cv->started || (gnlh->cmd != NL80211_CMD_NEW_SCAN_RESULTS && '
                'gnlh->cmd != NL80211_CMD_SCAN_ABORTED)) return NL_SKIP;')

        def first(events):
            started = False
            for index, cmd in events:
                if local and index != 7:
                    continue
                if cmd == 'start':
                    started = start in before
                elif started or gate not in before:
                    return cmd

        for result, opposite in [('done', 'abort'), ('abort', 'done')]:
            with self.subTest(result=result):
                self.assertEqual(first([(7, 'start'), (8, opposite), (7, result), (7, opposite)]), result)
                self.assertIsNone(first([(7, 'start'), (None, result), (8, result)]))
                self.assertEqual(first([(8, 'start'), (7, opposite), (7, 'start'), (7, result)]), result)
        self.assertIn('if (rem || ifindex != cv->ifindex) return NL_SKIP; ' + start + ' ' + gate + ' ' + stop, code)
        self.assertIn('!genlmsg_valid_hdr(hdr, 0)', code)
        self.assertIn('if (ifindex || attr->nla_type != NL80211_ATTR_IFINDEX || '
                      'nla_len(attr) != sizeof(uint32_t)) return NL_SKIP; ifindex = nla_get_u32(attr);', code)

    def test_only_completed_scans_can_dump_cached_results(self):
        code = self.patched
        self.assertIn('nl_socket_add_membership(events, cv.id)', code)
        self.assertIn('nl_socket_set_nonblocking(events)', code)
        self.assertIn('nl_socket_modify_cb(events, NL_CB_VALID, NL_CB_CUSTOM, nl80211_wait_cb, &cv)', code)
        self.assertIn('nla_put_u32(req->msg, NL80211_ATTR_IFINDEX, ifindex)', code)
        self.assertIn('if (!ifindex) goto out;', code)
        self.assertIn('nl80211_subscribe(events, "nl80211", "scan") || '
                      'nl80211_scan_request(ifindex, NL80211_CMD_TRIGGER_SCAN, 0, NULL, NULL) || '
                      'nl80211_wait(events, ifindex) != NL80211_CMD_NEW_SCAN_RESULTS) goto out; '
                      'if (nl80211_scan_request(ifindex, NL80211_CMD_GET_SCAN, NLM_F_DUMP,', code)
        self.assertIn('struct nl80211_scan_event cv = { .ifindex = ifindex };', code)
        self.assertIn('deadline = now + 20000;', code)
        self.assertIn('clock_gettime(CLOCK_MONOTONIC,', code)
        self.assertIn('now >= deadline', code)
        self.assertIn('poll(&pfd, 1, deadline - now)', code)
        self.assertIn('nl_recvmsgs_default(events) < 0', code)
        self.assertIn('nl_socket_free(events);', code)

    def test_active_ap_is_not_torn_down_or_restarted(self):
        self.assertIn('if (strtoul(flags, NULL, 0) & IFF_UP) '
                      'return nl80211_get_scanlist_nl(ifname, buf, len);', self.added)
        self.assertNotIn('iwinfo_ifdown(ifname)', self.added)
        self.assertNotIn('nl80211_hostapd_hup(', self.added)
        self.assertIn('iwinfo_ifdown(res);', self.added)
        self.assertIn('nl80211_ifdel(res); return rv;', self.added)
        self.assertNotIn('NL80211_ATTR_VIF_RADIO_MASK', self.added)
