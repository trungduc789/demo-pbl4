"""
Cửa sổ Quản lý & Trạng thái Máy Con (Client Status & Configuration Window - Presentation Layer):
- Tab 1: Giám sát lưu lượng trực tiếp (Đồ thị sóng 60s, Thẻ tốc độ Rx/Tx, CPU/RAM, Top tiến trình kèm nút Tự vệ cục bộ).
- Tab 2: Chính sách an ninh 2 lớp (Admin Enforced & Local Self-Protect) + Nhật ký kiểm toán (Audit Log).
- Tab 3: Chẩn đoán kết nối mạng & đo độ trễ tới Admin Server và Internet Gateway.
- Tab 4: Cấu hình kết nối Server & Thông tin định danh phần cứng máy con.
Phong cách: nền xám nhạt, nội dung đặt trong các thẻ trắng có bóng đổ nhẹ để tạo chiều sâu;
chỉ dùng chữ, màu trạng thái và icon thật của ứng dụng, không dùng emoji trang trí.
"""

import os
import sys
import time
from typing import Optional, List, Dict, Any
from PyQt6 import QtCore, QtGui
from PyQt6.QtWidgets import (
    QWidget, QMainWindow, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QLineEdit, QSpinBox, QCheckBox, QTableWidget, QTableWidgetItem,
    QTabWidget, QHeaderView, QFrame, QMessageBox, QApplication, QTextEdit,
    QProgressBar, QInputDialog, QAbstractItemView, QGraphicsDropShadowEffect
)


from application.traffic_analytics import format_bytes, format_speed
from presentation import ui_theme as ui
from presentation.widgets.sparkline_widget import TrafficSparklineWidget
from presentation.widgets.process_workers import ProcessIconManager


def get_client_config_path() -> str:
    """Xác định đường dẫn tệp client_config.json linh hoạt theo môi trường thực thi."""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "config", "client_config.json")


CONFIG_PATH = get_client_config_path()

# Màu riêng của cửa sổ Client
WINDOW_BG = "#F1F5F9"      # nền xám nhạt phía sau các thẻ
DOWN_COLOR = "#D97706"     # tải xuống (trùng màu đường sóng)
UP_COLOR = "#E11D48"       # tải lên
RAM_COLOR = "#7C3AED"


# =============================================================================
# CÁC HÀM DỰNG KHỐI GIAO DIỆN DÙNG CHUNG
# =============================================================================
def _add_shadow(widget: QWidget, blur: int = 22, dy: int = 3, alpha: int = 22):
    """Bóng đổ mềm phía dưới thẻ để tạo cảm giác nổi khỏi nền."""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QtGui.QColor(15, 23, 42, alpha))
    widget.setGraphicsEffect(eff)


def _card(name: str, shadow: bool = True) -> QFrame:
    card = QFrame()
    card.setObjectName(name)
    card.setStyleSheet(f"QFrame#{name} {{ background-color: {ui.SURFACE}; border: 1px solid {ui.BORDER}; border-radius: 12px; }}")
    if shadow:
        _add_shadow(card)
    return card


def _section_header(title: str, subtitle: str = "") -> QWidget:
    box = QWidget()
    box.setStyleSheet("background: transparent; border: none;")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(1)
    t = QLabel(title)
    t.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {ui.TEXT};")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setStyleSheet(f"font-size: 11px; color: {ui.MUTED};")
        lay.addWidget(s)
    return box


def _legend_dot(color: str, text: str) -> QWidget:
    w = QWidget()
    w.setStyleSheet("background: transparent; border: none;")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    dot = QFrame()
    dot.setFixedSize(10, 3)
    dot.setStyleSheet(f"background-color: {color}; border: none; border-radius: 1px;")
    lbl = QLabel(text)
    lbl.setStyleSheet(f"font-size: 11px; color: {ui.TEXT_2}; font-weight: 600;")
    lay.addWidget(dot)
    lay.addWidget(lbl)
    return w


def _style_table(tbl: QTableWidget, row_h: int = 36):
    """Bảng phẳng đặt bên trong thẻ: không viền ngoài, tiêu đề nền nhạt, kẻ dòng mảnh."""
    tbl.verticalHeader().setVisible(False)
    tbl.verticalHeader().setDefaultSectionSize(row_h)
    tbl.setShowGrid(False)
    tbl.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
    tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    tbl.setIconSize(QtCore.QSize(18, 18))
    tbl.setWordWrap(False)
    tbl.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
    tbl.horizontalHeader().setHighlightSections(False)
    tbl.horizontalHeader().setDefaultAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
    tbl.setStyleSheet(f"""
        QTableWidget {{
            background-color: {ui.SURFACE}; border: none; border-top: 1px solid {ui.BORDER};
            border-bottom-left-radius: 12px; border-bottom-right-radius: 12px;
            gridline-color: transparent; font-size: 12px; color: {ui.TEXT}; outline: none;
        }}
        QHeaderView::section {{
            background-color: {ui.SUBTLE}; color: {ui.TEXT_2}; font-size: 11px; font-weight: 600;
            border: none; border-bottom: 1px solid {ui.BORDER}; padding: 7px 10px;
        }}
        QTableWidget::item {{ border-bottom: 1px solid {ui.DIVIDER}; padding: 0px 10px; }}
        QTableWidget::item:selected {{ background-color: {ui.PRIMARY_SOFT}; color: {ui.TEXT}; }}
    """)


def _table_card(name: str, title: str, subtitle: str, table: QTableWidget,
                actions: Optional[List[QWidget]] = None) -> QFrame:
    """Thẻ chứa tiêu đề + nút thao tác + bảng (bảng tràn sát mép thẻ)."""
    card = _card(name, shadow=False)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(1, 1, 1, 1)
    lay.setSpacing(0)
    head = QWidget()
    head.setStyleSheet("background: transparent; border: none;")
    hl = QHBoxLayout(head)
    hl.setContentsMargins(16, 12, 14, 12)
    hl.setSpacing(8)
    hl.addWidget(_section_header(title, subtitle))
    hl.addStretch()
    for a in actions or []:
        hl.addWidget(a)
    lay.addWidget(head)
    lay.addWidget(table, stretch=1)
    return card


def _small_button(text: str, style: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setFixedHeight(28)
    btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    btn.setStyleSheet(style)
    return btn


def _cell_chip_button(btn: QPushButton) -> QWidget:
    box = QWidget()
    box.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(8, 0, 8, 0)
    lay.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
    lay.addWidget(btn)
    return box


def _chip_button_style(fg: str, bg: str, hover: str, border: str = "transparent") -> str:
    return f"""
        QPushButton {{
            background-color: {bg}; color: {fg}; font-size: 11px; font-weight: 600;
            border: 1px solid {border}; border-radius: 6px; padding: 2px 10px;
        }}
        QPushButton:hover {{ background-color: {hover}; }}
    """


# =============================================================================
# CỬA SỔ CHÍNH: CLIENT STATUS WINDOW (4 TABS + 2-TIER SECURITY CONTROL)
# =============================================================================
class ClientStatusWindow(QMainWindow):
    """Cửa sổ điều khiển và giám sát trung tâm của Agent máy con."""

    def __init__(self, agent_service, parent=None):
        super().__init__(parent)
        self.agent = agent_service
        self.icon_manager = ProcessIconManager()
        self._live_row_order: List[str] = []
        self._live_row_map: Dict[str, int] = {}
        self._live_action_buttons: Dict[str, QPushButton] = {}
        self._last_policies_snapshot: Optional[List[tuple]] = None
        self._last_conn_state: Optional[bool] = None
        self._exe_by_pid: Dict[int, str] = {}
        self._pid_by_name: Dict[str, int] = {}

        self._init_ui()

        # Timer định kỳ cập nhật trạng thái giao diện (chu kỳ 1 giây)
        self.refresh_timer = QtCore.QTimer(self)
        self.refresh_timer.setInterval(1000)
        self.refresh_timer.timeout.connect(self._refresh_ui)
        self.refresh_timer.start()

    def _init_ui(self):
        self.setWindowTitle("Client Agent - Network Monitor & Protect")
        self.resize(920, 740)
        self.setMinimumSize(780, 620)
        self.setStyleSheet(f"""
            QMainWindow {{ background-color: {WINDOW_BG}; }}
            QWidget {{
                color: {ui.TEXT};
                font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
            }}
            QWidget#clientCentral, QWidget#tabPage {{ background-color: {WINDOW_BG}; }}
            QLabel, QCheckBox {{ border: none; background: transparent; padding: 0px; }}
            QTabWidget::pane {{ border: none; background: transparent; top: 0px; }}
            QTabBar {{ background: transparent; }}
            QTabBar::tab {{
                background: transparent; color: {ui.TEXT_2}; padding: 7px 16px; margin-right: 4px;
                font-size: 12px; font-weight: 600; border: 1px solid transparent; border-radius: 8px;
            }}
            QTabBar::tab:hover {{ color: {ui.TEXT}; background-color: #E2E8F0; }}
            QTabBar::tab:selected {{
                background-color: {ui.SURFACE}; color: {ui.PRIMARY}; font-weight: 700; border: 1px solid {ui.BORDER};
            }}
            QPushButton {{
                background-color: {ui.PRIMARY}; color: #FFFFFF; font-size: 12px; font-weight: 600;
                border-radius: 6px; padding: 6px 16px; border: none;
            }}
            QPushButton:hover {{ background-color: {ui.PRIMARY_HOVER}; }}
            QPushButton:disabled {{ background-color: {ui.FAINT}; color: #F8FAFC; }}
            QLineEdit, QSpinBox {{
                background-color: {ui.SURFACE}; border: 1px solid {ui.FAINT}; border-radius: 6px;
                padding: 5px 10px; font-size: 12px; color: {ui.TEXT};
            }}
            QLineEdit:focus, QSpinBox:focus {{ border-color: {ui.PRIMARY}; }}
        """ + ui.check_box() + ui.GLOBAL_EXTRAS)

        central = QWidget()
        central.setObjectName("clientCentral")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(14)

        # 1. Thẻ tiêu đề: tên Agent, phiên bản, định danh máy và trạng thái kết nối
        header_card = _card("headerCard")
        header = QHBoxLayout(header_card)
        header.setContentsMargins(18, 14, 18, 14)
        header.setSpacing(12)

        accent = QFrame()
        accent.setFixedSize(4, 36)
        accent.setStyleSheet(f"background-color: {ui.PRIMARY}; border: none; border-radius: 2px;")
        header.addWidget(accent)

        header_left = QVBoxLayout()
        header_left.setSpacing(3)
        title_box = QHBoxLayout()
        title_box.setSpacing(8)
        lbl_title = QLabel("Client Network Agent")
        lbl_title.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {ui.TEXT};")
        lbl_ver = QLabel(f"v{self.agent.registration_data.agent_version}")
        lbl_ver.setStyleSheet(
            f"background-color: {ui.PRIMARY_SOFT}; color: {ui.PRIMARY_HOVER}; font-size: 11px; "
            f"font-weight: 700; padding: 2px 7px; border-radius: 4px;"
        )
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_ver)
        title_box.addStretch()
        header_left.addLayout(title_box)

        reg = self.agent.registration_data
        lbl_ident = QLabel(f"{reg.hostname}   ·   {reg.ip_address or 'LAN'}   ·   UUID {reg.device_uuid[:8]}")
        lbl_ident.setStyleSheet(f"font-size: 11px; color: {ui.TEXT_2};")
        header_left.addWidget(lbl_ident)
        header.addLayout(header_left)
        header.addStretch()

        conn_box = QVBoxLayout()
        conn_box.setSpacing(3)
        conn_cap = QLabel("ADMIN SERVER")
        conn_cap.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {ui.MUTED}; letter-spacing: 0.6px;")
        conn_cap.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        self.lbl_conn_badge = QLabel("Đang kết nối...")
        self.lbl_conn_badge.setStyleSheet(self._conn_badge_style(False))
        conn_box.addWidget(conn_cap)
        conn_box.addWidget(self.lbl_conn_badge, alignment=QtCore.Qt.AlignmentFlag.AlignRight)
        header.addLayout(conn_box)
        layout.addWidget(header_card)

        # 2. Tab Widget (4 Tabs)
        self.tab_widget = QTabWidget()
        self.tab_widget.addTab(self._create_live_tab(), "Giám sát trực tiếp")
        self.tab_widget.addTab(self._create_policy_tab(), "Chính sách && Nhật ký")
        self.tab_widget.addTab(self._create_diagnostics_tab(), "Chẩn đoán mạng")
        self.tab_widget.addTab(self._create_settings_tab(), "Cấu hình && Thiết bị")
        layout.addWidget(self.tab_widget)

        self.setCentralWidget(central)

    @staticmethod
    def _conn_badge_style(connected: bool) -> str:
        if connected:
            fg, bg, br = ui.SUCCESS, ui.SUCCESS_SOFT, "#BBF7D0"
        else:
            fg, bg, br = ui.TEXT_2, ui.DIVIDER, ui.BORDER
        return (
            f"background-color: {bg}; color: {fg}; font-size: 11px; font-weight: 700; "
            f"padding: 5px 12px; border-radius: 6px; border: 1px solid {br};"
        )

    @staticmethod
    def _new_tab_page() -> (QWidget, QVBoxLayout):
        tab = QWidget()
        tab.setObjectName("tabPage")
        l = QVBoxLayout(tab)
        l.setContentsMargins(2, 14, 2, 4)
        l.setSpacing(14)
        return tab, l

    # =========================================================================
    # TAB 1: GIÁM SÁT TRỰC TIẾP (LIVE MONITOR - DEFAULT TAB)
    # =========================================================================
    def _create_live_tab(self) -> QWidget:
        tab, l = self._new_tab_page()

        # Hàng 1: 2 thẻ tốc độ + thẻ tài nguyên hệ thống
        top_row = QHBoxLayout()
        top_row.setSpacing(14)
        self.card_down = self._create_metric_card("Tốc độ tải xuống", "0 B/s", DOWN_COLOR, "Rx")
        self.card_up = self._create_metric_card("Tốc độ tải lên", "0 B/s", UP_COLOR, "Tx")
        self.lbl_total_down = self.card_down.lbl_caption
        self.lbl_total_up = self.card_up.lbl_caption
        top_row.addWidget(self.card_down, stretch=1)
        top_row.addWidget(self.card_up, stretch=1)

        metrics_frame = _card("metricsFrame")
        ml = QVBoxLayout(metrics_frame)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(6)
        ml.addStretch()
        self.lbl_cpu, self.bar_cpu = self._add_resource_meter(ml, "CPU", ui.PRIMARY)
        ml.addSpacing(4)
        self.lbl_ram, self.bar_ram = self._add_resource_meter(ml, "RAM hệ thống", RAM_COLOR)
        ml.addStretch()
        top_row.addWidget(metrics_frame, stretch=1)
        l.addLayout(top_row)

        # Hàng 2: Đồ thị sóng 60 giây
        spark_frame = _card("sparkFrame")
        sl = QVBoxLayout(spark_frame)
        sl.setContentsMargins(16, 12, 16, 10)
        sl.setSpacing(6)
        sl_header = QHBoxLayout()
        sl_header.addWidget(_section_header("Diễn biến lưu lượng 60 giây"))
        sl_header.addStretch()
        sl_header.addWidget(_legend_dot(DOWN_COLOR, "Tải xuống"))
        sl_header.addSpacing(10)
        sl_header.addWidget(_legend_dot(UP_COLOR, "Tải lên"))
        sl.addLayout(sl_header)
        self.sparkline = TrafficSparklineWidget(max_points=60)
        sl.addWidget(self.sparkline)
        l.addWidget(spark_frame)

        # Hàng 3: Bảng tiến trình
        self.tbl_live_procs = QTableWidget()
        self.tbl_live_procs.setColumnCount(5)
        self.tbl_live_procs.setHorizontalHeaderLabels([
            "Ứng dụng", "PID", "Tải xuống (Rx)", "Tải lên (Tx)", "Tự vệ / Trạng thái"
        ])
        _style_table(self.tbl_live_procs, row_h=38)
        header = self.tbl_live_procs.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, wdt in ((1, 70), (2, 120), (3, 120), (4, 170)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.tbl_live_procs.setColumnWidth(col, wdt)
        for col in (2, 3):
            self.tbl_live_procs.horizontalHeaderItem(col).setTextAlignment(
                QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
            )
        procs_card = _table_card(
            "procsCard", "Tiến trình đang dùng băng thông",
            "Bấm nút ở cột cuối để tự chặn nhanh một ứng dụng trên máy này", self.tbl_live_procs,
        )
        l.addWidget(procs_card, stretch=1)
        return tab

    def _create_metric_card(self, title: str, value: str, color: str, tag: str = "") -> QFrame:
        """Thẻ tốc độ: nhãn + vạch màu, giá trị lớn, dòng tổng tích lũy bên dưới."""
        card = _card("metricCard")
        l = QVBoxLayout(card)
        l.setContentsMargins(16, 14, 16, 14)
        l.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        bar = QFrame()
        bar.setFixedSize(3, 12)
        bar.setStyleSheet(f"background-color: {color}; border: none; border-radius: 1px;")
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT_2};")
        top.addWidget(bar)
        top.addWidget(lbl_t)
        top.addStretch()
        if tag:
            lbl_tag = QLabel(tag)
            lbl_tag.setStyleSheet(
                f"font-size: 10px; font-weight: 700; color: {color}; background-color: {ui.SUBTLE}; "
                f"border: 1px solid {ui.BORDER}; border-radius: 4px; padding: 1px 6px;"
            )
            top.addWidget(lbl_tag)
        l.addLayout(top)

        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(f"font-size: 24px; font-weight: 800; color: {ui.TEXT};")
        l.addWidget(lbl_v)

        lbl_c = QLabel("Tổng: 0 B")
        lbl_c.setStyleSheet(f"font-size: 11px; color: {ui.MUTED};")
        l.addWidget(lbl_c)

        card.lbl_val = lbl_v
        card.lbl_caption = lbl_c
        return card

    @staticmethod
    def _add_resource_meter(parent_layout: QVBoxLayout, title: str, color: str):
        row = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT_2};")
        lbl_v = QLabel("0.0%")
        lbl_v.setStyleSheet(f"font-size: 15px; font-weight: 800; color: {ui.TEXT};")
        row.addWidget(lbl_t)
        row.addStretch()
        row.addWidget(lbl_v)
        parent_layout.addLayout(row)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setStyleSheet(f"""
            QProgressBar {{ background-color: {ui.DIVIDER}; border-radius: 3px; border: none; }}
            QProgressBar::chunk {{ background-color: {color}; border-radius: 3px; }}
        """)
        parent_layout.addWidget(bar)
        return lbl_v, bar

    # =========================================================================
    # TAB 2: CHÍNH SÁCH AN NINH 2 LỚP & NHẬT KÝ (2-TIER SECURITY & AUDIT)
    # =========================================================================
    def _create_policy_tab(self) -> QWidget:
        tab, l = self._new_tab_page()

        # Giải thích ngắn về 2 lớp chính sách
        info = QFrame()
        info.setObjectName("policyInfo")
        info.setStyleSheet(
            f"QFrame#policyInfo {{ background-color: {ui.PRIMARY_SOFT}; border: 1px solid #BFDBFE; border-radius: 10px; }}"
        )
        il = QHBoxLayout(info)
        il.setContentsMargins(14, 10, 14, 10)
        il.setSpacing(10)
        bar = QFrame()
        bar.setFixedSize(3, 30)
        bar.setStyleSheet(f"background-color: {ui.PRIMARY}; border: none; border-radius: 1px;")
        il.addWidget(bar)
        lbl_info = QLabel(
            "<b>Chính sách 2 lớp.</b> Lệnh từ <b>Admin</b> được khóa, máy con không tự gỡ được. "
            "Lệnh <b>Cục bộ</b> do người dùng máy này tự đặt và có thể gỡ bất cứ lúc nào."
        )
        lbl_info.setWordWrap(True)
        lbl_info.setStyleSheet("font-size: 12px; color: #1E3A8A;")
        il.addWidget(lbl_info, stretch=1)
        l.addWidget(info)

        # Nút tự vệ cục bộ
        self.btn_local_block = _small_button("Tự chặn ứng dụng", ui.button_danger_outline(padding="4px 12px"))
        self.btn_local_block.clicked.connect(self._on_prompt_local_block)
        self.btn_local_qos = _small_button(
            "Tự giới hạn (QoS)",
            _chip_button_style(ui.WARNING, ui.SURFACE, ui.WARNING_SOFT, border="#FDE68A").replace("11px", "12px").replace("2px 10px", "4px 12px"),
        )
        self.btn_local_qos.clicked.connect(self._on_prompt_local_qos)
        self.btn_clear_local = _small_button("Gỡ lệnh cục bộ", ui.button_secondary(padding="4px 12px"))
        self.btn_clear_local.clicked.connect(self._on_clear_all_local_policies)

        # Bảng chính sách 6 cột phân biệt rõ Nguồn Cấp & Quyền Gỡ Bỏ
        self.tbl_policies = QTableWidget()
        self.tbl_policies.setColumnCount(6)
        self.tbl_policies.setHorizontalHeaderLabels([
            "Ứng dụng", "Nguồn cấp", "Hành động", "Hạn mức", "Thời điểm", "Thao tác"
        ])
        _style_table(self.tbl_policies, row_h=40)
        pol_header = self.tbl_policies.horizontalHeader()
        pol_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, wdt in ((1, 100), (2, 150), (3, 90), (4, 85), (5, 150)):
            pol_header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.tbl_policies.setColumnWidth(col, wdt)
        l.addWidget(_table_card(
            "policiesCard", "Chính sách đang thực thi trên máy này", "",
            self.tbl_policies, actions=[self.btn_local_block, self.btn_local_qos, self.btn_clear_local],
        ), stretch=1)

        # Nhật ký kiểm toán
        self.tbl_audit = QTableWidget()
        self.tbl_audit.setColumnCount(5)
        self.tbl_audit.setHorizontalHeaderLabels([
            "Thời điểm", "Nguồn gửi", "Lệnh / Thao tác", "Đối tượng", "Chi tiết tác động"
        ])
        _style_table(self.tbl_audit, row_h=34)
        ah = self.tbl_audit.horizontalHeader()
        ah.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, wdt in ((0, 90), (1, 110), (2, 115), (3, 140)):
            ah.resizeSection(col, wdt)
        ah.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        l.addWidget(_table_card(
            "auditCard", "Nhật ký kiểm toán", "Các lệnh từ Admin Server và thao tác tự vệ trên máy này",
            self.tbl_audit,
        ), stretch=1)
        return tab

    # =========================================================================
    # XỬ LÝ TỰ VỆ CỤC BỘ (LOCAL SELF-PROTECTION HANDLERS)
    # =========================================================================
    def _get_candidate_app_names(self) -> List[str]:
        """Lấy danh sách tên các tiến trình đang hoạt động để gợi ý cho người dùng chọn."""
        names = []
        for p in getattr(self.agent, "latest_top_procs", []):
            n = str(getattr(p, "name", "")).strip()
            if n and n not in names:
                names.append(n)
        for n in ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "discord.exe", "steam.exe", "Zalo.exe"]:
            if n not in names:
                names.append(n)
        return names

    def _on_prompt_local_block(self):
        """Hộp thoại cho phép người dùng máy con tự chặn một ứng dụng cục bộ."""
        candidates = self._get_candidate_app_names()
        app_name, ok = QInputDialog.getItem(
            self,
            "Tự Chặn Ứng Dụng Cục Bộ",
            "Chọn hoặc nhập tên tiến trình (.exe) muốn chặn trên máy này:",
            candidates,
            0,
            True,
        )
        if not ok or not app_name.strip():
            return
        self._execute_local_block(app_name.strip())

    def _on_prompt_local_qos(self):
        """Hộp thoại cho phép người dùng máy con tự giới hạn băng thông (QoS) cục bộ."""
        candidates = self._get_candidate_app_names()
        app_name, ok = QInputDialog.getItem(
            self,
            "Tự Giới Hạn Băng Thông (QoS)",
            "Chọn hoặc nhập tên tiến trình (.exe) cần giới hạn tốc độ:",
            candidates,
            0,
            True,
        )
        if not ok or not app_name.strip():
            return
        app_name = app_name.strip()

        if hasattr(self.agent, "is_locked_by_admin") and self.agent.is_locked_by_admin(app_name):
            QMessageBox.warning(
                self,
                "Bị khóa bởi Admin Server",
                f"Ứng dụng '{app_name}' đang chịu chính sách bắt buộc từ Admin Server.\n"
                "Máy con không được phép thay đổi hoặc ghi đè chính sách của Quản trị viên!",
            )
            return

        limit_kbps, ok_lim = QInputDialog.getDouble(
            self,
            "Nhập Hạn Mức Tốc Độ",
            f"Nhập mức trần băng thông tối đa cho '{app_name}' (KB/s):",
            150.0,
            1.0,
            102400.0,
            1,
        )
        if not ok_lim:
            return

        if hasattr(self.agent, "apply_local_policy"):
            ok_exec, msg = self.agent.apply_local_policy(app_name, action="THROTTLE", limit_kbps=limit_kbps)
            if not ok_exec:
                QMessageBox.warning(self, "Không Thể Áp Dụng", msg)
            self._last_policies_snapshot = None
            self._refresh_ui()

    def _execute_local_block(self, app_name: str):
        """Thực thi chặn cục bộ cho `app_name`."""
        if not hasattr(self.agent, "apply_local_policy"):
            return
        ok, msg = self.agent.apply_local_policy(app_name, action="BLOCK")
        if not ok:
            QMessageBox.warning(self, "Không Thể Chặn", msg)
        self._last_policies_snapshot = None
        self._refresh_ui()

    def _execute_local_unblock(self, app_name: str):
        """Thực thi gỡ bỏ chính sách cục bộ (hoặc báo lỗi nếu bị Admin khóa)."""
        if not hasattr(self.agent, "remove_local_policy"):
            return
        ok, msg = self.agent.remove_local_policy(app_name)
        if not ok:
            QMessageBox.warning(self, "Bị khóa bởi Admin Server", msg)
        self._last_policies_snapshot = None
        self._refresh_ui()

    def _on_clear_all_local_policies(self):
        """Gỡ toàn bộ các lệnh cục bộ, giữ nguyên các lệnh của Admin."""
        if not hasattr(self.agent, "clear_all_local_policies"):
            return
        removed, kept_admin = self.agent.clear_all_local_policies()
        self._last_policies_snapshot = None
        self._refresh_ui()
        if kept_admin > 0:
            QMessageBox.information(
                self,
                "Đã Gỡ Chính Sách Cục Bộ",
                f"Đã gỡ {removed} chính sách cục bộ.\n"
                f"Giữ nguyên {kept_admin} chính sách bắt buộc từ Admin Server.",
            )

    def _on_live_proc_action_clicked(self, app_name: str):
        """Xử lý khi người dùng bấm nút hành động ngay trên bảng Tiến trình (Tab 1)."""
        pol = self.agent.get_policy_for_app(app_name) if hasattr(self.agent, "get_policy_for_app") else None
        if pol:
            # Với lệnh của Admin, remove_local_policy tự ghi nhận DENIED vào Audit Log và trả về cảnh báo
            self._execute_local_unblock(app_name)
        else:
            self._execute_local_block(app_name)

    # =========================================================================
    # TAB 3: CHẨN ĐOÁN MẠNG & PING (NETWORK DIAGNOSTICS)
    # =========================================================================
    def _create_diagnostics_tab(self) -> QWidget:
        tab, l = self._new_tab_page()

        # Hàng thẻ độ trễ + thẻ card mạng
        cards = QHBoxLayout()
        cards.setSpacing(14)
        self.card_srv_lat, self.lbl_srv_lat_val = self._create_latency_card(
            "cardSrvLat", "Độ trễ tới Admin Server", ui.SUCCESS,
            "RTT Heartbeat ↔ ACK (kết nối đang mở)",
        )
        self.card_net_lat, self.lbl_net_lat_val = self._create_latency_card(
            "cardNetLat", "Độ trễ Internet", ui.PRIMARY, "DNS 8.8.8.8:53",
        )
        cards.addWidget(self.card_srv_lat, stretch=1)
        cards.addWidget(self.card_net_lat, stretch=1)

        nic_frame = _card("nicFrame")
        nl = QVBoxLayout(nic_frame)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(6)
        nic_title = QLabel("Card mạng đang dùng")
        nic_title.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT_2};")
        nl.addWidget(nic_title)
        self.lbl_nic_name = QLabel("Tên: Đang phát hiện...")
        self.lbl_nic_speed = QLabel("Tốc độ: -- Mbps")
        self.lbl_nic_type = QLabel("Loại: --")
        self.lbl_nic_addr = QLabel("IP: --  ·  Gateway: --")
        self.lbl_nic_name.setStyleSheet(f"font-size: 15px; font-weight: 800; color: {ui.TEXT};")
        for lbl in (self.lbl_nic_speed, self.lbl_nic_type, self.lbl_nic_addr):
            lbl.setStyleSheet(f"font-size: 11px; color: {ui.MUTED};")
        nl.addWidget(self.lbl_nic_name)
        nl.addWidget(self.lbl_nic_speed)
        nl.addWidget(self.lbl_nic_type)
        nl.addWidget(self.lbl_nic_addr)
        nl.addStretch()
        cards.addWidget(nic_frame, stretch=1)
        l.addLayout(cards)

        # Nhật ký chẩn đoán dạng console tối
        diag_card = _card("diagCard", shadow=False)
        dl = QVBoxLayout(diag_card)
        dl.setContentsMargins(16, 12, 16, 16)
        dl.setSpacing(10)
        diag_header = QHBoxLayout()
        diag_header.addWidget(_section_header(
            "Kiểm tra chẩn đoán", "Driver WinDivert, ETW, kết nối tới Admin Server và Internet"
        ))
        diag_header.addStretch()
        self.btn_run_diag = QPushButton("Chạy kiểm tra ngay")
        self.btn_run_diag.setFixedHeight(32)
        self.btn_run_diag.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_run_diag.clicked.connect(self._on_run_diagnostic)
        diag_header.addWidget(self.btn_run_diag)
        dl.addLayout(diag_header)

        self.txt_diag_log = QTextEdit()
        self.txt_diag_log.setReadOnly(True)
        self.txt_diag_log.setPlaceholderText("Bấm \"Chạy kiểm tra ngay\" để bắt đầu chẩn đoán...")
        self.txt_diag_log.setStyleSheet("""
            QTextEdit {
                background-color: #0F172A;
                color: #E2E8F0;
                font-family: 'Consolas', 'Courier New', monospace;
                font-size: 12px;
                border: 1px solid #1E293B;
                border-radius: 8px;
                padding: 12px;
                selection-background-color: #334155;
            }
        """)
        dl.addWidget(self.txt_diag_log, stretch=1)
        l.addWidget(diag_card, stretch=1)

        # Cập nhật thông số card mạng ban đầu
        self._update_nic_info()
        return tab

    def _create_latency_card(self, name: str, title: str, color: str, caption: str):
        card = _card(name)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        bar = QFrame()
        bar.setFixedSize(3, 12)
        bar.setStyleSheet(f"background-color: {color}; border: none; border-radius: 1px;")
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT_2};")
        top.addWidget(bar)
        top.addWidget(lbl_t)
        top.addStretch()
        cl.addLayout(top)
        lbl_v = QLabel("-- ms")
        lbl_v.setStyleSheet(f"font-size: 24px; font-weight: 800; color: {ui.TEXT};")
        cl.addWidget(lbl_v)
        lbl_c = QLabel(caption)
        lbl_c.setStyleSheet(f"font-family: '{ui.MONO_FAMILY}'; font-size: 11px; color: {ui.MUTED};")
        cl.addWidget(lbl_c)
        return card, lbl_v

    def _update_nic_info(self):
        """Lấy thông số card mạng từ tầng nghiệp vụ."""
        try:
            if hasattr(self.agent, "get_active_nic_info"):
                nic = self.agent.get_active_nic_info()
                self.lbl_nic_name.setText(f"{nic.get('name', 'N/A')}")
                speed = nic.get("speed_mbps", 0) or 0
                speed_txt = f"{speed} Mbps" if speed > 0 else "không xác định"
                self.lbl_nic_speed.setText(f"Tốc độ liên kết: {speed_txt}")
                gateway = nic.get("gateway") or "không xác định"
                self.lbl_nic_type.setText(f"Loại: {nic.get('type', 'N/A')}")
                self.lbl_nic_addr.setText(f"IP: {nic.get('ip', '--')}  ·  Gateway: {gateway}")
        except Exception:
            pass

    def _on_run_diagnostic(self):
        """Xử lý sự kiện bấm nút chạy chẩn đoán."""
        self.btn_run_diag.setEnabled(False)
        self.btn_run_diag.setText("Đang kiểm tra...")
        self.txt_diag_log.clear()
        self.txt_diag_log.append("<div style='color: #93C5FD; font-weight: bold;'>[Bắt đầu] Đang kiểm tra hệ thống mạng và đo lường độ trễ...</div>")
        QApplication.processEvents()

        try:
            results = self.agent.run_full_diagnostics()
            self.txt_diag_log.clear()
            for line in results:
                if "✓" in line:
                    html_line = f"<div style='color: #4ADE80; margin-bottom: 4px;'>{line}</div>"
                elif "⚠" in line:
                    html_line = f"<div style='color: #FBBF24; margin-bottom: 4px;'>{line}</div>"
                elif "ℹ" in line:
                    html_line = f"<div style='color: #93C5FD; margin-bottom: 4px;'>{line}</div>"
                else:
                    html_line = f"<div style='color: #CBD5E1; margin-bottom: 4px;'>{line}</div>"
                self.txt_diag_log.append(html_line)
        except Exception as e:
            self.txt_diag_log.append(f"<div style='color: #F87171;'>Lỗi khi chạy chẩn đoán: {e}</div>")
        finally:
            self.btn_run_diag.setEnabled(True)
            self.btn_run_diag.setText("Chạy kiểm tra ngay")
            self._update_nic_info()

    # =========================================================================
    # TAB 4: CẤU HÌNH & THIẾT BỊ (SYSTEM & SETTINGS - MERGED)
    # =========================================================================
    def _create_settings_tab(self) -> QWidget:
        tab, l = self._new_tab_page()

        # Nhóm 1: Kết nối tới Admin Server
        grp_conn = _card("grpConn")
        cl = QVBoxLayout(grp_conn)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(12)
        cl.addWidget(_section_header("Kết nối máy chủ quản trị", "Địa chỉ Admin Server mà Agent sẽ tự động kết nối tới"))

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(4)
        lbl_ip = QLabel("Địa chỉ IP Server")
        lbl_ip.setStyleSheet(ui.field_label())
        self.txt_server_ip = QLineEdit(self.agent.server_host)
        self.txt_server_ip.setFixedHeight(32)
        lbl_port = QLabel("Cổng TCP")
        lbl_port.setStyleSheet(ui.field_label())
        self.spin_port = QSpinBox()
        self.spin_port.setRange(1, 65535)
        self.spin_port.setValue(self.agent.server_port)
        self.spin_port.setFixedHeight(32)
        self.spin_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        form.addWidget(lbl_ip, 0, 0)
        form.addWidget(lbl_port, 0, 1)
        form.addWidget(self.txt_server_ip, 1, 0)
        form.addWidget(self.spin_port, 1, 1)
        form.setColumnStretch(0, 3)
        form.setColumnStretch(1, 1)
        cl.addLayout(form)

        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet(f"background-color: {ui.DIVIDER}; border: none;")
        cl.addWidget(div)

        self.chk_toast = QCheckBox("Hiện thông báo góc màn hình khi Admin áp dụng chính sách")
        self.chk_toast.setChecked(getattr(self.agent, "show_toast_notifications", True))
        cl.addWidget(self.chk_toast)

        self.chk_autostart = QCheckBox("Tự khởi động cùng Windows (chạy ngầm dưới khay hệ thống)")
        autostart_fn = getattr(self.agent, "is_windows_autostart", None)
        self.chk_autostart.setChecked(bool(autostart_fn()) if callable(autostart_fn) else False)
        cl.addWidget(self.chk_autostart)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_save = QPushButton("Lưu cấu hình && kết nối lại")
        btn_save.setFixedHeight(34)
        btn_save.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._on_save_settings)
        btn_row.addWidget(btn_save)
        cl.addLayout(btn_row)
        l.addWidget(grp_conn)

        # Nhóm 2: Định danh thiết bị (lưới 2 cột)
        grp_dev = _card("grpDev")
        dl = QVBoxLayout(grp_dev)
        dl.setContentsMargins(18, 16, 18, 16)
        dl.setSpacing(12)

        dev_head = QHBoxLayout()
        dev_head.addWidget(_section_header("Thông tin định danh thiết bị", "Thông tin Agent gửi lên Admin Server khi đăng ký"))
        dev_head.addStretch()
        reg = self.agent.registration_data
        btn_copy = _small_button("Sao chép Device UUID", ui.button_secondary(padding="4px 12px"))
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(reg.device_uuid))
        dev_head.addWidget(btn_copy)
        dl.addLayout(dev_head)

        specs = [
            ("Tên máy (Hostname)", reg.hostname, False),
            ("Hệ điều hành", f"{reg.os_name} {reg.os_version}", False),
            ("Địa chỉ IP LAN", reg.ip_address, True),
            ("Địa chỉ MAC", reg.mac_address, True),
            ("Device UUID", reg.device_uuid, True),
            ("Phiên bản Agent", reg.agent_version, False),
        ]
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(12)
        for i, (label_text, val_text, mono) in enumerate(specs):
            cell = QVBoxLayout()
            cell.setSpacing(2)
            lbl_k = QLabel(label_text)
            lbl_k.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {ui.MUTED};")
            lbl_v = QLabel(val_text or "—")
            lbl_v.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            family = f"font-family: '{ui.MONO_FAMILY}';" if mono else ""
            lbl_v.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT}; {family}")
            cell.addWidget(lbl_k)
            cell.addWidget(lbl_v)
            grid.addLayout(cell, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        dl.addLayout(grid)
        l.addWidget(grp_dev)
        l.addStretch()
        return tab

    def _on_save_settings(self):
        """Ủy quyền lưu thiết lập cấu hình và cập nhật kết nối sang tầng Application (ClientAgentService)."""
        new_host = self.txt_server_ip.text().strip()
        new_port = self.spin_port.value()
        if not new_host:
            QMessageBox.warning(self, "Lỗi", "Địa chỉ IP máy chủ không được để trống!")
            return

        enable_autostart = self.chk_autostart.isChecked()
        show_toast = self.chk_toast.isChecked()

        if hasattr(self.agent, "save_client_config"):
            self.agent.save_client_config(
                server_host=new_host,
                server_port=new_port,
                show_toast=show_toast,
                auto_start=enable_autostart,
                config_path=CONFIG_PATH,
            )
        else:
            if hasattr(self.agent, "set_windows_autostart"):
                self.agent.set_windows_autostart(enable_autostart)
            self.agent.show_toast_notifications = show_toast
            self.agent.update_server_target(new_host, new_port)

        QMessageBox.information(
            self, "Thành Công", f"Đã lưu cấu hình và đang kết nối lại tới {new_host}:{new_port}!"
        )

    # =========================================================================
    # CẬP NHẬT GIAO DIỆN ĐỊNH KỲ (REFRESH LOOP)
    # =========================================================================
    def _style_live_action_button(self, btn: QPushButton, app_name: str):
        """Cập nhật giao diện nút Tự vệ trên bảng tiến trình theo trạng thái chính sách 2 lớp."""
        pol = self.agent.get_policy_for_app(app_name) if hasattr(self.agent, "get_policy_for_app") else None
        if pol:
            is_admin = pol.get("locked_by_admin", pol.get("source", "ADMIN") == "ADMIN")
            act = pol.get("action", "BLOCK")
            if is_admin:
                label = "Admin: Chặn" if act == "BLOCK" else f"Admin: QoS {pol.get('limit_kbps', 0):.0f}K"
                btn.setText(label)
                btn.setToolTip("Chính sách bắt buộc từ Admin Server - Không thể tự gỡ tại máy con")
                btn.setStyleSheet(_chip_button_style(ui.DANGER, ui.DANGER_SOFT, "#FEE2E2"))
            else:
                label = "Bỏ chặn (cục bộ)" if act == "BLOCK" else "Gỡ QoS (cục bộ)"
                btn.setText(label)
                btn.setToolTip("Chính sách tự vệ cục bộ - Nhấn để gỡ bỏ")
                btn.setStyleSheet(_chip_button_style(ui.PRIMARY_HOVER, ui.PRIMARY_SOFT, "#DBEAFE"))
        else:
            btn.setText("Tự chặn")
            btn.setToolTip(f"Chặn cục bộ kết nối mạng của '{app_name}'")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {ui.SURFACE}; color: {ui.TEXT_2}; font-size: 11px; font-weight: 600;
                    border: 1px solid {ui.FAINT}; border-radius: 6px; padding: 2px 12px;
                }}
                QPushButton:hover {{ background-color: {ui.DANGER_SOFT}; color: {ui.DANGER}; border-color: {ui.DANGER_BORDER}; }}
            """)

    def _resolve_exe(self, pid: int) -> str:
        """Hỏi tầng Application đường dẫn .exe của PID (chỉ ghi nhớ kết quả thành công)."""
        if not pid or pid <= 0:
            return ""
        if pid in self._exe_by_pid:
            return self._exe_by_pid[pid]
        fn = getattr(self.agent, "resolve_executable_path", None)
        exe = ""
        if callable(fn):
            try:
                exe = fn(pid) or ""
            except Exception:
                exe = ""
        if exe:
            self._exe_by_pid[pid] = exe
        return exe

    def _app_icon(self, name: str, pid: int = 0) -> QtGui.QIcon:
        """Icon thật của ứng dụng (từ file .exe); nếu chưa biết đường dẫn thì dùng ô chữ cái tạm thời."""
        if not pid:
            pid = self._pid_by_name.get(name.lower(), 0)
        exe = "" if self.icon_manager.has_real_icon(name) else self._resolve_exe(pid)
        return self.icon_manager.get_icon(exe, name)

    @staticmethod
    def _speed_brush(speed_kb: float) -> QtGui.QBrush:
        return QtGui.QBrush(QtGui.QColor(ui.TEXT if speed_kb * 1024.0 >= 1.0 else ui.FAINT))

    def _update_live_procs_table(self, top_procs: list):
        """Cập nhật bảng tiến trình Tab 1 giữ nguyên vị trí dòng để không bị nhảy loạn khi bấm nút."""
        proc_map: Dict[str, Any] = {}
        for p in top_procs:
            name = str(getattr(p, "name", "Unknown"))
            if name and name not in proc_map:
                proc_map[name] = p

        # Cập nhật các dòng đã có
        for row, name in enumerate(self._live_row_order):
            p = proc_map.get(name)
            down_val = getattr(p, "down_kbps", 0.0) if p else 0.0
            up_val = getattr(p, "up_kbps", 0.0) if p else 0.0
            pid_val = getattr(p, "pid", None) if p else None

            if pid_val is not None:
                it_pid = self.tbl_live_procs.item(row, 1)
                if it_pid:
                    it_pid.setText(str(pid_val))
                self._pid_by_name[name.lower()] = int(pid_val or 0)

            # Thay icon chữ cái bằng icon thật khi đã tra được đường dẫn .exe
            if not self.icon_manager.has_real_icon(name):
                it_name = self.tbl_live_procs.item(row, 0)
                if it_name:
                    it_name.setIcon(self._app_icon(name, int(pid_val or 0)))

            it_down = self.tbl_live_procs.item(row, 2)
            if it_down:
                it_down.setText(format_speed(down_val))
                it_down.setForeground(self._speed_brush(down_val))

            it_up = self.tbl_live_procs.item(row, 3)
            if it_up:
                it_up.setText(format_speed(up_val))
                it_up.setForeground(self._speed_brush(up_val))

            btn = self._live_action_buttons.get(name)
            if btn:
                self._style_live_action_button(btn, name)

        # Thêm dòng mới vào cuối bảng nếu chưa có
        for name, p in proc_map.items():
            if name not in self._live_row_map:
                row = self.tbl_live_procs.rowCount()
                self.tbl_live_procs.insertRow(row)
                self.tbl_live_procs.setRowHeight(row, 38)
                self._live_row_order.append(name)
                self._live_row_map[name] = row

                item_name = QTableWidgetItem(f" {name}")
                item_name.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold))
                pid0 = int(getattr(p, "pid", 0) or 0)
                self._pid_by_name[name.lower()] = pid0
                item_name.setIcon(self._app_icon(name, pid0))
                item_pid = QTableWidgetItem(str(getattr(p, "pid", 0)))
                item_pid.setForeground(QtGui.QBrush(QtGui.QColor(ui.MUTED)))
                down_val = getattr(p, "down_kbps", 0.0)
                up_val = getattr(p, "up_kbps", 0.0)
                item_down = QTableWidgetItem(format_speed(down_val))
                item_down.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                item_down.setForeground(self._speed_brush(down_val))
                item_up = QTableWidgetItem(format_speed(up_val))
                item_up.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
                item_up.setForeground(self._speed_brush(up_val))

                self.tbl_live_procs.setItem(row, 0, item_name)
                self.tbl_live_procs.setItem(row, 1, item_pid)
                self.tbl_live_procs.setItem(row, 2, item_down)
                self.tbl_live_procs.setItem(row, 3, item_up)

                btn_act = QPushButton()
                btn_act.setFixedHeight(26)
                btn_act.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
                self._style_live_action_button(btn_act, name)
                btn_act.clicked.connect(lambda _checked=False, n=name: self._on_live_proc_action_clicked(n))
                self.tbl_live_procs.setCellWidget(row, 4, _cell_chip_button(btn_act))
                self._live_action_buttons[name] = btn_act

    def _refresh_policies_table(self):
        """Cập nhật bảng chính sách Tab 2 (chỉ vẽ lại khi danh sách chính sách thực sự thay đổi)."""
        policies = list(self.agent.active_policies.values())
        snapshot = [
            (
                pol.get("app", ""),
                pol.get("source", "ADMIN"),
                bool(pol.get("locked_by_admin", pol.get("source", "ADMIN") == "ADMIN")),
                pol.get("action", ""),
                float(pol.get("limit_kbps", 0.0)),
                pol.get("direction", "both"),
                int(pol.get("time", 0)),
            )
            for pol in policies
        ]
        if snapshot == self._last_policies_snapshot:
            # Bảng không đổi: chỉ thay icon chữ cái bằng icon thật nếu đã tra được .exe
            for r in range(self.tbl_policies.rowCount()):
                it_app = self.tbl_policies.item(r, 0)
                if it_app:
                    name = it_app.text().strip()
                    if name and not self.icon_manager.has_real_icon(name):
                        it_app.setIcon(self._app_icon(name))
            return
        self._last_policies_snapshot = snapshot

        self.tbl_policies.setRowCount(len(policies))
        for r, pol in enumerate(policies):
            self.tbl_policies.setRowHeight(r, 40)
            app_name = pol.get("app", "")
            is_admin = pol.get("locked_by_admin", pol.get("source", "ADMIN") == "ADMIN")
            act = pol.get("action", "")
            act_label = "Chặn toàn bộ" if act == "BLOCK" else "Giới hạn băng thông"
            limit_str = f"{pol.get('limit_kbps', 0):.0f} KB/s" if act == "THROTTLE" else "0 KB/s"
            t_str = time.strftime("%H:%M:%S", time.localtime(pol.get("time", time.time())))

            it_app = QTableWidgetItem(f" {app_name}")
            it_app.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold))
            it_app.setIcon(self._app_icon(app_name))

            it_src = QTableWidgetItem("Admin" if is_admin else "Cục bộ")
            it_src.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold))
            it_src.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT if is_admin else ui.PRIMARY)))

            it_act = QTableWidgetItem(act_label)
            it_act.setForeground(QtGui.QBrush(QtGui.QColor(ui.DANGER if act == "BLOCK" else ui.WARNING)))
            it_act.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold))
            it_lim = QTableWidgetItem(limit_str)
            it_lim.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT_2)))
            it_time = QTableWidgetItem(t_str)
            it_time.setForeground(QtGui.QBrush(QtGui.QColor(ui.MUTED)))

            self.tbl_policies.setItem(r, 0, it_app)
            self.tbl_policies.setItem(r, 1, it_src)
            self.tbl_policies.setItem(r, 2, it_act)
            self.tbl_policies.setItem(r, 3, it_lim)
            self.tbl_policies.setItem(r, 4, it_time)

            btn_op = QPushButton()
            btn_op.setFixedHeight(26)
            btn_op.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            if is_admin:
                btn_op.setText("Khóa bởi Admin")
                btn_op.setToolTip("Chính sách bắt buộc từ Admin Server - không thể gỡ tại máy con")
                btn_op.setStyleSheet(_chip_button_style(ui.DANGER, ui.DANGER_SOFT, "#FEE2E2"))
            else:
                btn_op.setText("Gỡ bỏ")
                btn_op.setStyleSheet(_chip_button_style(ui.PRIMARY_HOVER, ui.PRIMARY_SOFT, "#DBEAFE"))
            btn_op.clicked.connect(lambda _checked=False, n=app_name: self._execute_local_unblock(n))
            self.tbl_policies.setCellWidget(r, 5, _cell_chip_button(btn_op))

    def _refresh_ui(self):
        """Cập nhật dữ liệu thời gian thực cho cả 4 tab."""
        # 1. Trạng thái kết nối
        is_conn = self.agent.net_client.is_connected()
        if is_conn:
            self.lbl_conn_badge.setText(f"Đã kết nối  {self.agent.server_host}:{self.agent.server_port}")
        else:
            self.lbl_conn_badge.setText(f"Mất kết nối  {self.agent.server_host}:{self.agent.server_port}")
        if is_conn != self._last_conn_state:
            self._last_conn_state = is_conn
            self.lbl_conn_badge.setStyleSheet(self._conn_badge_style(is_conn))

        # 2. Cập nhật Tab 1: Số liệu Live & Sparkline
        down_kb = getattr(self.agent, "latest_down_kbps", 0.0)
        up_kb = getattr(self.agent, "latest_up_kbps", 0.0)
        self.card_down.lbl_val.setText(format_speed(down_kb))
        self.card_up.lbl_val.setText(format_speed(up_kb))
        self.sparkline.add_sample(down_kb, up_kb)

        cpu_val = getattr(self.agent, "latest_cpu_pct", 0.0)
        ram_val = getattr(self.agent, "latest_ram_pct", 0.0)
        self.lbl_cpu.setText(f"{cpu_val:.1f}%")
        self.bar_cpu.setValue(int(cpu_val))

        self.lbl_ram.setText(f"{ram_val:.1f}%")
        self.bar_ram.setValue(int(ram_val))

        self.lbl_total_down.setText(f"Tổng tải xuống: {format_bytes(self.agent.total_rx_bytes)}")
        self.lbl_total_up.setText(f"Tổng tải lên: {format_bytes(self.agent.total_tx_bytes)}")

        # Bảng top tiến trình mạng (Cố định dòng + hỗ trợ nút Tự vệ cục bộ)
        top_procs = getattr(self.agent, "latest_top_procs", [])
        self._update_live_procs_table(top_procs)

        # 3. Cập nhật Tab 2: Chính sách 2 lớp & Nhật ký kiểm toán
        self._refresh_policies_table()

        # Bảng Nhật ký kiểm toán (Audit Logs)
        audit_fn = getattr(self.agent, "get_audit_logs", None)
        audit_logs = audit_fn() if callable(audit_fn) else []
        n_rows = min(len(audit_logs), 50)
        if self.tbl_audit.rowCount() != n_rows:
            self.tbl_audit.setRowCount(n_rows)
        for r, entry in enumerate(audit_logs[:50]):
            src = entry.get("source", "")
            values = [entry.get("time_str", ""), src, entry.get("action", ""),
                      entry.get("target", ""), entry.get("details", "")]
            for c, val in enumerate(values):
                it = QTableWidgetItem(val)
                if c == 0:
                    it.setForeground(QtGui.QBrush(QtGui.QColor(ui.MUTED)))
                    it.setFont(QtGui.QFont(ui.MONO_FAMILY, 9))
                elif c == 1:
                    is_admin_src = "admin" in str(src).lower()
                    it.setForeground(QtGui.QBrush(QtGui.QColor(ui.PRIMARY if is_admin_src else ui.TEXT_2)))
                    it.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold))
                elif c == 2:
                    it.setFont(QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold))
                elif c == 4:
                    it.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT_2)))
                self.tbl_audit.setItem(r, c, it)

        # 4. Cập nhật Tab 3: Thẻ độ trễ (đo bất đồng bộ trên luồng nền, không block GUI)
        if self.tab_widget.currentIndex() == 2 and hasattr(self.agent, "check_server_latency"):
            if hasattr(self.agent, "trigger_async_latency_check"):
                self.agent.trigger_async_latency_check()
                srv_ok = getattr(self.agent, "cached_server_ok", False)
                srv_lat = getattr(self.agent, "cached_server_latency", None)
                net_ok = getattr(self.agent, "cached_internet_ok", False)
                net_lat = getattr(self.agent, "cached_internet_latency", None)
            else:
                srv_lat, srv_ok, _ = self.agent.check_server_latency()
                net_lat, net_ok, _ = self.agent.check_internet_latency()

            if srv_ok and srv_lat is not None:
                self.lbl_srv_lat_val.setText(f"{srv_lat:.1f} ms")
            else:
                self.lbl_srv_lat_val.setText("-- ms")

            if net_ok and net_lat is not None:
                self.lbl_net_lat_val.setText(f"{net_lat:.1f} ms")
            else:
                self.lbl_net_lat_val.setText("-- ms")
