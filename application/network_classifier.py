"""
Định dạng Đơn vị Lưu lượng & Phân loại Địa chỉ IP / Giao thức / Vùng mạng (Network Classifier - Application Layer):
- Định dạng dung lượng (format_bytes), tốc độ (format_speed) và nhãn trần trục Y (format_ceiling_label).
- Nhận diện IP LAN / Loopback (is_private_or_loopback_ip) và tách lưu lượng LAN/WAN theo kết nối của từng tiến trình.
- Phân loại giao thức theo số cổng (classify_protocol_by_port) và vùng mạng theo IP (classify_network_region).
- Thống kê kết nối đang mở theo Host, Giao thức và Vùng mạng (aggregate_connections_usage).
"""

import ipaddress
from typing import Any, Dict, Iterable, List, Optional, Tuple


def format_bytes(num_bytes: float) -> str:
    """Quy đổi số byte sang chuỗi B, KB, MB, GB dễ đọc chuẩn GlassWire."""
    val = max(0.0, float(num_bytes))
    if val < 1024.0:
        return f"{val:,.0f} B"
    if val < 1024.0 * 1024.0:
        return f"{val / 1024.0:,.1f} KB"
    if val < 1024.0 * 1024.0 * 1024.0:
        return f"{val / (1024.0 * 1024.0):,.1f} MB"
    return f"{val / (1024.0 * 1024.0 * 1024.0):,.2f} GB"


def format_speed(speed_kb: float) -> str:
    """Quy đổi tốc độ KB/s sang chuỗi B/s, KB/s, MB/s."""
    val = max(0.0, float(speed_kb))
    if val <= 0.0:
        return "0 B/s"
    if val < 1.0:
        return f"{val * 1024.0:,.0f} B/s"
    if val < 1024.0:
        return f"{val:,.1f} KB/s"
    return f"{val / 1024.0:,.1f} MB/s"


def format_ceiling_label(target_tier_kb: float) -> str:
    """Định dạng nhãn trần trục Y (ví dụ '500 KB ▾' hoặc '10 MB ▾')."""
    if target_tier_kb >= 1024.0:
        mb_val = target_tier_kb / 1024.0
        if mb_val.is_integer():
            str_val = f"{int(mb_val)} MB"
        else:
            str_val = f"{mb_val:,.1f} MB"
    else:
        str_val = f"{int(target_tier_kb)} KB"
    return f"{str_val} ▾"


def _parse_ip(ip_str: str):
    try:
        return ipaddress.ip_address(str(ip_str).strip().split("%")[0])
    except ValueError:
        return None


def is_private_or_loopback_ip(ip_str: str) -> bool:
    """
    Địa chỉ thuộc mạng nội bộ (LAN) hay không, theo chuẩn RFC 1918 / RFC 4193 / link-local / loopback.
    Dùng thư viện ipaddress thay cho so khớp tiền tố chuỗi (tránh nhầm 172.200.x.x công cộng là LAN).
    """
    if not ip_str:
        return True
    ip = _parse_ip(ip_str)
    if ip is None:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def compute_lan_share_by_pid(connections: Iterable[Any]) -> Tuple[Dict[int, float], Dict[str, float]]:
    """
    Tỉ lệ lưu lượng LAN của từng tiến trình, suy ra từ các kết nối đang mở của chính tiến trình đó:
    share = số kết nối tới địa chỉ LAN / số kết nối có địa chỉ đích.
    Trả về (theo PID, theo tên tiến trình nếu có thuộc tính process_name).
    Tiến trình không có kết nối nào được coi là WAN (share = 0).
    """
    lan_pid: Dict[int, List[int]] = {}
    lan_name: Dict[str, List[int]] = {}
    for conn in connections:
        r_ip = getattr(conn, "remote_ip", None)
        if not r_ip:
            continue
        is_lan = 1 if is_private_or_loopback_ip(r_ip) else 0
        pid = int(getattr(conn, "pid", 0) or 0)
        lan_pid.setdefault(pid, [0, 0])
        lan_pid[pid][0] += is_lan
        lan_pid[pid][1] += 1
        name = getattr(conn, "process_name", "")
        if name:
            lan_name.setdefault(name.lower(), [0, 0])
            lan_name[name.lower()][0] += is_lan
            lan_name[name.lower()][1] += 1
    by_pid = {pid: lan / tot for pid, (lan, tot) in lan_pid.items() if tot}
    by_name = {name: lan / tot for name, (lan, tot) in lan_name.items() if tot}
    return by_pid, by_name


def split_sample_lan_bytes(
    proc_speeds: Iterable[Dict[str, Any]],
    lan_share_by_pid: Dict[int, float],
    lan_share_by_name: Optional[Dict[str, float]] = None,
) -> Tuple[float, float, Dict[str, float]]:
    """
    Tính lưu lượng LAN (KB/s) của một mẫu: cộng tốc độ của từng tiến trình nhân tỉ lệ LAN của tiến trình đó.
    Trả về (lan_down_kb, lan_up_kb, {tên tiến trình: tỉ lệ LAN}).
    """
    lan_share_by_name = lan_share_by_name or {}
    lan_down = 0.0
    lan_up = 0.0
    shares: Dict[str, float] = {}
    for p in proc_speeds:
        pid = int(p.get("pid", 0) or 0)
        name = p.get("name", "")
        share = lan_share_by_pid.get(pid)
        if share is None:
            share = lan_share_by_name.get(name.lower(), 0.0)
        lan_down += float(p.get("down_kb", 0.0)) * share
        lan_up += float(p.get("up_kb", 0.0)) * share
        if name:
            shares[name] = share
    return lan_down, lan_up, shares


def classify_protocol_by_port(port_num: int) -> str:
    """Phân loại tên giao thức hiển thị dựa trên số cổng TCP/UDP."""
    p = int(port_num or 0)
    if p == 443:
        return "HTTPS (TCP/443)"
    if p in (80, 8080):
        return f"HTTP (TCP/{p})"
    if p == 53:
        return "DNS (UDP/TCP 53)"
    if p in (445, 139, 137):
        return f"SMB / NetBIOS ({p})"
    if p == 3306:
        return "MySQL Database (3306)"
    if p in (9988, 9999):
        return f"PBL4 Control Channel ({p})"
    if p == 123:
        return "NTP Time Sync (123)"
    if p > 0:
        return f"Application Port ({p})"
    return "Other TCP / UDP"


def classify_network_region(ip_str: str) -> str:
    """Phân loại phạm vi mạng của địa chỉ đích (chỉ dựa trên chuẩn địa chỉ IP, không đoán nhà cung cấp)."""
    ip = _parse_ip(ip_str)
    if ip is None:
        return "Không xác định"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "Loopback (máy này)"
    if ip.is_link_local:
        return "Link-local (169.254.x / fe80::)"
    if ip.is_private:
        return "Mạng nội bộ LAN"
    if ip.is_multicast:
        return "Multicast"
    return "Internet (WAN)"


def aggregate_connections_usage(
    active_conns: Iterable[Any],
) -> Tuple[Dict[str, int], Dict[str, int], Dict[str, int], int]:
    """
    Thống kê số lượng kết nối theo Host, Giao thức và Khu vực mạng từ danh sách kết nối.
    Trả về: (host_counts, proto_counts, region_counts, total_conns)
    """
    host_counts: Dict[str, int] = {}
    proto_counts: Dict[str, int] = {}
    region_counts: Dict[str, int] = {}

    for conn in active_conns:
        r_ip = getattr(conn, "remote_ip", None) or (conn.raddr.ip if getattr(conn, "raddr", None) else None)
        if not r_ip:
            continue
        r_port = getattr(conn, "remote_port", None) or (conn.raddr.port if getattr(conn, "raddr", None) else None)
        host_str = f"{r_ip}:{r_port}" if r_port else str(r_ip)
        host_counts[host_str] = host_counts.get(host_str, 0) + 1

        proto_name = classify_protocol_by_port(int(r_port or 0))
        proto_counts[proto_name] = proto_counts.get(proto_name, 0) + 1

        region_name = classify_network_region(str(r_ip))
        region_counts[region_name] = region_counts.get(region_name, 0) + 1

    total_conns = max(sum(host_counts.values()), 1)
    return host_counts, proto_counts, region_counts, total_conns
