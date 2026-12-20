"""
Tích hợp Hệ điều hành, Định danh Thiết bị & Thăm dò Kết nối (OS Integration - Infrastructure Layer):
- Tạo định danh phần cứng ổn định (UUIDv5 từ Hostname + MAC Address) và thông tin OS.
- Đo độ trễ kết nối TCP (có DNS fallback) và phát hiện Card mạng (NIC) đang định tuyến chính.
- Quản lý khóa Registry khởi động cùng Windows (winreg) và mở thư mục trong File Explorer.
"""

import os
import sys
import time
import uuid
import socket
import platform
import subprocess
from typing import Any, Dict, Optional, Tuple
import psutil

from models.network_protocol import DeviceRegistrationData


def _is_usable_ipv4(ip: str) -> bool:
    """Loại bỏ loopback (127.x) và địa chỉ tự cấp APIPA (169.254.x — card mạng không nhận được DHCP)."""
    return bool(ip) and "." in ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip != "0.0.0.0"


def detect_primary_ipv4(probe_host: str = "8.8.8.8") -> str:
    """
    Tìm IPv4 của card mạng đang định tuyến chính:
    1. Hỏi bảng định tuyến bằng socket UDP 'connect' (không gửi gói nào ra ngoài).
    2. Nếu không có route ra ngoài: chọn IPv4 hợp lệ đầu tiên của card đang bật (bỏ APIPA/loopback).
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((probe_host, 80))
            ip = s.getsockname()[0]
            if _is_usable_ipv4(ip):
                return ip
    except OSError:
        pass
    try:
        stats = psutil.net_if_stats()
        for iface_name, addrs in psutil.net_if_addrs().items():
            if iface_name in stats and not stats[iface_name].isup:
                continue
            for addr in addrs:
                if addr.family == socket.AF_INET and _is_usable_ipv4(addr.address):
                    return addr.address
    except (OSError, psutil.Error):
        pass
    return "127.0.0.1"


def generate_device_info(agent_version: str = "1.0.0") -> Tuple[str, DeviceRegistrationData]:
    """Tạo UUID phần cứng ổn định và thu thập thông tin định danh hệ thống của máy trạm."""
    hostname = platform.node() or "unknown-host"
    os_name = platform.system() or "UnknownOS"
    os_version = platform.version() or "unknown"
    mac_num = uuid.getnode()
    mac_str = ":".join(f"{(mac_num >> (8 * i)) & 0xFF:02X}" for i in reversed(range(6)))
    stable_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{hostname}-{mac_num}"))

    local_ip = detect_primary_ipv4()

    reg_data = DeviceRegistrationData(
        device_uuid=stable_uuid,
        hostname=hostname,
        os_name=os_name,
        os_version=os_version,
        agent_version=agent_version,
        mac_address=mac_str,
        ip_address=local_ip,
    )
    return stable_uuid, reg_data


def measure_tcp_latency(
    host: str,
    port: int,
    timeout: float = 1.0,
    success_msg: str = "Kết nối TCP ổn định",
    dns_fallback_host: Optional[str] = None,
) -> Tuple[Optional[float], bool, str]:
    """Đo độ trễ kết nối TCP (hoặc DNS fallback) phục vụ chẩn đoán hạ tầng mạng."""
    t0 = time.perf_counter()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
        s.close()
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        return latency, True, success_msg
    except Exception:
        if dns_fallback_host:
            try:
                t1 = time.perf_counter()
                socket.gethostbyname(dns_fallback_host)
                latency = round((time.perf_counter() - t1) * 1000.0, 1)
                return latency, True, "DNS Lookup thành công"
            except Exception:
                return None, False, "Không phản hồi mạng ngoài"
        return None, False, "Không thể kết nối tới đích"


_GATEWAY_CACHE: Dict[str, Any] = {"ts": 0.0, "value": ""}


def _parse_windows_default_gateway(route_output: str, routing_ip: str = "") -> str:
    """Đọc gateway mặc định từ kết quả lệnh 'route print -4' (dòng Network Destination = 0.0.0.0)."""
    candidates = []
    for line in route_output.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
            gateway, interface = parts[2], parts[3]
            try:
                metric = int(parts[4])
            except ValueError:
                metric = 9999
            if gateway.count(".") == 3:
                candidates.append((interface != routing_ip, metric, gateway))
    return min(candidates)[2] if candidates else ""


def _parse_linux_default_gateway(proc_route: str) -> str:
    """Đọc gateway mặc định từ /proc/net/route (Destination = 00000000, cờ RTF_GATEWAY)."""
    for line in proc_route.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 4 and fields[1] == "00000000" and int(fields[3], 16) & 2:
            return socket.inet_ntoa(int(fields[2], 16).to_bytes(4, "little"))
    return ""


def get_default_gateway(routing_ip: str = "", cache_seconds: float = 30.0) -> str:
    """Gateway mặc định thật của máy (đọc bảng định tuyến của hệ điều hành). Không xác định được -> ""."""
    now = time.time()
    if now - _GATEWAY_CACHE["ts"] < cache_seconds:
        return _GATEWAY_CACHE["value"]
    gateway = ""
    try:
        if sys.platform == "win32":
            res = subprocess.run(
                ["route", "print", "-4", "0.0.0.0"],
                capture_output=True, text=True, errors="ignore", timeout=3,
            )
            gateway = _parse_windows_default_gateway(res.stdout, routing_ip)
        elif os.path.exists("/proc/net/route"):
            with open("/proc/net/route", "r", encoding="ascii") as f:
                gateway = _parse_linux_default_gateway(f.read())
    except (OSError, subprocess.SubprocessError, ValueError):
        gateway = ""
    _GATEWAY_CACHE.update(ts=now, value=gateway)
    return gateway


def get_active_nic_info(default_ip: str = "127.0.0.1", mac_address: str = "") -> Dict[str, Any]:
    """Thu thập thông tin card mạng chính đang định tuyến lưu lượng."""
    routing_ip = default_ip
    nic_name = "Tự động phát hiện"
    nic_speed = 0
    link_type = "Ethernet / Wi-Fi"

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        routing_ip = s.getsockname()[0]
        s.close()
    except Exception:
        pass

    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        for name, addr_list in addrs.items():
            for a in addr_list:
                if getattr(a, "address", "") == routing_ip:
                    nic_name = name
                    # MAC thật của chính card mạng đang định tuyến
                    for link in addr_list:
                        if link.family == psutil.AF_LINK and link.address:
                            mac_address = link.address.replace("-", ":").upper()
                            break
                    st = stats.get(name)
                    if st:
                        nic_speed = getattr(st, "speed", 0)
                    lower_name = name.lower()
                    if "wi-fi" in lower_name or "wireless" in lower_name or "wlan" in lower_name:
                        link_type = "Wi-Fi (Wireless 802.11)"
                    elif "ethernet" in lower_name or "eth" in lower_name:
                        link_type = "Ethernet (LAN Cable)"
                    break
    except Exception:
        pass

    return {
        "name": nic_name,
        "ip": routing_ip,
        "mac": mac_address,
        "speed_mbps": nic_speed,          # 0 = hệ điều hành không báo tốc độ liên kết
        "type": link_type,
        "gateway": get_default_gateway(routing_ip),
    }


def is_windows_autostart(reg_value_name: str = "ClientNetworkAgent") -> bool:
    """Kiểm tra khóa Registry tự khởi động cùng Windows."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, reg_value_name)
            return True
    except Exception:
        return False


def set_windows_autostart(enable: bool, reg_value_name: str = "ClientNetworkAgent") -> bool:
    """Bật / tắt khóa Registry tự khởi động cùng Windows."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                if getattr(sys, "frozen", False):
                    app_exe = sys.executable
                else:
                    app_exe = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}" --hide'
                winreg.SetValueEx(key, reg_value_name, 0, winreg.REG_SZ, app_exe)
            else:
                try:
                    winreg.DeleteValue(key, reg_value_name)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        print(f"[Collector Autostart Error] {e}")
        return False


def open_folder_in_os(folder_path: str) -> bool:
    """Mở thư mục bằng trình quản lý tệp mặc định của hệ điều hành (Explorer / xdg-open)."""
    try:
        if not folder_path:
            return False
        if not os.path.exists(folder_path):
            os.makedirs(folder_path, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(folder_path)
        else:
            subprocess.Popen(["xdg-open", folder_path])
        return True
    except Exception as e:
        print(f"[Collector OpenFolder Error] {e}")
        return False
