"""
Dịch vụ Quản lý Đội ngũ Máy con (Fleet Manager Service - Application Layer):
- Quản lý tập trung toàn bộ danh sách máy con và trạng thái thời gian thực (Online / Offline).
- Duy trì bộ đệm Telemetry và lịch sử 60 điểm cho đồ thị Admin (Zero Latency Display).
- Cung cấp API truy vấn tổng quan và gửi lệnh can thiệp từ xa (Firewall & Bandwidth Throttling).
"""

import time
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any, Callable

from config.settings import (
    SERVER_DEFAULT_HOST,
    SERVER_DEFAULT_PORT,
    MAX_DATA_POINTS,
)
from models.network_protocol import (
    CommandAction,
    DeviceRegistrationData,
    TelemetryPacket,
    CommandPacket,
    CommandResultPacket,
    ConnectionReportData,
)
from models.network_sample import TCPConnectionInfo
from infrastructure.network_server import NetworkServer
from infrastructure.network_collector import NetworkCollector
from utils.file_logger import FileLogger, LOGS_DIR
from utils.safe_print import safe_print as print


@dataclass
class FleetDeviceState:
    """Trạng thái thời gian thực và lịch sử lưu lượng của một máy con trong hệ thống."""
    device_uuid: str
    registration: Optional[DeviceRegistrationData] = None
    status: str = "offline"
    last_seen: float = field(default_factory=time.time)
    offline_at: float = 0.0
    ip_address: str = ""
    latest_telemetry: Optional[TelemetryPacket] = None
    download_history: deque = field(default_factory=lambda: deque(maxlen=MAX_DATA_POINTS))
    upload_history: deque = field(default_factory=lambda: deque(maxlen=MAX_DATA_POINTS))
    current_down_kbps: float = 0.0
    current_up_kbps: float = 0.0
    applied_policies: Dict[str, Dict] = field(default_factory=dict)
    # Danh sách kết nối TCP do chính máy con báo cáo gần nhất (dùng cho Network Scanner / Usage của Admin)
    connections: List[Any] = field(default_factory=list)
    connections_ts: float = 0.0

    @property
    def hostname(self) -> str:
        return self.registration.hostname if self.registration else "Unknown"

    @property
    def os_info(self) -> str:
        if not self.registration:
            return "Unknown"
        return f"{self.registration.os_name} {self.registration.os_version}".strip()


# Thời gian tối đa giữ trạng thái "lạc quan" của một lệnh đang chờ phản hồi trước khi tin báo cáo của máy con
PENDING_SYNC_GRACE_SEC = 10.0


class FleetManagerService:
    """Dịch vụ trung tâm chạy tại Server điều phối toàn bộ kết nối và dữ liệu máy con."""

    def __init__(
        self,
        host: str = SERVER_DEFAULT_HOST,
        port: int = SERVER_DEFAULT_PORT,
    ):
        self.host = host
        self.port = port

        self.server = NetworkServer(host=self.host, port=self.port)
        self.collector = NetworkCollector()
        self._exe_by_name_cache: Dict[str, str] = {}

        self._devices: Dict[str, FleetDeviceState] = {}
        self._pending_commands: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()

        self.on_fleet_updated: Optional[Callable[[], None]] = None
        self.on_telemetry_updated: Optional[Callable[[str, TelemetryPacket], None]] = None
        self.on_command_result: Optional[Callable[[CommandResultPacket], None]] = None

        self.server.on_device_registered = self._on_server_device_registered
        self.server.on_telemetry_received = self._on_server_telemetry_received
        self.server.on_command_result = self._on_server_command_result
        self.server.on_device_disconnected = self._on_server_device_disconnected

    def start(self) -> bool:
        """Khởi chạy máy chủ quản trị."""
        ok = self.server.start()
        if ok:
            print("[FleetService] Fleet Manager Service đã khởi động hoàn tất.")
        return ok

    def stop(self):
        """Dừng toàn bộ dịch vụ và đóng kết nối an toàn."""
        self.server.stop()
        print("[FleetService] Fleet Manager Service đã dừng.")

    # =========================================================================
    # SỰ KIỆN TỪ NETWORK SERVER
    # =========================================================================

    def _on_server_device_registered(self, reg_data: DeviceRegistrationData):
        """Xử lý khi có máy con đăng ký kết nối."""
        uuid_val = reg_data.device_uuid
        with self._lock:
            state = self._devices.get(uuid_val)
            if not state:
                state = FleetDeviceState(device_uuid=uuid_val)
                self._devices[uuid_val] = state

            state.registration = reg_data
            state.ip_address = reg_data.ip_address
            state.status = "online"
            state.last_seen = time.time()
            state.offline_at = 0.0

        if self.on_fleet_updated:
            try:
                self.on_fleet_updated()
            except Exception as e:
                print(f"[FleetService Callback Error on_fleet_updated] {e}")

    def _on_server_telemetry_received(self, device_uuid: str, telemetry: TelemetryPacket):
        """Xử lý khi nhận gói tin số liệu đo đạc thời gian thực từ máy con."""
        down_speed = telemetry.speeds.download_kbps
        up_speed = telemetry.speeds.upload_kbps
        ts = telemetry.timestamp

        with self._lock:
            state = self._devices.get(device_uuid)
            if not state:
                state = FleetDeviceState(device_uuid=device_uuid)
                self._devices[device_uuid] = state

            state.status = "online"
            state.last_seen = time.time()
            state.offline_at = 0.0
            state.latest_telemetry = telemetry
            state.current_down_kbps = down_speed
            state.current_up_kbps = up_speed
            state.download_history.append((ts, down_speed))
            state.upload_history.append((ts, up_speed))
            if telemetry.active_policies is not None:
                self._reconcile_policies_locked(device_uuid, state, telemetry.active_policies)
            if telemetry.connections is not None:
                state.connections = list(telemetry.connections)
                state.connections_ts = ts

        if self.on_telemetry_updated:
            try:
                self.on_telemetry_updated(device_uuid, telemetry)
            except Exception as e:
                print(f"[FleetService Callback Error on_telemetry_updated] {e}")

    def _reconcile_policies_locked(self, device_uuid: str, state: FleetDeviceState, reported: List[Any]):
        """
        Đồng bộ applied_policies của máy con theo danh sách chính sách mà chính máy con báo cáo
        (nguồn sự thật là máy con). Gọi khi đang giữ self._lock.
        - Ứng dụng đang có lệnh chờ phản hồi (PENDING) được giữ nguyên trạng thái lạc quan hiện tại,
          tránh nhấp nháy giao diện trong lúc lệnh còn trên đường truyền.
        - Nhờ vậy sau khi Server khởi động lại, hoặc khi máy con tự chặn cục bộ, Admin vẫn thấy đúng trạng thái.
        """
        # Chỉ tính các lệnh gửi gần đây; lệnh quá hạn (mất phản hồi) không được chặn việc đồng bộ mãi
        now_ts = time.time()
        recent = [
            meta for meta in self._pending_commands.values()
            if meta.get("device_uuid") == device_uuid and now_ts - meta.get("sent_at", now_ts) < PENDING_SYNC_GRACE_SEC
        ]
        pending_keys = {(meta.get("target_app") or "").lower() for meta in recent if meta.get("target_app")}
        has_pending_bulk = any(not meta.get("target_app") for meta in recent)
        if has_pending_bulk:
            return  # Lệnh gỡ hàng loạt đang chờ: đợi gói telemetry kế tiếp

        synced: Dict[str, Dict[str, Any]] = {}
        for pol in reported:
            app_key = (getattr(pol, "app", "") or "").lower()
            if not app_key or app_key in pending_keys:
                continue
            is_block = str(getattr(pol, "action", "BLOCK")).upper() == "BLOCK"
            synced[app_key] = {
                "action": CommandAction.BLOCK_APP.value if is_block else CommandAction.THROTTLE_SET.value,
                "app": getattr(pol, "app", app_key),
                "limit_kbps": 0.0 if is_block else float(getattr(pol, "limit_kbps", 0.0)),
                "direction": getattr(pol, "direction", "both"),
                "applied_at": float(getattr(pol, "applied_at", 0.0)) or time.time(),
                "status": "SUCCESS",
                "source": "LOCAL" if str(getattr(pol, "source", "ADMIN")).upper() == "LOCAL" else "ADMIN",
            }
        for app_key in pending_keys:
            if app_key in state.applied_policies:
                synced[app_key] = state.applied_policies[app_key]
        state.applied_policies = synced

    def _on_server_command_result(self, result: CommandResultPacket):
        """Xử lý khi nhận phản hồi kết quả thực thi lệnh can thiệp từ máy con."""
        uuid_val = result.device_uuid
        with self._lock:
            state = self._devices.get(uuid_val)
            cmd_meta = self._pending_commands.pop(result.command_id, None)
            if state and cmd_meta:
                app_key = (cmd_meta.get("target_app") or "").lower()
                if result.status == "SUCCESS":
                    if app_key and app_key in state.applied_policies:
                        state.applied_policies[app_key]["status"] = "SUCCESS"
                else:
                    prev_pol = cmd_meta.get("prev_policy")
                    if prev_pol is not None and app_key:
                        state.applied_policies[app_key] = prev_pol
                    elif app_key and app_key in state.applied_policies:
                        state.applied_policies[app_key]["status"] = "FAILED"
                        state.applied_policies[app_key]["error"] = result.message

        if self.on_command_result:
            try:
                self.on_command_result(result)
            except Exception as e:
                print(f"[FleetService Callback Error on_command_result] {e}")

    def _on_server_device_disconnected(self, device_uuid: str):
        """Xử lý khi một máy con bị ngắt kết nối."""
        now_ts = time.time()
        with self._lock:
            state = self._devices.get(device_uuid)
            if state:
                state.status = "offline"
                state.offline_at = now_ts
                state.current_down_kbps = 0.0
                state.current_up_kbps = 0.0
                last_ts = state.download_history[-1][0] if state.download_history else now_ts
                drop_ts = max(last_ts + 1.0, now_ts)
                if not state.download_history or state.download_history[-1][1] != 0.0:
                    state.download_history.append((drop_ts, 0.0))
                if not state.upload_history or state.upload_history[-1][1] != 0.0:
                    state.upload_history.append((drop_ts, 0.0))

        if self.on_fleet_updated:
            try:
                self.on_fleet_updated()
            except Exception as e:
                print(f"[FleetService Callback Error on_fleet_updated] {e}")

    # =========================================================================
    # CÁC API TRUY VẤN VÀ ĐIỀU KHIỂN CHO GIAO DIỆN ADMIN
    # =========================================================================

    def get_fleet_summary(self) -> Dict[str, Any]:
        """Tổng hợp thông số toàn bộ hệ thống phục vụ hiển thị thẻ HUD trên Admin UI."""
        with self._lock:
            total = len(self._devices)
            online = sum(1 for d in self._devices.values() if d.status == "online")
            offline = total - online
            total_down = sum(d.current_down_kbps for d in self._devices.values() if d.status == "online")
            total_up = sum(d.current_up_kbps for d in self._devices.values() if d.status == "online")

            return {
                "total_devices": total,
                "online_devices": online,
                "offline_devices": offline,
                "total_down_kbps": round(total_down, 2),
                "total_up_kbps": round(total_up, 2),
            }

    def get_all_device_states(self) -> List[FleetDeviceState]:
        """Lấy danh sách tất cả các máy con đang quản lý."""
        with self._lock:
            return sorted(
                list(self._devices.values()),
                key=lambda d: (0 if d.status == "online" else 1, d.hostname.lower()),
            )

    def get_device_state(self, device_uuid: str) -> Optional[FleetDeviceState]:
        """Lấy thông tin chi tiết của một máy con cụ thể."""
        with self._lock:
            return self._devices.get(device_uuid)

    def send_remote_command(
        self,
        device_uuid: str,
        action: str,
        target_app: str = "",
        limit_kbps: float = 0.0,
        direction: str = "both",
    ) -> Tuple[bool, str]:
        """Admin gửi lệnh can thiệp xuống máy con cụ thể."""
        with self._lock:
            state = self._devices.get(device_uuid)
            if not state:
                return False, f"Không tìm thấy máy con có UUID '{device_uuid}'"
            if state.status != "online":
                return False, f"Máy con '{state.hostname}' hiện đang Offline, không thể nhận lệnh."

        cmd_id = f"CMD-{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}"
        cmd = CommandPacket(
            command_id=cmd_id,
            target_device_uuid=device_uuid,
            action=action,
            target_app=target_app,
            limit_kbps=limit_kbps,
            direction=direction,
        )

        ok = self.server.send_command(device_uuid, cmd)
        if not ok:
            return False, f"Gửi lệnh tới máy '{state.hostname}' thất bại qua kênh truyền thông."

        with self._lock:
            if state:
                app_key = target_app.lower()
                prev_pol = dict(state.applied_policies[app_key]) if app_key in state.applied_policies else None
                self._pending_commands[cmd_id] = {
                    "device_uuid": device_uuid,
                    "action": action,
                    "target_app": target_app,
                    "prev_policy": prev_pol,
                    "sent_at": time.time(),
                }
                if action in (CommandAction.BLOCK_APP.value, CommandAction.THROTTLE_SET.value):
                    state.applied_policies[app_key] = {
                        "action": action,
                        "limit_kbps": limit_kbps,
                        "direction": direction,
                        "applied_at": time.time(),
                        "status": "PENDING",
                        "source": "ADMIN",
                    }
                elif action == CommandAction.UNBLOCK_APP.value:
                    state.applied_policies.pop(app_key, None)
                elif action == CommandAction.UNBLOCK_ALL.value:
                    for k in list(state.applied_policies.keys()):
                        if state.applied_policies[k].get("action") == CommandAction.BLOCK_APP.value:
                            del state.applied_policies[k]
                elif action == CommandAction.REMOVE_LIMIT.value:
                    if target_app:
                        state.applied_policies.pop(app_key, None)
                    else:
                        for k in list(state.applied_policies.keys()):
                            if state.applied_policies[k].get("action") == CommandAction.THROTTLE_SET.value:
                                del state.applied_policies[k]

        return True, f"Đã gửi lệnh '{action}' thành công tới '{state.hostname}' (ID: {cmd_id})"

    def _reported_connections(self, device_uuid: Optional[str]) -> List[ConnectionReportData]:
        if not device_uuid:
            return []
        with self._lock:
            state = self._devices.get(device_uuid)
            return list(state.connections) if state else []

    def get_raw_tcp_connections(self, device_uuid: Optional[str] = None) -> List[Any]:
        """
        Danh sách kết nối TCP của MÁY CON đang chọn (do máy con báo cáo qua TELEMETRY),
        không phải kết nối của chính máy Admin.
        """
        return [
            TCPConnectionInfo(
                protocol=c.protocol,
                local_ip=c.local_ip,
                local_port=c.local_port or None,
                remote_ip=c.remote_ip or None,
                remote_port=c.remote_port or None,
                state=c.state,
                pid=c.pid,
            )
            for c in self._reported_connections(device_uuid)
        ]

    def resolve_executable_path(self, pid: int, device_uuid: Optional[str] = None) -> str:
        """
        Lấy đường dẫn .exe để hiển thị icon cho tiến trình PID của MÁY CON.
        PID của máy con không có ý nghĩa trên máy Admin, nên tra tên tiến trình từ dữ liệu máy con gửi lên,
        rồi tìm ứng dụng cùng tên trên máy Admin (chỉ để lấy icon). Không thấy -> "" (dùng icon chữ cái).
        """
        if not device_uuid or not pid:
            return ""
        name = ""
        with self._lock:
            state = self._devices.get(device_uuid)
            if state:
                telem = state.latest_telemetry
                for p in (telem.top_processes if telem else []):
                    if p.pid == pid:
                        name = p.name
                        break
                if not name:
                    for c in state.connections:
                        if c.pid == pid:
                            name = c.process_name
                            break
        if not name:
            return ""
        if name not in self._exe_by_name_cache:
            self._exe_by_name_cache[name] = self.collector.find_local_executable_by_name(name)
        return self._exe_by_name_cache[name]

    def get_connections(self, device_uuid: Optional[str] = None) -> List[Dict]:
        """Danh sách kết nối TCP (kèm tên tiến trình) của máy con đang chọn."""
        result: List[Dict] = []
        for c in self._reported_connections(device_uuid):
            local_addr = f"{c.local_ip}:{c.local_port}" if c.local_port else c.local_ip
            if c.remote_ip and c.remote_port:
                remote_addr = f"{c.remote_ip}:{c.remote_port}"
            else:
                remote_addr = "*" if c.state == "LISTEN" else "-"
            result.append({
                "pid": c.pid,
                "process_name": c.process_name or f"PID {c.pid}",
                "protocol": c.protocol,
                "local_addr": local_addr,
                "remote_addr": remote_addr,
                "state": c.state,
            })
        return result

    def get_policy_history(self, limit: int = 200) -> List[Dict]:
        """Đọc lịch sử chính sách an ninh mạng từ FileLogger."""
        return FileLogger.read_policy_logs(limit)

    def get_connection_history_text(self, limit: int = 200) -> str:
        """Đọc nội dung nhật ký kết nối mạng từ FileLogger."""
        return FileLogger.read_connection_logs(limit)

    @staticmethod
    def get_logs_directory() -> str:
        """Trả về đường dẫn thư mục lưu trữ nhật ký."""
        return LOGS_DIR
