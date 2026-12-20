"""
Quản lý Chính sách An ninh 2 Lớp (2-Tier Policy) cho Client Agent (ClientPolicyMixin - Application Layer):
- Lớp 1 (Admin Enforced 🔒): Lệnh từ Admin Server, khóa cứng không cho phép người dùng máy con gỡ bỏ.
- Lớp 2 (Local Self-Protect 🔓): Người dùng máy con tự thiết lập cho các tiến trình chưa bị Admin khóa.
- Ủy quyền lưu trữ và định dạng Nhật ký Kiểm toán (Audit Log) cho `application.audit_logger`.
"""

import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from models.network_protocol import (
    CommandAction,
    CommandPacket,
    CommandResultPacket,
)
from application.audit_logger import (
    append_audit_entry,
    format_admin_command_audit,
)
from utils.safe_print import safe_print as print


ADMIN_POLICY_FILE = "admin_policies.json"


class ClientPolicyMixin:
    """Mixin cung cấp bộ xử lý lệnh từ xa, chính sách 2 lớp và nhật ký kiểm toán cho ClientAgentService."""

    # ------------------------------------------------------------------
    # LƯU / KHÔI PHỤC CHÍNH SÁCH ADMIN (giữ hiệu lực qua các lần khởi động lại Agent)
    # ------------------------------------------------------------------
    def _admin_policy_path(self) -> str:
        custom = getattr(self, "admin_policy_path", None) or os.environ.get("PBL4_ADMIN_POLICY_FILE")
        if custom:
            return custom
        if getattr(sys, "frozen", False):
            base = os.path.dirname(sys.executable)
        else:
            base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base, "config", ADMIN_POLICY_FILE)

    def _admin_policy_entries(self) -> List[Dict[str, Any]]:
        return [
            dict(pol) for pol in self.active_policies.values()
            if pol.get("locked_by_admin", pol.get("source", "ADMIN") == "ADMIN")
        ]

    def get_admin_blocked_apps(self) -> set:
        """Tên các ứng dụng đang bị Admin chặn (dùng khi thoát để giữ lại luật Firewall)."""
        return {p.get("app", "") for p in self._admin_policy_entries() if p.get("action") == "BLOCK"}

    def _save_admin_policies(self) -> None:
        path = self._admin_policy_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._admin_policy_entries(), f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except OSError as e:
            print(f"[ClientAgent] Không lưu được chính sách Admin: {e}")

    def restore_admin_policies(self) -> int:
        """Đọc file chính sách Admin đã lưu và áp dụng lại khi Agent khởi động. Trả về số chính sách khôi phục."""
        path = self._admin_policy_path()
        if not os.path.exists(path):
            return 0
        try:
            with open(path, "r", encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError) as e:
            print(f"[ClientAgent] File chính sách Admin bị hỏng, bỏ qua: {e}")
            return 0
        if not isinstance(saved, list):
            return 0

        restored = 0
        for pol in saved:
            if not isinstance(pol, dict):
                continue
            app = str(pol.get("app", "")).strip()
            is_block = pol.get("action") == "BLOCK"
            action = CommandAction.BLOCK_APP.value if is_block else CommandAction.THROTTLE_SET.value
            direction = str(pol.get("direction") or "both")
            limit = float(pol.get("limit_kbps") or 0.0)
            try:
                ok, msg = self._execute_shaper_command(action, app, direction, limit)
            except Exception as e:
                ok, msg = False, str(e)
            if ok:
                self._update_admin_policy_state(action, app, direction, limit, persist=False)
                restored += 1
            self.add_audit_log(
                "Client Agent",
                "RESTORE_ADMIN_POLICY",
                app or "*",
                "SUCCESS" if ok else "FAILED",
                f"Khôi phục chính sách Admin đã lưu ({'Chặn' if is_block else f'{limit:.0f} KB/s'}): {msg}",
            )
        if restored:
            print(f"[ClientAgent] Đã khôi phục {restored} chính sách Admin từ lần chạy trước.")
        return restored

    def _init_initial_audit_log(self):
        """Khởi tạo mục nhật ký ban đầu khi khởi động Agent."""
        self.add_audit_log(
            source="Client Agent",
            action="STARTUP",
            target=self.registration_data.hostname,
            status="SUCCESS",
            details=f"Khởi động tiến trình Agent Node thành công (UUID: {self.device_uuid[:8]}...)",
        )

    def add_audit_log(self, source: str, action: str, target: str, status: str, details: str):
        """Ghi nhận sự kiện kiểm toán nghiệp vụ an ninh vào bộ đệm."""
        append_audit_entry(
            audit_logs=self.audit_logs,
            audit_lock=self._audit_lock,
            source=source,
            action=action,
            target=target,
            status=status,
            details=details,
        )

    def get_audit_logs(self) -> List[Dict[str, Any]]:
        """Lấy danh sách nhật ký kiểm toán cho giao diện."""
        with self._audit_lock:
            return list(self.audit_logs)

    def _execute_shaper_command(
        self, action: str, app_name: str, direction: str, limit_kbps: float
    ) -> Tuple[bool, str]:
        """Thực thi thao tác tương ứng trên WinDivertPacketShaper."""
        if action == CommandAction.BLOCK_APP.value:
            if not app_name:
                return False, "Tên ứng dụng cần chặn không được để trống."
            existing_pol = self._find_policy_entry(app_name)
            if existing_pol and existing_pol.get("action") == "THROTTLE":
                try:
                    self.packet_shaper.remove_limit(app_name)
                except TypeError:
                    self.packet_shaper.remove_limit()
            return self.packet_shaper.block_app(app_name, direction=direction)

        if action == CommandAction.UNBLOCK_APP.value:
            if not app_name:
                return False, "Tên ứng dụng cần gỡ chặn không được để trống."
            return self.packet_shaper.unblock_app(app_name)

        if action == CommandAction.UNBLOCK_ALL.value:
            return self.packet_shaper.unblock_all()

        if action == CommandAction.THROTTLE_SET.value:
            if not app_name:
                return False, "Tên ứng dụng cần bóp băng thông không được để trống."
            if limit_kbps <= 0:
                return False, "Hạn mức băng thông phải lớn hơn 0 KB/s."
            existing_pol = self._find_policy_entry(app_name)
            if existing_pol and existing_pol.get("action") == "BLOCK":
                self.packet_shaper.unblock_app(app_name)
            return self.packet_shaper.apply_limit(app_name, limit_kbps=limit_kbps, direction=direction)

        if action == CommandAction.REMOVE_LIMIT.value:
            try:
                return self.packet_shaper.remove_limit(app_name if app_name else None)
            except TypeError:
                return self.packet_shaper.remove_limit()

        if action == CommandAction.PING.value:
            return (
                True,
                f"Pong from Client '{self.registration_data.hostname}' at {time.strftime('%H:%M:%S')}",
            )

        return False, f"Hành động không xác định: {action}"

    def _update_admin_policy_state(
        self, action: str, app_name: str, direction: str, limit_kbps: float, persist: bool = True
    ):
        """Cập nhật bảng active_policies sau khi lệnh từ Admin thực thi thành công (và lưu xuống file)."""
        self._apply_admin_policy_state(action, app_name, direction, limit_kbps)
        if persist:
            self._save_admin_policies()

    def _apply_admin_policy_state(self, action: str, app_name: str, direction: str, limit_kbps: float):
        app_key = app_name.lower()
        if action == CommandAction.BLOCK_APP.value:
            self._remove_policy_entry(app_key)
            self.active_policies[app_key] = {
                "action": "BLOCK",
                "app": app_name,
                "limit_kbps": 0.0,
                "direction": direction,
                "time": time.time(),
                "source": "ADMIN",
                "locked_by_admin": True,
            }
        elif action == CommandAction.THROTTLE_SET.value:
            self._remove_policy_entry(app_key)
            self.active_policies[app_key] = {
                "action": "THROTTLE",
                "app": app_name,
                "limit_kbps": limit_kbps,
                "direction": direction,
                "time": time.time(),
                "source": "ADMIN",
                "locked_by_admin": True,
            }
        elif action == CommandAction.UNBLOCK_APP.value:
            self._remove_policy_entry(app_key)
        elif action == CommandAction.UNBLOCK_ALL.value:
            for k in list(self.active_policies.keys()):
                if self.active_policies[k].get("action") == "BLOCK":
                    del self.active_policies[k]
        elif action == CommandAction.REMOVE_LIMIT.value:
            if app_key:
                pol = self._find_policy_entry(app_key)
                if pol and pol.get("action") == "THROTTLE":
                    self._remove_policy_entry(app_key)
            else:
                for k in list(self.active_policies.keys()):
                    if self.active_policies[k].get("action") == "THROTTLE":
                        del self.active_policies[k]

    def handle_remote_command(self, cmd: CommandPacket) -> Optional[CommandResultPacket]:
        """Xử lý lệnh can thiệp từ xa do Admin gửi tới (Lớp 1 - Admin Enforced 🔒)."""
        action = cmd.action
        app_name = cmd.target_app.strip()
        direction = cmd.direction or "both"
        limit_kbps = cmd.limit_kbps

        print(f"[ClientAgent Command Executing] Hành động: '{action}' | App: '{app_name}' | Limit: {limit_kbps} KB/s")

        try:
            success, message = self._execute_shaper_command(action, app_name, direction, limit_kbps)
        except Exception as e:
            success, message = False, f"Ngoại lệ khi thực thi lệnh: {e}"

        status_str = "SUCCESS" if success else "FAILED"
        print(f"[ClientAgent Command Finished] {cmd.command_id} -> {status_str}: {message}")

        audit_act, audit_desc = format_admin_command_audit(action, app_name, direction, limit_kbps, message)
        self.add_audit_log(
            source="Admin Server",
            action=audit_act,
            target=app_name or "*",
            status=status_str,
            details=audit_desc,
        )

        if success:
            self._update_admin_policy_state(action, app_name, direction, limit_kbps)
            self._notify_policy_toast(action, app_name, status_str, limit_kbps)

        return CommandResultPacket(
            command_id=cmd.command_id,
            device_uuid=self.device_uuid,
            status=status_str,
            message=message,
            applied_at=time.time(),
        )

    def _notify_policy_toast(self, action: str, app_name: str, status_str: str, limit_kbps: float):
        if self.on_policy_applied_locally:
            try:
                self.on_policy_applied_locally(action, app_name, status_str, limit_kbps)
            except Exception as ex:
                print(f"[ClientAgent Toast Error] {ex}")

    def _find_policy_entry(self, app_name: str) -> Optional[Dict[str, Any]]:
        """Tìm chính sách đang áp dụng cho ứng dụng (khớp cả tên có/không có .exe)."""
        if not app_name:
            return None
        raw = app_name.lower().strip()
        base = raw[:-4] if raw.endswith(".exe") else raw
        for c in (raw, f"{base}.exe", base):
            if c in self.active_policies:
                return self.active_policies[c]
        return None

    def _remove_policy_entry(self, app_name: str):
        """Xóa chính sách của ứng dụng khỏi bộ nhớ đệm theo mọi biến thể tên."""
        if not app_name:
            return
        raw = app_name.lower().strip()
        base = raw[:-4] if raw.endswith(".exe") else raw
        for c in (raw, f"{base}.exe", base):
            self.active_policies.pop(c, None)

    def get_policy_for_app(self, app_name: str) -> Optional[Dict[str, Any]]:
        """Trả về thông tin chính sách hiện hành của một ứng dụng (nếu có)."""
        return self._find_policy_entry(app_name)

    def is_locked_by_admin(self, app_name: str) -> bool:
        """Kiểm tra ứng dụng có đang bị khóa cứng bởi chính sách từ Admin Server hay không."""
        pol = self._find_policy_entry(app_name)
        if not pol:
            return False
        return bool(pol.get("locked_by_admin", pol.get("source", "ADMIN") == "ADMIN"))

    def apply_local_policy(
        self,
        app_name: str,
        action: str = "BLOCK",
        limit_kbps: float = 0.0,
        direction: str = "both",
    ) -> Tuple[bool, str]:
        """Người dùng tại máy con tự áp dụng chính sách bảo vệ cục bộ (Lớp 2 - Local Self-Protect)."""
        app_name = app_name.strip()
        if not app_name:
            return False, "Tên ứng dụng không được để trống."

        if self.is_locked_by_admin(app_name):
            msg = (
                f"Từ chối thao tác: Ứng dụng '{app_name}' đang chịu sự kiểm soát bắt buộc từ Admin Server (🔒 Admin Locked). "
                "Máy con không được phép thay đổi hoặc ghi đè chính sách của Quản trị viên!"
            )
            self.add_audit_log("Local User", f"DENIED_{action.upper()}", app_name, "DENIED", msg)
            return False, msg

        act_upper = action.upper()
        existing_local = self._find_policy_entry(app_name)
        if act_upper == "BLOCK":
            if existing_local and existing_local.get("action") == "THROTTLE":
                try:
                    self.packet_shaper.remove_limit(app_name)
                except TypeError:
                    self.packet_shaper.remove_limit()
            ok, msg = self.packet_shaper.block_app(app_name, direction=direction)
            if ok:
                self._remove_policy_entry(app_name)
                self.active_policies[app_name.lower()] = {
                    "action": "BLOCK",
                    "app": app_name,
                    "limit_kbps": 0.0,
                    "direction": direction,
                    "time": time.time(),
                    "source": "LOCAL",
                    "locked_by_admin": False,
                }
                self.add_audit_log(
                    "Local User",
                    "LOCAL_BLOCK",
                    app_name,
                    "SUCCESS",
                    f"Người dùng máy con chủ động chặn cục bộ '{app_name}' ({direction})",
                )
                self._notify_policy_toast("LOCAL_BLOCK", app_name, "SUCCESS", 0.0)
            return ok, msg

        if act_upper in ("THROTTLE", "QOS"):
            if limit_kbps <= 0:
                return False, "Hạn mức băng thông phải lớn hơn 0 KB/s."
            if existing_local and existing_local.get("action") == "BLOCK":
                self.packet_shaper.unblock_app(app_name)
            ok, msg = self.packet_shaper.apply_limit(app_name, limit_kbps=limit_kbps, direction=direction)
            if ok:
                self._remove_policy_entry(app_name)
                self.active_policies[app_name.lower()] = {
                    "action": "THROTTLE",
                    "app": app_name,
                    "limit_kbps": float(limit_kbps),
                    "direction": direction,
                    "time": time.time(),
                    "source": "LOCAL",
                    "locked_by_admin": False,
                }
                self.add_audit_log(
                    "Local User",
                    "LOCAL_QoS",
                    app_name,
                    "SUCCESS",
                    f"Người dùng máy con tự giới hạn tốc độ '{app_name}' mức {limit_kbps:.1f} KB/s ({direction})",
                )
                self._notify_policy_toast("LOCAL_THROTTLE", app_name, "SUCCESS", float(limit_kbps))
            return ok, msg

        return False, f"Hành động cục bộ không hợp lệ: {action}"

    def remove_local_policy(self, app_name: str) -> Tuple[bool, str]:
        """Người dùng tại máy con tự gỡ bỏ chính sách cục bộ do chính họ tạo."""
        app_name = app_name.strip()
        if not app_name:
            return False, "Tên ứng dụng không hợp lệ."

        if self.is_locked_by_admin(app_name):
            msg = (
                f"Từ chối gỡ bỏ: Chính sách đối với '{app_name}' được áp đặt bởi Admin Server (🔒 Admin Locked). "
                "Chỉ Quản trị viên mới có quyền mở khóa ứng dụng này!"
            )
            self.add_audit_log("Local User", "DENIED_UNBLOCK", app_name, "DENIED", msg)
            return False, msg

        pol = self._find_policy_entry(app_name)
        if pol and pol.get("action") == "THROTTLE":
            try:
                ok, msg = self.packet_shaper.remove_limit(app_name)
            except TypeError:
                ok, msg = self.packet_shaper.remove_limit()
        else:
            ok, msg = self.packet_shaper.unblock_app(app_name)

        self._remove_policy_entry(app_name)
        status_str = "SUCCESS" if ok else "FAILED"
        self.add_audit_log(
            "Local User",
            "LOCAL_UNBLOCK",
            app_name,
            status_str,
            f"Người dùng máy con đã gỡ bỏ chính sách tự vệ cục bộ cho '{app_name}'",
        )
        self._notify_policy_toast("LOCAL_UNBLOCK", app_name, status_str, 0.0)
        return ok, msg

    def clear_all_local_policies(self) -> Tuple[int, int]:
        """Chỉ gỡ bỏ các chính sách cục bộ do máy con tự tạo (LOCAL), giữ nguyên chính sách Admin."""
        removed = 0
        kept_admin = 0
        for key, pol in list(self.active_policies.items()):
            if pol.get("locked_by_admin", pol.get("source", "ADMIN") == "ADMIN"):
                kept_admin += 1
                continue
            app_name = pol.get("app", key)
            if pol.get("action") == "THROTTLE":
                try:
                    self.packet_shaper.remove_limit(app_name)
                except TypeError:
                    self.packet_shaper.remove_limit()
            else:
                self.packet_shaper.unblock_app(app_name)
            del self.active_policies[key]
            removed += 1

        if removed > 0:
            self.add_audit_log(
                "Local User",
                "LOCAL_CLEAR_ALL",
                "*",
                "SUCCESS",
                f"Đã gỡ {removed} chính sách cục bộ (Giữ nguyên {kept_admin} chính sách khóa bởi Admin).",
            )
            self._notify_policy_toast("LOCAL_CLEAR_ALL", "*", "SUCCESS", 0.0)
        return removed, kept_admin
