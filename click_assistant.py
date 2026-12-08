"""Windows visual countdown click assistant. F6 calibrate, F8 run, F9 stop."""
from __future__ import annotations

import ctypes as C
from contextlib import ExitStack
from ctypes import wintypes as W
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time

import cv2
import numpy as np
from PIL import Image
import PySide6
from PySide6.QtCore import QEvent, QRegularExpression, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app_version import APP_TITLE
from engine import ClockReader, CountdownSync, format_time, parse_time
from autocalibration import AutoCalibration, VisualLocator, LDPlayerLocator
from recordings import RecordingList, read_names, ld_record_names, decode, same_title, same_detail, selection_index
from sandstorm import SandstormFlow
import ui_theme as theme

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
USER32 = C.WinDLL("user32", use_last_error=True)
GDI32 = C.WinDLL("gdi32", use_last_error=True)
WINMM = C.WinDLL("winmm")


def declare(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, argtypes
    return fn


declare(USER32, "GetDC", W.HDC, W.HWND)
declare(USER32, "ReleaseDC", C.c_int, W.HWND, W.HDC)
declare(USER32, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
declare(USER32, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
declare(USER32, "GetAsyncKeyState", C.c_short, C.c_int)
declare(USER32, "GetSystemMetrics", C.c_int, C.c_int)
declare(USER32, "MessageBoxW", C.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)
ENUMWINDOWS = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
declare(USER32, "EnumWindows", W.BOOL, ENUMWINDOWS, W.LPARAM)
declare(USER32, "IsWindowVisible", W.BOOL, W.HWND)
declare(USER32, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
declare(USER32, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
declare(USER32, "GetWindow", W.HWND, W.HWND, W.UINT)
declare(USER32, "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
declare(USER32, "WindowFromPoint", W.HWND, W.POINT)
declare(USER32, "GetAncestor", W.HWND, W.HWND, W.UINT)
declare(USER32, "IsIconic", W.BOOL, W.HWND)
declare(USER32, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
declare(USER32, "GetForegroundWindow", W.HWND)
declare(USER32, "SetForegroundWindow", W.BOOL, W.HWND)
KERNEL = C.WinDLL("kernel32", use_last_error=True)
SECURITY = C.WinDLL("advapi32", use_last_error=True)
declare(KERNEL, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
declare(KERNEL, "CloseHandle", W.BOOL, W.HANDLE)
declare(SECURITY, "OpenProcessToken", W.BOOL, W.HANDLE, W.DWORD, C.POINTER(W.HANDLE))
declare(SECURITY, "GetTokenInformation", W.BOOL, W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD))
declare(SECURITY, "GetSidSubAuthorityCount", C.POINTER(C.c_ubyte), C.c_void_p)
declare(SECURITY, "GetSidSubAuthority", C.POINTER(W.DWORD), C.c_void_p, W.DWORD)
declare(GDI32, "CreateCompatibleDC", W.HDC, W.HDC)
declare(GDI32, "CreateCompatibleBitmap", W.HBITMAP, W.HDC, C.c_int, C.c_int)
declare(GDI32, "SelectObject", W.HGDIOBJ, W.HDC, W.HGDIOBJ)
declare(GDI32, "DeleteObject", W.BOOL, W.HGDIOBJ)
declare(GDI32, "DeleteDC", W.BOOL, W.HDC)
declare(GDI32, "BitBlt", W.BOOL, W.HDC, C.c_int, C.c_int, C.c_int, C.c_int,
        W.HDC, C.c_int, C.c_int, W.DWORD)
declare(GDI32, "GetDIBits", C.c_int, W.HDC, W.HBITMAP, W.UINT, W.UINT,
        C.c_void_p, C.c_void_p, W.UINT)


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class INPUTUNION(C.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", INPUTUNION)]


declare(USER32, "SendInput", W.UINT, W.UINT, C.POINTER(INPUT), C.c_int)


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
                ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


def screen_rect():
    return tuple(USER32.GetSystemMetrics(k) for k in (76, 77, 78, 79))


def window_class(hwnd):
    name = C.create_unicode_buffer(128)
    USER32.GetClassNameW(hwnd, name, len(name))
    return name.value


def window_rect(hwnd):
    rect = W.RECT()
    if hwnd and USER32.GetWindowRect(hwnd, C.byref(rect)) and rect.right > rect.left and rect.bottom > rect.top:
        return rect.left, rect.top, rect.right, rect.bottom
    return None


def integrity_level(pid):
    """Read the mandatory integrity RID, or return None if it is unavailable."""
    process = KERNEL.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return None
    token = W.HANDLE()
    try:
        if not SECURITY.OpenProcessToken(process, 8, C.byref(token)):  # TOKEN_QUERY
            return None
        size = W.DWORD()
        SECURITY.GetTokenInformation(token, 25, None, 0, C.byref(size))  # TokenIntegrityLevel
        if not size.value:
            return None
        label = C.create_string_buffer(size.value)
        if SECURITY.GetTokenInformation(token, 25, label, len(label), C.byref(size)):
            sid = C.c_void_p.from_buffer(label)
            count = SECURITY.GetSidSubAuthorityCount(sid)[0]
            if count:
                return SECURITY.GetSidSubAuthority(sid, count - 1)[0]
    finally:
        if token.value:
            KERNEL.CloseHandle(token)
        KERNEL.CloseHandle(process)
    return None


def check_input_access(hwnd):
    pid = W.DWORD()
    if hwnd and USER32.GetWindowThreadProcessId(hwnd, C.byref(pid)):
        target = integrity_level(pid.value)
        own = integrity_level(os.getpid())
        if target is not None and own is not None and target > own:
            raise RuntimeError('目标窗口的权限高于助手。请退出模拟器和启动器，普通双击重新打开后再试。'
                               '如果模拟器必须以管理员身份运行，再右键以管理员身份运行助手。')


@dataclass(frozen=True)
class RecorderWindow:
    hwnd: int
    rect: tuple
    game_hwnd: int = 0

    def record_directory(self):
        pid = W.DWORD()
        USER32.GetWindowThreadProcessId(self.hwnd, C.byref(pid))
        kernel = C.WinDLL("kernel32", use_last_error=True)
        declare(kernel, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
        declare(kernel, "CloseHandle", W.BOOL, W.HANDLE)
        declare(kernel, "QueryFullProcessImageNameW", W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD))
        handle = kernel.OpenProcess(0x1000, False, pid.value)
        if handle:
            try:
                size = W.DWORD(32768)
                name = C.create_unicode_buffer(size.value)
                if kernel.QueryFullProcessImageNameW(handle, 0, name, C.byref(size)):
                    return Path(name.value).parent / 'vms' / 'operationRecords'
            finally:
                kernel.CloseHandle(handle)
        return None

    def locator(self, check, sx, sy):
        def relative(rect):
            return tuple(v - (sx if i % 2 == 0 else sy) for i, v in enumerate(rect))
        region = relative(self.rect)
        if self.game_hwnd:
            game = window_rect(self.game_hwnd)
            if not game:
                raise RuntimeError('雷电模拟器窗口已关闭')
            scale = (USER32.GetDpiForWindow(self.hwnd) or 96) / 96
            return LDPlayerLocator(ASSETS / 'calibration.npz', check, region, relative(game), scale)
        return VisualLocator(ASSETS / 'calibration.npz', check, region)

    def verify_point(self, point, *, game=False):
        if game and not self.game_hwnd:
            return
        hwnd = USER32.WindowFromPoint(W.POINT(*point))
        expected = self.game_hwnd if game else self.hwnd
        if USER32.GetAncestor(hwnd, 2) != expected:
            raise RuntimeError('游戏或操作录制窗口被遮挡或已移动，请保持两个窗口可见')


def recording_window():
    matches = []

    @ENUMWINDOWS
    def visit(hwnd, unused):
        if USER32.IsWindowVisible(hwnd) and not USER32.IsIconic(hwnd):
            name = C.create_unicode_buffer(512)
            USER32.GetWindowTextW(hwnd, name, len(name))
            cls = window_class(hwnd)
            if cls == 'LDOperationRecorderWindow' or ('MuMu' in name.value and '操作录制' in name.value):
                rect = window_rect(hwnd)
                owner = USER32.GetWindow(hwnd, 4) if cls == 'LDOperationRecorderWindow' else 0
                if rect and (cls != 'LDOperationRecorderWindow' or (owner and window_class(owner) == 'LDPlayerMainFrame')):
                    matches.append(RecorderWindow(hwnd, rect, owner))
        return True

    USER32.EnumWindows(visit, 0)
    if len(matches) > 1:
        raise RuntimeError('找到多个操作录制窗口，请只保留需要校准的一个')
    return matches[0] if matches else None


def clamp_roi(center, width, height):
    sx, sy, sw, sh = screen_rect()
    x = max(sx, min(center[0] - width // 2, sx + sw - width))
    y = max(sy, min(center[1] - height // 2, sy + sh - height))
    return x, y, min(width, sw), min(height, sh)


class ScreenCapture:
    """Capture only the timer rectangle with a reusable Windows GDI bitmap."""

    def __init__(self, rect):
        self.x, self.y, self.w, self.h = rect
        self.screen = USER32.GetDC(None)
        self.dc = GDI32.CreateCompatibleDC(self.screen)
        self.bmp = GDI32.CreateCompatibleBitmap(self.screen, self.w, self.h)
        if not self.screen or not self.dc or not self.bmp:
            self.close()
            raise RuntimeError("无法创建屏幕截图缓冲区")
        self.old = GDI32.SelectObject(self.dc, self.bmp)
        self.header = BITMAPINFOHEADER(C.sizeof(BITMAPINFOHEADER), self.w, -self.h, 1, 32)
        self.buffer = (C.c_ubyte * (self.w * self.h * 4))()

    def grab(self):
        before = time.perf_counter()
        if not GDI32.BitBlt(self.dc, 0, 0, self.w, self.h, self.screen, self.x, self.y, 0x40CC0020):
            raise RuntimeError("屏幕截图失败")
        # GetDIBits requires the bitmap to be deselected from its DC.
        GDI32.SelectObject(self.dc, self.old)
        try:
            count = GDI32.GetDIBits(self.dc, self.bmp, 0, self.h, self.buffer, C.byref(self.header), 0)
        finally:
            GDI32.SelectObject(self.dc, self.bmp)
        if count != self.h:
            raise RuntimeError("读取屏幕图像失败")
        after = time.perf_counter()
        bgr = np.frombuffer(self.buffer, dtype=np.uint8).reshape(self.h, self.w, 4)[:, :, :3].copy()
        return bgr, (before + after) / 2

    def close(self):
        if getattr(self, "old", None):
            GDI32.SelectObject(self.dc, self.old)
        if getattr(self, "bmp", None):
            GDI32.DeleteObject(self.bmp)
        if getattr(self, "dc", None):
            GDI32.DeleteDC(self.dc)
        if getattr(self, "screen", None):
            USER32.ReleaseDC(None, self.screen)
        self.bmp = self.dc = self.screen = None


class Cancelled(Exception):
    pass


def check_stop(event):
    if event.is_set() or USER32.GetAsyncKeyState(0x78) & 0x8000:  # F9
        raise Cancelled()


def wait_until(deadline, event):
    while True:
        check_stop(event)
        left = deadline - time.perf_counter()
        if left <= 0:
            return
        if left > 0.003:
            event.wait(min(0.015, max(0.001, left - 0.002)))


def move_to(point, event):
    check_stop(event)
    if not USER32.SetCursorPos(*point):
        raise RuntimeError("移动鼠标失败")


def click(point, event, already_moved=False, *, hold_seconds=0.012):
    if not already_moved:
        move_to(point, event)
    check_stop(event)
    position = W.POINT()
    USER32.GetCursorPos(C.byref(position))
    if abs(position.x - point[0]) > 3 or abs(position.y - point[1]) > 3:
        raise RuntimeError("鼠标位置被移动，本次已取消，请运行时不要移动鼠标")
    down = INPUT(0, INPUTUNION(mi=MOUSEINPUT(0, 0, 0, 0x0002, 0, 0)))
    up = INPUT(0, INPUTUNION(mi=MOUSEINPUT(0, 0, 0, 0x0004, 0, 0)))
    sent = time.perf_counter()
    if USER32.SendInput(1, C.byref(down), C.sizeof(INPUT)) != 1:
        check_input_access(USER32.WindowFromPoint(position))
        raise RuntimeError("Windows 未接收鼠标按下操作，请切回模拟器并确认窗口可操作后重试。")
    try:
        event.wait(hold_seconds)
    finally:
        if USER32.SendInput(1, C.byref(up), C.sizeof(INPUT)) != 1:
            raise RuntimeError("鼠标松开事件发送失败，请手动点击一次鼠标")
    return sent


NAMES = {"macro": "① 录制开关", "challenge": "② 挑战", "start": "③ 开始／确定", "timer": "④ 计时器中心"}
TILE_META = [
    ("macro", "①", "录制开关"),
    ("challenge", "②", "挑战"),
    ("start", "③", "开始／确定"),
    ("timer", "④", "计时器中心"),
]
LEGACY_TIME_PRESET_NAME = '佩恩5926~5940，火影手游i敏：59。2秒开'
TIME_DEFAULTS = dict(target='04:59:15', offset='0', delay='1800', width='160', height='54', mode='full', dry=False)
EXTRA_TIME_PRESETS = [
    ('jasmine5940', dict(TIME_DEFAULTS, name='茉莉5940  录制文件在茉莉群  mumu分辨率1270*720', target='04:59:02', width='168', height='54')),
    ('imin5926', dict(TIME_DEFAULTS, name='i敏稳定5926  分享码ADK1YZ  mumu分辨率1600*900', target='04:59:15', width='163', height='51')),
]


# ---------------------------------------------------------------------------
# Lightweight field adapters for seamless preset load/save compatibility
# ---------------------------------------------------------------------------
class _LineEditField:
    def __init__(self, edit: QLineEdit):
        self._edit = edit

    def get(self) -> str:
        return self._edit.text()

    def set(self, value) -> None:
        self._edit.setText(str(value))


class _CheckField:
    def __init__(self, checkbox: theme.WarmCheckBox):
        self._box = checkbox

    def get(self) -> bool:
        return self._box.isChecked()

    def set(self, value) -> None:
        self._box.setChecked(bool(value))


class _ModeField:
    def __init__(self, full_btn: theme.WarmRadioButton, watch_btn: theme.WarmRadioButton):
        self._full = full_btn
        self._watch = watch_btn

    def get(self) -> str:
        return "watch" if self._watch.isChecked() else "full"

    def set(self, value) -> None:
        if value == "watch":
            self._watch.setChecked(True)
        else:
            self._full.setChecked(True)


class _TargetField:
    def __init__(self, app: "App"):
        self._app = app
        self._value = ""

    def get(self) -> str:
        return self._value

    def set(self, value) -> None:
        self._value = str(value)
        self._app.target_text_changed()


# ---------------------------------------------------------------------------
# Responsive Layout & Screen Helpers
# ---------------------------------------------------------------------------
def _screen_available_geometry(widget: QWidget | None = None):
    screen = None
    if widget is not None:
        screen = widget.screen()
        if screen is None and widget.windowHandle() is not None:
            screen = widget.windowHandle().screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else None


class AdaptiveStackedWidget(QStackedWidget):
    """QStackedWidget that sizes strictly to its active page (no hidden-page bloat)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.currentChanged.connect(self._sync_page_policies)

    def addWidget(self, widget: QWidget) -> int:
        idx = super().addWidget(widget)
        self._sync_page_policies(self.currentIndex())
        return idx

    def _sync_page_policies(self, current: int) -> None:
        for idx in range(self.count()):
            widget = self.widget(idx)
            if widget is None:
                continue
            if idx == current:
                widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            else:
                widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        cur = self.currentWidget()
        return cur.hasHeightForWidth() if cur is not None else super().hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:
        cur = self.currentWidget()
        if cur is not None:
            return cur.heightForWidth(width) if cur.hasHeightForWidth() else cur.sizeHint().height()
        return super().heightForWidth(width)

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.minimumSizeHint() if cur is not None else super().minimumSizeHint()


# ---------------------------------------------------------------------------
# Styled Warm Crafted Studio Dialogs
# ---------------------------------------------------------------------------
class SponsorDialog(QDialog):
    def __init__(self, image: Image.Image, parent: QWidget | None = None):
        super().__init__(parent)
        self._source = image
        self.setWindowTitle("打赏作者")
        self.setModal(True)
        self.setStyleSheet(theme.build_stylesheet())
        avail = _screen_available_geometry(parent or self)
        if avail is not None:
            side = max(260, min(560, avail.width() - 48, avail.height() - 104))
            self.setMaximumSize(max(300, avail.width() - 24), max(340, avail.height() - 32))
        else:
            side = 520
        self.setMinimumSize(min(280, side), min(320, side + 44))
        self.resize(side, side + 44)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(10)

        card = theme.Card(self, shadow=False)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 14, 14, 14)
        self.img_label = QLabel(card)
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setMinimumSize(120, 120)
        self.img_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        card_layout.addWidget(self.img_label)
        root.addWidget(card, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        tip = QLabel("感谢支持公益软件 · 按 Esc 关闭", self)
        tip.setObjectName("MutedText")
        tip.setWordWrap(True)
        close_btn = QPushButton("关闭", self)
        close_btn.setObjectName("OutlineButton")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        bottom.addWidget(tip, 1)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)
        self._refresh_pixmap()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_pixmap()

    def _refresh_pixmap(self) -> None:
        w = max(80, self.img_label.width() or (self.width() - 64))
        h = max(80, self.img_label.height() or (self.height() - 110))
        copy = self._source.copy()
        copy.thumbnail((w, h), Image.Resampling.LANCZOS)
        self.img_label.setPixmap(theme.pil_to_qpixmap(copy))


class ImagePreviewDialog(QDialog):
    def __init__(self, title: str, pixmap, caption: str, *, caption_color: str = theme.MUTED,
                 caption_bold: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(theme.build_stylesheet())
        avail = _screen_available_geometry(parent or self)

        display_pm = pixmap
        if avail is not None and not pixmap.isNull():
            max_w = max(220, avail.width() - 96)
            max_h = max(140, avail.height() - 180)
            if pixmap.width() > max_w or pixmap.height() > max_h:
                display_pm = pixmap.scaled(
                    max_w,
                    max_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        card = theme.Card(self, shadow=False)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 16, 16, 16)
        card_layout.setSpacing(12)

        frame = QFrame(card)
        frame.setObjectName("RecessedBox")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(12, 12, 12, 12)
        img = QLabel(frame)
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setPixmap(display_pm)
        frame_layout.addWidget(img)
        card_layout.addWidget(frame)

        lbl = QLabel(caption, card)
        lbl.setMinimumWidth(0)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color: {caption_color}; font-size: 13px; font-weight: {'700' if caption_bold else '500'}; background: transparent;"
        )
        card_layout.addWidget(lbl)
        root.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        ok_btn = QPushButton("关闭", self)
        ok_btn.setObjectName("OutlineButton")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)
        self.adjustSize()
        if avail is not None:
            self.setMaximumSize(max(280, avail.width() - 24), max(240, avail.height() - 40))
            self.resize(min(self.width(), avail.width() - 24), min(self.height(), avail.height() - 40))


class RenamePresetDialog(QDialog):
    def __init__(self, initial: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("重命名时间预设")
        self.setModal(True)
        avail = _screen_available_geometry(parent or self)
        min_w = min(420, max(280, avail.width() - 48)) if avail is not None else 420
        self.setMinimumWidth(min_w)
        if avail is not None:
            self.setMaximumWidth(max(min_w, avail.width() - 24))
        self.setStyleSheet(theme.build_stylesheet())

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        lbl = QLabel("请输入预设名称：", self)
        lbl.setObjectName("FieldLabel")
        root.addWidget(lbl)

        self.edit = QLineEdit(initial, self)
        self.edit.selectAll()
        root.addWidget(self.edit)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("取消", self)
        cancel_btn.setObjectName("OutlineButton")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)

        ok_btn = QPushButton("确定", self)
        ok_btn.setObjectName("AccentButton")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setStyleSheet(
            f"QPushButton {{ background-color: {theme.ACCENT}; color: #FFFFFF; border: none; "
            f"border-radius: 9px; padding: 6px 18px; font-size: 12.5px; font-weight: 700; }}"
            f"QPushButton:hover {{ background-color: {theme.ACCENT_HOVER}; }}"
        )
        ok_btn.clicked.connect(self.accept)
        ok_btn.setDefault(True)

        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        root.addLayout(btns)
        if avail is not None:
            self.resize(min(440, max(min_w, avail.width() - 48)), self.sizeHint().height())

    def value(self) -> str:
        return self.edit.text()


# ---------------------------------------------------------------------------
# Main Application Window (Warm Crafted Studio · Responsive Workbench)
# ---------------------------------------------------------------------------
class App(QMainWindow):
    _EDGE_MARGIN = 7
    _IDEAL_WIDTH = 960
    _IDEAL_HEIGHT = 668
    _MIN_WIDTH = 480
    _MIN_HEIGHT = 520
    _COMPACT_INIT_W = 820
    _COMPACT_ENTER_W = 812
    _COMPACT_EXIT_W = 828

    def __init__(self):
        super().__init__()
        self._dwm_applied = False
        self._screen_connected = False
        self._was_maximized_before_min = False
        self._compact_mode: bool | None = None
        self._form_compact: bool | None = None
        self._tiles_compact: bool | None = None
        self._tiles_single_col: bool | None = None
        self._readout_compact: bool | None = None
        self._footer_compact: bool | None = None
        self._footer_ultra: bool | None = None
        self._card_layouts: list[tuple[QVBoxLayout, tuple[int, int, int, int], tuple[int, int, int, int]]] = []
        self._ui_state = None
        self._live_reading = None  # tuple(seconds, left) while synced
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.closing = False
        self.pending = None
        self.macro_preview = None
        self.sponsor_window = None
        self.keys = {}
        self.points = {}
        self.sand_active = False
        self._target_sync = False
        self._preset_control_state = None
        self._escort_status_text = "先一键自动校准，或手动记录四个位置。F9 只停止本助手。"
        self._sand_status_text = "请先进行自动校准。"

        self.reader = ClockReader(ASSETS / "digits.npz")
        self.config = {}
        try:
            self.config = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
            self.points = {k: tuple(v) for k, v in self.config.get("points", {}).items()}
        except (OSError, ValueError, TypeError):
            pass

        self.load_time_presets()
        self.make_ui()
        self.apply_time_preset()

        self.recordings = self.config.get('recordings', [])
        try:
            for record in self.recordings:
                if not isinstance(record['name'], str) or decode(record['image']) is None:
                    raise ValueError('invalid recording')
        except (ValueError, TypeError, KeyError):
            self.recordings = []
            self.config.pop('selected_recording', None)
        self.update_recordings(self.recordings, persist=False)

        # Initial concise log hints so console starts populated and clean
        self.say("先一键自动校准，或手动记录四个位置。")
        self.log.append_line("F9 仅停止本助手。", "info")
        if self._preset_import_notice:
            self.say(self._preset_import_notice)
        self.sand_message(self._sand_status_text)

        self.refresh_monitor_display()
        self.refresh_state()
        self._root_container.setFocus()

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(20)
        self.poll_timer.timeout.connect(self.poll)
        self.poll_timer.start()

    # ------------------------------------------------------------------
    # Window chrome, HiDPI sizing, screenChanged & native frameless resize
    # ------------------------------------------------------------------
    def nativeEvent(self, eventType, message):
        handled, result = theme.handle_frameless_native_event(
            self,
            bytes(eventType),
            message,
            border_px=self._EDGE_MARGIN,
            titlebar_widget=getattr(self, "_title_bar", None),
        )
        if handled:
            return True, result
        return super().nativeEvent(eventType, message)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._dwm_applied:
            self._dwm_applied = True
            theme.enable_native_frameless_resize(self)
            theme.apply_win11_effects(self)
        if not self._screen_connected:
            handle = self.windowHandle()
            if handle is not None:
                self._screen_connected = True
                handle.screenChanged.connect(self._on_screen_changed)
        self._update_responsive_layout(force=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive_layout()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            maximized = self.isMaximized()
            if hasattr(self, "_max_btn"):
                self._max_btn.set_kind("restore" if maximized else "max")
            if hasattr(self, "_root_container"):
                self._root_container.setProperty("windowMaximized", maximized)
                style = self._root_container.style()
                if style is not None:
                    style.unpolish(self._root_container)
                    style.polish(self._root_container)
            self._update_responsive_layout()

    def minimize_window(self) -> None:
        self._was_maximized_before_min = self.isMaximized()
        self.showMinimized()

    def restore_window(self) -> None:
        if self.isMinimized():
            if self._was_maximized_before_min:
                self.showMaximized()
            else:
                self.showNormal()
        elif not self.isVisible():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _apply_screen_constraints(self, screen=None) -> tuple[int, int]:
        avail = screen.availableGeometry() if screen is not None else _screen_available_geometry(self)
        if avail is not None:
            min_w = min(self._MIN_WIDTH, max(360, avail.width() - 24))
            min_h = min(self._MIN_HEIGHT, max(360, avail.height() - 24))
        else:
            min_w, min_h = self._MIN_WIDTH, self._MIN_HEIGHT
        self.setMinimumSize(min_w, min_h)
        return min_w, min_h

    def _fit_and_center(self) -> None:
        avail = _screen_available_geometry(self)
        min_w, min_h = self._apply_screen_constraints()
        w, h = self._IDEAL_WIDTH, self._IDEAL_HEIGHT
        if avail is not None:
            w = max(min_w, min(w, avail.width() - 36))
            h = max(min_h, min(h, avail.height() - 40))
        self.resize(w, h)
        if avail is not None:
            x = avail.x() + max(0, (avail.width() - w) // 2)
            y = avail.y() + max(8, (avail.height() - h) // 2 - 10)
            x = min(x, max(avail.x(), avail.right() - w + 1))
            y = min(y, max(avail.y(), avail.bottom() - h + 1))
            self.move(x, y)

    def _on_screen_changed(self, screen) -> None:
        min_w, min_h = self._apply_screen_constraints(screen)
        if screen is not None and not self.isMaximized() and not self.isMinimized():
            avail = screen.availableGeometry()
            cur = self.size()
            new_w = max(min_w, min(cur.width(), avail.width() - 16))
            new_h = max(min_h, min(cur.height(), avail.height() - 16))
            if (new_w, new_h) != (cur.width(), cur.height()):
                self.resize(new_w, new_h)
        self._update_responsive_layout(force=True)

    # ------------------------------------------------------------------
    # Build UI (Warm Crafted Studio · Responsive Split / Stacked Workbench)
    # ------------------------------------------------------------------
    def _register_card_layout(
        self,
        layout: QVBoxLayout,
        wide_margins: tuple[int, int, int, int],
        compact_margins: tuple[int, int, int, int],
    ) -> None:
        layout.setContentsMargins(*wide_margins)
        self._card_layouts.append((layout, wide_margins, compact_margins))

    def make_ui(self) -> None:
        self.setWindowTitle(APP_TITLE)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
        )
        self.setWindowIcon(theme.make_qicon())
        self.setStyleSheet(theme.build_stylesheet())
        self._fit_and_center()

        root = QWidget(self)
        root.setObjectName("RootContainer")
        self._root_container = root
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. Unified Adaptive Header Bar
        self._title_bar = self._build_header()
        outer.addWidget(self._title_bar)

        # 2. Responsive Scrollable Workbench Body (2-col Wide / 1-col Compact)
        self.body_scroll = theme.ResponsiveScrollArea(root)
        self._scroll_content = QWidget()
        self._scroll_content.setObjectName("ScrollContent")
        self._body_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._scroll_content)
        self._body_layout.setContentsMargins(20, 16, 20, 10)
        self._body_layout.setSpacing(16)

        self.left_stack = AdaptiveStackedWidget(self._scroll_content)
        self.left_stack.addWidget(self._build_escort_prep_page())     # 0
        self.left_stack.addWidget(self._build_escort_settings_page()) # 1
        self.left_stack.addWidget(self._build_sandstorm_page())       # 2
        self._body_layout.addWidget(self.left_stack, 57)

        self.right_console = self._build_right_console()
        self._body_layout.addWidget(self.right_console, 43)

        self.body_scroll.setWidget(self._scroll_content)
        outer.addWidget(self.body_scroll, 1)

        # 3. Adaptive Footer Strip
        self._footer = self._build_footer()
        outer.addWidget(self._footer)

        # Connect mode/page navigation
        self.activity_toggle.changed.connect(self._on_activity_changed)
        self.sub_tabs.changed.connect(self._on_subtab_changed)

        self._update_responsive_layout(force=True)

    def _build_header(self) -> theme.TitleBar:
        bar = theme.TitleBar(self, self._root_container)
        self._hdr_grid = QGridLayout(bar)
        self._hdr_grid.setContentsMargins(20, 8, 14, 0)
        self._hdr_grid.setHorizontalSpacing(10)
        self._hdr_grid.setVerticalSpacing(2)

        # Brand Identity
        self._hdr_brand = QWidget(bar)
        self._hdr_brand_row = QHBoxLayout(self._hdr_brand)
        self._hdr_brand_row.setContentsMargins(0, 0, 0, 8)
        self._hdr_brand_row.setSpacing(11)

        self._hdr_icon_lbl = QLabel(self._hdr_brand)
        self._hdr_icon_lbl.setPixmap(theme.icon_pixmap(38))
        self._hdr_icon_lbl.setFixedSize(38, 38)
        self._hdr_brand_row.addWidget(self._hdr_icon_lbl)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(3)

        name, _, version = APP_TITLE.rpartition(" v")
        title_line = QHBoxLayout()
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(7)
        app_title = QLabel(name or APP_TITLE, self._hdr_brand)
        app_title.setObjectName("AppTitle")
        title_line.addWidget(app_title)
        if version:
            ver_pill = theme.PillBadge(f"v{version}", tone="stone", bold=True, font_size=11, pad_h=7, pad_v=1, parent=self._hdr_brand)
            title_line.addWidget(ver_pill)
        title_line.addStretch(1)
        title_col.addLayout(title_line)

        emu_pill = theme.PillBadge("MuMu / 雷电 14", tone="muted", bold=False, font_size=10.5, pad_h=8, pad_v=1, parent=self._hdr_brand)
        title_col.addWidget(emu_pill, 0, Qt.AlignmentFlag.AlignLeft)
        self._hdr_brand_row.addLayout(title_col)

        # Activity Pill Switcher
        self._hdr_toggle_wrap = QWidget(bar)
        self._hdr_toggle_v = QVBoxLayout(self._hdr_toggle_wrap)
        self._hdr_toggle_v.setContentsMargins(0, 0, 0, 8)
        self._hdr_toggle_v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.activity_toggle = theme.SegmentedToggle(["猪车护送", "沙暴来袭"], self._hdr_toggle_wrap)
        self._hdr_toggle_v.addWidget(self.activity_toggle)

        # Window Caption Buttons
        self._hdr_win_btns = QWidget(bar)
        win_row = QHBoxLayout(self._hdr_win_btns)
        win_row.setContentsMargins(0, 0, 0, 0)
        win_row.setSpacing(4)

        min_btn = theme.WinCaptionButton("min", self._hdr_win_btns)
        min_btn.setToolTip("最小化")
        min_btn.clicked.connect(self.minimize_window)

        self._max_btn = theme.WinCaptionButton("max", self._hdr_win_btns)
        self._max_btn.setToolTip("最大化 / 还原")
        self._max_btn.clicked.connect(lambda: self.showNormal() if self.isMaximized() else self.showMaximized())

        close_btn = theme.WinCaptionButton("close", self._hdr_win_btns)
        close_btn.setToolTip("关闭")
        close_btn.clicked.connect(self.close)

        for btn in (min_btn, self._max_btn, close_btn):
            win_row.addWidget(btn)

        # Underline Sub-Tabs / Sandstorm Hint flush to bottom border
        self.header_nav_stack = AdaptiveStackedWidget(bar)
        self.header_nav_stack.setFixedHeight(32)
        self.header_nav_stack.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.sub_tabs = theme.UnderlineTabs(["准备与校准", "时间与运行设置"], bar)
        self.header_nav_stack.addWidget(self.sub_tabs)

        self._sand_nav_hint = QLabel("强敌来袭 · 自动匹配触发", bar)
        self._sand_nav_hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sand_nav_hint.setStyleSheet(
            f"color: {theme.MUTED}; font-size: 12px; font-weight: 600; padding-right: 4px; background: transparent;"
        )
        self.header_nav_stack.addWidget(self._sand_nav_hint)

        return bar

    def _build_escort_prep_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # Card 1: 自动校准（推荐）
        auto_card = theme.Card(page)
        auto_l = QVBoxLayout(auto_card)
        self._register_card_layout(auto_l, (18, 14, 18, 14), (15, 13, 15, 13))
        auto_l.setSpacing(10)

        auto_hdr = QHBoxLayout()
        auto_hdr.setSpacing(8)
        t1 = QLabel("自动校准", auto_card)
        t1.setObjectName("CardTitle")
        auto_hdr.addWidget(t1)
        auto_hdr.addWidget(theme.PillBadge("推荐", tone="accent", bold=True, font_size=11, pad_h=8, pad_v=2, parent=auto_card))
        auto_hdr.addStretch(1)
        self.preview_arrow_btn = QPushButton("查看箭头定位", auto_card)
        self.preview_arrow_btn.setObjectName("OutlineButton")
        self.preview_arrow_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_arrow_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preview_arrow_btn.clicked.connect(self.show_macro_preview)
        auto_hdr.addWidget(self.preview_arrow_btn)
        auto_l.addLayout(auto_hdr)

        self.auto_button = QPushButton("一键自动校准  →  进入游戏  →  暂停", auto_card)
        self.auto_button.setObjectName("AccentButton")
        self.auto_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.auto_button.setMinimumWidth(0)
        self.auto_button.setMinimumHeight(44)
        self.auto_button.clicked.connect(self.auto_calibrate)
        auto_l.addWidget(self.auto_button)

        auto_note = QLabel(
            "打开活动页与录制列表并滚至顶部，停止所有录制；进入一局暂停后自动扫描名称，扫描和选择均不会启动录制。",
            auto_card,
        )
        auto_note.setObjectName("MutedText")
        auto_note.setMinimumWidth(0)
        auto_note.setWordWrap(True)
        auto_l.addWidget(auto_note)

        rec_row = QHBoxLayout()
        rec_row.setSpacing(10)
        rec_lbl = QLabel("使用录制", auto_card)
        rec_lbl.setObjectName("FieldLabel")
        rec_row.addWidget(rec_lbl)
        self.recording_choice = theme.WarmComboBox(auto_card)
        self.recording_choice.setMinimumHeight(36)
        self.recording_choice.set_placeholder("请先自动校准或刷新列表")
        self.recording_choice.activated.connect(self.choose_recording)
        rec_row.addWidget(self.recording_choice, 1)

        self.refresh_button = QPushButton("刷新列表", auto_card)
        self.refresh_button.setObjectName("OutlineButton")
        self.refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.refresh_button.setMinimumHeight(36)
        self.refresh_button.clicked.connect(self.refresh_recordings)
        rec_row.addWidget(self.refresh_button)
        auto_l.addLayout(rec_row)
        layout.addWidget(auto_card)

        # Card 2: 手动校准（备用 · 2x2 Bento Tiles）
        manual_card = theme.Card(page)
        manual_l = QVBoxLayout(manual_card)
        self._register_card_layout(manual_l, (18, 14, 18, 13), (15, 13, 15, 13))
        manual_l.setSpacing(10)

        manual_hdr = QHBoxLayout()
        manual_hdr.setSpacing(8)
        t2 = QLabel("手动校准", manual_card)
        t2.setObjectName("CardTitle")
        manual_hdr.addWidget(t2)
        manual_hdr.addWidget(theme.PillBadge("备用 · 移至目标按 F6", tone="stone", bold=False, font_size=11, pad_h=9, pad_v=2, parent=manual_card))
        manual_hdr.addStretch(1)
        manual_l.addLayout(manual_hdr)

        self._manual_grid = QGridLayout()
        self._manual_grid.setHorizontalSpacing(10)
        self._manual_grid.setVerticalSpacing(10)
        self.cal_buttons = []
        self.point_tiles = {}
        for idx, (key, num, title) in enumerate(TILE_META):
            tile = theme.CalibrationTile(num, title, manual_card)
            tile.clicked.connect(lambda _=False, k=key: self.calibrate(k))
            self._manual_grid.addWidget(tile, idx // 2, idx % 2)
            self.cal_buttons.append(tile)
            self.point_tiles[key] = tile
            self.set_point_label(key)
        self._manual_grid.setColumnStretch(0, 1)
        self._manual_grid.setColumnStretch(1, 1)
        self._manual_grid.setRowStretch(0, 1)
        self._manual_grid.setRowStretch(1, 1)
        manual_l.addLayout(self._manual_grid, 1)

        manual_foot = QLabel("① 手动校准后改用手动位置  ·  ③ 对应选人界面“确定”，请先选好角色  ·  调整窗口后需重新校准", manual_card)
        manual_foot.setObjectName("FootnoteText")
        manual_foot.setMinimumWidth(0)
        manual_foot.setWordWrap(True)
        manual_l.addWidget(manual_foot)
        layout.addWidget(manual_card, 1)

        return page

    def _build_escort_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # Card 1: 使用时间预设
        preset_card = theme.Card(page)
        preset_l = QVBoxLayout(preset_card)
        self._register_card_layout(preset_l, (18, 12, 18, 12), (15, 12, 15, 12))
        preset_l.setSpacing(8)

        p_hdr = QHBoxLayout()
        pt = QLabel("使用时间", preset_card)
        pt.setObjectName("CardTitle")
        p_hdr.addWidget(pt)
        p_hdr.addStretch(1)
        self.time_count = theme.PillBadge("0 / 10 个预设", tone="stone", bold=False, font_size=11, pad_h=9, pad_v=2, parent=preset_card)
        p_hdr.addWidget(self.time_count)
        preset_l.addLayout(p_hdr)

        self.time_choice = theme.WarmComboBox(preset_card)
        self.time_choice.setMinimumHeight(36)
        self.time_choice.activated.connect(self.choose_time_preset)
        preset_l.addWidget(self.time_choice)

        p_btns = QHBoxLayout()
        p_btns.setSpacing(8)
        self.new_time_button = QPushButton("新建预设", preset_card)
        self.rename_time_button = QPushButton("重命名", preset_card)
        self.delete_time_button = QPushButton("删除", preset_card)
        for btn, handler in (
            (self.new_time_button, self.new_time_preset),
            (self.rename_time_button, self.rename_time_preset),
            (self.delete_time_button, self.delete_time_preset),
        ):
            btn.setObjectName("OutlineButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(handler)
            p_btns.addWidget(btn)
        p_btns.addStretch(1)
        preset_l.addLayout(p_btns)
        layout.addWidget(preset_card)

        # Card 2: 触发设置
        opts_card = theme.Card(page)
        opts_l = QVBoxLayout(opts_card)
        self._register_card_layout(opts_l, (18, 12, 18, 12), (15, 12, 15, 12))
        opts_l.setSpacing(8)

        ot = QLabel("触发设置", opts_card)
        ot.setObjectName("CardTitle")
        opts_l.addWidget(ot)

        self._opts_grid = QGridLayout()
        self._opts_grid.setHorizontalSpacing(8)
        self._opts_grid.setVerticalSpacing(8)

        self.target = _TargetField(self)

        # Row 0: 目标倒计时 (MM : SS : CC)
        self._opts_lbl0 = QLabel("目标倒计时", opts_card)
        self._opts_lbl0.setObjectName("FieldLabel")

        self._opts_time_box = QWidget(opts_card)
        time_row = QHBoxLayout(self._opts_time_box)
        time_row.setContentsMargins(0, 0, 0, 0)
        time_row.setSpacing(3)
        self.target_entries: list[QLineEdit] = []
        validator = QRegularExpressionValidator(QRegularExpression(r"^\d{0,2}$"), self)
        for part in range(3):
            if part:
                colon = QLabel(":", self._opts_time_box)
                colon.setStyleSheet(f"font-weight: 700; font-size: 14px; color: {theme.MUTED}; background: transparent;")
                time_row.addWidget(colon)
            entry = QLineEdit(self._opts_time_box)
            entry.setObjectName("TimePart")
            entry.setMaxLength(2)
            entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
            entry.setValidator(validator)
            entry.textChanged.connect(self.target_parts_changed)
            entry.editingFinished.connect(lambda e=entry: self._pad_target_entry(e))
            time_row.addWidget(entry)
            self.target_entries.append(entry)

        self._opts_tip0 = QLabel("分 : 秒 : 百分之一秒", opts_card)
        self._opts_tip0.setObjectName("MutedText")
        self._opts_tip0.setMinimumWidth(0)
        self._opts_tip0.setWordWrap(True)

        # Row 1: 时间微调
        self._opts_lbl1 = QLabel("时间微调（毫秒）", opts_card)
        self._opts_lbl1.setObjectName("FieldLabel")
        self.offset_edit = QLineEdit(str(self.config.get("offset", 0)), opts_card)
        self.offset_edit.setFixedWidth(134)
        self.offset = _LineEditField(self.offset_edit)
        self._opts_tip1 = QLabel("负数提前，正数延后；0 不调整", opts_card)
        self._opts_tip1.setObjectName("MutedText")
        self._opts_tip1.setMinimumWidth(0)
        self._opts_tip1.setWordWrap(True)

        # Row 2: 挑战→开始间隔
        self._opts_lbl2 = QLabel("挑战→开始（毫秒）", opts_card)
        self._opts_lbl2.setObjectName("FieldLabel")
        self.delay_edit = QLineEdit(str(self.config.get("delay", 1800)), opts_card)
        self.delay_edit.setFixedWidth(134)
        self.delay = _LineEditField(self.delay_edit)
        self._opts_tip2 = QLabel("等待选人界面出现，默认 1800", opts_card)
        self._opts_tip2.setObjectName("MutedText")
        self._opts_tip2.setMinimumWidth(0)
        self._opts_tip2.setWordWrap(True)

        # Row 3: 识别框宽 × 高
        self._opts_lbl3 = QLabel("识别框宽 × 高", opts_card)
        self._opts_lbl3.setObjectName("FieldLabel")

        self._opts_size_box = QWidget(opts_card)
        size_row = QHBoxLayout(self._opts_size_box)
        size_row.setContentsMargins(0, 0, 0, 0)
        size_row.setSpacing(6)
        self.width_edit = QLineEdit(str(self.config.get("width", 160)), self._opts_size_box)
        self.width_edit.setFixedWidth(60)
        self.width_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.width = _LineEditField(self.width_edit)
        times_lbl = QLabel("×", self._opts_size_box)
        times_lbl.setStyleSheet(f"color: {theme.MUTED}; font-weight: 700; background: transparent;")
        self.height_edit = QLineEdit(str(self.config.get("height", 54)), self._opts_size_box)
        self.height_edit.setFixedWidth(60)
        self.height_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.height = _LineEditField(self.height_edit)
        self.preview_roi_btn = QPushButton("预览识别区域", self._opts_size_box)
        self.preview_roi_btn.setObjectName("OutlineButton")
        self.preview_roi_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_roi_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preview_roi_btn.clicked.connect(self.preview)
        size_row.addWidget(self.width_edit)
        size_row.addWidget(times_lbl)
        size_row.addWidget(self.height_edit)
        size_row.addSpacing(4)
        size_row.addWidget(self.preview_roi_btn)
        size_row.addStretch(1)

        opts_l.addLayout(self._opts_grid)
        layout.addWidget(opts_card)

        # Card 3: 运行模式
        mode_card = theme.Card(page)
        mode_l = QVBoxLayout(mode_card)
        self._register_card_layout(mode_l, (18, 12, 18, 12), (15, 12, 15, 12))
        mode_l.setSpacing(5)

        mt = QLabel("运行模式", mode_card)
        mt.setObjectName("CardTitle")
        mode_l.addWidget(mt)

        self.mode_full = theme.WarmRadioButton("完整流程：挑战 → 开始 → 定时点击开关", mode_card)
        self.mode_watch = theme.WarmRadioButton("仅监听计时器：我手动开始挑战", mode_card)
        self.mode = _ModeField(self.mode_full, self.mode_watch)
        self.mode.set(self.config.get("mode", "full"))

        self.dry_check = theme.WarmCheckBox("试运行：所有步骤均不点击，需手动开始挑战", mode_card)
        self.dry = _CheckField(self.dry_check)
        self.dry.set(False)

        mode_l.addWidget(self.mode_full)
        mode_l.addWidget(self.mode_watch)
        mode_l.addWidget(self.dry_check)
        mode_l.addStretch(1)
        layout.addWidget(mode_card, 1)

        self.target.set(str(self.config.get("target", "04:59:15")))
        return page

    def _build_sandstorm_page(self) -> QWidget:
        page = QWidget()
        settings = self.config.get('sandstorm', {})
        self.sand_records = settings.get('records', [])
        self.sand_game = settings.get('game')
        self._sand_status_text = '已校准，可选择录制后运行。' if self.sand_game else '请先进行自动校准。'

        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)

        # Card 1: 自动校准
        setup_card = theme.Card(page)
        setup_l = QVBoxLayout(setup_card)
        self._register_card_layout(setup_l, (18, 13, 18, 13), (15, 13, 15, 13))
        setup_l.setSpacing(9)

        hdr1 = QHBoxLayout()
        hdr1.setSpacing(8)
        t1 = QLabel("自动校准", setup_card)
        t1.setObjectName("CardTitle")
        hdr1.addWidget(t1)
        hdr1.addWidget(theme.PillBadge("沙暴来袭", tone="accent", bold=True, font_size=11, pad_h=8, pad_v=2, parent=setup_card))
        hdr1.addStretch(1)
        setup_l.addLayout(hdr1)

        note = QLabel(
            "打开沙暴来袭活动页与雷电或 MuMu 的操作录制列表，保持两个窗口可见。"
            "校准会扫描全部录制，使用当前角色进入一局，再暂停并退出战斗。",
            setup_card,
        )
        note.setObjectName("MutedText")
        note.setMinimumWidth(0)
        note.setWordWrap(True)
        setup_l.addWidget(note)

        self.sand_cal = QPushButton("一键自动校准", setup_card)
        self.sand_cal.setObjectName("AccentButton")
        self.sand_cal.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sand_cal.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sand_cal.setMinimumWidth(0)
        self.sand_cal.setMinimumHeight(44)
        self.sand_cal.clicked.connect(lambda: self.start_sand(True))
        setup_l.addWidget(self.sand_cal)
        layout.addWidget(setup_card)

        # Card 2: 正式运行配置
        opt_card = theme.Card(page)
        opt_l = QVBoxLayout(opt_card)
        self._register_card_layout(opt_l, (18, 13, 18, 13), (15, 13, 15, 13))
        opt_l.setSpacing(9)

        hdr2 = QHBoxLayout()
        t2 = QLabel("正式运行", opt_card)
        t2.setObjectName("CardTitle")
        hdr2.addWidget(t2)
        hdr2.addStretch(1)
        self.sand_preview_btn = QPushButton("查看原图", opt_card)
        self.sand_preview_btn.setObjectName("OutlineButton")
        self.sand_preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sand_preview_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sand_preview_btn.clicked.connect(self.show_macro_preview)
        hdr2.addWidget(self.sand_preview_btn)
        opt_l.addLayout(hdr2)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)

        lbl_rec = QLabel("使用录制", opt_card)
        lbl_rec.setObjectName("FieldLabel")
        grid.addWidget(lbl_rec, 0, 0)
        self.sand_choice = theme.WarmComboBox(opt_card)
        self.sand_choice.setMinimumHeight(36)
        self.sand_choice.set_placeholder("请先自动校准")
        self.sand_choice.activated.connect(lambda _idx: self.save())
        grid.addWidget(self.sand_choice, 0, 1)

        lbl_delay = QLabel("延后（毫秒）", opt_card)
        lbl_delay.setObjectName("FieldLabel")
        grid.addWidget(lbl_delay, 1, 0)

        delay_wrap = QWidget(opt_card)
        delay_row = QHBoxLayout(delay_wrap)
        delay_row.setContentsMargins(0, 0, 0, 0)
        delay_row.setSpacing(10)
        self.sand_delay_entry = QLineEdit(str(settings.get('delay_ms', 0)), delay_wrap)
        self.sand_delay_entry.setFixedWidth(120)
        self.sand_delay = _LineEditField(self.sand_delay_entry)
        self.sand_delay_entry.textChanged.connect(lambda _t: self.refresh_monitor_display())
        delay_tip = QLabel("填 0 立即点击", delay_wrap)
        delay_tip.setObjectName("MutedText")
        delay_tip.setMinimumWidth(0)
        delay_tip.setWordWrap(True)
        delay_row.addWidget(self.sand_delay_entry)
        delay_row.addWidget(delay_tip, 1)
        grid.addWidget(delay_wrap, 1, 1)

        opt_l.addLayout(grid)

        sand_note = QLabel("从首次识别到「强敌来袭」起算；填 0 立即点击。", opt_card)
        sand_note.setObjectName("FootnoteText")
        sand_note.setMinimumWidth(0)
        sand_note.setWordWrap(True)
        opt_l.addWidget(sand_note)
        layout.addWidget(opt_card)

        # Card 3: 操作流程（与右侧运行日志底部对齐）
        guide_card = theme.Card(page)
        guide_l = QVBoxLayout(guide_card)
        self._register_card_layout(guide_l, (18, 12, 18, 12), (15, 12, 15, 12))
        guide_l.setSpacing(7)

        gt = QLabel("使用流程", guide_card)
        gt.setObjectName("CardTitle")
        guide_l.addWidget(gt)

        steps_box = QFrame(guide_card)
        steps_box.setObjectName("RecessedBox")
        sb_l = QVBoxLayout(steps_box)
        sb_l.setContentsMargins(12, 9, 12, 9)
        sb_l.setSpacing(7)
        for badge, desc in (
            ("① 准备窗口", "打开沙暴来袭活动页与模拟器操作录制列表，保持两窗口不被遮挡。"),
            ("② 自动校准", "点击上方一键自动校准，扫描录制列表并定位战斗按钮后自动返回活动页。"),
            ("③ 匹配触发", "选择录制并设定延后毫秒，按 F8 启动后识别到「强敌来袭」自动点击。"),
        ):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            pill = theme.PillBadge(badge, tone="stone", bold=True, font_size=11, pad_h=8, pad_v=2, parent=steps_box)
            lbl = QLabel(desc, steps_box)
            lbl.setObjectName("MutedText")
            lbl.setMinimumWidth(0)
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            lbl.setContentsMargins(0, 1, 0, 0)
            row.addWidget(pill, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(lbl, 1, Qt.AlignmentFlag.AlignTop)
            sb_l.addLayout(row)
        sb_l.addStretch(1)
        guide_l.addWidget(steps_box, 1)
        layout.addWidget(guide_card, 1)

        self.fill_sand_choices(settings.get('selected', 0))
        return page

    def _build_right_console(self) -> QWidget:
        col = QWidget()
        layout = QVBoxLayout(col)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self._right_layout = layout

        # Card 1: 运行状态 & 控制台
        status_card = theme.Card(col)
        status_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._status_card = status_card
        sc_l = QVBoxLayout(status_card)
        self._register_card_layout(sc_l, (18, 13, 18, 12), (15, 13, 15, 12))
        sc_l.setSpacing(9)

        hdr = QHBoxLayout()
        st_title = QLabel("运行状态", status_card)
        st_title.setObjectName("CardTitle")
        hdr.addWidget(st_title)
        hdr.addStretch(1)
        self.state_badge = theme.PillBadge("● 就绪", tone="success", bold=True, font_size=11.5, pad_h=11, pad_v=3, parent=status_card)
        hdr.addWidget(self.state_badge)
        sc_l.addLayout(hdr)

        # Recessed Digital Monitor Panel
        monitor = QFrame(status_card)
        monitor.setObjectName("RecessedBox")
        monitor.setMinimumHeight(120)
        monitor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._monitor_frame = monitor
        mon_l = QVBoxLayout(monitor)
        mon_l.setContentsMargins(14, 10, 14, 8)
        mon_l.setSpacing(3)

        self.readout_digits = QLabel("04:59:15", monitor)
        self.readout_digits.setObjectName("ReadoutDigits")
        self.readout_digits.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.readout_digits.setMinimumHeight(44)
        mon_l.addWidget(self.readout_digits)

        self.readout_sub = QLabel("等待校准并开始执行", monitor)
        self.readout_sub.setObjectName("ReadoutSub")
        self.readout_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.readout_sub.setMinimumWidth(0)
        self.readout_sub.setWordWrap(True)
        self.readout_sub.setMinimumHeight(20)
        mon_l.addWidget(self.readout_sub)

        self.workflow_label = QLabel("① 校准  →  ② 活动页  →  ③ F8", monitor)
        self.workflow_label.setObjectName("WorkflowSteps")
        self.workflow_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.workflow_label.setMinimumWidth(0)
        self.workflow_label.setWordWrap(True)
        self.workflow_label.setMinimumHeight(20)
        mon_l.addSpacing(2)
        mon_l.addWidget(self.workflow_label)

        mon_l.addSpacing(3)
        self.progress = theme.SlimProgressBar(monitor)
        mon_l.addWidget(self.progress)
        sc_l.addWidget(monitor)

        # Tactile Hero CTA Buttons
        self.run_button = theme.HeroActionButton("start", "开始执行", "F8", status_card)
        self.run_button.clicked.connect(self.start)
        sc_l.addWidget(self.run_button)

        self.stop_button = theme.HeroActionButton("stop", "停止助手", "F9", status_card)
        self.stop_button.clicked.connect(self.cancel)
        sc_l.addWidget(self.stop_button)

        self.hotkey_legend = QLabel("[F6] 位置  ·  [F8] 开始  ·  [F9] 停止", status_card)
        self.hotkey_legend.setObjectName("HotkeyLegend")
        self.hotkey_legend.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hotkey_legend.setMinimumWidth(0)
        self.hotkey_legend.setWordWrap(True)
        sc_l.addWidget(self.hotkey_legend)

        layout.addWidget(status_card)

        # Card 2: 运行日志 (separate Escort / Sandstorm panes in stack)
        log_card = theme.Card(col)
        self._log_card = log_card
        log_l = QVBoxLayout(log_card)
        self._register_card_layout(log_l, (18, 12, 18, 12), (15, 12, 15, 12))
        log_l.setSpacing(7)

        lhdr = QHBoxLayout()
        lt = QLabel("运行日志", log_card)
        lt.setObjectName("CardTitle")
        lhdr.addWidget(lt)
        lhdr.addStretch(1)
        log_l.addLayout(lhdr)

        self.log_stack = AdaptiveStackedWidget(log_card)

        escort_log_wrap = QWidget(log_card)
        el_v = QVBoxLayout(escort_log_wrap)
        el_v.setContentsMargins(0, 0, 0, 0)
        el_v.setSpacing(7)
        self.status_banner = theme.StatusBanner(self._escort_status_text, escort_log_wrap)
        self.log = theme.LogConsole(escort_log_wrap)
        el_v.addWidget(self.status_banner)
        el_v.addWidget(self.log, 1)
        self.log_stack.addWidget(escort_log_wrap)

        sand_log_wrap = QWidget(log_card)
        sl_v = QVBoxLayout(sand_log_wrap)
        sl_v.setContentsMargins(0, 0, 0, 0)
        sl_v.setSpacing(7)
        self.sand_status_banner = theme.StatusBanner(self._sand_status_text, sand_log_wrap)
        self.sand_log = theme.LogConsole(sand_log_wrap)
        sl_v.addWidget(self.sand_status_banner)
        sl_v.addWidget(self.sand_log, 1)
        self.log_stack.addWidget(sand_log_wrap)

        log_l.addWidget(self.log_stack, 1)
        layout.addWidget(log_card, 1)
        return col

    def _build_footer(self) -> QWidget:
        footer = QWidget(self._root_container)
        footer.setFixedHeight(44)
        self._footer_grid = QGridLayout(footer)
        self._footer_grid.setContentsMargins(20, 4, 20, 12)
        self._footer_grid.setHorizontalSpacing(10)
        self._footer_grid.setColumnStretch(0, 1)
        self._footer_grid.setColumnStretch(1, 0)
        self._footer_grid.setColumnStretch(2, 1)

        self._sponsor_btn = QPushButton("打赏作者", footer)
        self._sponsor_btn.setObjectName("PillGhostButton")
        self._sponsor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sponsor_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._sponsor_btn.clicked.connect(self.show_sponsor)
        self._footer_grid.addWidget(self._sponsor_btn, 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.public_notice = QLabel("公益软件 · 允许转载 · 严禁收费", footer)
        self.public_notice.setObjectName("FooterNotice")
        self.public_notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._footer_grid.addWidget(self.public_notice, 0, 1, Qt.AlignmentFlag.AlignCenter)

        self.watermark = QLabel("@MinDna", footer)
        self.watermark.setObjectName("FooterMark")
        self._footer_grid.addWidget(self.watermark, 0, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return footer

    # ------------------------------------------------------------------
    # Responsive Reflow Engine (Wide 2-col <-> Compact 1-col)
    # ------------------------------------------------------------------
    def _update_responsive_layout(self, *, force: bool = False) -> None:
        if not hasattr(self, "_body_layout"):
            return
        w = max(1, self.size().width())

        # 1. Main workbench breakpoint (16px hysteresis centered at 820px)
        if self._compact_mode is None:
            compact = w < self._COMPACT_INIT_W
        elif self._compact_mode:
            compact = w < self._COMPACT_EXIT_W
        else:
            compact = w < self._COMPACT_ENTER_W

        if force or compact != self._compact_mode:
            self._compact_mode = compact
            self._apply_header_layout(compact)
            self._apply_workbench_layout(compact)

        # 2. Effective column widths for fine-grained form & tile reflow
        left_w = (w - 36) if compact else int((w - 56) * 0.57)
        right_w = (w - 36) if compact else int((w - 56) * 0.43)

        # 3. Trigger settings form: 3-col inline tips vs 2-col stacked tips (8px hysteresis around 510px)
        if self._form_compact is None:
            form_compact = left_w < 510
        elif self._form_compact:
            form_compact = left_w < 514
        else:
            form_compact = left_w < 506
        if force or form_compact != self._form_compact:
            self._form_compact = form_compact
            self._apply_form_layout(form_compact)

        # 4. Manual calibration tiles: compact density on tight widths, 1-col only on ultra-narrow displays
        tiles_compact = compact or left_w < 490
        tiles_single = left_w < 360
        if force or (tiles_compact, tiles_single) != (self._tiles_compact, self._tiles_single_col):
            self._tiles_compact = tiles_compact
            self._tiles_single_col = tiles_single
            self._apply_tiles_layout(tiles_compact, tiles_single)

        # 5. Digital readout compact font when right column is very tight
        readout_compact = right_w < 310
        if force or readout_compact != self._readout_compact:
            self._readout_compact = readout_compact
            self._apply_right_compact(readout_compact)

        # 6. Footer compact spacing at narrow widths
        footer_compact = w < 640
        footer_ultra = w < 420
        if force or (footer_compact, footer_ultra) != (self._footer_compact, self._footer_ultra):
            self._footer_compact = footer_compact
            self._footer_ultra = footer_ultra
            self._apply_footer_layout(footer_compact, footer_ultra)

    def _apply_header_layout(self, compact: bool) -> None:
        self._title_bar.set_compact(compact)
        self.activity_toggle.set_compact(compact)
        self.sub_tabs.set_compact(compact)

        for widget in (self._hdr_brand, self._hdr_toggle_wrap, self._hdr_win_btns, self.header_nav_stack):
            self._hdr_grid.removeWidget(widget)

        if compact:
            self._hdr_icon_lbl.setPixmap(theme.icon_pixmap(32))
            self._hdr_icon_lbl.setFixedSize(32, 32)
            self._hdr_brand_row.setContentsMargins(0, 0, 0, 2)
            self._hdr_brand_row.setSpacing(9)
            self._hdr_toggle_v.setContentsMargins(0, 0, 0, 6)
            self._hdr_grid.setContentsMargins(14, 8, 12, 0)
            self._hdr_grid.setHorizontalSpacing(8)
            self._hdr_grid.setVerticalSpacing(6)
            self._hdr_grid.setColumnStretch(0, 0)
            self._hdr_grid.setColumnStretch(1, 1)
            self._hdr_grid.setColumnStretch(2, 0)
            self._hdr_grid.addWidget(self._hdr_brand, 0, 0, 1, 2, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._hdr_grid.addWidget(self._hdr_win_btns, 0, 2, 1, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            self._hdr_grid.addWidget(self._hdr_toggle_wrap, 1, 0, 1, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._hdr_grid.addWidget(self.header_nav_stack, 1, 2, 1, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        else:
            self._hdr_icon_lbl.setPixmap(theme.icon_pixmap(38))
            self._hdr_icon_lbl.setFixedSize(38, 38)
            self._hdr_brand_row.setContentsMargins(0, 0, 0, 8)
            self._hdr_brand_row.setSpacing(11)
            self._hdr_toggle_v.setContentsMargins(0, 0, 0, 8)
            self._hdr_grid.setContentsMargins(20, 8, 14, 0)
            self._hdr_grid.setHorizontalSpacing(10)
            self._hdr_grid.setVerticalSpacing(2)
            self._hdr_grid.setColumnStretch(0, 1)
            self._hdr_grid.setColumnStretch(1, 0)
            self._hdr_grid.setColumnStretch(2, 1)
            self._hdr_grid.addWidget(self._hdr_brand, 0, 0, 2, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._hdr_grid.addWidget(self._hdr_toggle_wrap, 0, 1, 2, 1, Qt.AlignmentFlag.AlignCenter)
            self._hdr_grid.addWidget(self._hdr_win_btns, 0, 2, 1, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            self._hdr_grid.addWidget(self.header_nav_stack, 1, 2, 1, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self._title_bar.updateGeometry()

    def _apply_workbench_layout(self, compact: bool) -> None:
        for card_l, wide_m, compact_m in self._card_layouts:
            card_l.setContentsMargins(*(compact_m if compact else wide_m))
        self.run_button.set_compact(compact)
        self.stop_button.set_compact(compact)

        if compact:
            self._body_layout.setDirection(QBoxLayout.Direction.TopToBottom)
            self._body_layout.setContentsMargins(14, 12, 14, 12)
            self._body_layout.setSpacing(12)
            self._body_layout.setStretch(0, 0)
            self._body_layout.setStretch(1, 1)
            self._right_layout.setSpacing(12)
            self.left_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self.right_console.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self.log.setMinimumHeight(136)
            self.sand_log.setMinimumHeight(136)
        else:
            self._body_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            self._body_layout.setContentsMargins(20, 14, 20, 10)
            self._body_layout.setSpacing(16)
            self._body_layout.setStretch(0, 57)
            self._body_layout.setStretch(1, 43)
            self._right_layout.setSpacing(12)
            self.left_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.right_console.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.log.setMinimumHeight(76)
            self.sand_log.setMinimumHeight(76)
        self._scroll_content.updateGeometry()

    def _apply_form_layout(self, form_compact: bool) -> None:
        widgets = (
            self._opts_lbl0, self._opts_time_box, self._opts_tip0,
            self._opts_lbl1, self.offset_edit, self._opts_tip1,
            self._opts_lbl2, self.delay_edit, self._opts_tip2,
            self._opts_lbl3, self._opts_size_box,
        )
        for widget in widgets:
            self._opts_grid.removeWidget(widget)

        if form_compact:
            self.offset_edit.setFixedWidth(116)
            self.delay_edit.setFixedWidth(116)
            self.width_edit.setFixedWidth(54)
            self.height_edit.setFixedWidth(54)
            self._opts_grid.setVerticalSpacing(5)
            self._opts_grid.setColumnStretch(0, 0)
            self._opts_grid.setColumnStretch(1, 1)
            self._opts_grid.setColumnStretch(2, 0)
            self._opts_grid.addWidget(self._opts_lbl0, 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self._opts_time_box, 0, 1, Qt.AlignmentFlag.AlignLeft)
            self._opts_grid.addWidget(self._opts_tip0, 1, 1)
            self._opts_grid.addWidget(self._opts_lbl1, 2, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self.offset_edit, 2, 1, Qt.AlignmentFlag.AlignLeft)
            self._opts_grid.addWidget(self._opts_tip1, 3, 1)
            self._opts_grid.addWidget(self._opts_lbl2, 4, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self.delay_edit, 4, 1, Qt.AlignmentFlag.AlignLeft)
            self._opts_grid.addWidget(self._opts_tip2, 5, 1)
            self._opts_grid.addWidget(self._opts_lbl3, 6, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self._opts_size_box, 6, 1)
        else:
            self.offset_edit.setFixedWidth(116)
            self.delay_edit.setFixedWidth(116)
            self.width_edit.setFixedWidth(58)
            self.height_edit.setFixedWidth(58)
            self._opts_grid.setVerticalSpacing(8)
            self._opts_grid.setColumnStretch(0, 0)
            self._opts_grid.setColumnStretch(1, 0)
            self._opts_grid.setColumnStretch(2, 1)
            self._opts_grid.addWidget(self._opts_lbl0, 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self._opts_time_box, 0, 1, Qt.AlignmentFlag.AlignLeft)
            self._opts_grid.addWidget(self._opts_tip0, 0, 2)
            self._opts_grid.addWidget(self._opts_lbl1, 1, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self.offset_edit, 1, 1, Qt.AlignmentFlag.AlignLeft)
            self._opts_grid.addWidget(self._opts_tip1, 1, 2)
            self._opts_grid.addWidget(self._opts_lbl2, 2, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self.delay_edit, 2, 1, Qt.AlignmentFlag.AlignLeft)
            self._opts_grid.addWidget(self._opts_tip2, 2, 2)
            self._opts_grid.addWidget(self._opts_lbl3, 3, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._opts_grid.addWidget(self._opts_size_box, 3, 1, 1, 2)

    def _apply_tiles_layout(self, tiles_compact: bool, tiles_single: bool) -> None:
        for tile in self.cal_buttons:
            tile.set_compact(tiles_compact)
            self._manual_grid.removeWidget(tile)

        for r in range(4):
            self._manual_grid.setRowStretch(r, 0)
        if tiles_single:
            self._manual_grid.setColumnStretch(0, 1)
            self._manual_grid.setColumnStretch(1, 0)
            for idx, tile in enumerate(self.cal_buttons):
                self._manual_grid.addWidget(tile, idx, 0)
                self._manual_grid.setRowStretch(idx, 1)
        else:
            self._manual_grid.setColumnStretch(0, 1)
            self._manual_grid.setColumnStretch(1, 1)
            for idx, tile in enumerate(self.cal_buttons):
                self._manual_grid.addWidget(tile, idx // 2, idx % 2)
            self._manual_grid.setRowStretch(0, 1)
            self._manual_grid.setRowStretch(1, 1)

    def _apply_right_compact(self, readout_compact: bool) -> None:
        self.readout_digits.setProperty("compact", readout_compact)
        style = self.readout_digits.style()
        if style is not None:
            style.unpolish(self.readout_digits)
            style.polish(self.readout_digits)
        self.readout_digits.setMinimumHeight(38 if readout_compact else 44)

    def _apply_footer_layout(self, footer_compact: bool, footer_ultra: bool) -> None:
        self.public_notice.setText("公益免费 · 严禁收费" if footer_ultra else "公益软件 · 允许转载 · 严禁收费")
        if footer_compact:
            self._footer.setFixedHeight(40)
            self._footer_grid.setContentsMargins(14, 4, 14, 10)
            self._footer_grid.setHorizontalSpacing(8)
            self._footer_grid.setColumnStretch(0, 0)
            self._footer_grid.setColumnStretch(1, 1)
            self._footer_grid.setColumnStretch(2, 0)
        else:
            self._footer.setFixedHeight(44)
            self._footer_grid.setContentsMargins(20, 4, 20, 12)
            self._footer_grid.setHorizontalSpacing(10)
            self._footer_grid.setColumnStretch(0, 1)
            self._footer_grid.setColumnStretch(1, 0)
            self._footer_grid.setColumnStretch(2, 1)

    # ------------------------------------------------------------------
    # Navigation & Live Monitor Display
    # ------------------------------------------------------------------
    def _is_sandstorm_tab(self) -> bool:
        return self.activity_toggle.current_index() == 1

    def _on_activity_changed(self, index: int) -> None:
        if index == 1:
            self.left_stack.setCurrentIndex(2)
            self.header_nav_stack.setCurrentIndex(1)
            self.log_stack.setCurrentIndex(1)
        else:
            self.left_stack.setCurrentIndex(self.sub_tabs.current_index())
            self.header_nav_stack.setCurrentIndex(0)
            self.log_stack.setCurrentIndex(0)
        self.left_stack.updateGeometry()
        self._scroll_content.updateGeometry()
        self.refresh_monitor_display()

    def _on_subtab_changed(self, index: int) -> None:
        if not self._is_sandstorm_tab():
            self.left_stack.setCurrentIndex(index)
            self.left_stack.updateGeometry()
            self._scroll_content.updateGeometry()

    def refresh_monitor_display(self) -> None:
        if not hasattr(self, "workflow_label"):
            return
        if self._is_sandstorm_tab():
            self.workflow_label.setText("① 校准  →  ② 选录制  →  ③ F8")
            self.hotkey_legend.setText("[F8] 开始执行  ·  [F9] 停止助手")
            delay_txt = self.sand_delay.get().strip() or "0"
            if self.busy:
                self.readout_digits.setText("运行中")
                self.readout_sub.setText("沙暴来袭任务运行中 · 按 F9 随时停止")
            elif self.sand_game:
                self.readout_digits.setText(f"{delay_txt} ms")
                self.readout_sub.setText("已校准 · 选择录制后按 F8 开始执行")
            else:
                self.readout_digits.setText("待校准")
                self.readout_sub.setText("请先进行沙暴来袭自动校准")
            return

        self.workflow_label.setText("① 校准  →  ② 活动页  →  ③ F8")
        self.hotkey_legend.setText("[F6] 位置  ·  [F8] 开始  ·  [F9] 停止")
        if self.pending:
            self.readout_digits.setText("等待 F6")
            self.readout_sub.setText(f"移至 {NAMES[self.pending]} 中央按 F6，F9 取消")
            return
        if self.busy and self._live_reading is not None:
            sec, left = self._live_reading
            self.readout_digits.setText(format_time(sec))
            self.readout_sub.setText(f"已对时 · 距触发约 {left:.2f} 秒")
            return

        target_txt = self.target.get().strip()
        display_target = target_txt if target_txt and len(target_txt.split(":")) == 3 and all(target_txt.split(":")) else "00:00:00"
        self.readout_digits.setText(display_target)
        if self.busy:
            self.readout_sub.setText("任务运行中 · 按 F9 随时停止")
        else:
            ready_cal = "timer" in self.points and ("macro" in self.points or self.selected_recording() is not None)
            if ready_cal:
                self.readout_sub.setText("当前目标倒计时 · 已校准，按 F8 执行")
            else:
                self.readout_sub.setText("等待校准并开始执行")

    # ------------------------------------------------------------------
    # Sandstorm UI & Worker
    # ------------------------------------------------------------------
    def fill_sand_choices(self, index) -> None:
        self.sand_choice.blockSignals(True)
        self.sand_choice.clear()
        for i, record in enumerate(self.sand_records):
            self.sand_choice.addItem(f'{i + 1}. {record["name"]}')
        if self.sand_records:
            sel = index if isinstance(index, int) and 0 <= index < len(self.sand_records) else 0
            self.sand_choice.setCurrentIndex(sel)
        else:
            self.sand_choice.set_placeholder('请先自动校准')
            self.sand_choice.setCurrentIndex(-1)
        self.sand_choice.blockSignals(False)

    def sand_message(self, message: str) -> None:
        self._sand_status_text = message
        tone = theme.classify(message)
        self.sand_status_banner.set_message(message, tone)
        self.sand_log.append_line(message, tone)

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.run_button.setEnabled(enabled)
        self.auto_button.setEnabled(enabled)
        self.recording_choice.setEnabled(enabled)
        self.refresh_button.setEnabled(enabled)
        self.preview_arrow_btn.setEnabled(enabled)
        self.preview_roi_btn.setEnabled(enabled)
        for btn in self.cal_buttons:
            btn.setEnabled(enabled)

    def _set_sand_controls_enabled(self, enabled: bool) -> None:
        self.sand_cal.setEnabled(enabled)
        self.run_button.setEnabled(enabled)
        self.sand_choice.setEnabled(enabled)
        self.sand_delay_entry.setEnabled(enabled)
        self.sand_preview_btn.setEnabled(enabled)

    def start_sand(self, calibration: bool = False) -> None:
        if self.busy or self.pending or self.closing:
            return
        index = self.sand_choice.currentIndex()
        delay = 0
        if not calibration:
            if not self.sand_game or not 0 <= index < len(self.sand_records):
                self.sand_message('请先完成自动校准，再选择录制。')
                return
            try:
                delay = int(self.sand_delay.get())
                if not 0 <= delay <= 2147483647:
                    raise ValueError
            except ValueError:
                self.sand_message('延后毫秒数须为 0 至 2147483647 的整数。')
                return
        record = self.sand_records[index] if 0 <= index < len(self.sand_records) else None
        self.save()
        self.stop.clear()
        self.sand_active = self.busy = True
        self.activity_toggle.set_option_enabled(0, False)
        self._set_sand_controls_enabled(False)
        self.sand_message('3 秒后开始自动校准。' if calibration else f'3 秒后开始匹配，使用录制「{record["name"]}」。')
        self.refresh_monitor_display()
        self.refresh_state()
        self.minimize_window()
        threading.Thread(target=self.sand_worker, args=(calibration, record, delay, self.sand_game), daemon=True).start()

    def sand_worker(self, calibration, record, delay, calibrated_game):
        def check():
            check_stop(self.stop)

        def wait(seconds):
            wait_until(time.perf_counter() + seconds, self.stop)

        restore = True
        WINMM.timeBeginPeriod(1)
        try:
            wait(3)
            sx, sy, sw, sh = screen_rect()
            with ExitStack() as stack:
                captures = {}

                def capture(box):
                    x, y, right, bottom = box
                    if not (0 <= x < right <= sw and 0 <= y < bottom <= sh):
                        raise RuntimeError('识别区域超出屏幕，请移回窗口并重新校准。')
                    if box not in captures:
                        cap = ScreenCapture((sx + x, sy + y, right - x, bottom - y))
                        stack.callback(cap.close)
                        captures[box] = cap
                    return captures[box]

                full = capture((0, 0, sw, sh))
                window = recording_window()
                if not window:
                    raise RuntimeError('请打开雷电或 MuMu 的操作录制窗口')
                service = self.recording_service(full, sx, sy, window)
                locator = VisualLocator(ASSETS / 'sandstorm.npz', check, game_region=service.locator.game_region)

                def game_click(p, *, hold_seconds=0.08):
                    point = (sx + p[0], sy + p[1])
                    window.verify_point(point, game=True)
                    hwnd = USER32.WindowFromPoint(W.POINT(*point))
                    root = USER32.GetAncestor(hwnd, 2)
                    if not root or root == window.hwnd:
                        raise RuntimeError('游戏按钮被遮挡，请保持游戏窗口可见。')
                    check_input_access(hwnd)
                    if USER32.GetForegroundWindow() != root and USER32.SetForegroundWindow(root):
                        wait(0.12)
                    if USER32.GetAncestor(USER32.WindowFromPoint(W.POINT(*point)), 2) != root:
                        raise RuntimeError('游戏窗口位置已变化，请重新校准。')
                    return click(point, self.stop, hold_seconds=hold_seconds)

                flow = SandstormFlow(locator, full.grab, lambda box: capture(box).grab()[0],
                                     game_click, wait, check, self.post)
                if calibration:
                    records = service.scan()
                    check()
                    game = flow.calibrate()
                    check()
                    self.events.put(('sand_calibrated', (records, game)))
                else:
                    arrow = service.locate(record)
                    left, top, right, bottom = service.locator.recording_region
                    unit = arrow.scale
                    ax, ay = arrow.center
                    row_box = (left, max(top, ay - round(19 * unit)), right, min(bottom, ay + round(17 * unit)))
                    row_capture = capture(row_box)
                    expected_title = decode(record['image'])
                    expected_detail = decode(record['detail']) if record.get('detail') else None

                    def trigger():
                        if window_rect(window.hwnd) != window.rect:
                            raise RuntimeError('录制窗口位置已变化或已关闭。')
                        row, _ = row_capture.grab()
                        matches = service.locator.macro_rows(row, row_box[:2])
                        if (len(matches) != 1 or not same_title(matches[0][1], expected_title)
                                or not same_detail(matches[0][0].detail, expected_detail)):
                            raise RuntimeError('所选录制行已移动、被遮挡或正在运行。')
                        button = matches[0][0]
                        point = (sx + left + button.center[0], sy + row_box[1] + button.center[1])
                        window.verify_point(point)
                        return click(point, self.stop)

                    flow.run(delay, trigger, calibrated_game)
                    restore = False
        except Cancelled:
            self.post('沙暴来袭任务已停止。')
        except Exception as error:
            self.post(f'沙暴来袭任务已停止：{error}')
        finally:
            WINMM.timeEndPeriod(1)
            self.events.put(('sand_done', restore))

    # ------------------------------------------------------------------
    # Popups & Previews
    # ------------------------------------------------------------------
    def show_sponsor(self) -> None:
        if self.sponsor_window is not None and self.sponsor_window.isVisible():
            self.sponsor_window.raise_()
            self.sponsor_window.activateWindow()
            return
        try:
            with Image.open(ASSETS / "sponsor.jpg") as image:
                source = image.convert("RGB")
        except OSError as error:
            QMessageBox.critical(self, "无法显示赞赏码", str(error))
            return
        self.sponsor_window = SponsorDialog(source, self)
        self.sponsor_window.exec()

    # ------------------------------------------------------------------
    # Target Countdown Parts Synchronization
    # ------------------------------------------------------------------
    def _pad_target_entry(self, entry: QLineEdit) -> None:
        txt = entry.text()
        if txt.isdigit() and len(txt) < 2:
            entry.setText(txt.zfill(2))

    def target_text_changed(self) -> None:
        if self._target_sync or not hasattr(self, "target_entries"):
            return
        self._target_sync = True
        try:
            parts = self.target.get().strip().replace('：', ':').replace('.', ':').split(':')
            for index, entry in enumerate(self.target_entries):
                entry.setText(parts[index] if index < len(parts) else '')
        finally:
            self._target_sync = False
        self.refresh_monitor_display()

    def target_parts_changed(self) -> None:
        if self._target_sync:
            return
        self._target_sync = True
        try:
            parts = [e.text() for e in self.target_entries]
            self.target._value = ':'.join(v.zfill(2) if v else '' for v in parts) if any(parts) else ''
        finally:
            self._target_sync = False
        self.refresh_monitor_display()

    # ------------------------------------------------------------------
    # Point Calibration Tile Status & Header State
    # ------------------------------------------------------------------
    def point_text(self, key: str) -> str:
        return f"已记录 {self.points[key]}" if key in self.points else "尚未校准"

    def set_point_label(self, key: str, text: str | None = None, *, state: str | None = None) -> None:
        text = text or self.point_text(key)
        if state is None:
            state = "empty" if text == "尚未校准" else "ok"
        tile = self.point_tiles[key]
        display = "按所选录制定位" if text == "执行前按所选录制重新定位" else text
        tile.set_status(display, state)
        tile.setToolTip(text)

    def refresh_state(self) -> None:
        state = 'pending' if self.pending else 'busy' if self.busy else 'idle'
        if state == self._ui_state:
            return
        self._ui_state = state
        badge_text = {'idle': '● 就绪', 'busy': '● 运行中', 'pending': '● 等待 F6 记录'}[state]
        badge_tone = {'idle': 'success', 'busy': 'accent', 'pending': 'warn'}[state]
        self.state_badge.set_tone(badge_tone, badge_text)
        self.progress.set_busy(state == 'busy')
        suffix = {'busy': '运行中', 'pending': '等待 F6'}.get(state)
        self.setWindowTitle(f'{APP_TITLE} · {suffix}' if suffix else APP_TITLE)
        self.refresh_monitor_display()

    def say(self, message: str) -> None:
        self._escort_status_text = message
        tone = theme.classify(message)
        self.status_banner.set_message(message, tone)
        self.log.append_line(message, tone)

    def save(self) -> None:
        self.config['sandstorm'] = dict(
            records=self.sand_records,
            selected=self.sand_choice.currentIndex(),
            game=self.sand_game,
            delay_ms=self.sand_delay.get(),
        )
        self.store_time_preset()
        self.config.update(
            points=self.points,
            target=self.target.get(),
            offset=self.offset.get(),
            delay=self.delay.get(),
            width=self.width.get(),
            height=self.height.get(),
            mode=self.mode.get(),
        )
        try:
            (ROOT / "settings.json").write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as error:
            self.say(f"设置无法保存：{error}")

    # ------------------------------------------------------------------
    # Time Presets (up to 10)
    # ------------------------------------------------------------------
    def load_time_presets(self) -> None:
        saved = self.config.get('time_presets')
        self.time_presets = []
        if isinstance(saved, list):
            for item in saved[:10]:
                if isinstance(item, dict) and isinstance(item.get('name'), str) and item['name'].strip():
                    self.time_presets.append(dict(name=item['name'], **{k: item.get(k, v) for k, v in TIME_DEFAULTS.items()}))
        selected = self.config.get('selected_time_preset', 0)
        previous = self.time_presets[selected] if isinstance(selected, int) and 0 <= selected < len(self.time_presets) else None
        if not self.config.get('removed_legacy_time_preset'):
            self.time_presets = [item for item in self.time_presets if item['name'].strip() != LEGACY_TIME_PRESET_NAME]
            self.config['removed_legacy_time_preset'] = True
        if not self.time_presets:
            self.time_presets = [dict(preset) for _, preset in EXTRA_TIME_PRESETS]
        imported = self.config.get('imported_time_presets', [])
        imported = set(item for item in imported if isinstance(item, str)) if isinstance(imported, list) else set()
        skipped = 0
        for identity, preset in EXTRA_TIME_PRESETS:
            if identity in imported:
                continue
            name = ' '.join(preset['name'].split())
            if any(' '.join(item['name'].split()) == name for item in self.time_presets):
                imported.add(identity)
            elif len(self.time_presets) < 10:
                self.time_presets.append(dict(preset))
                imported.add(identity)
            else:
                skipped += 1
        self.config['imported_time_presets'] = sorted(imported)
        self._preset_import_notice = (
            f'时间预设已达 10 个，另有 {skipped} 个新增预设未加入；删除不需要的预设后，重启程序即可补充。'
            if skipped else ''
        )
        self.time_index = next((i for i, item in enumerate(self.time_presets) if item is previous), 0)
        self._preset_control_state = None

    def store_time_preset(self) -> None:
        self.time_presets[self.time_index].update({key: getattr(self, key).get() for key in TIME_DEFAULTS})
        self.config['time_presets'] = self.time_presets
        self.config['selected_time_preset'] = self.time_index

    def apply_time_preset(self) -> None:
        preset = self.time_presets[self.time_index]
        for key in TIME_DEFAULTS:
            getattr(self, key).set(preset[key])
        self.time_choice.blockSignals(True)
        self.time_choice.clear()
        for i, item in enumerate(self.time_presets):
            self.time_choice.addItem(f'{i + 1}. {item["name"]}')
        self.time_choice.setCurrentIndex(self.time_index)
        self.time_choice.blockSignals(False)
        self.time_count.set_tone("stone", f'{len(self.time_presets)} / 10 个预设')
        self.update_time_controls()
        self.refresh_monitor_display()

    def update_time_controls(self) -> None:
        state = (self.busy, len(self.time_presets))
        if state == self._preset_control_state:
            return
        self._preset_control_state = state
        self.time_choice.setEnabled(not self.busy)
        self.new_time_button.setEnabled(not self.busy and len(self.time_presets) < 10)
        self.delete_time_button.setEnabled(not self.busy and len(self.time_presets) > 1)
        self.rename_time_button.setEnabled(not self.busy)

    def choose_time_preset(self, index: int) -> None:
        if self.busy or not 0 <= index < len(self.time_presets):
            self.time_choice.setCurrentIndex(self.time_index)
            return
        self.store_time_preset()
        self.time_index = index
        self.apply_time_preset()
        self.save()
        self.say(f'已使用时间预设：{self.time_presets[index]["name"]}')

    def new_time_preset(self) -> None:
        if self.busy or len(self.time_presets) >= 10:
            return
        self.store_time_preset()
        number = 2
        names = {p['name'] for p in self.time_presets}
        while f'预设{number}' in names:
            number += 1
        self.time_presets.append(dict(self.time_presets[0], name=f'预设{number}', target=''))
        self.time_index = len(self.time_presets) - 1
        self.apply_time_preset()
        self.save()
        self.say('已新建时间预设：请填写目标倒计时，其余设置已复制预设1。')

    def delete_time_preset(self) -> None:
        if self.busy or len(self.time_presets) <= 1:
            return
        removed = self.time_presets.pop(self.time_index)
        self.time_index = min(self.time_index, len(self.time_presets) - 1)
        self.apply_time_preset()
        self.save()
        self.say(f'已删除时间预设：{removed["name"]}')

    def rename_time_preset(self) -> None:
        if self.busy:
            return
        preset = self.time_presets[self.time_index]
        dlg = RenamePresetDialog(preset['name'], self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = dlg.value().strip()
        if not name or any(i != self.time_index and p['name'] == name for i, p in enumerate(self.time_presets)):
            QMessageBox.critical(self, '检查名称', '名称不能为空，也不能与其他时间预设重复。')
            return
        self.store_time_preset()
        preset['name'] = name
        self.apply_time_preset()
        self.save()
        self.say(f'时间预设已重命名为：{name}')

    # ------------------------------------------------------------------
    # Manual & Auto Calibration + Recordings
    # ------------------------------------------------------------------
    def calibrate(self, key: str) -> None:
        if self.busy:
            return
        if self.pending and self.pending != key:
            self.set_point_label(self.pending)
        self.pending = key
        self.set_point_label(key, "请按 F6 记录", state="pending")
        self.say(f"请把鼠标移到{NAMES[key]}中央，按 F6 记录；F9 取消。")
        self.refresh_state()
        self.minimize_window()

    def selected_recording(self):
        index = self.config.get('selected_recording')
        return self.recordings[index] if isinstance(index, int) and 0 <= index < len(self.recordings) else None

    def update_recordings(self, records, persist: bool = True) -> None:
        previous = self.selected_recording() if hasattr(self, 'recordings') else None
        self.recordings = records
        self.config['recordings'] = records
        self.recording_choice.blockSignals(True)
        self.recording_choice.clear()
        for i, r in enumerate(records):
            self.recording_choice.addItem(f'{i + 1}. {r["name"]}')
        index = selection_index(records, previous)
        if records and (persist or self.config.get('selected_recording') is not None):
            self.config['selected_recording'] = index
            self.recording_choice.setCurrentIndex(index)
            self.set_point_label('macro', '执行前按所选录制重新定位')
        else:
            self.config.pop('selected_recording', None)
            self.recording_choice.set_placeholder('手动位置' if 'macro' in self.points else '请先自动校准或刷新列表')
            self.recording_choice.setCurrentIndex(-1)
        self.recording_choice.blockSignals(False)
        self.refresh_monitor_display()
        if persist:
            self.macro_preview = None
            self.save()
            self.say(f'已识别 {len(records)} 项录制，可从“使用录制”中选择；名称以原始截图为准。')

    def choose_recording(self, index: int) -> None:
        if self.busy:
            return
        if not 0 <= index < len(self.recordings):
            return
        self.config['selected_recording'] = index
        self.macro_preview = None
        self.set_point_label('macro', '执行前按所选录制重新定位')
        self.save()
        self.refresh_monitor_display()
        self.say(f'已选择：{self.selected_recording()["name"]}。执行前自动找到该行播放三角。')

    def recording_service(self, cap, sx, sy, window=None):
        window = window or recording_window()
        if not window:
            raise RuntimeError('请打开雷电或 MuMu 的操作录制窗口')
        check_input_access(window.hwnd)

        def check():
            check_stop(self.stop)

        def wait(seconds):
            self.stop.wait(seconds)
            check()

        locator = window.locator(check, sx, sy)

        def wheel(delta):
            check()
            if window_rect(window.hwnd) != window.rect:
                raise RuntimeError('录制窗口位置已变化，请重新校准')
            x, y, r, b = window.rect
            point = (round(x + (r - x) * (0.55 if window.game_hwnd else 0.35)), round(y + (b - y) * 0.55))
            window.verify_point(point)
            move_to(point, self.stop)
            packet = INPUT(type=0, u=INPUTUNION(mi=MOUSEINPUT(0, 0, delta & 0xffffffff, 0x0800, 0, 0)))
            if USER32.SendInput(1, C.byref(packet), C.sizeof(INPUT)) != 1:
                raise RuntimeError('无法滚动录制列表，请检查权限')

        def scroll(delta):
            wheel(delta)
            if delta > 120:
                last_top = None
                stalled = 0
                while True:
                    wait(0.08)
                    thumb = locator.scrollbar(cap.grab()[0])
                    if not thumb or thumb[0] <= thumb[2] + thumb[4]:
                        return
                    stalled = stalled + 1 if last_top is not None and thumb[0] >= last_top else 0
                    if stalled >= 5:
                        raise RuntimeError('录制列表未能滚动到顶部，请检查窗口遮挡')
                    last_top = thumb[0]
                    wheel(120 if window.game_hwnd else 12000)

        def ocr(images):
            return read_names(images, ASSETS / 'recording_ocr.ps1', check)

        if window.game_hwnd:
            directory = window.record_directory()
            names = lambda images: ld_record_names(images, directory, locator.scale, ocr, check)
        else:
            names = ocr
        return RecordingList(locator, cap.grab, scroll, wait, check, self.post, names)

    def refresh_recordings(self) -> None:
        if self.busy or self.pending:
            return
        self.stop.clear()
        self.busy = True
        self._set_controls_enabled(False)
        self.say('3 秒后滚动识别所有录制名称，不会进入游戏或启动录制。F9 可停止。')
        self.refresh_state()
        self.minimize_window()
        threading.Thread(target=self.recordings_worker, daemon=True).start()

    def recordings_worker(self):
        cap = None
        try:
            wait_until(time.perf_counter() + 3, self.stop)
            sx, sy, sw, sh = screen_rect()
            cap = ScreenCapture((sx, sy, sw, sh))
            records = self.recording_service(cap, sx, sy).scan()
            check_stop(self.stop)
            self.events.put(('recordings', records))
        except Cancelled:
            self.post('录制列表识别已停止，原选择保留。')
        except Exception as error:
            self.post(f'录制列表识别失败：{error}。原选择保留。')
        finally:
            if cap:
                cap.close()
            self.events.put(('auto_done', None))

    def auto_calibrate(self) -> None:
        if self.busy or self.pending:
            return
        if self.dry.get():
            QMessageBox.information(self, "试运行已开启", "自动校准需要点击挑战、确定和暂停。请先取消勾选试运行。")
            return
        self.stop.clear()
        self.busy = True
        self._set_controls_enabled(False)
        self.say("3 秒后自动校准。请保持活动页、录制列表可见，不要移动窗口和鼠标。")
        self.refresh_state()
        self.minimize_window()
        threading.Thread(target=self.auto_worker, daemon=True).start()

    def auto_worker(self):
        cap = None
        try:
            wait_until(time.perf_counter() + 3, self.stop)
            sx, sy, sw, sh = screen_rect()
            cap = ScreenCapture((sx, sy, sw, sh))

            def check():
                check_stop(self.stop)

            def wait(seconds):
                check()
                self.stop.wait(seconds)
                check()

            def send(point):
                target = (point[0] + sx, point[1] + sy)
                if window:
                    window.verify_point(target, game=True)
                return click(target, self.stop)

            window = recording_window()
            service = self.recording_service(cap, sx, sy, window) if window else None
            locator = service.locator if service else VisualLocator(ASSETS / 'calibration.npz', check)
            if window and window.game_hwnd:
                service.scroll(12000)
                wait(0.2)

            def preview(frame, match):
                x, y, r, b = match.box
                pad = max(12, round(12 * match.scale))
                left, top = max(0, x - pad), max(0, y - pad)
                picture = frame[top:b + pad, left:r + pad].copy()
                cv2.rectangle(picture, (x - left - 2, y - top - 2), (r - left + 2, b - top + 2), (0, 230, 0), 2)
                self.events.put(("macro_preview", picture))

            flow = AutoCalibration(locator, self.reader, cap.grab, send, wait, check, self.post, preview=preview)
            result = flow.run()
            check()
            result['provider'] = locator.provider
            result["points"] = {k: (p[0] + sx, p[1] + sy) for k, p in result["points"].items()}
            self.events.put(("calibrated", result))
            self.post('游戏位置校准完成；开始滚动识别操作录制名称。')
            try:
                records = (service or self.recording_service(cap, sx, sy)).scan()
                self.events.put(('recordings', records))
            except Cancelled:
                self.post('名称识别已取消；游戏位置已保存。可稍后刷新录制列表。')
            except Exception as error:
                self.post(f'游戏位置已保存，但名称识别失败：{error}。可稍后刷新录制列表。')
        except Cancelled:
            self.post("自动校准已停止，旧位置保留。若已经进入游戏，请手动暂停。")
        except Exception as e:
            self.post(f"自动校准未完成：{e}。旧位置保留；若已进入游戏，请手动暂停。")
        finally:
            if cap:
                cap.close()
            self.events.put(("auto_done", None))

    def show_macro_preview(self) -> None:
        if self.busy:
            return
        if self._is_sandstorm_tab():
            index = self.sand_choice.currentIndex()
            if not 0 <= index < len(self.sand_records):
                self.sand_message('请先校准并选择录制，再查看原图。')
                return
            record = self.sand_records[index]
        else:
            record = self.selected_recording()
        if self.macro_preview is None and not record:
            QMessageBox.information(self, "箭头定位", "自动校准识别到箭头后，这里会显示实际截图与绿色定位框。")
            return
        source = decode(record['image']) if record else self.macro_preview
        if record and record.get('detail'):
            source = np.vstack((source, decode(record['detail'])))
        im = Image.fromarray(cv2.cvtColor(source, cv2.COLOR_BGR2RGB))
        im = im.resize((im.width * 2, im.height * 2))
        im.thumbnail((850, 250))
        text = (
            '所选录制的名称原始截图。执行前重新定位该行的播放三角。\n文字识别可能有误；被省略的长名称请在模拟器中核对。'
            if record else '绿色框内为识别到的播放三角，点击位置在框中心。'
        )
        dlg = ImagePreviewDialog("所选录制 · 名称原图与箭头定位", theme.pil_to_qpixmap(im), text, parent=self)
        dlg.exec()

    def collect_point(self) -> None:
        if self.pending is None:
            return
        p = W.POINT()
        if not USER32.GetCursorPos(C.byref(p)):
            return
        key, self.pending = self.pending, None
        self.points[key] = (p.x, p.y)
        if key == 'macro':
            self.config.pop('selected_recording', None)
            self.recording_choice.blockSignals(True)
            self.recording_choice.set_placeholder('手动位置')
            self.recording_choice.setCurrentIndex(-1)
            self.recording_choice.blockSignals(False)
            self.macro_preview = None
        self.config.pop("auto_scale", None)
        self.set_point_label(key)
        self.save()
        self.restore_window()
        self.say(f"{NAMES[key]}已校准：({p.x}, {p.y})")
        self.refresh_state()

    def roi(self):
        width, height = int(self.width.get()), int(self.height.get())
        if not 60 <= width <= 600 or not 20 <= height <= 200:
            raise ValueError("识别框宽需为 60～600，高需为 20～200")
        return clamp_roi(self.points["timer"], width, height)

    def preview(self) -> None:
        if self.busy:
            return
        if "timer" not in self.points:
            QMessageBox.information(self, "先校准", "请先校准计时器中心。")
            return
        try:
            roi = self.roi()
        except ValueError as e:
            QMessageBox.critical(self, "检查参数", str(e))
            return
        self.minimize_window()
        QTimer.singleShot(500, lambda: self.show_preview(roi))

    def show_preview(self, roi) -> None:
        cap = None
        try:
            cap = ScreenCapture(roi)
            frame, _ = cap.grab()
            result = self.reader.read(frame)
            self.restore_window()
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            im = Image.fromarray(rgb)
            im.thumbnail((600, 200))
            if im.width < 400:
                im = im.resize((im.width * 3, im.height * 3))
            text = f"当前识别：{format_time(result.seconds)}" if result else "当前未识别到计时器。请检查区域是否包含完整 MM:SS:CC。"
            dlg = ImagePreviewDialog(
                "计时器区域预览 · 此处不点击",
                theme.pil_to_qpixmap(im),
                text,
                caption_color=theme.SUCCESS if result else theme.DANGER,
                caption_bold=True,
                parent=self,
            )
            dlg.exec()
        except Exception as e:
            self.restore_window()
            QMessageBox.critical(self, "预览失败", str(e))
        finally:
            if cap:
                cap.close()

    # ------------------------------------------------------------------
    # Escort Execution & Worker
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._is_sandstorm_tab():
            self.start_sand()
            return
        if self.busy or self.pending:
            return
        try:
            dry = self.dry.get()
            if not all(e.text().strip() for e in self.target_entries):
                raise ValueError('请完整填写目标倒计时的三个小框：分、秒、百分之一秒')
            full = self.mode.get() == "full" and not dry
            needed = ["timer"] + ([] if dry else ["macro"]) + (["challenge", "start"] if full else [])
            missing = [NAMES[k] for k in needed if k not in self.points and not (k == 'macro' and self.selected_recording())]
            if missing:
                raise ValueError("请先校准：" + "、".join(missing))
            target = parse_time(self.target.get())
            offset = float(self.offset.get())
            delay = float(self.delay.get())
            if not all(math.isfinite(x) for x in (target, offset, delay)):
                raise ValueError("参数必须是有限数字")
            if not 0 < target < 300 or not -5000 <= offset <= 5000 or not 200 <= delay <= 30000:
                raise ValueError("目标须在 00:00:01～04:59:99；微调 ±5000 毫秒；界面间隔 200～30000 毫秒")
            effective = target - offset / 1000
            if not 0.01 <= effective <= 299.8:
                raise ValueError("微调后的实际触发时间须在 00:00:01～04:59:80，留出对时所需时间")
            cfg = dict(
                target=target, offset=offset, delay=delay, dry=dry, full=full,
                roi=self.roi(), points=dict(self.points), auto_scale=self.config.get("auto_scale"),
                auto_provider=self.config.get('auto_provider', 'mumu'), recording=self.selected_recording(),
            )
        except (ValueError, KeyError) as e:
            QMessageBox.critical(self, "检查设置", str(e))
            return
        self.save()
        self.stop.clear()
        self._live_reading = None
        self.busy = True
        self._set_controls_enabled(False)
        self.say(f"3 秒后{'试运行' if dry else '执行'}；实际目标 {format_time(effective)}。请勿移动窗口或鼠标。")
        self.refresh_state()
        self.minimize_window()
        threading.Thread(target=self.worker, args=(cfg,), daemon=True).start()

    def post(self, text: str) -> None:
        self.events.put(("message", text))

    def verify_auto_button(self, cfg, name: str) -> None:
        scale = cfg.get("auto_scale")
        if not scale:
            return
        locator = VisualLocator(ASSETS / "calibration.npz", lambda: check_stop(self.stop))
        height, width = locator.assets[name].shape[:2]
        point = cfg["points"][name]
        rect = clamp_roi(point, round(width * scale + 40), round(height * scale + 40))
        cap = ScreenCapture(rect)
        try:
            frame, _ = cap.grab()
        finally:
            cap.close()
        match = locator.find(frame, name, scale=scale)
        if not match or max(abs(match.center[i] + rect[i] - point[i]) for i in range(2)) > 6:
            raise RuntimeError(f'保存位置未显示{NAMES[name]}。校准暂停后请先返回活动页；移动窗口后需重新校准')

    def worker(self, cfg):
        cap = None
        ld_window = None
        WINMM.timeBeginPeriod(1)
        try:
            wait_until(time.perf_counter() + 3, self.stop)
            if cfg.get('recording') and not cfg['dry']:
                provider = cfg['recording'].get('provider', 'mumu')
                if cfg.get('auto_scale') and cfg.get('auto_provider', 'mumu') != provider:
                    raise RuntimeError('游戏位置与录制来自不同模拟器，请在当前模拟器重新校准')
                if provider == 'ldplayer':
                    ld_window = recording_window()
                    if not ld_window or not ld_window.game_hwnd:
                        raise RuntimeError('请打开所选录制所属的雷电操作录制窗口')
                self.post(f'正在定位所选录制：{cfg["recording"]["name"]}。请等待提示后再手动开局。')
                sx, sy, sw, sh = screen_rect()
                cap = ScreenCapture((sx, sy, sw, sh))
                service = self.recording_service(cap, sx, sy, ld_window) if ld_window else self.recording_service(cap, sx, sy)
                match = service.locate(cfg['recording'])
                cfg['points']['macro'] = (match.center[0] + sx, match.center[1] + sy)
                cap.close()
                cap = None
                self.post('所选录制已定位。')
            if cfg["full"]:
                if cfg.get("auto_scale"):
                    self.verify_auto_button(cfg, "challenge")
                self.post("点击挑战，等待选人界面。")
                if ld_window:
                    ld_window.verify_point(cfg["points"]["challenge"], game=True)
                click(cfg["points"]["challenge"], self.stop)
                wait_until(time.perf_counter() + cfg["delay"] / 1000, self.stop)
                if cfg.get("auto_scale"):
                    self.verify_auto_button(cfg, "start")
                if ld_window:
                    ld_window.verify_point(cfg["points"]["start"], game=True)
                click(cfg["points"]["start"], self.stop)
                self.post("已点击开始／确定，等待屏幕计时器。")
            else:
                self.post("已开始监听，请手动开始挑战。")
            cap = ScreenCapture(cfg["roi"])
            sync = CountdownSync()
            started = time.perf_counter()
            last_recognized = None
            latest_value = None
            next_report = 0
            deadline = None
            moved = False
            while True:
                check_stop(self.stop)
                now = time.perf_counter()
                if now - started > 420:
                    raise RuntimeError("任务超过 7 分钟，已停止")
                if last_recognized is None and now - started > 60:
                    raise RuntimeError("60 秒内未识别到计时器。请检查窗口、校准位置及游戏是否开始")
                if last_recognized is not None and now - last_recognized > 0.5:
                    raise RuntimeError("计时器消失或无法识别超过 0.5 秒，已取消点击")
                # Reserve the final 15 ms for scheduling, not another screen capture.
                if deadline is not None and deadline - now <= 0.015:
                    if now - deadline > 0.030:
                        raise RuntimeError("已错过目标超过 30 毫秒，未补点；请重试")
                    if not sync.fresh(now) or now - (last_recognized or 0) > 0.10:
                        raise RuntimeError("临近目标时计时器停止更新，已取消点击")
                    if not cfg["dry"] and not moved:
                        move_to(cfg["points"]["macro"], self.stop)
                        moved = True
                    wait_until(deadline, self.stop)
                    if time.perf_counter() - deadline > 0.030:
                        raise RuntimeError("系统调度延迟超过 30 毫秒，未点击")
                    if ld_window:
                        if window_rect(ld_window.hwnd) != ld_window.rect:
                            raise RuntimeError('雷电录制窗口已移动，请重新定位')
                        ld_window.verify_point(cfg["points"]["macro"])
                    sent = time.perf_counter() if cfg["dry"] else click(cfg["points"]["macro"], self.stop, True)
                    record = dict(
                        local_time=time.strftime("%Y-%m-%d %H:%M:%S"), dry_run=cfg["dry"],
                        target=format_time(cfg["target"]), offset_ms=cfg["offset"],
                        effective_target=format_time(cfg["target"] - cfg["offset"] / 1000),
                        last_reading=format_time(latest_value),
                        scheduler_error_ms=round((sent - deadline) * 1000, 3),
                        recording=cfg.get('recording', {}).get('name') if cfg.get('recording') else None,
                        note="调度误差不等于游戏内实际误差；游戏受理结果未验证",
                    )
                    try:
                        with (ROOT / "runs.jsonl").open("a", encoding="utf-8") as f:
                            f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    except OSError as e:
                        self.post(f"日志保存失败：{e}")
                    self.post(f"{'试运行命中，未点击' if cfg['dry'] else '已发送一次录制开关点击'}；调度偏差 {record['scheduler_error_ms']:+.1f} ms。游戏内实际时间需复核。")
                    break
                frame, captured = cap.grab()
                reading = self.reader.read(frame)
                if reading:
                    last_recognized = captured
                    latest_value = reading.seconds
                    sync.update(captured, reading.seconds)
                    deadline = sync.deadline(cfg["target"], cfg["offset"])
                    if deadline is not None:
                        left = deadline - time.perf_counter()
                        if left < -0.030:
                            raise RuntimeError("对时完成时目标时间已过，已取消点击。请在挑战开始前启动助手")
                        if not cfg["dry"] and left <= 0.15 and not moved:
                            move_to(cfg["points"]["macro"], self.stop)
                            moved = True
                        if time.perf_counter() > next_report:
                            self.events.put(("reading", (reading.seconds, max(0.0, left))))
                            self.post(f"已对时：{format_time(reading.seconds)}；距触发约 {max(0, left):.2f} 秒。")
                            next_report = time.perf_counter() + 0.5
                if sync.last_change is not None and time.perf_counter() - sync.last_change > 0.35:
                    raise RuntimeError("计时器暂停或连续读数不一致，已取消点击")
                self.stop.wait(0.002)
        except Cancelled:
            self.post("已停止助手。若操作录制已经启动，请在模拟器里停止录制。")
        except Exception as e:
            self.post(f"本次停止：{e}")
        finally:
            if cap:
                cap.close()
            WINMM.timeEndPeriod(1)
            self.events.put(("done", None))

    def cancel(self) -> None:
        self.stop.set()
        if self.pending:
            key = self.pending
            self.pending = None
            self.set_point_label(key)
            self.restore_window()
            self.say("已取消校准")
            self.refresh_state()

    # ------------------------------------------------------------------
    # Event & Global Hotkey Poll Loop (20ms)
    # ------------------------------------------------------------------
    def poll(self) -> None:
        self.update_time_controls()
        self.refresh_state()
        sand_enabled = not ((self.busy or self.pending) and not self.sand_active)
        self.activity_toggle.set_option_enabled(1, sand_enabled)

        modal_open = QApplication.activeModalWidget() is not None
        for key, action in [(0x75, self.collect_point), (0x77, self.start), (0x78, self.cancel)]:
            down = bool(USER32.GetAsyncKeyState(key) & 0x8000)
            if down and not self.keys.get(key, False) and not modal_open:
                action()
            self.keys[key] = down

        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "message":
                    if self.sand_active:
                        self.sand_message(value)
                    else:
                        self.say(value)
                elif kind == "reading":
                    self._live_reading = value
                    self.refresh_monitor_display()
                elif kind == 'sand_calibrated':
                    old_index = self.sand_choice.currentIndex()
                    previous = self.sand_records[old_index] if 0 <= old_index < len(self.sand_records) else None
                    self.sand_records, self.sand_game = value
                    selected = selection_index(self.sand_records, previous)
                    self.fill_sand_choices(selected)
                    self.save()
                    self.refresh_monitor_display()
                    self.sand_message(f'校准完成，已返回活动页。共 {len(self.sand_records)} 项录制，请选择后运行。')
                elif kind == 'sand_done':
                    self.sand_active = self.busy = False
                    self.activity_toggle.set_option_enabled(0, True)
                    self._set_sand_controls_enabled(True)
                    self.refresh_state()
                    if value and not self.closing:
                        self.restore_window()
                elif kind == "macro_preview":
                    self.macro_preview = value
                elif kind == 'recordings':
                    self.update_recordings(value)
                elif kind == "calibrated":
                    self.points.update(value["points"])
                    self.config["auto_scale"] = value["scale"]
                    self.config["auto_provider"] = value["provider"]
                    self.width.set(str(value["width"]))
                    self.height.set(str(value["height"]))
                    for key in self.point_tiles:
                        self.set_point_label(key)
                    if self.selected_recording():
                        self.set_point_label('macro', '执行前按所选录制重新定位')
                    self.save()
                    self.refresh_monitor_display()
                    if value["paused"]:
                        self.say("自动校准完成并已检测到暂停。正式执行前请手动返回活动页，再按 F8。")
                    else:
                        self.say("位置已保存，已发送一次暂停点击，但无法确认暂停成功，请检查游戏。正式执行前返回活动页。")
                elif kind in ("done", "auto_done"):
                    self.busy = False
                    self._live_reading = None
                    self._set_controls_enabled(True)
                    self.activity_toggle.set_option_enabled(1, True)
                    self.refresh_state()
                    if kind == "auto_done" and not self.closing:
                        self.restore_window()
        except queue.Empty:
            pass

        if self.closing and not self.busy:
            self.poll_timer.stop()
            super().close()

    def closeEvent(self, event) -> None:
        self.closing = True
        self.cancel()
        self.save()
        if self.busy:
            event.ignore()
            return
        self.poll_timer.stop()
        event.accept()


def main():
    try:
        USER32.SetProcessDpiAwarenessContext(C.c_void_p(-4))
    except (AttributeError, OSError):
        USER32.SetProcessDPIAware()
    cv2.setNumThreads(1)

    if len(sys.argv) in (3, 4) and sys.argv[1] == "--self-test":
        qt_app = QApplication.instance() or QApplication(sys.argv)
        app = App()
        visual = VisualLocator(ASSETS / "calibration.npz")
        report = dict(
            ok=True,
            title=app.windowTitle(),
            templates=len(app.reader.labels),
            calibration_assets=list(visual.assets),
            input_size=C.sizeof(INPUT),
            recording_ocr=(ASSETS / 'recording_ocr.ps1').is_file(),
            recording_picker=bool(app.recording_choice),
            time_preset_picker=bool(app.time_choice),
            time_preset_count=len(app.time_presets),
            pyside6=str(PySide6.__version__),
            opencv=cv2.__version__,
            numpy=np.__version__,
        )
        if len(sys.argv) == 4 and sys.argv[3] == '--ocr':
            sample = np.full((30, 250, 3), 50, np.uint8)
            cv2.putText(sample, 'Test5912', (8, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (240, 240, 240), 1, cv2.LINE_AA)
            report['ocr_test'] = read_names([sample], ASSETS / 'recording_ocr.ps1')
            report['ok'] = report['ok'] and '5912' in report['ocr_test'][0]
        Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        app.poll_timer.stop()
        app.deleteLater()
        qt_app.quit()
        return

    kernel = C.WinDLL("kernel32", use_last_error=True)
    declare(kernel, "CreateMutexW", W.HANDLE, C.c_void_p, W.BOOL, W.LPCWSTR)
    declare(kernel, "CloseHandle", W.BOOL, W.HANDLE)
    mutex = kernel.CreateMutexW(None, False, "Local\\TuntunCountdownClickAssistantV1")
    if not mutex:
        raise RuntimeError("无法创建单实例保护")
    if C.get_last_error() == 183:
        USER32.MessageBoxW(None, "点击助手已经打开，请从任务栏打开现有窗口。", "点击助手", 0)
        kernel.CloseHandle(mutex)
        return

    qt_app = QApplication(sys.argv)
    qt_app.setWindowIcon(theme.make_qicon())
    app = App()
    app.show()
    try:
        sys.exit(qt_app.exec())
    finally:
        kernel.CloseHandle(mutex)


if __name__ == "__main__":
    main()
