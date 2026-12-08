"""Warm Crafted Studio presentation layer for the PySide6 click assistant.

Only affects visual styling, reusable widgets and app icons; no input,
timing or recognition logic lives here.
"""
from __future__ import annotations

import ctypes as C
import functools
import html
import math
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    from ctypes import wintypes as W
else:
    W = None

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FONT = "Microsoft YaHei UI"
MONO = "Cascadia Mono"
MONO_FALLBACK = "Consolas"

# Warm Crafted Studio palette (Version 3)
BG = "#F5F2EB"
HEADER_BG = "#FFFDF9"
SURFACE = "#FFFFFF"
SURFACE_WARM = "#FAF8F4"
RECESSED = "#F4EFE6"
TRACK = "#E9E3D8"
BORDER = "#E5DFD3"
BORDER_STRONG = "#D6CEC0"
OUTER_BORDER = "#D9D1C3"

TEXT = "#1E2430"
MUTED = "#6B665E"
FAINT = "#979187"

ACCENT = "#DC6B19"
ACCENT_HOVER = "#C75E12"
ACCENT_PRESSED = "#AD4F0C"
ACCENT_SOFT = "#F9E7D6"
ACCENT_SOFT_TEXT = "#B6520E"
ACCENT_DISABLED = "#E5B998"

DARK = "#1E2430"
DARK_HOVER = "#2A3242"
DARK_PRESSED = "#151A24"
DARK_DISABLED = "#8E949E"

DANGER = "#C93B2F"
DANGER_SOFT = "#FDF2F1"
DANGER_HOVER = "#FBE5E3"
DANGER_PRESSED = "#F6D4D0"
DANGER_BORDER = "#DFA6A0"

SUCCESS = "#1E874B"
SUCCESS_SOFT = "#DDF2E4"
SUCCESS_TINT = "#F4FBF6"
SUCCESS_BORDER = "#B6DFC3"

WARN = "#B8640B"
WARN_SOFT = "#FDF0D8"
WARN_BORDER = "#ECC98D"

INFO = "#5C564E"
INFO_SOFT = "#F0EBE1"

TONES = dict(
    info=(INFO, INFO_SOFT),
    ok=(SUCCESS, SUCCESS_SOFT),
    warn=(WARN, WARN_SOFT),
    error=(DANGER, DANGER_SOFT),
)

STATES = dict(
    idle=("● 就绪", SUCCESS, SUCCESS_SOFT),
    busy=("● 运行中", ACCENT_SOFT_TEXT, ACCENT_SOFT),
    pending=("● 等待 F6 记录", WARN, WARN_SOFT),
)

_ERROR_WORDS = (
    "失败", "错误", "本次停止", "未完成", "已停止：", "超过", "错过", "不可用", "须为", "须在",
    "无法创建", "无法滚动", "无法保存", "无法显示", "未识别到", "已取消点击", "未点击",
)
_WARN_WORDS = (
    "但", "已停止", "已取消", "取消", "请先", "请检查", "无法确认", "可能消耗", "尚未", "已达",
)
_OK_WORDS = (
    "完成", "已发送", "已校准", "已识别", "已定位", "已保存", "命中", "已选择", "已使用",
    "已新建", "已删除", "已重命名", "可选择录制后运行", "已对时",
)


def classify(message: str) -> str:
    """Pick a colour tone for a status message (cosmetic only)."""
    if any(word in message for word in _ERROR_WORDS):
        return "error"
    if any(word in message for word in _WARN_WORDS):
        return "warn"
    if any(word in message for word in _OK_WORDS):
        return "ok"
    return "info"


@functools.lru_cache(maxsize=1)
def _icon_master() -> Image.Image:
    """Draw the warm amber stopwatch icon once at 1024 px."""
    ss = 1024
    y, x = np.mgrid[0:ss, 0:ss].astype(np.float32) / (ss - 1)
    t = (x * 0.35 + y * 0.65)[..., None]
    top = np.array((238, 128, 42, 255), np.float32)
    bottom = np.array((198, 86, 18, 255), np.float32)
    bg = Image.fromarray((top * (1 - t) + bottom * t).astype(np.uint8), "RGBA")
    glow = Image.new("RGBA", (ss, ss), (255, 255, 255, 0))
    ImageDraw.Draw(glow).ellipse((-ss * 0.3, -ss * 0.85, ss * 1.3, ss * 0.42), fill=(255, 255, 255, 28))
    bg = Image.alpha_composite(bg, glow)
    mask = Image.new("L", (ss, ss), 0)
    m = ss * 0.035
    ImageDraw.Draw(mask).rounded_rectangle((m, m, ss - m, ss - m), radius=ss * 0.24, fill=255)
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    img.paste(bg, (0, 0), mask)

    white = (255, 255, 255, 255)
    fg = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(fg)
    cx, cy, r = ss * 0.5, ss * 0.555, ss * 0.28
    ring_w = round(ss * 0.062)
    # Crown & stem
    d.rounded_rectangle((cx - ss * 0.09, cy - r - ss * 0.135, cx + ss * 0.09, cy - r - ss * 0.065),
                        radius=ss * 0.03, fill=white)
    d.rectangle((cx - ss * 0.032, cy - r - ss * 0.08, cx + ss * 0.032, cy - r + ss * 0.015), fill=white)
    # Side pusher
    a = math.radians(-42)
    x1, y1 = cx + (r + ss * 0.005) * math.cos(a), cy + (r + ss * 0.005) * math.sin(a)
    x2, y2 = cx + (r + ss * 0.075) * math.cos(a), cy + (r + ss * 0.075) * math.sin(a)
    d.line((x1, y1, x2, y2), fill=white, width=round(ss * 0.052))
    d.ellipse((x2 - ss * 0.026, y2 - ss * 0.026, x2 + ss * 0.026, y2 + ss * 0.026), fill=white)
    # Crisp ring outline
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=white, width=ring_w)
    # Hands (12 o'clock and ~2 o'clock)
    d.line((cx, cy, cx, cy - r * 0.54), fill=white, width=round(ss * 0.05))
    a2 = math.radians(-35)
    d.line((cx, cy, cx + r * 0.44 * math.cos(a2), cy + r * 0.44 * math.sin(a2)), fill=white, width=round(ss * 0.045))
    d.ellipse((cx - ss * 0.038, cy - ss * 0.038, cx + ss * 0.038, cy + ss * 0.038), fill=white)

    shade = Image.new("RGBA", (ss, ss), (110, 38, 0, 0))
    shade.putalpha(fg.split()[3].point(lambda v: v * 85 // 255))
    shade = shade.filter(ImageFilter.GaussianBlur(ss * 0.02))
    img.alpha_composite(shade, (0, round(ss * 0.018)))
    img.alpha_composite(fg)
    return img


def icon_image(size: int = 256) -> Image.Image:
    return _icon_master().resize((size, size), Image.Resampling.LANCZOS)


def save_ico(path: str | Path) -> None:
    icon_image(256).save(path, sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])


# ---------------------------------------------------------------------------
# PySide6 UI layer (imported lazily so build.ps1 can call save_ico cleanly)
# ---------------------------------------------------------------------------
try:
    from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
    from PySide6.QtGui import (
        QColor,
        QFont,
        QFontMetrics,
        QGuiApplication,
        QIcon,
        QImage,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QPolygonF,
        QTextCursor,
    )
    from PySide6.QtWidgets import (
        QAbstractButton,
        QComboBox,
        QFrame,
        QGraphicsDropShadowEffect,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QVBoxLayout,
        QWidget,
    )
    HAS_QT = True
except ImportError:
    HAS_QT = False


if HAS_QT:
    def pil_to_qpixmap(pil_img: Image.Image) -> QPixmap:
        rgba = pil_img.convert("RGBA")
        data = rgba.tobytes("raw", "RGBA")
        qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
        return QPixmap.fromImage(qimg.copy())

    def bgr_to_qpixmap(bgr: np.ndarray) -> QPixmap:
        rgb = np.ascontiguousarray(bgr[:, :, ::-1])
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, w * ch, QImage.Format.Format_RGB888)
        return QPixmap.fromImage(qimg.copy())

    def icon_pixmap(size: int = 38) -> QPixmap:
        # Render at 2x for sharp HiDPI display
        pm = pil_to_qpixmap(icon_image(size * 2))
        pm.setDevicePixelRatio(2.0)
        return pm

    def make_qicon() -> QIcon:
        icon = QIcon()
        for sz in (16, 24, 32, 48, 64, 128):
            icon.addPixmap(pil_to_qpixmap(icon_image(sz)))
        return icon

    def apply_win11_effects(widget: QWidget) -> None:
        """Enable Windows 11 native DWM rounded corners and drop shadow if available."""
        try:
            hwnd = int(widget.winId())
            dwm = C.WinDLL("dwmapi")
            # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
            pref = C.c_int(2)
            dwm.DwmSetWindowAttribute(C.c_void_p(hwnd), C.c_uint(33), C.byref(pref), C.sizeof(pref))
            # Subtle native frame shadow
            class MARGINS(C.Structure):
                _fields_ = [("left", C.c_int), ("right", C.c_int), ("top", C.c_int), ("bottom", C.c_int)]
            margins = MARGINS(1, 1, 1, 1)
            dwm.DwmExtendFrameIntoClientArea(C.c_void_p(hwnd), C.byref(margins))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Windows native frameless resize, Aero Snap & DPI-aware hit-testing
    # ------------------------------------------------------------------
    WM_NCCALCSIZE = 0x0083
    WM_NCHITTEST = 0x0084

    HTCLIENT = 1
    HTCAPTION = 2
    HTLEFT = 10
    HTRIGHT = 11
    HTTOP = 12
    HTTOPLEFT = 13
    HTTOPRIGHT = 14
    HTBOTTOM = 15
    HTBOTTOMLEFT = 16
    HTBOTTOMRIGHT = 17

    if sys.platform == "win32" and W is not None:
        _U32 = C.WinDLL("user32", use_last_error=True)
        _SHELL32 = C.WinDLL("shell32", use_last_error=True)
        _IS_64 = C.sizeof(C.c_void_p) == 8
        _get_window_long = _U32.GetWindowLongPtrW if _IS_64 else _U32.GetWindowLongW
        _set_window_long = _U32.SetWindowLongPtrW if _IS_64 else _U32.SetWindowLongW
        _get_window_long.restype = C.c_ssize_t
        _get_window_long.argtypes = (W.HWND, C.c_int)
        _set_window_long.restype = C.c_ssize_t
        _set_window_long.argtypes = (W.HWND, C.c_int, C.c_ssize_t)
        _U32.SetWindowPos.restype = W.BOOL
        _U32.SetWindowPos.argtypes = (W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
        _U32.GetWindowRect.restype = W.BOOL
        _U32.GetWindowRect.argtypes = (W.HWND, C.POINTER(W.RECT))
        _U32.ScreenToClient.restype = W.BOOL
        _U32.ScreenToClient.argtypes = (W.HWND, C.POINTER(W.POINT))
        _U32.IsZoomed.restype = W.BOOL
        _U32.IsZoomed.argtypes = (W.HWND,)
        _U32.MonitorFromWindow.restype = W.HMONITOR
        _U32.MonitorFromWindow.argtypes = (W.HWND, W.DWORD)
        _U32.GetMonitorInfoW.restype = W.BOOL
        _U32.GetMonitorInfoW.argtypes = (W.HMONITOR, C.c_void_p)
        _SHELL32.SHAppBarMessage.restype = C.c_size_t
        _SHELL32.SHAppBarMessage.argtypes = (W.DWORD, C.c_void_p)

        _GWL_STYLE = -16
        _WS_THICKFRAME = 0x00040000
        _WS_CAPTION = 0x00C00000
        _WS_MAXIMIZEBOX = 0x00010000
        _WS_MINIMIZEBOX = 0x00020000
        _WS_SYSMENU = 0x00080000
        _SWP_NOSIZE = 0x0001
        _SWP_NOMOVE = 0x0002
        _SWP_NOZORDER = 0x0004
        _SWP_NOACTIVATE = 0x0010
        _SWP_FRAMECHANGED = 0x0020
        _MONITOR_DEFAULTTONEAREST = 2
        _ABM_GETSTATE = 0x00000004
        _ABM_GETTASKBARPOS = 0x00000005
        _ABS_AUTOHIDE = 0x00000001
        _ABE_LEFT = 0
        _ABE_TOP = 1
        _ABE_RIGHT = 2
        _ABE_BOTTOM = 3

        class _NCCALCSIZE_PARAMS(C.Structure):
            _fields_ = [("rgrc", W.RECT * 3), ("lppos", C.c_void_p)]

        class _MONITORINFO(C.Structure):
            _fields_ = [
                ("cbSize", W.DWORD),
                ("rcMonitor", W.RECT),
                ("rcWork", W.RECT),
                ("dwFlags", W.DWORD),
            ]

        class _APPBARDATA(C.Structure):
            _fields_ = [
                ("cbSize", W.DWORD),
                ("hWnd", W.HWND),
                ("uCallbackMessage", W.UINT),
                ("uEdge", W.UINT),
                ("rc", W.RECT),
                ("lParam", C.c_ssize_t),
            ]

    def _is_widget_interactive_at(container: QWidget, pos: QPoint) -> bool:
        child = container.childAt(pos)
        while child is not None and child is not container:
            if (
                child.isVisible()
                and not child.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                and isinstance(child, (QAbstractButton, QComboBox, QLineEdit, SegmentedToggle, UnderlineTabs))
            ):
                return True
            child = child.parentWidget()
        return False

    def enable_native_frameless_resize(window: QWidget) -> bool:
        """Enable Win32 thick-frame styles on a frameless Qt window for native resize & Aero Snap.

        Pair with `handle_frameless_native_event` in the window's `nativeEvent` so
        `WM_NCCALCSIZE` removes the standard non-client border and keeps maximize
        inside the monitor work area. Safe to call multiple times (idempotent).
        """
        if sys.platform != "win32" or W is None:
            return False
        try:
            hwnd = int(window.winId())
            if not hwnd:
                return False
            style = _get_window_long(hwnd, _GWL_STYLE)
            desired = _WS_THICKFRAME | _WS_CAPTION | _WS_MAXIMIZEBOX | _WS_MINIMIZEBOX | _WS_SYSMENU
            if (style & desired) != desired:
                _set_window_long(hwnd, _GWL_STYLE, style | desired)
                _U32.SetWindowPos(
                    hwnd,
                    0,
                    0,
                    0,
                    0,
                    0,
                    _SWP_FRAMECHANGED | _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE,
                )
            return True
        except Exception:
            return False

    def handle_frameless_nchittest(
        window: QWidget,
        message,
        *,
        border_px: int = 7,
        titlebar_widget: QWidget | None = None,
    ) -> tuple[bool, int]:
        """Handle Win32 `WM_NCHITTEST` in physical screen coords (DPI-aware, never uses QCursor.pos)."""
        if sys.platform != "win32" or W is None:
            return False, 0
        try:
            msg = W.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0
        if msg.message != WM_NCHITTEST or not msg.hWnd:
            return False, 0

        rect = W.RECT()
        if not _U32.GetWindowRect(msg.hWnd, C.byref(rect)):
            return False, 0
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return False, 0

        x = C.c_short(msg.lParam & 0xFFFF).value
        y = C.c_short((msg.lParam >> 16) & 0xFFFF).value
        if not (rect.left <= x <= rect.right and rect.top <= y <= rect.bottom):
            return False, 0

        dpr = max(1.0, float(window.devicePixelRatioF()))
        is_maximized = window.isMaximized() or window.isFullScreen() or bool(_U32.IsZoomed(msg.hWnd))

        if not is_maximized and border_px > 0:
            border = max(5, round(border_px * dpr))
            can_x = window.minimumWidth() < window.maximumWidth()
            can_y = window.minimumHeight() < window.maximumHeight()
            left = can_x and (x < rect.left + border)
            right = can_x and (x >= rect.right - border)
            top = can_y and (y < rect.top + border)
            bottom = can_y and (y >= rect.bottom - border)
            if top and left:
                return True, HTTOPLEFT
            if top and right:
                return True, HTTOPRIGHT
            if bottom and left:
                return True, HTBOTTOMLEFT
            if bottom and right:
                return True, HTBOTTOMRIGHT
            if left:
                return True, HTLEFT
            if right:
                return True, HTRIGHT
            if top:
                return True, HTTOP
            if bottom:
                return True, HTBOTTOM

        if titlebar_widget is not None and titlebar_widget.isVisible():
            pt = W.POINT(x, y)
            if _U32.ScreenToClient(msg.hWnd, C.byref(pt)):
                local_pos = QPoint(int(pt.x / dpr), int(pt.y / dpr))
            else:
                local_pos = QPoint(int((x - rect.left) / dpr), int((y - rect.top) / dpr))
            tb_pos = titlebar_widget.mapFrom(window, local_pos)
            if titlebar_widget.rect().contains(tb_pos):
                if hasattr(titlebar_widget, "is_interactive_at"):
                    interactive = titlebar_widget.is_interactive_at(tb_pos)
                else:
                    interactive = _is_widget_interactive_at(titlebar_widget, tb_pos)
                return True, (HTCLIENT if interactive else HTCAPTION)

        return True, HTCLIENT

    def handle_frameless_native_event(
        window: QWidget,
        event_type,
        message,
        *,
        border_px: int = 7,
        titlebar_widget: QWidget | None = None,
    ) -> tuple[bool, int]:
        """Handle Win32 `WM_NCCALCSIZE` (taskbar-safe maximize) and `WM_NCHITTEST` (resize/caption)."""
        if sys.platform != "win32" or W is None or event_type != b"windows_generic_MSG":
            return False, 0
        try:
            msg = W.MSG.from_address(int(message))
        except (TypeError, ValueError):
            return False, 0

        if msg.message == WM_NCCALCSIZE:
            if msg.wParam and msg.hWnd and _U32.IsZoomed(msg.hWnd):
                params = _NCCALCSIZE_PARAMS.from_address(msg.lParam)
                monitor = _U32.MonitorFromWindow(msg.hWnd, _MONITOR_DEFAULTTONEAREST)
                mi = _MONITORINFO()
                mi.cbSize = C.sizeof(_MONITORINFO)
                if monitor and _U32.GetMonitorInfoW(monitor, C.byref(mi)):
                    work = mi.rcWork
                    # Leave 1 px on the auto-hide taskbar edge so Windows can reveal it.
                    if (
                        work.left == mi.rcMonitor.left
                        and work.top == mi.rcMonitor.top
                        and work.right == mi.rcMonitor.right
                        and work.bottom == mi.rcMonitor.bottom
                    ):
                        abd = _APPBARDATA()
                        abd.cbSize = C.sizeof(_APPBARDATA)
                        if _SHELL32.SHAppBarMessage(_ABM_GETSTATE, C.byref(abd)) & _ABS_AUTOHIDE:
                            if _SHELL32.SHAppBarMessage(_ABM_GETTASKBARPOS, C.byref(abd)):
                                if abd.uEdge == _ABE_LEFT:
                                    work.left += 1
                                elif abd.uEdge == _ABE_TOP:
                                    work.top += 1
                                elif abd.uEdge == _ABE_RIGHT:
                                    work.right -= 1
                                elif abd.uEdge == _ABE_BOTTOM:
                                    work.bottom -= 1
                    params.rgrc[0] = work
            return True, 0

        if msg.message == WM_NCHITTEST:
            return handle_frameless_nchittest(
                window,
                message,
                border_px=border_px,
                titlebar_widget=titlebar_widget,
            )

        return False, 0

    def add_card_shadow(widget: QWidget, blur: int = 16, y_offset: int = 3, alpha: int = 18) -> None:
        effect = QGraphicsDropShadowEffect(widget)
        effect.setBlurRadius(blur)
        effect.setOffset(0, y_offset)
        effect.setColor(QColor(82, 64, 42, alpha))
        widget.setGraphicsEffect(effect)

    def build_stylesheet() -> str:
        return f"""
        * {{
            font-family: "{FONT}", "PingFang SC", "Segoe UI", sans-serif;
            color: {TEXT};
        }}
        QMainWindow, QDialog {{
            background-color: {BG};
        }}
        QWidget#RootContainer {{
            background-color: {BG};
            border: 1px solid {OUTER_BORDER};
        }}
        QWidget#RootContainer[windowMaximized="true"] {{
            border: none;
        }}
        QScrollArea#ResponsiveScroll {{
            background: transparent;
            border: none;
        }}
        QScrollArea#ResponsiveScroll > QWidget > QWidget,
        QWidget#ScrollContent {{
            background: transparent;
            border: none;
        }}
        QFrame#HeaderBar {{
            background-color: {HEADER_BG};
            border-bottom: 1px solid {BORDER};
        }}
        QFrame#Card {{
            background-color: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 14px;
        }}
        QFrame#RecessedBox {{
            background-color: {RECESSED};
            border: 1px solid {BORDER};
            border-radius: 11px;
        }}
        QLabel#CardTitle {{
            font-size: 15px;
            font-weight: 700;
            color: {TEXT};
            background: transparent;
        }}
        QLabel#AppTitle {{
            font-size: 16px;
            font-weight: 700;
            color: {TEXT};
            background: transparent;
        }}
        QLabel#MutedText {{
            font-size: 12px;
            color: {MUTED};
            background: transparent;
        }}
        QLabel#FootnoteText {{
            font-size: 11.5px;
            color: {FAINT};
            background: transparent;
        }}
        QLabel#FieldLabel {{
            font-size: 13px;
            font-weight: 600;
            color: {TEXT};
            background: transparent;
        }}
        QLabel#ReadoutDigits {{
            font-family: "{MONO}", "{MONO_FALLBACK}", monospace;
            font-size: 34px;
            font-weight: 600;
            color: {TEXT};
            letter-spacing: 1px;
            background: transparent;
        }}
        QLabel#ReadoutDigits[compact="true"] {{
            font-size: 28px;
        }}
        QLabel#ReadoutSub {{
            font-size: 12.5px;
            font-weight: 500;
            color: {MUTED};
            background: transparent;
        }}
        QLabel#WorkflowSteps {{
            font-size: 12px;
            color: {MUTED};
            background: transparent;
        }}
        QLabel#HotkeyLegend {{
            font-family: "{FONT}", "Segoe UI", sans-serif;
            font-size: 12px;
            color: {MUTED};
            background: transparent;
        }}
        QLabel#FooterNotice {{
            font-size: 12px;
            color: {MUTED};
            background: transparent;
        }}
        QLabel#FooterMark {{
            font-size: 12px;
            font-weight: 600;
            color: {MUTED};
            background: transparent;
        }}

        /* Secondary outline buttons */
        QPushButton#OutlineButton {{
            background-color: {SURFACE_WARM};
            color: {TEXT};
            border: 1px solid {BORDER_STRONG};
            border-radius: 9px;
            padding: 6px 13px;
            font-size: 12.5px;
            font-weight: 600;
        }}
        QPushButton#OutlineButton:hover {{
            background-color: {RECESSED};
            border-color: #C4BAA9;
        }}
        QPushButton#OutlineButton:pressed {{
            background-color: {TRACK};
        }}
        QPushButton#OutlineButton:disabled {{
            color: {FAINT};
            background-color: {SURFACE_WARM};
            border-color: {BORDER};
        }}

        /* Pill footer button */
        QPushButton#PillGhostButton {{
            background-color: {SURFACE_WARM};
            color: {TEXT};
            border: 1px solid {BORDER_STRONG};
            border-radius: 13px;
            min-height: 26px;
            max-height: 26px;
            padding: 0px 15px;
            font-size: 12px;
            font-weight: 600;
        }}
        QPushButton#PillGhostButton:hover {{
            background-color: {RECESSED};
            border-color: {ACCENT};
            color: {ACCENT_SOFT_TEXT};
        }}
        QPushButton#PillGhostButton:pressed {{
            background-color: {ACCENT_SOFT};
        }}

        /* Warm primary CTA button (auto calibrate) */
        QPushButton#AccentButton {{
            background-color: {ACCENT};
            color: #FFFFFF;
            border: none;
            border-radius: 10px;
            padding: 10px 16px;
            font-size: 14px;
            font-weight: 700;
        }}
        QPushButton#AccentButton:hover {{
            background-color: {ACCENT_HOVER};
        }}
        QPushButton#AccentButton:pressed {{
            background-color: {ACCENT_PRESSED};
        }}
        QPushButton#AccentButton:disabled {{
            background-color: {ACCENT_DISABLED};
            color: #FFFDF9;
        }}

        /* Window caption buttons */
        QPushButton#WinBtn, QPushButton#WinCloseBtn {{
            background-color: transparent;
            border: none;
            border-radius: 6px;
            font-size: 13px;
            color: {MUTED};
            min-width: 30px;
            max-width: 30px;
            min-height: 24px;
            max-height: 24px;
        }}
        QPushButton#WinBtn:hover {{
            background-color: {TRACK};
            color: {TEXT};
        }}
        QPushButton#WinCloseBtn:hover {{
            background-color: #E84A3C;
            color: #FFFFFF;
        }}

        /* Inputs & ComboBoxes */
        QLineEdit {{
            background-color: {SURFACE_WARM};
            border: 1px solid {BORDER_STRONG};
            border-radius: 8px;
            padding: 5px 10px;
            font-size: 13px;
            color: {TEXT};
            selection-background-color: {ACCENT_SOFT};
            selection-color: {TEXT};
        }}
        QLineEdit:focus {{
            background-color: {SURFACE};
            border: 1.5px solid {ACCENT};
        }}
        QLineEdit:disabled {{
            color: {FAINT};
            background-color: {RECESSED};
            border-color: {BORDER};
        }}
        QLineEdit#TimePart {{
            font-family: "{MONO}", "{MONO_FALLBACK}", monospace;
            font-size: 14px;
            font-weight: 700;
            padding: 5px 4px;
            min-width: 38px;
            max-width: 42px;
        }}

        QComboBox {{
            background-color: {SURFACE_WARM};
            border: 1px solid {BORDER_STRONG};
            border-radius: 9px;
            padding: 6px 32px 6px 11px;
            font-size: 13px;
            color: {TEXT};
        }}
        QComboBox:hover {{
            border-color: #C2B8A6;
            background-color: {SURFACE};
        }}
        QComboBox:on {{
            border: 1.5px solid {ACCENT};
            background-color: {SURFACE};
        }}
        QComboBox:disabled {{
            color: {FAINT};
            background-color: {RECESSED};
            border-color: {BORDER};
        }}
        QComboBox::drop-down {{
            border: none;
            width: 28px;
        }}
        QComboBox::down-arrow {{
            image: none;
        }}
        QComboBox QAbstractItemView {{
            background-color: {SURFACE};
            border: 1px solid {BORDER_STRONG};
            border-radius: 8px;
            padding: 4px;
            outline: 0;
            selection-background-color: {ACCENT_SOFT};
            selection-color: {ACCENT_SOFT_TEXT};
        }}
        QComboBox QAbstractItemView::item {{
            min-height: 28px;
            padding: 4px 10px;
            border-radius: 6px;
        }}

        /* Scrollbars */
        QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 3px 1px 3px 1px;
        }}
        QScrollBar::handle:vertical {{
            background: #D6CEC0;
            border-radius: 4px;
            min-height: 26px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: #BEB4A3;
        }}
        QScrollBar::handle:vertical:pressed {{
            background: #A99E8C;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: transparent;
            height: 0px;
        }}
        QScrollArea#ResponsiveScroll QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 4px 2px 4px 1px;
        }}
        QScrollArea#ResponsiveScroll QScrollBar::handle:vertical {{
            background: #D6CEC0;
            border-radius: 4px;
            min-height: 30px;
        }}
        QScrollArea#ResponsiveScroll QScrollBar::handle:vertical:hover {{
            background: #BEB4A3;
        }}
        QScrollArea#ResponsiveScroll QScrollBar::handle:vertical:pressed {{
            background: #A99E8C;
        }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 0px;
        }}
        QScrollBar::handle:horizontal,
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
            background: transparent;
            width: 0px;
            height: 0px;
        }}

        /* Log console */
        QPlainTextEdit#LogConsole {{
            background-color: {RECESSED};
            border: 1px solid {BORDER};
            border-radius: 10px;
            padding: 8px 10px;
            font-family: "{FONT}", "Segoe UI", sans-serif;
            font-size: 12px;
            color: {TEXT};
            selection-background-color: {ACCENT_SOFT};
            selection-color: {TEXT};
        }}

        /* MessageBox / Dialog styling */
        QMessageBox {{
            background-color: {BG};
        }}
        QMessageBox QLabel {{
            color: {TEXT};
            font-size: 13px;
        }}
        QMessageBox QPushButton {{
            background-color: {SURFACE};
            color: {TEXT};
            border: 1px solid {BORDER_STRONG};
            border-radius: 8px;
            padding: 6px 16px;
            font-size: 12.5px;
            font-weight: 600;
            min-width: 72px;
        }}
        QMessageBox QPushButton:hover {{
            background-color: {RECESSED};
            border-color: {ACCENT};
        }}
        """

    class ResponsiveScrollArea(QScrollArea):
        """Borderless, transparent vertical-only scroll area styled via `#ResponsiveScroll`."""

        def __init__(self, parent: QWidget | None = None):
            super().__init__(parent)
            self.setObjectName("ResponsiveScroll")
            self.setFrameShape(QFrame.Shape.NoFrame)
            self.setWidgetResizable(True)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            self.viewport().setAutoFillBackground(False)

    class Card(QFrame):
        def __init__(self, parent: QWidget | None = None, *, shadow: bool = True):
            super().__init__(parent)
            self.setObjectName("Card")
            if shadow:
                add_card_shadow(self, blur=16, y_offset=2, alpha=15)

    class PillBadge(QLabel):
        _STYLES = {
            "accent": (ACCENT_SOFT_TEXT, ACCENT_SOFT),
            "stone": (MUTED, TRACK),
            "muted": (MUTED, "#ECE7DD"),
            "success": (SUCCESS, SUCCESS_SOFT),
            "warn": (WARN, WARN_SOFT),
            "error": (DANGER, DANGER_SOFT),
            "info": (INFO, INFO_SOFT),
        }

        def __init__(self, text: str = "", tone: str = "stone", *, bold: bool = True,
                     font_size: float = 11, pad_h: int = 9, pad_v: int = 2,
                     parent: QWidget | None = None):
            super().__init__(text, parent)
            self._tone = tone
            self._bold = bold
            self._font_size = font_size
            self._pad_h = pad_h
            self._pad_v = pad_v
            self.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self.set_tone(tone)

        def set_metrics(self, *, font_size: float | None = None,
                        pad_h: int | None = None, pad_v: int | None = None) -> None:
            if font_size is not None:
                self._font_size = font_size
            if pad_h is not None:
                self._pad_h = pad_h
            if pad_v is not None:
                self._pad_v = pad_v
            self.set_tone(self._tone)

        def set_tone(self, tone: str, text: str | None = None) -> None:
            self._tone = tone
            if text is not None:
                self.setText(text)
            fg, bg = self._STYLES.get(tone, self._STYLES["stone"])
            weight = "700" if self._bold else "500"
            radius = max(8, int((self._font_size + self._pad_v * 2 + 4) // 2))
            self.setStyleSheet(
                f"background-color: {bg}; color: {fg}; border: none; "
                f"border-radius: {radius}px; padding: {self._pad_v}px {self._pad_h}px; "
                f"font-size: {self._font_size}px; font-weight: {weight};"
            )

    class WarmComboBox(QComboBox):
        """QComboBox with a crisp vector-painted warm chevron arrow and reliable placeholder."""

        def __init__(self, parent: QWidget | None = None):
            super().__init__(parent)
            self._placeholder = ""
            self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.setMinimumContentsLength(8)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        def minimumSizeHint(self) -> QSize:
            sh = super().minimumSizeHint()
            return QSize(110, max(32, sh.height()))

        def sizeHint(self) -> QSize:
            sh = super().sizeHint()
            return QSize(max(160, min(sh.width(), 260)), max(34, sh.height()))

        def set_placeholder(self, text: str) -> None:
            self._placeholder = text
            self.update()

        def showPopup(self) -> None:
            view = self.view()
            if view is not None:
                fm = view.fontMetrics()
                max_w = 0
                for idx in range(self.count()):
                    max_w = max(max_w, fm.horizontalAdvance(self.itemText(idx)))
                screen = self.screen() or QGuiApplication.primaryScreen()
                avail_w = screen.availableGeometry().width() if screen is not None else 800
                desired = max(self.width(), min(max_w + 42, max(self.width(), avail_w - 32)))
                view.setMinimumWidth(desired)
            super().showPopup()

        def paintEvent(self, event) -> None:
            super().paintEvent(event)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.currentIndex() == -1 and self._placeholder:
                painter.setPen(QColor(MUTED if self.isEnabled() else FAINT))
                painter.setFont(self.font())
                text_rect = QRectF(12.0, 0.0, max(10.0, self.width() - 38.0), float(self.height()))
                elided = painter.fontMetrics().elidedText(
                    self._placeholder, Qt.TextElideMode.ElideRight, int(text_rect.width())
                )
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
            color = QColor(FAINT if not self.isEnabled() else MUTED)
            pen = QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            cx = self.width() - 16
            cy = self.height() / 2.0 + 0.5
            path = QPainterPath()
            path.moveTo(cx - 4.2, cy - 2.2)
            path.lineTo(cx, cy + 2.2)
            path.lineTo(cx + 4.2, cy - 2.2)
            painter.drawPath(path)

    class SegmentedToggle(QFrame):
        """Warm stone pill segmented toggle (猪车护送 | 沙暴来袭)."""
        changed = Signal(int)

        def __init__(self, options: list[str], parent: QWidget | None = None):
            super().__init__(parent)
            self._index = 0
            self._compact = False
            self._buttons: list[QPushButton] = []
            self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self._layout = QHBoxLayout(self)
            for idx, text in enumerate(options):
                btn = QPushButton(text, self)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                btn.clicked.connect(lambda _=False, i=idx: self.set_index(i, emit=True))
                self._layout.addWidget(btn)
                self._buttons.append(btn)
            self._refresh()

        def set_compact(self, compact: bool) -> None:
            compact = bool(compact)
            if compact == self._compact:
                return
            self._compact = compact
            self._refresh()
            self.updateGeometry()

        def current_index(self) -> int:
            return self._index

        def set_option_enabled(self, index: int, enabled: bool) -> None:
            if 0 <= index < len(self._buttons):
                self._buttons[index].setEnabled(enabled)
                self._refresh()

        def set_index(self, index: int, *, emit: bool = False) -> None:
            if not (0 <= index < len(self._buttons)):
                return
            if not self._buttons[index].isEnabled() and emit:
                return
            if index == self._index:
                return
            self._index = index
            self._refresh()
            if emit:
                self.changed.emit(index)

        def _refresh(self) -> None:
            if self._compact:
                frame_radius, btn_radius = 15, 11
                pad_v, pad_h, font_size = 4, 11, 12
                self._layout.setContentsMargins(3, 2, 3, 2)
                self._layout.setSpacing(2)
            else:
                frame_radius, btn_radius = 17, 13
                pad_v, pad_h, font_size = 5, 16, 13
                self._layout.setContentsMargins(4, 3, 4, 3)
                self._layout.setSpacing(3)
            self.setStyleSheet(
                f"QFrame {{ background-color: {TRACK}; border: 1px solid #DFD8CA; border-radius: {frame_radius}px; }}"
            )
            for idx, btn in enumerate(self._buttons):
                active = idx == self._index
                if active:
                    btn.setStyleSheet(
                        f"QPushButton {{ background-color: {SURFACE}; color: {TEXT}; "
                        f"border: 1px solid #E2DBD0; border-radius: {btn_radius}px; "
                        f"padding: {pad_v}px {pad_h}px; font-size: {font_size}px; font-weight: 700; }}"
                    )
                else:
                    btn.setStyleSheet(
                        f"QPushButton {{ background-color: transparent; color: {MUTED}; "
                        f"border: 1px solid transparent; border-radius: {btn_radius}px; "
                        f"padding: {pad_v}px {pad_h}px; font-size: {font_size}px; font-weight: 600; }}"
                        f"QPushButton:hover:!disabled {{ color: {TEXT}; background-color: rgba(255,255,255,0.45); }}"
                        f"QPushButton:disabled {{ color: #B3ACA0; }}"
                    )

    class UnderlineTabs(QWidget):
        """Header right-aligned underline tabs (准备与校准 | 时间与运行设置)."""
        changed = Signal(int)

        def __init__(self, options: list[str], parent: QWidget | None = None):
            super().__init__(parent)
            self._index = 0
            self._compact = False
            self._buttons: list[QPushButton] = []
            self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self._layout = QHBoxLayout(self)
            self._layout.setContentsMargins(0, 0, 0, 0)
            for idx, text in enumerate(options):
                btn = QPushButton(text, self)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                btn.clicked.connect(lambda _=False, i=idx: self.set_index(i, emit=True))
                self._layout.addWidget(btn)
                self._buttons.append(btn)
            self._refresh()

        def set_compact(self, compact: bool) -> None:
            compact = bool(compact)
            if compact == self._compact:
                return
            self._compact = compact
            self._refresh()
            self.updateGeometry()

        def current_index(self) -> int:
            return self._index

        def set_index(self, index: int, *, emit: bool = False) -> None:
            if not (0 <= index < len(self._buttons)) or index == self._index:
                return
            self._index = index
            self._refresh()
            if emit:
                self.changed.emit(index)

        def _refresh(self) -> None:
            if self._compact:
                self._layout.setSpacing(12)
                pad_top, pad_bot, font_size = 3, 5, 12
            else:
                self._layout.setSpacing(16)
                pad_top, pad_bot, font_size = 4, 6, 13
            for idx, btn in enumerate(self._buttons):
                if idx == self._index:
                    btn.setStyleSheet(
                        f"QPushButton {{ background: transparent; color: {TEXT}; border: none; "
                        f"border-bottom: 2.5px solid {ACCENT}; padding: {pad_top}px 2px {pad_bot}px 2px; "
                        f"font-size: {font_size}px; font-weight: 700; }}"
                    )
                else:
                    btn.setStyleSheet(
                        f"QPushButton {{ background: transparent; color: {MUTED}; border: none; "
                        f"border-bottom: 2.5px solid transparent; padding: {pad_top}px 2px {pad_bot}px 2px; "
                        f"font-size: {font_size}px; font-weight: 500; }}"
                        f"QPushButton:hover {{ color: {TEXT}; }}"
                    )

    class CalibrationTile(QPushButton):
        """Interactive 2x2 manual calibration tile matching Version 3."""

        def __init__(self, number_label: str, title: str, parent: QWidget | None = None):
            super().__init__(parent)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.setMinimumWidth(0)
            self.setMinimumHeight(76)
            self._state = "empty"
            self._compact = False

            self._layout = QVBoxLayout(self)
            self._layout.setContentsMargins(14, 10, 14, 10)
            self._layout.setSpacing(6)
            self._layout.addStretch(1)

            self._top_label = QLabel(f"{number_label} {title}", self)
            self._top_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._top_label.setStyleSheet(
                f"font-size: 13.5px; font-weight: 700; color: {TEXT}; background: transparent;"
            )
            self._layout.addWidget(self._top_label)

            self.status_badge = PillBadge("尚未校准", tone="stone", bold=True, font_size=11, pad_h=9, pad_v=2, parent=self)
            self.status_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._layout.addWidget(self.status_badge, 0, Qt.AlignmentFlag.AlignLeft)
            self._layout.addStretch(1)
            self._apply_style()

        def set_compact(self, compact: bool) -> None:
            compact = bool(compact)
            if compact == self._compact:
                return
            self._compact = compact
            if compact:
                self.setMinimumHeight(66)
                self._layout.setContentsMargins(11, 8, 11, 8)
                self._layout.setSpacing(5)
                self._top_label.setStyleSheet(
                    f"font-size: 12.5px; font-weight: 700; color: {TEXT}; background: transparent;"
                )
                self.status_badge.set_metrics(font_size=10.5, pad_h=7, pad_v=2)
            else:
                self.setMinimumHeight(76)
                self._layout.setContentsMargins(14, 10, 14, 10)
                self._layout.setSpacing(6)
                self._top_label.setStyleSheet(
                    f"font-size: 13.5px; font-weight: 700; color: {TEXT}; background: transparent;"
                )
                self.status_badge.set_metrics(font_size=11, pad_h=9, pad_v=2)
            self.updateGeometry()

        def set_status(self, text: str, state: str = "empty") -> None:
            """state in ('empty', 'ok', 'pending')."""
            self._state = state
            tone = {"empty": "stone", "ok": "success", "pending": "warn"}.get(state, "stone")
            self.status_badge.set_tone(tone, text)
            self._apply_style()

        def _apply_style(self) -> None:
            if self._state == "pending":
                bg, border, hover_bg, hover_border = WARN_SOFT, ACCENT, "#FCE8C3", ACCENT
            elif self._state == "ok":
                bg, border, hover_bg, hover_border = SUCCESS_TINT, SUCCESS_BORDER, "#E9F7ED", SUCCESS
            else:
                bg, border, hover_bg, hover_border = SURFACE_WARM, BORDER, "#F3EEE4", ACCENT
            self.setStyleSheet(
                f"CalibrationTile {{ background-color: {bg}; border: 1px solid {border}; border-radius: 11px; text-align: left; }}"
                f"CalibrationTile:hover:!disabled {{ background-color: {hover_bg}; border-color: {hover_border}; }}"
                f"CalibrationTile:pressed:!disabled {{ background-color: {TRACK}; }}"
                f"CalibrationTile:disabled {{ background-color: {RECESSED}; border-color: {BORDER}; }}"
            )

    class HeroActionButton(QPushButton):
        """Custom-painted high-craft primary Start (charcoal + amber) & Stop (crimson outline) CTA."""

        def __init__(self, variant: str, label: str, shortcut: str, parent: QWidget | None = None):
            super().__init__(parent)
            self._variant = variant
            self._label = label
            self._shortcut = shortcut
            self._hovered = False
            self._compact = False
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setMinimumHeight(44 if variant == "start" else 40)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        def set_compact(self, compact: bool) -> None:
            compact = bool(compact)
            if compact == self._compact:
                return
            self._compact = compact
            if compact:
                self.setMinimumHeight(40 if self._variant == "start" else 36)
            else:
                self.setMinimumHeight(44 if self._variant == "start" else 40)
            self.updateGeometry()
            self.update()

        def minimumSizeHint(self) -> QSize:
            return QSize(130, self.minimumHeight())

        def sizeHint(self) -> QSize:
            return QSize(200, self.minimumHeight())

        def enterEvent(self, event) -> None:
            self._hovered = True
            self.update()
            super().enterEvent(event)

        def leaveEvent(self, event) -> None:
            self._hovered = False
            self.update()
            super().leaveEvent(event)

        def paintEvent(self, event) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
            radius = 10.0
            enabled = self.isEnabled()
            down = self.isDown()

            if self._variant == "start":
                if not enabled:
                    bg = QColor(DARK_DISABLED)
                elif down:
                    bg = QColor(DARK_PRESSED)
                elif self._hovered:
                    bg = QColor(DARK_HOVER)
                else:
                    bg = QColor(DARK)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg)
                painter.drawRoundedRect(rect, radius, radius)

                icon_color = QColor("#F0A56B" if not enabled else "#ED8532")
                text_color = QColor("#E7E9ED" if not enabled else "#FFFFFF")
                key_color = QColor("#F0B482" if not enabled else "#ED8532")
            else:
                if not enabled:
                    bg = QColor(SURFACE_WARM)
                    border = QColor(BORDER)
                elif down:
                    bg = QColor(DANGER_PRESSED)
                    border = QColor(DANGER)
                elif self._hovered:
                    bg = QColor(DANGER_HOVER)
                    border = QColor(DANGER)
                else:
                    bg = QColor(SURFACE)
                    border = QColor(DANGER_BORDER)
                painter.setPen(QPen(border, 1.3))
                painter.setBrush(bg)
                painter.drawRoundedRect(rect, radius, radius)

                icon_color = QColor(FAINT if not enabled else DANGER)
                text_color = QColor(FAINT if not enabled else DANGER)
                key_color = text_color

            font = QFont(FONT, 10.5 if self._compact else 11)
            font.setBold(True)
            painter.setFont(font)
            fm = painter.fontMetrics()
            key_text = f" ({self._shortcut})" if self._shortcut else ""
            key_w = fm.horizontalAdvance(key_text)
            icon_w = 11.0
            gap = 8.0
            max_label_w = max(20.0, self.width() - 20.0 - icon_w - gap - key_w)
            label_text = fm.elidedText(self._label, Qt.TextElideMode.ElideRight, int(max_label_w))
            label_w = fm.horizontalAdvance(label_text)
            total_w = icon_w + gap + label_w + key_w
            start_x = max(10.0, (self.width() - total_w) / 2.0)
            cy = self.height() / 2.0

            # Draw crisp vector glyph (play triangle or rounded square)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(icon_color)
            if self._variant == "start":
                tri = QPolygonF([
                    QPointF(start_x + 1.0, cy - 5.5),
                    QPointF(start_x + 10.5, cy),
                    QPointF(start_x + 1.0, cy + 5.5),
                ])
                painter.drawPolygon(tri)
            else:
                painter.drawRoundedRect(QRectF(start_x, cy - 5.0, 10.0, 10.0), 2.2, 2.2)

            baseline = cy + (fm.ascent() - fm.descent()) / 2.0
            text_x = start_x + icon_w + gap
            painter.setPen(text_color)
            painter.drawText(QPointF(text_x, baseline), label_text)
            if key_text:
                painter.setPen(key_color)
                painter.drawText(QPointF(text_x + label_w, baseline), key_text)

    class WarmRadioButton(QAbstractButton):
        """Vector-sharp warm-amber radio button for any Windows DPI with narrow-width wrapping."""
        _TEXT_LEFT = 26

        def __init__(self, text: str, parent: QWidget | None = None):
            super().__init__(parent)
            self.setText(text)
            self.setCheckable(True)
            self.setAutoExclusive(True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            sp.setHeightForWidth(True)
            self.setSizePolicy(sp)
            self.setMinimumHeight(26)

        def hasHeightForWidth(self) -> bool:
            return True

        def heightForWidth(self, width: int) -> int:
            fm = QFontMetrics(QFont(FONT, 10))
            avail = max(60, width - self._TEXT_LEFT - 2)
            flags = int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap)
            rect = fm.boundingRect(QRect(0, 0, avail, 10000), flags, self.text())
            return max(26, rect.height() + 6)

        def minimumSizeHint(self) -> QSize:
            return QSize(120, 26)

        def sizeHint(self) -> QSize:
            fm = QFontMetrics(QFont(FONT, 10))
            return QSize(min(320, fm.horizontalAdvance(self.text()) + self._TEXT_LEFT + 6), max(26, fm.height() + 6))

        def paintEvent(self, event) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = QFont(FONT, 10)
            painter.setFont(font)
            fm = painter.fontMetrics()
            r = 7.5
            cx = r + 2.0
            avail_w = max(20.0, self.width() - (self._TEXT_LEFT + 2.0))
            single_line = fm.horizontalAdvance(self.text()) <= avail_w + 1.0
            cy = (self.height() / 2.0) if single_line else min(self.height() / 2.0, max(12.0, fm.height() / 2.0 + 3.0))
            checked = self.isChecked()
            enabled = self.isEnabled()

            border = QColor(FAINT if not enabled else (ACCENT if checked else BORDER_STRONG))
            painter.setPen(QPen(border, 1.6))
            painter.setBrush(QColor(SURFACE if enabled else RECESSED))
            painter.drawEllipse(QPointF(cx, cy), r, r)

            if checked:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(FAINT if not enabled else ACCENT))
                painter.drawEllipse(QPointF(cx, cy), 4.0, 4.0)

            painter.setPen(QColor(FAINT if not enabled else TEXT))
            if single_line:
                text_rect = QRectF(float(self._TEXT_LEFT), 0.0, avail_w, float(self.height()))
                flags = int(Qt.AlignmentFlag.AlignVCenter) | int(Qt.AlignmentFlag.AlignLeft)
            else:
                text_rect = QRectF(float(self._TEXT_LEFT), 3.0, avail_w, max(18.0, self.height() - 3.0))
                flags = int(Qt.AlignmentFlag.AlignTop) | int(Qt.AlignmentFlag.AlignLeft) | int(Qt.TextFlag.TextWordWrap)
            painter.drawText(text_rect, flags, self.text())

    class WarmCheckBox(QAbstractButton):
        """Vector-sharp warm-amber checkbox for any Windows DPI with narrow-width wrapping."""
        _TEXT_LEFT = 26

        def __init__(self, text: str, parent: QWidget | None = None):
            super().__init__(parent)
            self.setText(text)
            self.setCheckable(True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            sp.setHeightForWidth(True)
            self.setSizePolicy(sp)
            self.setMinimumHeight(26)

        def hasHeightForWidth(self) -> bool:
            return True

        def heightForWidth(self, width: int) -> int:
            fm = QFontMetrics(QFont(FONT, 10))
            avail = max(60, width - self._TEXT_LEFT - 2)
            flags = int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap)
            rect = fm.boundingRect(QRect(0, 0, avail, 10000), flags, self.text())
            return max(26, rect.height() + 6)

        def minimumSizeHint(self) -> QSize:
            return QSize(120, 26)

        def sizeHint(self) -> QSize:
            fm = QFontMetrics(QFont(FONT, 10))
            return QSize(min(320, fm.horizontalAdvance(self.text()) + self._TEXT_LEFT + 6), max(26, fm.height() + 6))

        def paintEvent(self, event) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = QFont(FONT, 10)
            painter.setFont(font)
            fm = painter.fontMetrics()
            size = 15.0
            avail_w = max(20.0, self.width() - (self._TEXT_LEFT + 2.0))
            single_line = fm.horizontalAdvance(self.text()) <= avail_w + 1.0
            cy = (self.height() / 2.0) if single_line else min(self.height() / 2.0, max(12.0, fm.height() / 2.0 + 3.0))
            box = QRectF(2.0, cy - size / 2.0, size, size)
            checked = self.isChecked()
            enabled = self.isEnabled()

            if checked:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(FAINT if not enabled else ACCENT))
                painter.drawRoundedRect(box, 4.0, 4.0)
                pen = QPen(QColor("#FFFFFF"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                path = QPainterPath()
                path.moveTo(box.left() + 3.4, cy + 0.3)
                path.lineTo(box.left() + 6.4, cy + 3.4)
                path.lineTo(box.right() - 3.2, cy - 3.2)
                painter.drawPath(path)
            else:
                painter.setPen(QPen(QColor(FAINT if not enabled else BORDER_STRONG), 1.5))
                painter.setBrush(QColor(SURFACE if enabled else RECESSED))
                painter.drawRoundedRect(box, 4.0, 4.0)

            painter.setPen(QColor(FAINT if not enabled else TEXT))
            if single_line:
                text_rect = QRectF(float(self._TEXT_LEFT), 0.0, avail_w, float(self.height()))
                flags = int(Qt.AlignmentFlag.AlignVCenter) | int(Qt.AlignmentFlag.AlignLeft)
            else:
                text_rect = QRectF(float(self._TEXT_LEFT), 3.0, avail_w, max(18.0, self.height() - 3.0))
                flags = int(Qt.AlignmentFlag.AlignTop) | int(Qt.AlignmentFlag.AlignLeft) | int(Qt.TextFlag.TextWordWrap)
            painter.drawText(text_rect, flags, self.text())

    class SlimProgressBar(QProgressBar):
        """Slim 3px warm-amber indeterminate activity bar."""

        def __init__(self, parent: QWidget | None = None):
            super().__init__(parent)
            self.setTextVisible(False)
            self.setFixedHeight(3)
            self.setRange(0, 100)
            self.setValue(0)
            self.setStyleSheet(
                f"QProgressBar {{ background-color: transparent; border: none; border-radius: 1px; }}"
                f"QProgressBar::chunk {{ background-color: {ACCENT}; border-radius: 1px; }}"
            )

        def set_busy(self, busy: bool) -> None:
            if busy:
                self.setRange(0, 0)
            else:
                self.setRange(0, 100)
                self.setValue(0)

    class StatusBanner(QFrame):
        """Compact tone-tinted latest status strip."""

        def __init__(self, initial: str = "", parent: QWidget | None = None):
            super().__init__(parent)
            self.setMinimumWidth(0)
            layout = QHBoxLayout(self)
            layout.setContentsMargins(10, 6, 10, 6)
            layout.setSpacing(7)
            self.dot = QLabel("●", self)
            self.dot.setFixedWidth(10)
            self.dot.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            self.label = QLabel(initial, self)
            self.label.setMinimumWidth(0)
            self.label.setWordWrap(True)
            layout.addWidget(self.dot)
            layout.addWidget(self.label, 1)
            self.set_message(initial, classify(initial) if initial else "info")

        def set_message(self, text: str, tone: str | None = None) -> None:
            tone = tone or classify(text)
            fg, bg = TONES.get(tone, TONES["info"])
            self.label.setText(text)
            self.setStyleSheet(
                f"StatusBanner {{ background-color: {bg}; border: none; border-radius: 8px; }}"
            )
            self.dot.setStyleSheet(f"color: {fg}; font-size: 9px; background: transparent; padding-top: 2px;")
            self.label.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: 600; background: transparent;")

    class LogConsole(QPlainTextEdit):
        """Read-only timestamped log box matching Version 3."""

        def __init__(self, parent: QWidget | None = None):
            super().__init__(parent)
            self.setObjectName("LogConsole")
            self.setReadOnly(True)
            self.setMaximumBlockCount(500)
            self.setFrameShape(QFrame.Shape.NoFrame)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setMinimumHeight(88)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        def minimumSizeHint(self) -> QSize:
            return QSize(120, self.minimumHeight())

        def sizeHint(self) -> QSize:
            sh = super().sizeHint()
            sh.setHeight(110)
            return sh

        def append_line(self, message: str, tone: str) -> None:
            ts = time.strftime("%H:%M:%S")
            color = TEXT if tone == "info" else TONES.get(tone, (TEXT, ""))[0]
            safe_msg = html.escape(message).replace("\n", "<br>")
            snippet = (
                f'<span style="color:{FAINT}; font-family:\'{MONO}\',\'{MONO_FALLBACK}\',monospace;">{ts}</span>'
                f'&nbsp;&nbsp;<span style="color:{color};">{safe_msg}</span>'
            )
            self.appendHtml(snippet)
            cursor = self.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.setTextCursor(cursor)
            self.ensureCursorVisible()

    class WinCaptionButton(QPushButton):
        """Crisp vector-painted minimize / maximize / restore / close caption button."""

        def __init__(self, kind: str, parent: QWidget | None = None):
            super().__init__(parent)
            self._kind = kind
            self._hovered = False
            self.setFixedSize(32, 24)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setFlat(True)

        def set_kind(self, kind: str) -> None:
            self._kind = kind
            self.update()

        def enterEvent(self, event) -> None:
            self._hovered = True
            self.update()
            super().enterEvent(event)

        def leaveEvent(self, event) -> None:
            self._hovered = False
            self.update()
            super().leaveEvent(event)

        def paintEvent(self, event) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            rect = QRectF(self.rect())
            if self._hovered:
                bg = QColor("#E5483B" if self._kind == "close" else TRACK)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg)
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6.0, 6.0)
            fg = QColor("#FFFFFF" if (self._hovered and self._kind == "close") else (TEXT if self._hovered else MUTED))
            pen = QPen(fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            cx, cy = rect.center().x(), rect.center().y()
            if self._kind == "min":
                painter.drawLine(QPointF(cx - 5.0, cy + 0.5), QPointF(cx + 5.0, cy + 0.5))
            elif self._kind == "max":
                painter.drawRoundedRect(QRectF(cx - 4.5, cy - 4.5, 9.0, 9.0), 1.4, 1.4)
            elif self._kind == "restore":
                painter.drawRoundedRect(QRectF(cx - 3.0, cy - 5.0, 7.5, 7.5), 1.2, 1.2)
                painter.setBrush(QColor(TRACK if self._hovered else HEADER_BG))
                painter.drawRoundedRect(QRectF(cx - 5.0, cy - 2.5, 7.5, 7.5), 1.2, 1.2)
            elif self._kind == "close":
                painter.drawLine(QPointF(cx - 4.5, cy - 4.5), QPointF(cx + 4.5, cy + 4.5))
                painter.drawLine(QPointF(cx + 4.5, cy - 4.5), QPointF(cx - 4.5, cy + 4.5))

    class TitleBar(QFrame):
        """Unified custom frameless header bar with dynamic height and smooth Windows dragging."""

        def __init__(self, window: QWidget, parent: QWidget | None = None):
            super().__init__(parent)
            self._window = window
            self._compact = False
            self.setObjectName("HeaderBar")
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.setMinimumHeight(72)

        def set_compact(self, compact: bool) -> None:
            compact = bool(compact)
            if compact == self._compact:
                return
            self._compact = compact
            self.setMinimumHeight(0 if compact else 72)
            self.setProperty("compact", compact)
            style = self.style()
            if style is not None:
                style.unpolish(self)
                style.polish(self)
            self.updateGeometry()

        def is_interactive_at(self, pos: QPoint) -> bool:
            return _is_widget_interactive_at(self, pos)

        def _is_interactive(self, pos: QPoint) -> bool:
            return self.is_interactive_at(pos)

        def mousePressEvent(self, event) -> None:
            if event.button() == Qt.MouseButton.LeftButton and not self.is_interactive_at(event.position().toPoint()):
                handle = self._window.windowHandle()
                if handle is not None and handle.startSystemMove():
                    event.accept()
                    return
            super().mousePressEvent(event)

        def mouseDoubleClickEvent(self, event) -> None:
            if event.button() == Qt.MouseButton.LeftButton and not self.is_interactive_at(event.position().toPoint()):
                if self._window.isMaximized():
                    self._window.showNormal()
                else:
                    self._window.showMaximized()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)
