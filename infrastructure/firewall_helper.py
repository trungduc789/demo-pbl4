"""
Bộ Quản lý Quy tắc Windows Defender Firewall & Đóng Kết nối TCP (Firewall Helper - Infrastructure Layer):
- Thực thi thêm / gỡ quy tắc netsh advfirewall cho ứng dụng bị chặn.
- Cắt đứt ngay lập tức các kết nối TCP đang mở của tiến trình qua SetTcpEntry (iphlpapi).
"""

import os
import re
import subprocess
from typing import Set
import psutil
from utils.safe_print import safe_print as print


_RULE_PREFIX = "PBL4_Block_"
_ALLOWED_ACTIONS = {"block", "allow"}
# Ký tự không được phép trong tên luật: chỉ giữ chữ, số, '.', '_', '-'
_UNSAFE_RULE_CHARS = re.compile(r"[^a-z0-9._-]+")
# Đường dẫn Windows hợp lệ không bao giờ chứa các ký tự này
_FORBIDDEN_PATH_CHARS = set('"<>|*?\r\n')


def clean_rule_name(app_name: str) -> str:
    """Sinh tên luật an toàn: chỉ gồm [a-z0-9._-], không thể chèn ký tự điều khiển lệnh."""
    raw = (app_name or "").lower().strip()
    if raw.endswith(".exe"):
        raw = raw[:-4]
    raw = _UNSAFE_RULE_CHARS.sub("_", raw).strip("_") or "unknown"
    return f"{_RULE_PREFIX}{raw[:80]}"


def _is_safe_exe_path(exe_path: str) -> bool:
    return bool(exe_path) and not any(ch in _FORBIDDEN_PATH_CHARS for ch in exe_path)


def _run_netsh(command_line: str, timeout: float = 3) -> subprocess.CompletedProcess:
    """
    Gọi netsh trực tiếp (shell=False) để cmd.exe không bao giờ diễn giải các ký tự
    như '&', '|', '>' trong tham số. Mọi giá trị ghép vào command_line đều đã được
    làm sạch bởi clean_rule_name() hoặc kiểm tra bởi _is_safe_exe_path().
    """
    return subprocess.run(
        command_line,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        timeout=timeout,
    )


def remove_all_pbl4_firewall_rules() -> int:
    """
    Quét và gỡ bỏ toàn bộ các quy tắc tường lửa có tiền tố 'PBL4_Block_' đang tồn tại
    trong Windows Defender Firewall (phòng trường hợp tiến trình trước thoát đột ngột).
    """
    removed_count = 0
    try:
        res = _run_netsh("netsh advfirewall firewall show rule name=all", timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[Firewall Rule Warning] Không đọc được danh sách luật: {e}")
        return 0
    if res.returncode != 0 or not res.stdout:
        return 0

    rule_names = set()
    for line in res.stdout.splitlines():
        if _RULE_PREFIX not in line:
            continue
        parts = line.split(":", 1)
        rname = parts[1].strip() if len(parts) > 1 else line.strip()
        # Chỉ xoá luật có tên an toàn do chính chương trình tạo ra
        if rname.startswith(_RULE_PREFIX) and '"' not in rname:
            rule_names.add(rname)
    for rname in rule_names:
        try:
            _run_netsh(f'netsh advfirewall firewall delete rule name="{rname}"')
            removed_count += 1
        except (OSError, subprocess.SubprocessError):
            pass
    return removed_count


def remove_windows_firewall_rule(app_name: str) -> bool:
    rule_name = clean_rule_name(app_name)
    try:
        for rname in (f"{rule_name}_Out", f"{rule_name}_In", rule_name):
            _run_netsh(f'netsh advfirewall firewall delete rule name="{rname}"')
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _find_exe_path(app_name: str) -> str:
    target = app_name.lower().strip()
    target_base = target[:-4] if target.endswith(".exe") else target
    for p in psutil.process_iter(["name", "exe"]):
        try:
            p_name = (p.info.get("name") or "").lower()
            p_base = p_name[:-4] if p_name.endswith(".exe") else p_name
            if p_base == target_base:
                cand = p.info.get("exe") or ""
                if cand and os.path.exists(cand):
                    return cand
        except (psutil.Error, OSError):
            continue
    return ""


def apply_windows_firewall_rule(app_name: str, exe_path: str = "", action: str = "block") -> bool:
    if action not in _ALLOWED_ACTIONS:
        print(f"[Firewall Rule Warning] Hành động không hợp lệ: {action!r}")
        return False

    rule_name = clean_rule_name(app_name)
    if not exe_path or not os.path.exists(exe_path):
        exe_path = _find_exe_path(app_name)

    if not exe_path or not os.path.exists(exe_path):
        print(
            f"[Firewall Rule Warning] Chưa có đường dẫn .exe tuyệt đối của '{app_name}', "
            "WinDivert Kernel Dropper sẽ đảm nhiệm chặn toàn bộ gói tin."
        )
        return False
    if not _is_safe_exe_path(exe_path):
        print(f"[Firewall Rule Warning] Đường dẫn chứa ký tự không hợp lệ, bỏ qua: {exe_path!r}")
        return False

    remove_windows_firewall_rule(app_name)

    prog_param = f'program="{exe_path}"'
    cmd_out = f'netsh advfirewall firewall add rule name="{rule_name}_Out" dir=out action={action} {prog_param} enable=yes'
    cmd_in = f'netsh advfirewall firewall add rule name="{rule_name}_In" dir=in action={action} {prog_param} enable=yes'
    try:
        r1 = _run_netsh(cmd_out)
        r2 = _run_netsh(cmd_in)
        return r1.returncode == 0 and r2.returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[Firewall Rule Warning] {e}")
        return False


def terminate_app_sockets(app_pids: Set[int]):
    """Cắt đứt ngay lập tức các kết nối TCP hiện có của ứng dụng bằng SetTcpEntry."""
    try:
        import ctypes
        import socket
        from ctypes import wintypes

        class MIB_TCPROW(ctypes.Structure):
            _fields_ = [
                ("dwState", wintypes.DWORD),
                ("dwLocalAddr", wintypes.DWORD),
                ("dwLocalPort", wintypes.DWORD),
                ("dwRemoteAddr", wintypes.DWORD),
                ("dwRemotePort", wintypes.DWORD),
            ]

        MIB_TCP_STATE_DELETE_TCB = 12
        for pid in app_pids:
            try:
                for conn in psutil.Process(pid).net_connections(kind="tcp"):
                    if conn.status == "ESTABLISHED" and conn.laddr and conn.raddr:
                        row = MIB_TCPROW()
                        row.dwState = MIB_TCP_STATE_DELETE_TCB
                        try:
                            row.dwLocalAddr = int.from_bytes(socket.inet_aton(conn.laddr.ip), "little")
                            row.dwLocalPort = socket.htons(conn.laddr.port)
                            row.dwRemoteAddr = int.from_bytes(socket.inet_aton(conn.raddr.ip), "little")
                            row.dwRemotePort = socket.htons(conn.raddr.port)
                            ctypes.windll.iphlpapi.SetTcpEntry(ctypes.byref(row))
                        except Exception:
                            pass
            except Exception:
                pass
    except Exception:
        pass
