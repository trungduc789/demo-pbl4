"""
Giao diện Phân tích Nhật ký Hoạt động & Chính sách Mạng (Log Analysis View - Presentation Layer):
- Thẻ tổng hợp nhanh: tổng sự kiện, số lần chặn, giới hạn băng thông, gỡ bỏ (kèm số lỗi / bị từ chối).
- Nhật ký chính sách (policies.log) hiển thị theo cột: Thời gian, Hành động, Tiến trình, Chi tiết, Trạng thái.
- Nhật ký kết nối (connections.log) dạng văn bản có tô màu theo trạng thái socket.
- Một ô tìm kiếm + bộ lọc hành động dùng chung cho cả hai loại nhật ký; mở thư mục nhật ký.
- Tuân thủ kiến trúc 3 lớp: chỉ nhận dữ liệu đã phân tích từ tầng Application.
"""

from typing import Callable, Dict, List, Optional
from PyQt6 import QtWidgets, QtCore, QtGui
from presentation import ui_theme as ui
from utils.safe_print import safe_print as print


# Nhãn hiển thị & kiểu màu cho từng loại hành động / trạng thái trong policies.log
_ACTION_LABELS = {
    "POLICY_BLOCK": ("Chặn", "danger"),
    "POLICY_APPLY": ("Giới hạn", "warning"),
    "POLICY_UNBLOCK": ("Bỏ chặn", "success"),
    "POLICY_REMOVE": ("Gỡ giới hạn", "success"),
}
_STATUS_LABELS = {
    "SUCCESS": ("Thành công", "success"),
    "FAILED": ("Thất bại", "danger"),
    "DENIED": ("Từ chối", "warning"),
}
# Bộ lọc nhanh theo hành động: (nhãn, hàm kiểm tra)
_ACTION_FILTERS = [
    ("Tất cả hành động", lambda e: True),
    ("Chặn", lambda e: e.get("action") == "POLICY_BLOCK"),
    ("Giới hạn băng thông", lambda e: e.get("action") == "POLICY_APPLY"),
    ("Bỏ chặn / Gỡ giới hạn", lambda e: e.get("action") in ("POLICY_UNBLOCK", "POLICY_REMOVE")),
    ("Thất bại / Từ chối", lambda e: e.get("status") in ("FAILED", "DENIED")),
]


def _chip(text: str, kind: str) -> QtWidgets.QLabel:
    lbl = QtWidgets.QLabel(text)
    lbl.setStyleSheet(ui.status_chip(kind))
    lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    return lbl


def _chip_cell(text: str, kind: str) -> QtWidgets.QWidget:
    w = QtWidgets.QWidget()
    w.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    w.setStyleSheet("background: transparent;")
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
    lay.addWidget(_chip(text, kind))
    return w


class _ConnectionLogHighlighter(QtGui.QSyntaxHighlighter):
    """Tô màu nhật ký kết nối: thời gian mờ, giao thức, tên tiến trình đậm, trạng thái socket theo màu."""

    def __init__(self, document):
        super().__init__(document)

        def fmt(color: str, bold: bool = False) -> QtGui.QTextCharFormat:
            f = QtGui.QTextCharFormat()
            f.setForeground(QtGui.QColor(color))
            if bold:
                f.setFontWeight(QtGui.QFont.Weight.DemiBold)
            return f

        R = QtCore.QRegularExpression
        self._rules = [
            (R(r"^\[[^\]]*\]"), fmt(ui.MUTED)),                               # [thời gian]
            (R(r"\[(TCP|UDP)\]"), fmt(ui.PRIMARY, True)),                      # [TCP]
            (R(r"(?<=\] )[^\[\(|]+?(?= \(PID)"), fmt(ui.TEXT, True)),          # tên tiến trình
            (R(r"\(PID=[^)]*\)"), fmt(ui.MUTED)),
            (R(r"\[ESTABLISHED\]"), fmt(ui.SUCCESS, True)),
            (R(r"\[LISTEN\]"), fmt(ui.PRIMARY, True)),
            (R(r"\[(TIME_WAIT|CLOSE_WAIT|FIN_WAIT\w*|SYN_\w+|CLOSE|LAST_ACK|CLOSING|NONE)\]"), fmt(ui.WARNING, True)),
        ]

    def highlightBlock(self, text: str):
        for regex, f in self._rules:
            it = regex.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), f)


class LogAnalysisView(QtWidgets.QWidget):
    """Màn hình phân tích nhật ký bảo mật và kết nối mạng."""

    def __init__(
        self,
        fetch_policy_logs: Optional[Callable[[int], List[Dict]]] = None,
        fetch_connection_logs: Optional[Callable[[int], str]] = None,
        get_logs_dir: Optional[Callable[[], str]] = None,
        open_logs_folder_cb: Optional[Callable[[], bool]] = None,
        parent: Optional[QtWidgets.QWidget] = None,
    ):
        super().__init__(parent)
        self._fetch_policy_logs = fetch_policy_logs
        self._fetch_connection_logs = fetch_connection_logs
        self._get_logs_dir = get_logs_dir
        self._open_logs_folder_cb = open_logs_folder_cb
        self.raw_policy_logs: List[Dict] = []
        self._raw_conn_text: str = ""
        self._init_ui()

    # =========================================================================
    # DỰNG GIAO DIỆN
    # =========================================================================
    def _init_ui(self):
        self.setObjectName("logPage")
        self.setStyleSheet(f"QWidget#logPage {{ background-color: {ui.SUBTLE}; }}")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # 1. Tiêu đề trang + nút thao tác
        header_layout = QtWidgets.QHBoxLayout()
        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        title = QtWidgets.QLabel("Nhật ký hoạt động")
        title.setStyleSheet(ui.page_title())
        self.lbl_subtitle = QtWidgets.QLabel(
            "Thao tác chặn, bỏ chặn, giới hạn băng thông và kết nối mạng được ghi vào logs/policies.log và logs/connections.log"
        )
        self.lbl_subtitle.setStyleSheet(ui.page_subtitle())
        title_box.addWidget(title)
        title_box.addWidget(self.lbl_subtitle)
        header_layout.addLayout(title_box)
        header_layout.addStretch()

        self.btn_open_folder = QtWidgets.QPushButton("Mở thư mục logs")
        self.btn_open_folder.setFixedHeight(ui.CONTROL_HEIGHT)
        self.btn_open_folder.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_open_folder.setStyleSheet(ui.button_secondary())
        self.btn_open_folder.clicked.connect(self.open_logs_folder)
        header_layout.addWidget(self.btn_open_folder, alignment=QtCore.Qt.AlignmentFlag.AlignVCenter)

        self.btn_refresh = QtWidgets.QPushButton("Làm mới")
        self.btn_refresh.setFixedHeight(ui.CONTROL_HEIGHT)
        self.btn_refresh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setStyleSheet(ui.button_primary())
        self.btn_refresh.clicked.connect(self.refresh_logs)
        header_layout.addWidget(self.btn_refresh, alignment=QtCore.Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header_layout)

        # 2. Thẻ tổng hợp nhanh
        cards = QtWidgets.QHBoxLayout()
        cards.setSpacing(14)
        self.card_total = self._create_stat_card("Sự kiện chính sách", ui.PRIMARY)
        self.card_block = self._create_stat_card("Chặn ứng dụng", ui.DANGER)
        self.card_throttle = self._create_stat_card("Giới hạn băng thông", "#D97706")
        self.card_remove = self._create_stat_card("Bỏ chặn / Gỡ giới hạn", ui.SUCCESS)
        for c in (self.card_total, self.card_block, self.card_throttle, self.card_remove):
            cards.addWidget(c)
        layout.addLayout(cards)

        # 3. Khung nhật ký: thanh chuyển loại nhật ký + tìm kiếm + lọc, bên dưới là nội dung
        log_card = QtWidgets.QFrame()
        log_card.setObjectName("logCard")
        log_card.setStyleSheet(ui.card("logCard"))
        card_layout = QtWidgets.QVBoxLayout(log_card)
        card_layout.setContentsMargins(1, 1, 1, 1)
        card_layout.setSpacing(0)

        toolbar = QtWidgets.QWidget()
        toolbar.setObjectName("logToolbar")
        toolbar.setStyleSheet(
            f"QWidget#logToolbar {{ background: transparent; border: none; border-bottom: 1px solid {ui.BORDER}; }}"
        )
        tb = QtWidgets.QHBoxLayout(toolbar)
        tb.setContentsMargins(14, 10, 14, 10)
        tb.setSpacing(10)

        seg = QtWidgets.QFrame()
        seg.setObjectName("logSeg")
        seg.setStyleSheet(f"QFrame#logSeg {{ background-color: {ui.DIVIDER}; border: none; border-radius: 8px; }}")
        seg_l = QtWidgets.QHBoxLayout(seg)
        seg_l.setContentsMargins(3, 3, 3, 3)
        seg_l.setSpacing(2)
        self.btn_tab_policy = QtWidgets.QPushButton("Chính sách")
        self.btn_tab_conn = QtWidgets.QPushButton("Kết nối mạng")
        for i, b in enumerate((self.btn_tab_policy, self.btn_tab_conn)):
            b.setFixedHeight(26)
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, idx=i: self.log_tabs.setCurrentIndex(idx))
            seg_l.addWidget(b)
        tb.addWidget(seg)
        tb.addStretch()

        self.cbo_action_filter = QtWidgets.QComboBox()
        self.cbo_action_filter.addItems([label for label, _ in _ACTION_FILTERS])
        self.cbo_action_filter.setFixedHeight(ui.CONTROL_HEIGHT)
        self.cbo_action_filter.setStyleSheet(ui.combo_box(min_width=150))
        self.cbo_action_filter.currentIndexChanged.connect(lambda _i: self._apply_filters())
        tb.addWidget(self.cbo_action_filter)

        self.txt_policy_filter = QtWidgets.QLineEdit()
        self.txt_policy_filter.setPlaceholderText("Tìm theo tiến trình, hành động, địa chỉ IP...")
        self.txt_policy_filter.setClearButtonEnabled(True)
        self.txt_policy_filter.setFixedHeight(ui.CONTROL_HEIGHT)
        self.txt_policy_filter.setMinimumWidth(280)
        self.txt_policy_filter.setStyleSheet(ui.line_edit())
        self.txt_policy_filter.textChanged.connect(self.filter_policy_logs)
        tb.addWidget(self.txt_policy_filter)
        card_layout.addWidget(toolbar)

        # QTabWidget ẩn thanh tab (điều khiển bằng nút phân đoạn ở trên) để giữ tương thích log_tabs
        self.log_tabs = QtWidgets.QTabWidget()
        self.log_tabs.tabBar().hide()
        self.log_tabs.setDocumentMode(True)
        self.log_tabs.setStyleSheet("QTabWidget::pane { border: none; background: transparent; }")
        self.log_tabs.currentChanged.connect(self._on_tab_changed)

        # Tab 1: Bảng chính sách
        tab_pol = QtWidgets.QWidget()
        tab_pol.setStyleSheet("background: transparent;")
        pol_layout = QtWidgets.QVBoxLayout(tab_pol)
        pol_layout.setContentsMargins(0, 0, 0, 0)
        pol_layout.setSpacing(0)
        self.policy_stack = QtWidgets.QStackedWidget()

        self.policy_log_table = QtWidgets.QTableWidget()
        self.policy_log_table.setColumnCount(5)
        self.policy_log_table.setHorizontalHeaderLabels(
            ["Thời gian", "Hành động", "Tiến trình", "Chi tiết", "Trạng thái"]
        )
        self.policy_log_table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {ui.SURFACE}; border: none; border-bottom-left-radius: 10px;
                border-bottom-right-radius: 10px; gridline-color: transparent; font-size: 12px;
                color: {ui.TEXT}; outline: none;
            }}
            QHeaderView::section {{
                background-color: {ui.SUBTLE}; color: {ui.TEXT_2}; font-size: 11px; font-weight: 600;
                border: none; border-bottom: 1px solid {ui.BORDER}; padding: 8px 12px;
            }}
            QTableWidget::item {{ border-bottom: 1px solid {ui.DIVIDER}; padding: 0px 12px; }}
            QTableWidget::item:selected {{ background-color: {ui.PRIMARY_SOFT}; color: {ui.TEXT}; }}
        """)
        self.policy_log_table.setShowGrid(False)
        self.policy_log_table.setWordWrap(False)
        self.policy_log_table.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.policy_log_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.policy_log_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.policy_log_table.verticalHeader().setVisible(False)
        self.policy_log_table.verticalHeader().setDefaultSectionSize(42)
        hh = self.policy_log_table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setDefaultAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        for col, width in ((0, 160), (1, 130), (2, 190), (4, 130)):
            hh.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeMode.Fixed)
            self.policy_log_table.setColumnWidth(col, width)
        hh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.policy_stack.addWidget(self.policy_log_table)

        self.lbl_policy_empty = QtWidgets.QLabel()
        self.lbl_policy_empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_policy_empty.setWordWrap(True)
        self.lbl_policy_empty.setStyleSheet(f"font-size: 12px; color: {ui.MUTED}; background: transparent; padding: 40px;")
        self.policy_stack.addWidget(self.lbl_policy_empty)
        pol_layout.addWidget(self.policy_stack)
        self.log_tabs.addTab(tab_pol, "Nhật ký chính sách (policies.log)")

        # Tab 2: Nhật ký kết nối dạng văn bản có tô màu
        tab_conn = QtWidgets.QWidget()
        tab_conn.setStyleSheet("background: transparent;")
        conn_layout = QtWidgets.QVBoxLayout(tab_conn)
        conn_layout.setContentsMargins(12, 12, 12, 12)
        self.txt_conn_log = QtWidgets.QPlainTextEdit()
        self.txt_conn_log.setReadOnly(True)
        self.txt_conn_log.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        self.txt_conn_log.setStyleSheet(f"""
            QPlainTextEdit {{
                font-family: '{ui.MONO_FAMILY}', 'Courier New', monospace; font-size: 12px;
                background-color: {ui.SUBTLE}; border: 1px solid {ui.BORDER}; border-radius: 8px;
                color: {ui.TEXT_2}; padding: 8px; selection-background-color: {ui.PRIMARY_SOFT};
                selection-color: {ui.TEXT};
            }}
        """)
        self._conn_highlighter = _ConnectionLogHighlighter(self.txt_conn_log.document())
        conn_layout.addWidget(self.txt_conn_log)
        self.log_tabs.addTab(tab_conn, "Nhật ký kết nối mạng (connections.log)")

        card_layout.addWidget(self.log_tabs, stretch=1)
        layout.addWidget(log_card, stretch=1)
        self._on_tab_changed(0)
        self._update_stats([])

    def _create_stat_card(self, title: str, accent: str) -> QtWidgets.QFrame:
        card = QtWidgets.QFrame()
        card.setObjectName("statCard")
        card.setFixedHeight(92)
        card.setStyleSheet(ui.card("statCard"))
        l = QtWidgets.QVBoxLayout(card)
        l.setContentsMargins(16, 12, 16, 12)
        l.setSpacing(4)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(8)
        bar = QtWidgets.QFrame()
        bar.setFixedSize(3, 12)
        bar.setStyleSheet(f"background-color: {accent}; border: none; border-radius: 1px;")
        lbl_t = QtWidgets.QLabel(title)
        lbl_t.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {ui.TEXT_2}; background: transparent; border: none;")
        top.addWidget(bar)
        top.addWidget(lbl_t)
        top.addStretch()
        l.addLayout(top)
        lbl_v = QtWidgets.QLabel("0")
        lbl_v.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {ui.TEXT}; background: transparent; border: none;")
        l.addWidget(lbl_v)
        lbl_c = QtWidgets.QLabel("")
        lbl_c.setStyleSheet(f"font-size: 11px; color: {ui.MUTED}; background: transparent; border: none;")
        l.addWidget(lbl_c)
        card.lbl_val = lbl_v
        card.lbl_caption = lbl_c
        return card

    # =========================================================================
    # ĐIỀU KHIỂN
    # =========================================================================
    def _on_tab_changed(self, index: int):
        active = (
            f"QPushButton {{ background-color: {ui.SURFACE}; color: {ui.TEXT}; font-size: 12px; font-weight: 700; "
            f"border: 1px solid {ui.BORDER}; border-radius: 6px; padding: 2px 14px; }}"
        )
        inactive = (
            f"QPushButton {{ background-color: transparent; color: {ui.TEXT_2}; font-size: 12px; font-weight: 600; "
            f"border: 1px solid transparent; border-radius: 6px; padding: 2px 14px; }}"
            f"QPushButton:hover {{ color: {ui.TEXT}; }}"
        )
        self.btn_tab_policy.setStyleSheet(active if index == 0 else inactive)
        self.btn_tab_conn.setStyleSheet(active if index == 1 else inactive)
        # Bộ lọc hành động chỉ áp dụng cho nhật ký chính sách
        self.cbo_action_filter.setVisible(index == 0)

    def open_logs_folder(self):
        """Ủy quyền mở thư mục logs xuống tầng Application."""
        try:
            if self._open_logs_folder_cb:
                self._open_logs_folder_cb()
        except Exception as e:
            print(f"[UI] Không thể mở thư mục logs: {e}")

    def refresh_logs(self):
        """Tải dữ liệu nhật ký mới nhất thông qua callback tầng Application."""
        try:
            if self._fetch_policy_logs:
                self.raw_policy_logs = self._fetch_policy_logs(200)
            else:
                self.raw_policy_logs = []

            if self._fetch_connection_logs:
                self._raw_conn_text = self._fetch_connection_logs(200) or ""
            else:
                self._raw_conn_text = "Chưa có nhật ký kết nối nào được ghi nhận."

            self._update_stats(self.raw_policy_logs)
            self._apply_filters()
        except Exception as e:
            print(f"[UI] Lỗi khi tải nhật ký: {e}")

    def _update_stats(self, logs: List[Dict]):
        total = len(logs)
        n_block = sum(1 for e in logs if e.get("action") == "POLICY_BLOCK")
        n_thr = sum(1 for e in logs if e.get("action") == "POLICY_APPLY")
        n_rm = sum(1 for e in logs if e.get("action") in ("POLICY_UNBLOCK", "POLICY_REMOVE"))
        n_bad = sum(1 for e in logs if e.get("status") in ("FAILED", "DENIED"))
        self.card_total.lbl_val.setText(str(total))
        self.card_total.lbl_caption.setText(
            f"{n_bad} thất bại / bị từ chối" if n_bad else "Tất cả đều thành công" if total else "200 sự kiện gần nhất"
        )
        self.card_block.lbl_val.setText(str(n_block))
        self.card_block.lbl_caption.setText("Firewall + WinDivert")
        self.card_throttle.lbl_val.setText(str(n_thr))
        self.card_throttle.lbl_caption.setText("Token Bucket QoS")
        self.card_remove.lbl_val.setText(str(n_rm))
        self.card_remove.lbl_caption.setText("Khôi phục kết nối")

    # =========================================================================
    # LỌC & HIỂN THỊ
    # =========================================================================
    def _apply_filters(self):
        query = self.txt_policy_filter.text().strip().lower()
        _label, action_ok = _ACTION_FILTERS[max(0, self.cbo_action_filter.currentIndex())]
        filtered = [
            e for e in self.raw_policy_logs
            if action_ok(e) and (not query or query in e.get("raw", "").lower())
        ]
        self.render_policy_table(filtered)

        # Nhật ký kết nối: chỉ giữ các dòng khớp từ khóa
        if query:
            lines = [ln for ln in self._raw_conn_text.splitlines() if query in ln.lower()]
            text = "\n".join(lines) if lines else f"Không có dòng nào khớp với \"{query}\"."
        else:
            text = self._raw_conn_text
        self.txt_conn_log.setPlainText(text)
        self.txt_conn_log.moveCursor(QtGui.QTextCursor.MoveOperation.End)

        n_lines = len([ln for ln in self._raw_conn_text.splitlines() if ln.strip()])
        self.btn_tab_policy.setText(f"Chính sách  {len(filtered)}")
        self.btn_tab_conn.setText(f"Kết nối mạng  {n_lines}")

    def render_policy_table(self, logs: List[Dict]):
        """Hiển thị danh sách log chính sách đã phân tích lên bảng."""
        self.policy_log_table.clearContents()
        self.policy_log_table.setRowCount(len(logs))
        mono = QtGui.QFont(ui.MONO_FAMILY, 9)
        bold = QtGui.QFont(ui.FONT_FAMILY, 9, QtGui.QFont.Weight.DemiBold)

        for row_idx, item in enumerate(logs):
            self.policy_log_table.setRowHeight(row_idx, 42)
            ts = item.get("timestamp", "")
            action = item.get("action", "POLICY")
            details = item.get("details", item.get("raw", ""))
            status = item.get("status", "SUCCESS")
            target = item.get("target", "")
            summary = item.get("summary", "")
            policy_type = item.get("policy_type", "")

            ts_item = QtWidgets.QTableWidgetItem(ts)
            ts_item.setFont(mono)
            ts_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.MUTED)))

            act_label, act_kind = _ACTION_LABELS.get(action, (action, "neutral"))
            act_item = QtWidgets.QTableWidgetItem(action)
            act_item.setForeground(QtGui.QBrush(QtGui.QColor(0, 0, 0, 0)))

            proc_item = QtWidgets.QTableWidgetItem(target or "—")
            proc_item.setFont(bold)

            if target or policy_type:
                detail_text = "  ·  ".join(p for p in (policy_type, summary) if p)
            else:
                detail_text = details
            det_item = QtWidgets.QTableWidgetItem(detail_text)
            det_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT_2)))
            det_item.setToolTip(item.get("raw", details))

            st_label, st_kind = _STATUS_LABELS.get(status, (status, "neutral"))
            status_item = QtWidgets.QTableWidgetItem(status)
            status_item.setForeground(QtGui.QBrush(QtGui.QColor(0, 0, 0, 0)))

            self.policy_log_table.setItem(row_idx, 0, ts_item)
            self.policy_log_table.setItem(row_idx, 1, act_item)
            self.policy_log_table.setItem(row_idx, 2, proc_item)
            self.policy_log_table.setItem(row_idx, 3, det_item)
            self.policy_log_table.setItem(row_idx, 4, status_item)
            self.policy_log_table.setCellWidget(row_idx, 1, _chip_cell(act_label, act_kind))
            self.policy_log_table.setCellWidget(row_idx, 4, _chip_cell(st_label, st_kind))

        if logs:
            self.policy_stack.setCurrentIndex(0)
        else:
            if self.raw_policy_logs:
                self.lbl_policy_empty.setText("Không có sự kiện nào khớp với điều kiện lọc.")
            else:
                self.lbl_policy_empty.setText(
                    "Chưa có sự kiện chính sách nào.\nKhi bạn chặn hoặc giới hạn băng thông một ứng dụng, sự kiện sẽ xuất hiện tại đây."
                )
            self.policy_stack.setCurrentIndex(1)

    def filter_policy_logs(self, query: str):
        """Lọc nhật ký theo từ khóa (giữ tên hàm cũ để Dashboard gọi được)."""
        if self.txt_policy_filter.text() != query:
            self.txt_policy_filter.blockSignals(True)
            self.txt_policy_filter.setText(query)
            self.txt_policy_filter.blockSignals(False)
        self._apply_filters()
