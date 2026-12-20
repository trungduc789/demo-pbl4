"""
Giao diện Bảng Quản trị Đội ngũ Máy con (Admin Fleet View - Presentation Layer):
- Thẻ chỉ số tổng quan toàn mạng: Tổng máy, Trực tuyến (kèm thanh tỉ lệ), Tổng tải xuống, Tổng tải lên.
- Khung "Danh sách máy con": tìm kiếm, lọc trạng thái và bảng máy con theo thời gian thực
  (Trạng thái, Tên máy + UUID, IP, Hệ điều hành, Tốc độ, Chính sách, Thao tác).
- Trạng thái và chính sách hiển thị bằng nhãn chữ trên nền màu nhạt, không dùng icon hay emoji.
- Nút xem chi tiết máy con (Drill-down Remote View) và nút chuyển nhanh sang Protect để can thiệp Firewall & QoS.
"""

import time
from typing import Dict, List, Optional, Any
from PyQt6 import QtWidgets, QtCore, QtGui
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QFrame, QAbstractItemView, QProgressBar
)
from presentation import ui_theme as ui


# Chỉ số cột của bảng máy con
COL_STATUS, COL_NAME, COL_IP, COL_OS, COL_DOWN, COL_UP, COL_POLICY, COL_ACTION = range(8)
ROW_HEIGHT = 56


def _chip(text: str, kind: str) -> QLabel:
    """Nhãn trạng thái dạng chữ trên nền nhạt (success / danger / warning / neutral)."""
    lbl = QLabel(text)
    lbl.setStyleSheet(ui.status_chip(kind))
    lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    return lbl


def _passive_cell(layout_cls=QHBoxLayout, margins=(0, 0, 8, 0), spacing=6):
    """Tạo widget đặt trong ô bảng nhưng 'trong suốt' với chuột để double-click vẫn chọn được dòng."""
    w = QWidget()
    w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    w.setStyleSheet("background: transparent;")
    lay = layout_cls(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    lay.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
    return w, lay


class AdminFleetView(QWidget):
    """Màn hình chính của Admin: Quản lý danh sách toàn bộ các máy trạm trong mạng."""

    # Tín hiệu khi Admin chọn 1 máy để can thiệp: phát ra (device_uuid)
    machine_selected = QtCore.pyqtSignal(str)
    # Tín hiệu khi Admin muốn chuyển thẳng đến tab Protect cho 1 máy: phát ra (device_uuid)
    machine_protect_requested = QtCore.pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._raw_devices: List[Any] = []
        self._current_summary: Dict[str, Any] = {}
        self._rendered_uuids: List[str] = []
        # Tham chiếu các widget hiển thị trong từng dòng để cập nhật tại chỗ
        self._row_cells: List[Dict[str, Any]] = []
        self._init_ui()

    # =========================================================================
    # DỰNG GIAO DIỆN
    # =========================================================================
    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        self.setObjectName("fleetPage")
        self.setStyleSheet(f"QWidget#fleetPage {{ background-color: {ui.SUBTLE}; }}")

        # 1. Tiêu đề trang
        header_layout = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Quản trị hệ thống mạng")
        title.setStyleSheet(ui.page_title())
        subtitle = QLabel("Theo dõi trạng thái, lưu lượng và chính sách của các máy con trong mạng LAN")
        subtitle.setStyleSheet(ui.page_subtitle())
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header_layout.addLayout(title_box)
        header_layout.addStretch()

        self.lbl_last_update = QLabel("Chưa có dữ liệu")
        self.lbl_last_update.setStyleSheet(ui.caption())
        header_layout.addWidget(self.lbl_last_update, alignment=QtCore.Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(header_layout)

        # 2. Thẻ chỉ số tổng quan
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(14)

        self.card_total = self._create_hud_card("Tổng số máy", "0 máy", "Đã đăng ký với Admin Server", ui.PRIMARY)
        self.card_status = self._create_hud_card("Trực tuyến", "0 Online / 0 Offline", "", ui.SUCCESS, with_bar=True)
        self.card_down = self._create_hud_card("Tổng tải xuống", "0 B/s", "Cộng dồn các máy đang online", "#D97706")
        self.card_up = self._create_hud_card("Tổng tải lên", "0 B/s", "Cộng dồn các máy đang online", "#E11D48")

        for c in (self.card_total, self.card_status, self.card_down, self.card_up):
            cards_layout.addWidget(c)
        layout.addLayout(cards_layout)

        # 3. Khung danh sách máy con (tiêu đề + tìm kiếm + bảng)
        list_card = QFrame()
        list_card.setObjectName("deviceListCard")
        list_card.setStyleSheet(ui.card("deviceListCard"))
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(0)

        toolbar = QWidget()
        toolbar.setObjectName("deviceListToolbar")
        toolbar.setStyleSheet(
            f"QWidget#deviceListToolbar {{ background: transparent; border: none; "
            f"border-bottom: 1px solid {ui.BORDER}; }}"
        )
        fb_layout = QHBoxLayout(toolbar)
        fb_layout.setContentsMargins(16, 12, 16, 12)
        fb_layout.setSpacing(10)

        lbl_list = QLabel("Danh sách máy con")
        lbl_list.setStyleSheet(ui.section_title())
        fb_layout.addWidget(lbl_list)

        self.lbl_list_count = QLabel("0")
        self.lbl_list_count.setStyleSheet(ui.status_chip("neutral"))
        fb_layout.addWidget(self.lbl_list_count)
        fb_layout.addStretch()

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Tìm theo tên máy, IP hoặc UUID")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFixedHeight(ui.CONTROL_HEIGHT)
        self.txt_search.setMinimumWidth(300)
        self.txt_search.setStyleSheet(ui.line_edit())
        self.txt_search.textChanged.connect(self._apply_filter)
        fb_layout.addWidget(self.txt_search)

        self.cbo_status_filter = QComboBox()
        self.cbo_status_filter.addItems(["Tất cả máy", "Chỉ máy Online", "Chỉ máy Offline"])
        self.cbo_status_filter.setFixedHeight(ui.CONTROL_HEIGHT)
        self.cbo_status_filter.setStyleSheet(ui.combo_box(min_width=130))
        self.cbo_status_filter.currentIndexChanged.connect(self._apply_filter)
        fb_layout.addWidget(self.cbo_status_filter)
        list_layout.addWidget(toolbar)

        # 4. Bảng danh sách máy con
        self.tbl_devices = QTableWidget()
        self.tbl_devices.setColumnCount(8)
        self.tbl_devices.setHorizontalHeaderLabels([
            "Trạng thái", "Tên máy", "Địa chỉ IP", "Hệ điều hành",
            "Tải xuống", "Tải lên", "Chính sách", "Thao tác"
        ])
        self.tbl_devices.verticalHeader().setVisible(False)
        self.tbl_devices.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.tbl_devices.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_devices.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_devices.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_devices.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.tbl_devices.setShowGrid(False)
        self.tbl_devices.setStyleSheet(f"""
            QTableWidget {{
                background-color: {ui.SURFACE}; border: none; border-bottom-left-radius: 10px;
                border-bottom-right-radius: 10px; gridline-color: transparent; font-size: 12px; color: {ui.TEXT};
                outline: none;
            }}
            QHeaderView::section {{
                background-color: {ui.SUBTLE}; color: {ui.TEXT_2}; font-size: 11px; font-weight: 600;
                border: none; border-bottom: 1px solid {ui.BORDER}; padding: 8px 12px;
            }}
            QTableWidget::item {{ border-bottom: 1px solid {ui.DIVIDER}; padding: 0px 12px; }}
            QTableWidget::item:selected {{ background-color: {ui.PRIMARY_SOFT}; color: {ui.TEXT}; }}
        """)

        header = self.tbl_devices.horizontalHeader()
        header.setHighlightSections(False)
        widths = {COL_STATUS: 110, COL_IP: 130, COL_OS: 170, COL_DOWN: 100, COL_UP: 100, COL_POLICY: 170, COL_ACTION: 215}
        for col in range(8):
            if col == COL_NAME:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
                self.tbl_devices.setColumnWidth(col, widths[col])

        _left = QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter
        _right = QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        for col in range(8):
            head_item = self.tbl_devices.horizontalHeaderItem(col)
            if head_item:
                head_item.setTextAlignment(_right if col in (COL_DOWN, COL_UP) else _left)

        self.tbl_devices.cellDoubleClicked.connect(self._on_table_row_double_clicked)
        list_layout.addWidget(self.tbl_devices, stretch=1)

        # Trạng thái rỗng khi chưa có máy nào / không khớp bộ lọc
        self.lbl_empty = QLabel("Chưa có máy con nào kết nối tới Admin Server")
        self.lbl_empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty.setStyleSheet(f"font-size: 12px; color: {ui.MUTED}; padding: 32px; background: transparent; border: none;")
        self.lbl_empty.setVisible(False)
        list_layout.addWidget(self.lbl_empty)

        layout.addWidget(list_card, stretch=1)

    def _create_hud_card(self, title: str, value: str, caption: str, accent: str, with_bar: bool = False) -> QFrame:
        """Thẻ chỉ số: vạch màu nhỏ + nhãn, giá trị lớn, dòng chú thích (hoặc thanh tỉ lệ)."""
        card = QFrame()
        card.setObjectName("hudCard")
        card.setFixedHeight(104)
        card.setStyleSheet(ui.card("hudCard"))
        l = QVBoxLayout(card)
        l.setContentsMargins(18, 14, 18, 14)
        l.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        accent_bar = QFrame()
        accent_bar.setFixedSize(3, 12)
        accent_bar.setStyleSheet(f"background-color: {accent}; border: none; border-radius: 1px;")
        title_row.addWidget(accent_bar)
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT_2}; border: none; background: transparent;")
        title_row.addWidget(lbl_t)
        title_row.addStretch()
        l.addLayout(title_row)

        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {ui.TEXT}; border: none; background: transparent;")
        l.addWidget(lbl_v)
        card.lbl_val = lbl_v  # Gắn thuộc tính để cập nhật sau

        if with_bar:
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(5)
            bar.setStyleSheet(f"""
                QProgressBar {{ background-color: {ui.DIVIDER}; border: none; border-radius: 2px; }}
                QProgressBar::chunk {{ background-color: {accent}; border-radius: 2px; }}
            """)
            bar_holder = QWidget()
            bar_holder.setFixedHeight(15)
            bar_holder.setStyleSheet("background: transparent; border: none;")
            bh = QVBoxLayout(bar_holder)
            bh.setContentsMargins(0, 5, 0, 5)
            bh.addWidget(bar)
            l.addWidget(bar_holder)
            card.bar = bar
        else:
            lbl_c = QLabel(caption)
            lbl_c.setFixedHeight(15)
            lbl_c.setStyleSheet(f"font-size: 11px; color: {ui.MUTED}; border: none; background: transparent;")
            l.addWidget(lbl_c)
            card.lbl_caption = lbl_c
        return card

    @staticmethod
    def _format_speed(speed_kbps: float) -> str:
        """Định dạng tốc độ mạng KB/s hoặc MB/s dễ đọc."""
        if speed_kbps >= 1024.0:
            return f"{speed_kbps / 1024.0:,.1f} MB/s"
        elif speed_kbps >= 1.0:
            return f"{speed_kbps:,.1f} KB/s"
        elif speed_kbps > 0:
            return f"{speed_kbps * 1024.0:,.0f} B/s"
        return "0 B/s"

    # =========================================================================
    # CẬP NHẬT DỮ LIỆU
    # =========================================================================
    def update_fleet_data(self, devices: List[Any], summary: Dict[str, Any]):
        """Cập nhật dữ liệu toàn bộ danh sách máy và thẻ HUD."""
        self._raw_devices = devices
        self._current_summary = summary

        tot = summary.get("total_devices", len(devices))
        onl = summary.get("online_devices", sum(1 for d in devices if getattr(d, 'status', '') == 'online'))
        offl = summary.get("offline_devices", tot - onl)
        tot_down = summary.get("total_down_kbps", 0.0)
        tot_up = summary.get("total_up_kbps", 0.0)

        self.card_total.lbl_val.setText(f"{tot} máy")
        self.card_status.lbl_val.setText(f"{onl} Online  /  {offl} Offline")
        self.card_status.bar.setValue(int(round(100.0 * onl / tot)) if tot else 0)
        self.card_down.lbl_val.setText(self._format_speed(tot_down))
        self.card_up.lbl_val.setText(self._format_speed(tot_up))
        self.lbl_last_update.setText(f"Cập nhật lúc {time.strftime('%H:%M:%S')}")

        self._apply_filter()

    def _apply_filter(self):
        """Lọc danh sách máy dựa trên từ khóa tìm kiếm và bộ lọc trạng thái."""
        search_kw = self.txt_search.text().strip().lower()
        status_mode = self.cbo_status_filter.currentIndex()  # 0: All, 1: Online, 2: Offline

        filtered = []
        for d in self._raw_devices:
            st = getattr(d, 'status', 'offline')
            if status_mode == 1 and st != 'online':
                continue
            if status_mode == 2 and st != 'offline':
                continue

            hname = getattr(d, 'hostname', '').lower()
            uuid_val = getattr(d, 'device_uuid', '').lower()
            ip = getattr(d, 'ip_address', '').lower()

            if search_kw:
                if (search_kw not in hname) and (search_kw not in uuid_val) and (search_kw not in ip):
                    continue

            filtered.append(d)

        self.lbl_list_count.setText(
            f"{len(filtered)}" if len(filtered) == len(self._raw_devices) else f"{len(filtered)} / {len(self._raw_devices)}"
        )
        if not self._raw_devices:
            self.lbl_empty.setText("Chưa có máy con nào kết nối tới Admin Server")
        else:
            self.lbl_empty.setText("Không có máy nào khớp với điều kiện tìm kiếm")
        self.lbl_empty.setVisible(not filtered)
        self._render_table(filtered)

    def _make_item(self, row: int, col: int) -> QTableWidgetItem:
        item = self.tbl_devices.item(row, col)
        if not item:
            item = QTableWidgetItem()
            item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
            self.tbl_devices.setItem(row, col, item)
        return item

    def _build_row_widgets(self, row: int, uuid_val: str) -> Dict[str, Any]:
        """Tạo các widget hiển thị cố định cho một dòng (chỉ gọi khi cấu trúc bảng thay đổi)."""
        cells: Dict[str, Any] = {}

        # Trạng thái: nhãn chip
        w, lay = _passive_cell()
        cells["status_chip"] = _chip("Online", "success")
        lay.addWidget(cells["status_chip"])
        self.tbl_devices.setCellWidget(row, COL_STATUS, w)

        # Tên máy: 2 dòng (hostname + UUID)
        w, lay = _passive_cell(QVBoxLayout, margins=(0, 0, 8, 0), spacing=1)
        cells["host"] = QLabel()
        cells["host"].setStyleSheet(f"font-size: 12px; font-weight: 700; color: {ui.TEXT}; background: transparent;")
        cells["uuid"] = QLabel()
        cells["uuid"].setStyleSheet(
            f"font-family: '{ui.MONO_FAMILY}'; font-size: 11px; color: {ui.MUTED}; background: transparent;"
        )
        lay.addWidget(cells["host"])
        lay.addWidget(cells["uuid"])
        self.tbl_devices.setCellWidget(row, COL_NAME, w)

        # Chính sách: các chip đếm số luật
        w, lay = _passive_cell()
        cells["policy_box"] = lay
        self.tbl_devices.setCellWidget(row, COL_POLICY, w)
        cells["policy_key"] = None

        # Thao tác: 2 nút
        action_widget = QWidget()
        action_widget.setStyleSheet("background: transparent;")
        action_layout = QHBoxLayout(action_widget)
        action_layout.setContentsMargins(8, 0, 8, 2)
        action_layout.setSpacing(8)
        action_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)

        btn_view = QPushButton("Chi tiết")
        btn_view.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_view.setFixedHeight(28)
        btn_view.setMinimumWidth(74)
        btn_view.setStyleSheet(ui.button_secondary(padding="4px 12px"))
        btn_view.clicked.connect(lambda checked, uid=uuid_val: self.machine_selected.emit(uid))
        action_layout.addWidget(btn_view)

        btn_protect = QPushButton("Chặn / QoS")
        btn_protect.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_protect.setFixedHeight(28)
        btn_protect.setMinimumWidth(100)
        btn_protect.setStyleSheet(ui.button_primary(padding="4px 12px"))
        btn_protect.clicked.connect(lambda checked, uid=uuid_val: self.machine_protect_requested.emit(uid))
        action_layout.addWidget(btn_protect)
        self.tbl_devices.setCellWidget(row, COL_ACTION, action_widget)
        return cells

    def _set_policy_chips(self, cells: Dict[str, Any], num_block: int, num_throttle: int, num_local: int = 0):
        key = (num_block, num_throttle, num_local)
        if cells.get("policy_key") == key:
            return
        cells["policy_key"] = key
        lay: QHBoxLayout = cells["policy_box"]
        while lay.count():
            child = lay.takeAt(0)
            if child.widget():
                child.widget().hide()
                child.widget().setParent(None)
                child.widget().deleteLater()
        if num_block > 0:
            lay.addWidget(_chip(f"{num_block} Chặn", "danger"))
        if num_throttle > 0:
            lay.addWidget(_chip(f"{num_throttle} Giới hạn", "warning"))
        if num_local > 0:
            local_chip = _chip(f"{num_local} Cục bộ", "neutral")
            local_chip.setToolTip("Chính sách do người dùng máy con tự đặt (Local Self-Protect)")
            lay.addWidget(local_chip)
        if num_block == 0 and num_throttle == 0 and num_local == 0:
            lbl = QLabel("Bình thường")
            lbl.setStyleSheet(f"font-size: 12px; color: {ui.MUTED}; background: transparent;")
            lay.addWidget(lbl)

    def _render_table(self, devices: List[Any]):
        """Render danh sách máy con vào bảng giao diện (hỗ trợ cập nhật tại chỗ In-place tốc độ cao)."""
        new_uuids = [getattr(d, 'device_uuid', '') for d in devices]
        structure_changed = (new_uuids != self._rendered_uuids) or (self.tbl_devices.rowCount() != len(devices))

        if structure_changed:
            self.tbl_devices.clearContents()
            self.tbl_devices.setRowCount(len(devices))
            self._rendered_uuids = new_uuids
            self._row_cells = []

        transparent = QtGui.QColor(0, 0, 0, 0)

        for row, dev in enumerate(devices):
            uuid_val = getattr(dev, 'device_uuid', '')
            status = getattr(dev, 'status', 'offline')
            hostname = getattr(dev, 'hostname', 'Unknown')
            ip = getattr(dev, 'ip_address', '127.0.0.1')
            os_info = getattr(dev, 'os_info', 'Windows')
            down_kbps = getattr(dev, 'current_down_kbps', 0.0)
            up_kbps = getattr(dev, 'current_up_kbps', 0.0)
            applied = getattr(dev, 'applied_policies', {})
            is_online = status == "online"

            if structure_changed:
                self.tbl_devices.setRowHeight(row, ROW_HEIGHT)
                self._row_cells.append(self._build_row_widgets(row, uuid_val))
            cells = self._row_cells[row]

            # Cột 0: Trạng thái (chữ trong item giữ cho tìm kiếm / kiểm thử, hiển thị bằng chip)
            status_item = self._make_item(row, COL_STATUS)
            status_item.setText("● ONLINE" if is_online else "○ OFFLINE")
            status_item.setForeground(transparent)
            chip: QLabel = cells["status_chip"]
            chip.setText("Online" if is_online else "Offline")
            chip.setStyleSheet(ui.status_chip("success" if is_online else "neutral"))

            # Cột 1: Tên máy & UUID
            name_item = self._make_item(row, COL_NAME)
            name_item.setText(f"{hostname}  {uuid_val[:8]}")
            name_item.setForeground(transparent)
            name_item.setToolTip(f"UUID: {uuid_val}")
            name_item.setData(QtCore.Qt.ItemDataRole.UserRole, uuid_val)
            cells["host"].setText(hostname)
            cells["host"].setStyleSheet(
                f"font-size: 12px; font-weight: 700; color: {ui.TEXT if is_online else ui.TEXT_2}; background: transparent;"
            )
            cells["uuid"].setText(uuid_val[:13] if len(uuid_val) > 13 else uuid_val)

            # Cột 2: IP
            ip_item = self._make_item(row, COL_IP)
            ip_item.setFont(QtGui.QFont(ui.MONO_FAMILY, 9))
            ip_item.setForeground(QtGui.QColor(ui.TEXT if is_online else ui.MUTED))
            ip_item.setText(ip or "N/A")

            # Cột 3: Hệ điều hành
            os_item = self._make_item(row, COL_OS)
            os_item.setForeground(QtGui.QColor(ui.TEXT_2 if is_online else ui.MUTED))
            os_item.setText(os_info)

            # Cột 4 & 5: Tốc độ
            for col, val in ((COL_DOWN, down_kbps), (COL_UP, up_kbps)):
                sp_item = self._make_item(row, col)
                sp_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                sp_item.setText(self._format_speed(val))
                active = is_online and val > 0
                sp_item.setForeground(QtGui.QColor(ui.TEXT if active else ui.FAINT))
                sp_item.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold if active else QtGui.QFont.Weight.Normal))

            # Cột 6: Chính sách
            all_applied = [p for p in applied.values() if p.get('status') != 'FAILED'] if applied else []
            # Lệnh do Admin áp đặt được đếm theo loại; lệnh máy con tự đặt (LOCAL) đếm riêng
            active_applied = [p for p in all_applied if p.get('source', 'ADMIN') != 'LOCAL']
            num_local = len(all_applied) - len(active_applied)
            num_block = sum(1 for p in active_applied if p.get('action') == 'BLOCK_APP')
            num_throttle = sum(1 for p in active_applied if p.get('action') == 'THROTTLE_SET')
            policy_item = self._make_item(row, COL_POLICY)
            if all_applied:
                parts = []
                if num_block > 0:
                    parts.append(f"{num_block} Chặn")
                if num_throttle > 0:
                    parts.append(f"{num_throttle} Giới hạn")
                if num_local > 0:
                    parts.append(f"{num_local} Cục bộ")
                policy_item.setText(", ".join(parts) or f"{len(all_applied)} chính sách")
            else:
                policy_item.setText("Bình thường")
            policy_item.setForeground(transparent)
            self._set_policy_chips(cells, num_block, num_throttle, num_local)

    def _on_table_row_double_clicked(self, row: int, col: int):
        """Khi double click vào dòng nào đó thì mở ngay máy đó."""
        item = self.tbl_devices.item(row, COL_NAME)
        if item:
            uuid_val = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if uuid_val:
                self.machine_selected.emit(uuid_val)
