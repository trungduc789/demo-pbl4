"""
Widget Đồ thị Sóng Lưu lượng 60 giây cho cửa sổ Client (TrafficSparklineWidget):
- Vẽ bằng PyQtGraph giống trang Traffic Monitor của Admin: vùng tô tải xuống (vàng cam) và tải lên (đỏ hồng).
- Dùng đúng thuật toán làm mượt của Admin (lọc Gauss + nội suy Hermite PCHIP - generate_glasswire_wave).
- Trục thời gian cuộn liên tục theo đồng hồ thực (~25 khung hình/giây) nên sóng trôi mượt, không giật theo từng giây.
- Trục Y chọn mức trần theo bậc có chống rung (select_y_ceiling_tier); rê chuột để xem tốc độ tại thời điểm bất kỳ.
"""

import time
from collections import deque
from typing import List

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtWidgets

from application.traffic_analytics import format_speed, generate_glasswire_wave, select_y_ceiling_tier
from presentation.widgets.chart_scrubber_widgets import TimeAxisItem

WINDOW_SECONDS = 60.0
DENSE_POINTS = 300
FRAME_INTERVAL_MS = 40

DOWN_PEN = "#D97706"
DOWN_BRUSH = (245, 158, 11, 200)
UP_PEN = "#E11D48"
UP_BRUSH = (244, 63, 94, 190)


Y_HEADROOM = 1.12  # chừa khoảng trống phía trên mức trần để nhãn trên cùng không bị cắt


def _short_speed(kb: float) -> str:
    """Nhãn trục ngắn gọn: 0, 512 B/s, 25 KB/s, 1.5 MB/s."""
    if kb <= 0:
        return "0"
    if kb < 1.0:
        return f"{kb * 1024.0:.0f} B/s"
    if kb < 1024.0:
        return f"{kb:.0f} KB/s"
    mb = kb / 1024.0
    return f"{mb:.0f} MB/s" if mb >= 10 or mb == int(mb) else f"{mb:.1f} MB/s"


def _speed_ticks(ceiling: float):
    """3 mốc trục Y: 0, một nửa mức trần và mức trần."""
    return [[(0.0, "0"), (ceiling / 2.0, _short_speed(ceiling / 2.0)), (ceiling, _short_speed(ceiling))]]


class TrafficSparklineWidget(QtWidgets.QWidget):
    """Widget đồ thị sóng thời gian thực 60 giây cho Tải xuống & Tải lên."""

    def __init__(self, max_points: int = 60, parent=None):
        super().__init__(parent)
        self.max_points = max_points
        # Giữ thuộc tính cũ để tương thích: 60 giá trị gần nhất của từng chiều
        self.down_points: List[float] = [0.0] * max_points
        self.up_points: List[float] = [0.0] * max_points
        self._samples: deque = deque(maxlen=max_points + 15)  # (timestamp, down_kb, up_kb)

        self._y_max = 50.0
        self._y_hold_until = 0.0
        self._last_x_dense = None
        self._last_down = None
        self._last_up = None

        self.setFixedHeight(180)
        self.setStyleSheet("background: transparent; border: none;")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        pg.setConfigOption("antialias", True)
        self.time_axis = TimeAxisItem(orientation="bottom")
        self.time_axis.set_window_duration(WINDOW_SECONDS)
        self.speed_axis = pg.AxisItem(orientation="left")
        self.speed_axis.setTicks(_speed_ticks(self._y_max))
        self.plot_widget = pg.PlotWidget(
            axisItems={"bottom": self.time_axis, "left": self.speed_axis}, background="#FFFFFF"
        )
        self.plot_widget.setMenuEnabled(False)
        self.plot_widget.hideButtons()
        vb = self.plot_widget.getViewBox()
        vb.setDefaultPadding(0.0)
        vb.setMouseEnabled(x=False, y=False)
        self.plot_widget.showGrid(x=False, y=True, alpha=0.10)
        self.plot_widget.enableAutoRange(axis="y", enable=False)
        self.plot_widget.setYRange(0, self._y_max * Y_HEADROOM, padding=0.0)

        for axis in (self.time_axis, self.speed_axis):
            axis.setPen(pg.mkPen("#E2E8F0", width=1))
            axis.setTextPen(pg.mkPen("#94A3B8"))
        self.speed_axis.setWidth(70)

        self.curve_down = self.plot_widget.plot(pen=pg.mkPen(DOWN_PEN, width=2.0), fillLevel=0, brush=DOWN_BRUSH)
        self.curve_up = self.plot_widget.plot(pen=pg.mkPen(UP_PEN, width=1.6), fillLevel=0, brush=UP_BRUSH)

        # Đường dóng và nhãn khi rê chuột
        self.v_line = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen("#3B82F6", width=1.2, style=QtCore.Qt.PenStyle.DashLine)
        )
        self.v_line.hide()
        self.plot_widget.addItem(self.v_line, ignoreBounds=True)
        self.hover_marker = pg.ScatterPlotItem(size=8, pen=pg.mkPen("#2563EB", width=2), brush=pg.mkBrush("#FFFFFF"))
        self.hover_marker.hide()
        self.plot_widget.addItem(self.hover_marker)

        self.hover_badge = QtWidgets.QLabel(self.plot_widget)
        self.hover_badge.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.hover_badge.setStyleSheet(
            "background-color: rgba(15, 23, 42, 0.92); color: #FFFFFF; border-radius: 6px; "
            "padding: 5px 9px; font-size: 11px;"
        )
        self.hover_badge.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hover_badge.hide()
        self._hover_x = None

        self.plot_widget.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self.plot_widget.viewport().installEventFilter(self)
        layout.addWidget(self.plot_widget)

        # Vòng vẽ lại liên tục để trục thời gian trôi mượt
        self._frame_timer = QtCore.QTimer(self)
        self._frame_timer.setInterval(FRAME_INTERVAL_MS)
        self._frame_timer.timeout.connect(self._on_frame)
        self._frame_timer.start()

    # ------------------------------------------------------------------ dữ liệu
    def add_sample(self, down_kb: float, up_kb: float):
        """Thêm một điểm dữ liệu mới (gọi mỗi giây từ cửa sổ Client)."""
        d = max(0.0, float(down_kb))
        u = max(0.0, float(up_kb))
        self.down_points.pop(0)
        self.down_points.append(d)
        self.up_points.pop(0)
        self.up_points.append(u)
        self._samples.append((time.time(), d, u))
        self.refresh_now()

    # ------------------------------------------------------------------ vẽ
    def _on_frame(self):
        if self.isVisible():
            self.refresh_now()

    def refresh_now(self, now: float = None):
        """Tính lại sóng mượt cho cửa sổ 60 giây kết thúc tại `now` và cập nhật đồ thị."""
        now = time.time() if now is None else now
        x_start = now - WINDOW_SECONDS
        x_dense = np.linspace(x_start, now, DENSE_POINTS)

        if len(self._samples) >= 2:
            arr = np.array(self._samples, dtype=float)
            x_raw, d_raw, u_raw = arr[:, 0], arr[:, 1], arr[:, 2]
            # Neo điểm 0 ở đầu cửa sổ khi chưa đủ dữ liệu để sóng không bị cụt
            if x_raw[0] > x_start:
                x_raw = np.concatenate([[x_start - 1.0], x_raw])
                d_raw = np.concatenate([[0.0], d_raw])
                u_raw = np.concatenate([[0.0], u_raw])
            # Kéo giá trị cuối vượt quá thời điểm hiện tại vài giây: phần "tắt dần" của bộ lọc Gauss
            # rơi ra ngoài khung nhìn nên mép phải của sóng không bị tụt xuống đột ngột
            tail_x = np.arange(max(x_raw[-1], now) + 1.0, now + 16.0, 1.0)
            if tail_x.size:
                x_raw = np.concatenate([x_raw, tail_x])
                d_raw = np.concatenate([d_raw, np.full(tail_x.size, d_raw[-1])])
                u_raw = np.concatenate([u_raw, np.full(tail_x.size, u_raw[-1])])
            y_down = np.clip(generate_glasswire_wave(x_raw, d_raw, x_dense, WINDOW_SECONDS), 0.0, None)
            y_up = np.clip(generate_glasswire_wave(x_raw, u_raw, x_dense, WINDOW_SECONDS), 0.0, None)
            # Mức trần dựa trên đỉnh của sóng đã làm mượt để sóng chiếm phần lớn chiều cao khung
            peak = float(max(y_down.max(initial=0.0), y_up.max(initial=0.0)))
        else:
            y_down = np.zeros_like(x_dense)
            y_up = np.zeros_like(x_dense)
            peak = 0.0

        new_max, self._y_hold_until, changed = select_y_ceiling_tier(
            peak, self._y_max, now, self._y_hold_until,
        )
        if changed:
            self._y_max = new_max
            self.speed_axis.setTicks(_speed_ticks(new_max))
            self.plot_widget.setYRange(0, new_max * Y_HEADROOM, padding=0.0)

        self.curve_down.setData(x_dense, y_down)
        self.curve_up.setData(x_dense, y_up)
        self.plot_widget.setXRange(x_start, now, padding=0.0)
        self._last_x_dense, self._last_down, self._last_up = x_dense, y_down, y_up

        if self._hover_x is not None:
            self._update_hover(self._hover_x)

    # ------------------------------------------------------------------ rê chuột
    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Type.Leave:
            self._hover_x = None
            self.v_line.hide()
            self.hover_marker.hide()
            self.hover_badge.hide()
        return super().eventFilter(obj, event)

    def _on_mouse_moved(self, scene_pos):
        vb = self.plot_widget.getViewBox()
        if not vb.sceneBoundingRect().contains(scene_pos):
            return
        mouse_pt = vb.mapSceneToView(scene_pos)
        # Lưu khoảng cách tới mép phải để điểm dóng trôi cùng sóng
        self._hover_x = float(mouse_pt.x()) - time.time()
        self._update_hover(self._hover_x)

    def _update_hover(self, rel_x: float):
        if self._last_x_dense is None:
            return
        x = time.time() + rel_x
        idx = int(np.clip(np.searchsorted(self._last_x_dense, x), 0, len(self._last_x_dense) - 1))
        xd = float(self._last_x_dense[idx])
        d_val = float(self._last_down[idx])
        u_val = float(self._last_up[idx])

        self.v_line.setPos(xd)
        self.v_line.show()
        self.hover_marker.setData([xd], [d_val])
        self.hover_marker.show()

        t_str = time.strftime("%H:%M:%S", time.localtime(xd))
        self.hover_badge.setText(
            f"<b>{t_str}</b><br>"
            f"<span style='color:#FBBF24;'>Tải xuống: {format_speed(d_val)}</span><br>"
            f"<span style='color:#FB7185;'>Tải lên: {format_speed(u_val)}</span>"
        )
        self.hover_badge.adjustSize()
        vb = self.plot_widget.getViewBox()
        scene_pt = vb.mapViewToScene(QtCore.QPointF(xd, d_val))
        view_pt = self.plot_widget.mapFromScene(scene_pt)
        bx = view_pt.x() + 12
        if bx + self.hover_badge.width() > self.plot_widget.width() - 4:
            bx = view_pt.x() - self.hover_badge.width() - 12
        by = max(4, min(view_pt.y() - self.hover_badge.height() // 2, self.plot_widget.height() - self.hover_badge.height() - 30))
        self.hover_badge.move(int(bx), int(by))
        self.hover_badge.show()
        self.hover_badge.raise_()
