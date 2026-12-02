"""Windows Alt+数字全局快捷键: 独立注册,通过Qt主线程接收消息。"""
from ctypes import wintypes

from PyQt5.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal
import win32con
import win32gui
import logging

logger = logging.getLogger(__name__)

_HOTKEY_ID = 0x5411
_VOCABULARY_HOTKEY_ID = 0x5412
_SPEAK_HOTKEY_ID = 0x5413
_MODIFIERS = win32con.MOD_ALT | 0x4000  # MOD_NOREPEAT
_VIRTUAL_KEY = ord("1")


def _foreground_desc() -> str:
    """按下快捷键那一刻的前台窗口, 只用于日志。

    "Alt+1 没反应"和"Alt+1 有反应但打不了字"是两回事: 前者是快捷键没送达,
    后者送达了但焦点/前台给了别人。记下这一刻谁在前台, 才能把两者分开。
    """
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return "None"
        cls = win32gui.GetClassName(hwnd) or ""
        title = win32gui.GetWindowText(hwnd) or ""
        return f"{cls[:32]}「{title[:32]}」"
    except Exception:
        return "?"


class _HotkeyEventFilter(QAbstractNativeEventFilter):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if self.owner.registered and msg.message == win32con.WM_HOTKEY and msg.wParam == self.owner.hotkey_id:
                logger.info("收到快捷键 %s (WM_HOTKEY id=0x%X), 当时前台=%s",
                            self.owner.label, self.owner.hotkey_id, _foreground_desc())
                self.owner.activated.emit()
                return True, 0
        return False, 0


class GlobalHotkey(QObject):
    activated = pyqtSignal()

    def __init__(self, app, virtual_key=_VIRTUAL_KEY, hotkey_id=_HOTKEY_ID, label=None):
        super().__init__(app)
        self._app = app
        self.virtual_key = virtual_key
        self.hotkey_id = hotkey_id
        # VK_RETURN=13, chr(13) 是回车符, 日志里会断行, 所以允许显式给标签
        self.label = label or f"Alt+{chr(virtual_key)}"
        self._quit_hooked = False
        self._filter = _HotkeyEventFilter(self)
        self.registered = False
        self.error = ""

    def start(self) -> bool:
        if self.registered:
            return True
        try:
            win32gui.RegisterHotKey(None, self.hotkey_id, _MODIFIERS, self.virtual_key)
        except win32gui.error as e:
            self.error = f"{self.label} 注册失败,可能已被其他程序占用 (错误码 {e.winerror})"
            return False
        self.registered = True
        self._app.installNativeEventFilter(self._filter)
        if not self._quit_hooked:
            # 弹窗朗读键每次显示/隐藏都会 start/stop; 只连一次, 免得连接数随弹窗次数增长
            self._app.aboutToQuit.connect(self.stop)
            self._quit_hooked = True
        self.error = ""
        return True

    def stop(self):
        if not self.registered:
            return
        try:
            win32gui.UnregisterHotKey(None, self.hotkey_id)
        except win32gui.error:
            pass
        finally:
            self.registered = False
            self._app.removeNativeEventFilter(self._filter)
