"""
Bộ quy chuẩn thiết kế dùng chung (Design Tokens & Style Helpers - Presentation Layer):
- Một bảng màu trung tính duy nhất cho toàn bộ giao diện (nền trắng, chữ xám đậm, một màu nhấn xanh dương).
- Màu ngữ nghĩa chỉ dùng cho trạng thái: xanh lá (cho phép / online), đỏ (chặn), hổ phách (giới hạn).
- Các hàm sinh stylesheet cho nút bấm, ô nhập, combobox, bảng và thẻ, để mọi trang có cùng một phong cách
  phẳng, gọn, không dùng biểu tượng hay emoji trang trí.
"""

# ---------------------------------------------------------------------------
# BẢNG MÀU
# ---------------------------------------------------------------------------
TEXT = "#0F172A"          # Chữ chính
TEXT_2 = "#475569"        # Chữ phụ
MUTED = "#94A3B8"         # Chữ mờ, giá trị bằng 0
FAINT = "#CBD5E1"         # Viền đậm
BORDER = "#E2E8F0"        # Viền mặc định
DIVIDER = "#F1F5F9"       # Đường kẻ giữa các dòng
SURFACE = "#FFFFFF"       # Nền thẻ / bảng
SUBTLE = "#F8FAFC"        # Nền nhạt (hover, thanh phụ)

PRIMARY = "#2563EB"
PRIMARY_HOVER = "#1D4ED8"
PRIMARY_SOFT = "#EFF6FF"

SUCCESS = "#15803D"
SUCCESS_SOFT = "#F0FDF4"
DANGER = "#B91C1C"
DANGER_SOFT = "#FEF2F2"
DANGER_BORDER = "#FECACA"
WARNING = "#B45309"
WARNING_SOFT = "#FFFBEB"

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"

CONTROL_HEIGHT = 30


def _chevron_path() -> str:
    """Ghi một mũi tên chevron SVG nhỏ ra thư mục tạm để dùng làm mũi tên của QComboBox."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "pbl4_ui_chevron_down.svg")
    if not os.path.exists(path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                    '<path d="M3 4.5 L6 7.5 L9 4.5" fill="none" stroke="#64748B" stroke-width="1.5" '
                    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
                )
        except OSError:
            return ""
    return path.replace("\\", "/")


def _check_icon_path() -> str:
    """Dấu tích trắng cho QCheckBox khi được chọn."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "pbl4_ui_check_white.svg")
    if not os.path.exists(path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                    '<path d="M2.5 6.2 L5 8.5 L9.5 3.5" fill="none" stroke="#FFFFFF" stroke-width="1.8" '
                    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
                )
        except OSError:
            return ""
    return path.replace("\\", "/")


def check_box() -> str:
    return f"""
        QCheckBox {{ font-size: 12px; color: {TEXT}; spacing: 10px; background: transparent; }}
        QCheckBox::indicator {{
            width: 16px; height: 16px; border: 1px solid {FAINT}; border-radius: 4px; background-color: {SURFACE};
        }}
        QCheckBox::indicator:hover {{ border-color: {PRIMARY}; }}
        QCheckBox::indicator:checked {{
            background-color: {PRIMARY}; border-color: {PRIMARY}; image: url("{_check_icon_path()}");
        }}
    """


# ---------------------------------------------------------------------------
# NÚT BẤM
# ---------------------------------------------------------------------------
def button_primary(padding: str = "4px 14px") -> str:
    return f"""
        QPushButton {{
            background-color: {PRIMARY}; color: #FFFFFF; border: none; border-radius: 6px;
            padding: {padding}; font-size: 12px; font-weight: 600;
        }}
        QPushButton:hover {{ background-color: {PRIMARY_HOVER}; }}
        QPushButton:disabled {{ background-color: {FAINT}; }}
    """


def button_secondary(padding: str = "4px 14px") -> str:
    return f"""
        QPushButton {{
            background-color: {SURFACE}; color: {TEXT_2}; border: 1px solid {FAINT}; border-radius: 6px;
            padding: {padding}; font-size: 12px; font-weight: 600;
        }}
        QPushButton:hover {{ background-color: {SUBTLE}; color: {TEXT}; border-color: {MUTED}; }}
    """


def button_danger_outline(padding: str = "4px 14px") -> str:
    return f"""
        QPushButton {{
            background-color: {SURFACE}; color: {DANGER}; border: 1px solid {DANGER_BORDER}; border-radius: 6px;
            padding: {padding}; font-size: 12px; font-weight: 600;
        }}
        QPushButton:hover {{ background-color: {DANGER_SOFT}; }}
    """


def button_ghost() -> str:
    return f"""
        QPushButton {{
            background-color: transparent; color: {PRIMARY}; border: none; border-radius: 6px;
            padding: 4px 10px; font-size: 12px; font-weight: 600;
        }}
        QPushButton:hover {{ background-color: {PRIMARY_SOFT}; }}
    """


# ---------------------------------------------------------------------------
# Ô NHẬP & COMBOBOX
# ---------------------------------------------------------------------------
def line_edit() -> str:
    return f"""
        QLineEdit {{
            background-color: {SURFACE}; border: 1px solid {FAINT}; border-radius: 6px;
            padding: 4px 10px; font-size: 12px; color: {TEXT};
        }}
        QLineEdit:focus {{ border: 1px solid {PRIMARY}; }}
    """


def combo_box(min_width: int = 0) -> str:
    width_rule = f"min-width: {min_width}px;" if min_width else ""
    return f"""
        QComboBox {{
            background-color: {SURFACE}; border: 1px solid {FAINT}; border-radius: 6px;
            padding: 4px 10px; font-size: 12px; color: {TEXT}; {width_rule}
        }}
        QComboBox:hover {{ border-color: {MUTED}; }}
        QComboBox:focus {{ border: 1px solid {PRIMARY}; }}
        QComboBox::drop-down {{ border: none; width: 26px; }}
        QComboBox::down-arrow {{ image: url("{_chevron_path()}"); width: 12px; height: 12px; }}
        QComboBox QAbstractItemView {{
            background-color: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER};
            selection-background-color: {PRIMARY_SOFT}; selection-color: {TEXT}; padding: 4px; outline: none;
        }}
    """


# ---------------------------------------------------------------------------
# BẢNG DỮ LIỆU
# ---------------------------------------------------------------------------
def table(row_padding: str = "4px 10px") -> str:
    return f"""
        QTableWidget {{
            background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
            gridline-color: transparent; font-size: 12px; color: {TEXT};
            selection-background-color: {PRIMARY_SOFT}; selection-color: {TEXT}; outline: none;
        }}
        QHeaderView::section {{
            background-color: {SUBTLE}; color: {TEXT_2}; font-size: 11px; font-weight: 600;
            border: none; border-bottom: 1px solid {BORDER}; padding: 8px 10px;
        }}
        QTableWidget::item {{ border-bottom: 1px solid {DIVIDER}; padding: {row_padding}; }}
        QTableWidget::item:selected {{ background-color: {PRIMARY_SOFT}; color: {TEXT}; }}
    """


# ---------------------------------------------------------------------------
# NHÃN & THẺ
# ---------------------------------------------------------------------------
def page_title() -> str:
    return f"font-size: 18px; font-weight: 700; color: {TEXT}; background: transparent; border: none;"


def page_subtitle() -> str:
    return f"font-size: 12px; color: {TEXT_2}; background: transparent; border: none;"


def section_title() -> str:
    return f"font-size: 13px; font-weight: 700; color: {TEXT}; background: transparent; border: none;"


def field_label() -> str:
    return f"font-size: 12px; font-weight: 600; color: {TEXT_2}; background: transparent; border: none;"


def caption() -> str:
    return f"font-size: 11px; font-weight: 600; color: {MUTED}; background: transparent; border: none;"


def card(object_name: str, background: str = SURFACE) -> str:
    return f"""
        QFrame#{object_name} {{
            background-color: {background}; border: 1px solid {BORDER}; border-radius: 10px;
        }}
    """


def status_chip(kind: str) -> str:
    """Nhãn trạng thái dạng chữ trên nền nhạt: success / danger / warning / neutral."""
    palette = {
        "success": (SUCCESS, SUCCESS_SOFT),
        "danger": (DANGER, DANGER_SOFT),
        "warning": (WARNING, WARNING_SOFT),
        "neutral": (TEXT_2, DIVIDER),
    }
    fg, bg = palette.get(kind, palette["neutral"])
    return (
        f"color: {fg}; background-color: {bg}; border: none; border-radius: 4px; "
        f"font-size: 11px; font-weight: 700; padding: 3px 8px;"
    )


# ---------------------------------------------------------------------------
# STYLESHEET TOÀN CỤC (thanh cuộn, menu, tooltip)
# ---------------------------------------------------------------------------
GLOBAL_EXTRAS = f"""
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {FAINT}; border-radius: 3px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {MUTED}; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {FAINT}; border-radius: 3px; min-width: 30px; }}
    QScrollBar::handle:horizontal:hover {{ background: {MUTED}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; border: none; background: none; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
    QMenu {{ background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 4px; color: {TEXT}; font-size: 12px; }}
    QMenu::item:selected {{ background-color: {PRIMARY_SOFT}; color: {TEXT}; }}
    QToolTip {{ background-color: {TEXT}; color: #FFFFFF; border: none; padding: 4px 8px; font-size: 11px; }}
"""
