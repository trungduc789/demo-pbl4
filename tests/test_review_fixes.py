"""
Kiểm thử các bản sửa sau đợt rà soát code:
- Chặn chèn lệnh khi gọi netsh (tên luật an toàn, không dùng shell).
- Đồng bộ tốc độ ứng dụng bị giới hạn không bị nhân theo số tiến trình.
- Lưu / khôi phục chính sách Admin qua các lần khởi động lại Agent.
- Máy con gửi danh sách kết nối, Admin xem đúng kết nối của máy được chọn.
- Máy con phát hiện Server im lặng (treo / đứt cáp) và đo RTT qua HEARTBEAT_ACK.
- Lịch sử nén theo phút cho khung 24 giờ.
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import infrastructure.firewall_helper as fh
from infrastructure.shaper_models import is_valid_app_name
from application.process_aggregator import sync_shaper_speeds_to_proc_dicts
from application.client_policy_manager import ClientPolicyMixin
from application.wave_chart_math import MinuteHistory, compute_window_traffic
from models.network_protocol import (
    CommandAction,
    ConnectionReportData,
    SpeedMetricsData,
    TelemetryPacket,
)


class TestFirewallCommandInjection(unittest.TestCase):
    def test_rule_name_is_sanitized_and_shell_is_never_used(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append((cmd, kw.get("shell")))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(fh.subprocess, "run", fake_run):
            fh.remove_windows_firewall_rule('x" & calc & "')

        self.assertTrue(calls)
        for cmd, shell in calls:
            self.assertFalse(shell)
            self.assertNotIn("&", cmd)
            self.assertNotIn("calc &", cmd)
        self.assertEqual(fh.clean_rule_name("Chrome.exe"), "PBL4_Block_chrome")

    def test_invalid_app_names_rejected(self):
        self.assertTrue(is_valid_app_name("chrome.exe"))
        self.assertTrue(is_valid_app_name("Microsoft Teams"))
        for bad in ('x" & calc & "', "a|b", "..\\evil.exe", "", "a" * 200):
            self.assertFalse(is_valid_app_name(bad), bad)

    def test_unsafe_exe_path_rejected(self):
        self.assertTrue(fh._is_safe_exe_path(r"C:\Program Files\App\app.exe"))
        self.assertFalse(fh._is_safe_exe_path('C:\\a"&calc&".exe'))


class TestThrottledSpeedSync(unittest.TestCase):
    class _Shaper:
        is_active = True

        def get_status(self):
            return {"throttled_apps": {"chrome.exe": {
                "target_app": "chrome.exe", "current_down_kbps": 100.0,
                "current_up_kbps": 10.0, "direction": "both",
            }}}

    def test_total_equals_shaper_speed_and_no_substring_match(self):
        procs = [
            {"name": "chrome.exe", "down_kb": 50.0, "up_kb": 0.0},
            {"name": "chrome.exe", "down_kb": 30.0, "up_kb": 0.0},
            {"name": "chrome.exe", "down_kb": 20.0, "up_kb": 0.0},
            {"name": "chromedriver.exe", "down_kb": 5.0, "up_kb": 1.0},
        ]
        sync_shaper_speeds_to_proc_dicts(self._Shaper(), procs)
        chrome_total = sum(p["down_kb"] for p in procs if p["name"] == "chrome.exe")
        self.assertAlmostEqual(chrome_total, 100.0)
        self.assertEqual(procs[3]["down_kb"], 5.0)


class _FakeShaper:
    def __init__(self):
        self.blocked = set()
        self.limits = {}

    def block_app(self, app, direction="both"):
        self.blocked.add(app)
        return True, "ok"

    def unblock_app(self, app):
        self.blocked.discard(app)
        return True, "ok"

    def apply_limit(self, app, limit_kbps, direction="both"):
        self.limits[app] = limit_kbps
        return True, "ok"

    def remove_limit(self, app=None):
        self.limits.pop(app, None)
        return True, "ok"

    def unblock_all(self):
        self.blocked.clear()
        return True, "ok"


class _FakeAgent(ClientPolicyMixin):
    def __init__(self, path):
        import threading
        self.admin_policy_path = path
        self.active_policies = {}
        self.packet_shaper = _FakeShaper()
        self.audit_logs = []
        self._audit_lock = threading.Lock()
        self.on_policy_applied_locally = None


class TestAdminPolicyPersistence(unittest.TestCase):
    def test_admin_policies_survive_agent_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "admin_policies.json")
        a1 = _FakeAgent(path)
        a1._execute_shaper_command(CommandAction.BLOCK_APP.value, "chrome.exe", "both", 0.0)
        a1._update_admin_policy_state(CommandAction.BLOCK_APP.value, "chrome.exe", "both", 0.0)
        a1._update_admin_policy_state(CommandAction.THROTTLE_SET.value, "zalo.exe", "both", 200.0)
        a1.apply_local_policy("game.exe", action="BLOCK")   # chính sách cục bộ: không được lưu
        self.assertEqual(a1.get_admin_blocked_apps(), {"chrome.exe"})

        a2 = _FakeAgent(path)                                 # Agent khởi động lại
        self.assertEqual(a2.restore_admin_policies(), 2)
        self.assertIn("chrome.exe", a2.packet_shaper.blocked)
        self.assertEqual(a2.packet_shaper.limits.get("zalo.exe"), 200.0)
        self.assertTrue(a2.is_locked_by_admin("chrome.exe"))
        self.assertNotIn("game.exe", a2.packet_shaper.blocked)

    def test_unblock_from_admin_removes_saved_policy(self):
        path = os.path.join(tempfile.mkdtemp(), "admin_policies.json")
        a1 = _FakeAgent(path)
        a1._update_admin_policy_state(CommandAction.BLOCK_APP.value, "chrome.exe", "both", 0.0)
        a1._update_admin_policy_state(CommandAction.UNBLOCK_APP.value, "chrome.exe", "both", 0.0)
        self.assertEqual(_FakeAgent(path).restore_admin_policies(), 0)


class TestRemoteConnectionReport(unittest.TestCase):
    def test_connections_roundtrip_and_old_clients_compatible(self):
        conns = [ConnectionReportData(pid=42, process_name="chrome.exe", protocol="TCP",
                                      local_ip="192.168.1.5", local_port=50000,
                                      remote_ip="142.250.1.1", remote_port=443, state="ESTABLISHED")]
        pkt = TelemetryPacket(device_uuid="u", timestamp=1.0, speeds=SpeedMetricsData(0, 0, 0, 0), connections=conns)
        back = TelemetryPacket.from_dict(pkt.to_dict())
        self.assertEqual(back.connections[0].process_name, "chrome.exe")
        old = TelemetryPacket(device_uuid="u", timestamp=1.0, speeds=SpeedMetricsData(0, 0, 0, 0)).to_dict()
        self.assertNotIn("connections", old)
        self.assertIsNone(TelemetryPacket.from_dict(old).connections)

    def test_fleet_returns_connections_of_selected_device_only(self):
        from application.fleet_manager_service import FleetManagerService
        fleet = FleetManagerService.__new__(FleetManagerService)
        import threading
        fleet._lock = threading.RLock()
        fleet._devices = {}
        fleet._pending_commands = {}
        fleet.on_telemetry_updated = None
        fleet._exe_by_name_cache = {}

        conns = [ConnectionReportData(pid=7, process_name="zalo.exe", protocol="TCP", local_ip="10.0.0.2",
                                      local_port=1234, remote_ip="10.0.0.1", remote_port=9988, state="ESTABLISHED")]
        pkt = TelemetryPacket(device_uuid="dev-A", timestamp=time.time(), speeds=SpeedMetricsData(0, 0, 0, 0),
                              connections=conns)
        fleet._on_server_telemetry_received("dev-A", pkt)

        self.assertEqual(fleet.get_raw_tcp_connections(None), [])
        self.assertEqual(fleet.get_raw_tcp_connections("dev-B"), [])
        raw = fleet.get_raw_tcp_connections("dev-A")
        self.assertEqual(raw[0].remote_ip, "10.0.0.1")
        self.assertEqual(fleet.get_connections("dev-A")[0]["process_name"], "zalo.exe")


class TestServerSilenceWatchdog(unittest.TestCase):
    def test_silence_detection_and_rtt(self):
        from infrastructure.network_client import NetworkClient
        c = NetworkClient(server_silence_timeout=6.0)
        c._last_rx_monotonic = time.monotonic() - 2.0
        self.assertFalse(c._server_is_silent())
        c._last_rx_monotonic = time.monotonic() - 7.0
        self.assertTrue(c._server_is_silent())
        c._record_rtt(time.time() - 0.012)
        self.assertGreaterEqual(c.last_rtt_ms, 11.0)
        self.assertLess(c.last_rtt_ms, 200.0)


class TestLongHistory(unittest.TestCase):
    def test_minute_history_covers_24_hours(self):
        m = MinuteHistory()
        t0 = 1_700_000_040.0
        for i in range(0, 86400, 1):
            m.add(t0 + i, 100.0, 10.0, 25.0, 1.0)
        t, d, u, lan_d, lan_u = m.arrays()
        self.assertGreaterEqual(len(t), 1440)
        self.assertGreater(t[-1] - t[0], 23.9 * 3600)
        self.assertAlmostEqual(float(d.mean()), 100.0)
        self.assertAlmostEqual(float(lan_d.mean()), 25.0)

    def test_window_traffic_scope_uses_measured_lan_share(self):
        samples = [{"t": 100.0, "down_b": 1000.0, "up_b": 100.0, "lan_down_b": 400.0, "lan_up_b": 0.0,
                    "procs": {"smb.exe": (400.0, 0.0, 1.0), "chrome.exe": (600.0, 100.0, 0.0)}}]
        d, u, apps = compute_window_traffic(samples, 60.0, 100.0, scope="lan")
        self.assertEqual((d, u), (400.0, 0.0))
        self.assertIn("smb.exe", apps)
        self.assertNotIn("chrome.exe", apps)
        d, u, apps = compute_window_traffic(samples, 60.0, 100.0, scope="wan")
        self.assertEqual((d, u), (600.0, 100.0))
        self.assertNotIn("smb.exe", apps)


if __name__ == "__main__":
    unittest.main()
