"""
Giao diện Quét Kết nối Mạng (Network Scanner View - Presentation Layer):
- Hiển thị danh sách kết nối Socket TCP theo thời gian thực (PID, Tiến trình, Giao thức, Địa chỉ Local/Remote, Trạng thái).
- Tuân thủ kiến trúc 3 lớp: nhận dữ liệu đã làm giàu (enriched) từ tầng Application.
"""

from typing import Callable, Dict, List, Optional
from PyQt6 import QtWidgets, QtCore, QtGui
from presentation import ui_theme as ui
from utils.safe_print import safe_print as print


# Màu chữ theo trạng thái socket: chỉ tô màu những trạng thái cần chú ý
_STATE_COLORS = {
    "ESTABLISHED": ui.SUCCESS,
    "LISTEN": ui.PRIMARY,
}


class NetworkScannerView(QtWidgets.QWidget):
    """Màn hình Network Scanner hiển thị bảng kết nối Socket TCP."""

    def __init__(
        self,
        fetch_connections: Optional[Callable[[], List[Dict]]] = None,
        parent: Optional[QtWidgets.QWidget] = None,
    ):
        super().__init__(parent)
        self._fetch_connections = fetch_connections
        self._init_ui()

    def _init_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(12)

        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        title = QtWidgets.QLabel("Network Scanner")
        title.setStyleSheet(ui.page_title())
        self.lbl_subtitle = QtWidgets.QLabel("Danh sách kết nối socket TCP đang mở trên máy")
        self.lbl_subtitle.setStyleSheet(ui.page_subtitle())
        title_box.addWidget(title)
        title_box.addWidget(self.lbl_subtitle)
        header.addLayout(title_box)
        header.addStretch()

        self.btn_refresh = QtWidgets.QPushButton("Làm mới")
        self.btn_refresh.setFixedHeight(ui.CONTROL_HEIGHT)
        self.btn_refresh.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setStyleSheet(ui.button_secondary())
        self.btn_refresh.clicked.connect(self.refresh_connections)
        header.addWidget(self.btn_refresh, alignment=QtCore.Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)

        self.conn_table = QtWidgets.QTableWidget()
        self.conn_table.setColumnCount(6)
        self.conn_table.setHorizontalHeaderLabels(
            ["PID", "Tiến trình", "Giao thức", "Địa chỉ local", "Địa chỉ remote", "Trạng thái"]
        )
        self.conn_table.setStyleSheet(ui.table(row_padding="2px 12px"))
        self.conn_table.setShowGrid(False)
        self.conn_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.conn_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.conn_table.verticalHeader().setVisible(False)
        self.conn_table.verticalHeader().setDefaultSectionSize(34)

        head = self.conn_table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 80), (2, 100), (5, 130)):
            head.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeMode.Fixed)
            self.conn_table.setColumnWidth(col, width)
        layout.addWidget(self.conn_table)

    def refresh_connections(self):
        """Làm mới danh sách kết nối TCP thông qua callback tầng Application."""
        try:
            conns = self._fetch_connections() if self._fetch_connections else []
            self.conn_table.setRowCount(len(conns))

            mono = QtGui.QFont(ui.MONO_FAMILY, 9)
            semibold = QtGui.QFont(ui.FONT_FAMILY, 8, QtGui.QFont.Weight.DemiBold)
            established = 0

            for row_idx, conn in enumerate(conns):
                pid_item = QtWidgets.QTableWidgetItem(str(conn["pid"]))
                pid_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.MUTED)))

                name_item = QtWidgets.QTableWidgetItem(conn["process_name"])
                name_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT)))

                proto_item = QtWidgets.QTableWidgetItem(conn["protocol"])
                proto_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT_2)))

                local_item = QtWidgets.QTableWidgetItem(conn["local_addr"])
                local_item.setFont(mono)
                local_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT_2)))
                remote_item = QtWidgets.QTableWidgetItem(conn["remote_addr"])
                remote_item.setFont(mono)
                remote_item.setForeground(QtGui.QBrush(QtGui.QColor(ui.TEXT_2)))

                state_str = conn["state"]
                if state_str == "ESTABLISHED":
                    established += 1
                state_item = QtWidgets.QTableWidgetItem(state_str)
                state_item.setFont(semibold)
                state_item.setForeground(QtGui.QBrush(QtGui.QColor(_STATE_COLORS.get(state_str, ui.MUTED))))

                self.conn_table.setItem(row_idx, 0, pid_item)
                self.conn_table.setItem(row_idx, 1, name_item)
                self.conn_table.setItem(row_idx, 2, proto_item)
                self.conn_table.setItem(row_idx, 3, local_item)
                self.conn_table.setItem(row_idx, 4, remote_item)
                self.conn_table.setItem(row_idx, 5, state_item)

            self.lbl_subtitle.setText(
                f"Danh sách kết nối socket TCP đang mở trên máy   ·   {len(conns)} kết nối, {established} ESTABLISHED"
            )
        except Exception as e:
            print(f"[UI] Lỗi khi làm mới kết nối: {e}")
