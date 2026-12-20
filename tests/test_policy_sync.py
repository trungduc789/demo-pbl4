"""
Kiểm thử đồng bộ chính sách qua gói TELEMETRY (máy con báo cáo -> Server đối soát):
- Gói TELEMETRY mang danh sách chính sách (Admin & Cục bộ) và giữ tương thích với máy con cũ không gửi trường này.
- Server dựng lại applied_policies sau khi khởi động lại (mất bộ nhớ) chỉ từ báo cáo của máy con.
- Chính sách máy con tự đặt (LOCAL) hiển thị được ở Admin; chính sách đã gỡ trên máy con biến mất khỏi Server.
- Lệnh Admin đang chờ phản hồi (PENDING) không bị báo cáo cũ ghi đè.
"""

import os
import sys
import time
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from models.network_protocol import (
    CommandAction,
    DeviceRegistrationData,
    PolicyReportData,
    SpeedMetricsData,
    TelemetryPacket,
)
from application.fleet_manager_service import FleetManagerService


DEV = "uuid-sync-0001"


def _telemetry(policies):
    return TelemetryPacket(
        device_uuid=DEV,
        timestamp=time.time(),
        speeds=SpeedMetricsData(download_kbps=10.0, upload_kbps=2.0),
        active_policies=policies,
    )


class TestPolicySyncOverTelemetry(unittest.TestCase):

    def setUp(self):
        # Không gọi start(): chỉ kiểm tra logic đối soát, không mở socket
        self.fleet = FleetManagerService(host="127.0.0.1", port=19911)
        self.fleet._on_server_device_registered(
            DeviceRegistrationData(device_uuid=DEV, hostname="PC-SYNC", os_name="Windows", os_version="11")
        )
        # Server không thực sự gửi được qua mạng trong kiểm thử: giả lập gửi thành công
        self.fleet.server.send_command = lambda uid, cmd: True

    def test_packet_roundtrip_and_backward_compat(self):
        pkt = _telemetry([
            PolicyReportData(app="Zalo.exe", action="BLOCK", source="ADMIN", applied_at=1.0),
            PolicyReportData(app="chrome.exe", action="THROTTLE", limit_kbps=500.0, source="LOCAL"),
        ])
        back = TelemetryPacket.from_dict(pkt.to_dict())
        self.assertEqual(len(back.active_policies), 2)
        self.assertEqual(back.active_policies[1].source, "LOCAL")
        self.assertEqual(back.active_policies[1].limit_kbps, 500.0)

        # Máy con đời cũ / bot giả lập không gửi trường này -> None (Server không xóa trạng thái)
        old = _telemetry(None).to_dict()
        self.assertNotIn("active_policies", old)
        self.assertIsNone(TelemetryPacket.from_dict(old).active_policies)

    def test_server_restart_rebuilds_policies_from_client_report(self):
        # Server vừa khởi động lại: chưa biết gì về chính sách trên máy con
        self.assertEqual(self.fleet.get_device_state(DEV).applied_policies, {})

        self.fleet._on_server_telemetry_received(DEV, _telemetry([
            PolicyReportData(app="Zalo.exe", action="BLOCK", source="ADMIN"),
            PolicyReportData(app="chrome.exe", action="THROTTLE", limit_kbps=500.0, source="LOCAL"),
        ]))
        applied = self.fleet.get_device_state(DEV).applied_policies
        self.assertEqual(applied["zalo.exe"]["action"], CommandAction.BLOCK_APP.value)
        self.assertEqual(applied["zalo.exe"]["source"], "ADMIN")
        self.assertEqual(applied["chrome.exe"]["action"], CommandAction.THROTTLE_SET.value)
        self.assertEqual(applied["chrome.exe"]["limit_kbps"], 500.0)
        self.assertEqual(applied["chrome.exe"]["source"], "LOCAL")

        # Người dùng máy con gỡ chính sách cục bộ -> báo cáo kế tiếp không còn chrome.exe
        self.fleet._on_server_telemetry_received(DEV, _telemetry([
            PolicyReportData(app="Zalo.exe", action="BLOCK", source="ADMIN"),
        ]))
        applied = self.fleet.get_device_state(DEV).applied_policies
        self.assertIn("zalo.exe", applied)
        self.assertNotIn("chrome.exe", applied)

    def test_old_client_without_report_keeps_known_state(self):
        ok, _ = self.fleet.send_remote_command(DEV, CommandAction.BLOCK_APP.value, "steam.exe")
        self.assertTrue(ok)
        self.fleet._on_server_telemetry_received(DEV, _telemetry(None))
        self.assertIn("steam.exe", self.fleet.get_device_state(DEV).applied_policies)

    def test_pending_admin_command_not_overwritten_by_stale_report(self):
        ok, _ = self.fleet.send_remote_command(DEV, CommandAction.BLOCK_APP.value, "discord.exe")
        self.assertTrue(ok)
        # Báo cáo được gửi trước khi máy con kịp thực thi lệnh: chưa có discord.exe
        self.fleet._on_server_telemetry_received(DEV, _telemetry([]))
        pol = self.fleet.get_device_state(DEV).applied_policies.get("discord.exe")
        self.assertIsNotNone(pol)
        self.assertEqual(pol["status"], "PENDING")


if __name__ == "__main__":
    unittest.main()
