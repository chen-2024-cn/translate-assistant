"""
独立翻译面板 (托盘菜单 → 打开翻译面板)
窗口可自由缩放, 原文/译文区域可滚动、可选择, 翻译在后台线程执行
"""
import threading
import time

import win32api
import win32con
import win32gui
import win32process

import pyperclip
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QEvent
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit,
    QSplitter, QCheckBox, QApplication,
)

import config
from tts_engine import TTSEngine
from vocabulary_entry import english_word, speakable_word
from vocabulary_store import VocabularyStore
from vocabulary_ui import VocabularySaveButton, VocabularyWindow, add_speak_shortcuts

import logging

logger = logging.getLogger(__name__)

# 抢前台的重试次数上限。超过后只反复 activateWindow(), 避免在 1.5s 内不断抢用户焦点。
_FOCUS_FORCE_ATTEMPTS = 3
# 聚焦重试间隔(ms)。窗口激活是异步的, 15ms 太密, 60ms 内可完成十几次检查。
_FOCUS_RETRY_INTERVAL_MS = 60
# 边打字边查词库的防抖间隔(ms)。敲键期间不查, 停顿 180ms 才查一次:
# 一次 SQLite 查询只有几毫秒, 但每键一次会让"输入法上屏"这一类突发输入反复开库。
_DYNAMIC_LOOKUP_DELAY_MS = 180


def _window_desc(hwnd) -> str:
    """把 HWND 描述成 类名「标题」, 只用于日志排查。"""
    if not hwnd:
        return "None"
    try:
        cls = win32gui.GetClassName(hwnd) or ""
        title = win32gui.GetWindowText(hwnd) or ""
        return f"{cls[:32]}「{title[:32]}」"
    except Exception:
        return str(hwnd)


def _real_window_backend() -> bool:
    """是否真的接了 Windows 桌面。offscreen 后端(测试/无头)没有真实前台窗口,
    前台判断与抢焦点都没有意义, 直接跳过。"""
    return not QApplication.platformName().startswith("offscreen")


# 只给日志用的事件名。QEvent.Type 在不同 PyQt5 版本上 str() 表现不一致,
# 直接映射成稳定字符串, 免得同一行日志在两个版本里长得不一样。
_EVENT_NAMES = {
    QEvent.Show: "Show",
    QEvent.Hide: "Hide",
    QEvent.WindowActivate: "WindowActivate",
    QEvent.WindowDeactivate: "WindowDeactivate",
    QEvent.WindowStateChange: "WindowStateChange",
    QEvent.FocusIn: "FocusIn",
    QEvent.FocusOut: "FocusOut",
}


def _event_name(event_type) -> str:
    return _EVENT_NAMES.get(event_type, str(int(event_type)))


STYLE = """
QWidget {
    background-color: #1e1e2e;
    color: #cdd6f4;
    font-size: 18px;
}
QTextEdit {
    background-color: #313244;
    border: 1px solid #45475a;
    border-radius: 8px;
    padding: 12px;
    font-size: 24px;
    selection-background-color: #585b70;
}
#ResultEdit {
    color: #a6e3a1;
}
QPushButton {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 6px;
    padding: 10px 26px;
}
QPushButton:hover {
    background-color: #45475a;
    border-color: #89b4fa;
    color: #89b4fa;
}
QPushButton:disabled {
    color: #6c7086;
}
#SmallBtn {
    padding: 4px 16px;
    font-size: 16px;
}
#SectionLabel {
    color: #6c7086;
    font-size: 16px;
}
QSplitter::handle {
    background-color: #45475a;
    height: 3px;
    margin: 3px 40px;
    border-radius: 1px;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
}
"""


class TranslatePanel(QWidget):
    _done = pyqtSignal(str, str, str, int)   # 原文, 译文, 引擎名, 输入版本
    _failed = pyqtSignal(str, int)

    def __init__(self, vocabulary=None, on_open_vocabulary=None):
        super().__init__(None)
        self._busy = False
        self._translator = None
        self._revision = 0
        self._focus_requested = False
        self._focus_deadline = 0
        self._focus_select_all = False
        self._focus_started = 0.0
        self._focus_attempts = 0
        self._key_seen = False
        # 输入法是否正在组字(preedit 非空)。组字中的回车是"上屏", 不能当翻译。
        self._ime_composing = False
        # 状态栏当前那行字是不是 _dynamic_lookup 写的(决定能不能被下一次打字撤掉)
        self._dynamic_status = False
        self._focus_timer = QTimer(self)
        self._focus_timer.setInterval(_FOCUS_RETRY_INTERVAL_MS)
        self._focus_timer.timeout.connect(self._complete_input_focus)
        # 动态查词: 单次触发 + 每次输入重启, 就是防抖(debounce)最省事的实现。
        self._dynamic_timer = QTimer(self)
        self._dynamic_timer.setSingleShot(True)
        self._dynamic_timer.setInterval(_DYNAMIC_LOOKUP_DELAY_MS)
        self._dynamic_timer.timeout.connect(self._dynamic_lookup)
        self._vocabulary = vocabulary if vocabulary is not None else VocabularyStore()
        # 词库变动(收藏/删除)后立刻对齐面板: 否则用户刚在词库窗口收藏了 world,
        # 面板还挂着"词库中没有 world", 要再敲一个字才刷新 —— 这是本次交互改造的必然缺口,
        # 因为释义只在"敲键"时被查, 而收藏不是敲键。
        self._vocabulary.changed.connect(self._on_vocabulary_changed)

        self._vocabulary_window = None
        self._open_vocabulary = on_open_vocabulary or self._show_vocabulary

        self.setWindowTitle("翻译助手 - 翻译面板")
        self.resize(940, 720)
        self.setMinimumSize(560, 400)
        self.setStyleSheet(STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("输入文本进行翻译")
        title.setStyleSheet("color: #89b4fa; font-size: 21px; font-weight: bold;")
        header.addWidget(title)
        header.addStretch()
        self.vocabulary_btn = QPushButton("词库")
        self.vocabulary_btn.setCursor(Qt.PointingHandCursor)
        self.vocabulary_btn.clicked.connect(self._open_vocabulary)
        header.addWidget(self.vocabulary_btn)
        self.pin_box = QCheckBox("置顶")
        # 置顶是"点一下就完"的工具型控件, 不该抢键盘焦点: 否则点过它再关闭重开,
        # Qt 会把焦点恢复到它身上, 用户敲的字全被复选框吃掉(只剩空格能切换勾选)。
        self.pin_box.setFocusPolicy(Qt.NoFocus)
        self.pin_box.toggled.connect(self._on_pin)
        header.addWidget(self.pin_box)
        layout.addLayout(header)

        self.input_edit = QTextEdit()
        self.input_edit.setAcceptRichText(False)
        self.input_edit.setPlaceholderText("在此输入或粘贴要翻译的文本，按 Enter 翻译，Ctrl+Enter 换行")
        # 装事件过滤器只为留证据: 按键真的到达输入框时记一行。
        # "打不了字"有两种成因——前台没抢到(按键去了别的程序), 和前台抢到了但焦点
        # 不在输入框。有没有这一行日志, 是区分两者的唯一办法。
        self.input_edit.installEventFilter(self)

        self.result_edit = QTextEdit()
        self.result_edit.setObjectName("ResultEdit")
        self.result_edit.setReadOnly(True)
        self.result_edit.setPlaceholderText("译文会显示在这里")

        def small_btn(text, slot):
            b = QPushButton(text)
            b.setObjectName("SmallBtn")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            return b

        def section(label, edit, *buttons):
            box = QWidget()
            col = QVBoxLayout(box)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(6)
            head = QHBoxLayout()
            tag = QLabel(label)
            tag.setObjectName("SectionLabel")
            head.addWidget(tag)
            head.addStretch()
            for b in buttons:
                head.addWidget(b)
            col.addLayout(head)
            col.addWidget(edit, 1)
            return box

        self.speak_input_btn = small_btn("🔊 朗读原文", self._speak_input)
        self.speak_result_btn = small_btn("🔊 朗读译文", self._speak_result)
        self.copy_btn = small_btn("复制译文", self._copy)
        self.save_word_btn = VocabularySaveButton(self._vocabulary)
        self.save_word_btn.setObjectName("SmallBtn")
        self.input_edit.textChanged.connect(self._input_changed)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(section("原文", self.input_edit, self.speak_input_btn))
        splitter.addWidget(section("译文", self.result_edit,
                                   self.save_word_btn, self.speak_result_btn, self.copy_btn))
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([280, 320])
        layout.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        self.translate_btn = QPushButton("翻译  (Enter)")
        self.translate_btn.setCursor(Qt.PointingHandCursor)
        self.translate_btn.clicked.connect(self._translate)
        clear_btn = QPushButton("清空")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.clicked.connect(self._clear)
        stop_btn = QPushButton("停止朗读")
        stop_btn.setCursor(Qt.PointingHandCursor)
        stop_btn.clicked.connect(self._stop_speak)
        buttons.addWidget(self.translate_btn)
        buttons.addWidget(clear_btn)
        buttons.addStretch()
        buttons.addWidget(stop_btn)
        layout.addLayout(buttons)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #6c7086; font-size: 15px;")
        layout.addWidget(self.status)

        # ⚠️ 这里不能再用 QShortcut("Ctrl+Enter") 翻译: 用户要求回车翻译、Ctrl+Enter 换行,
        # 快捷键会把 Ctrl+Enter 抢走, 换行永远插不进去。回车语义统一由
        # _handle_enter_key() 在输入框的事件过滤器里判定。
        self.save_word_btn.feedback.connect(self.status.setText)
        self.speak_shortcuts = add_speak_shortcuts(self, self._speak_word_hotkey)
        self._done.connect(self._on_done)
        self._failed.connect(self._on_failed)

    def _diag(self) -> str:
        """一行式现场快照, 只写日志、不参与任何判断。

        排查"面板可见但打不了字"需要的不是某个布尔值, 而是同一时刻的全套现场:
        谁占着前台(线程 ID 决定是不是同一个输入队列)、Qt 认为激活与否、焦点落在
        哪个控件、窗口是隐藏/最小化/置顶。缺一项就只能靠猜——这些字段就是为此存在的。
        任何一项取不到都不能让日志本身炸掉, 否则出问题时反而没有日志。
        """
        try:
            fg = win32gui.GetForegroundWindow()
        except Exception:
            fg = 0
        try:
            fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        except Exception:
            fg_tid = 0
        try:
            hwnd = int(self.winId())
            tid = win32api.GetCurrentThreadId()
        except Exception:
            hwnd = tid = 0
        widget = QApplication.focusWidget()
        focus = f"{type(widget).__name__}#{widget.objectName() or '-'}" if widget else "None"
        pin = getattr(self, "pin_box", None)
        return (
            f"panel=0x{hwnd:X}/tid{tid} fg=0x{fg:X}/tid{fg_tid} {_window_desc(fg)} | "
            f"qt_active={self.isActiveWindow()} visible={self.isVisible()} "
            f"min={self.isMinimized()} topmost={bool(pin and pin.isChecked())} "
            f"focus={focus} keys={getattr(self, '_key_seen', False)}"
        )

    def _focus_elapsed(self) -> float:
        """本轮聚焦请求已经花了多久(秒), 用于判断是"还没轮到"还是"真的失败了"。"""
        started = getattr(self, "_focus_started", 0.0)
        return (time.monotonic() - started) if started else 0.0

    def present(self):
        """显示并带到最前; 已经打开时不会重复创建"""
        logger.info("召回面板: 开始 | %s", self._diag())
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        if not self._native_is_foreground():
            logger.info("召回面板: 前台不属于本窗口, 尝试抢前台 | %s", self._diag())
            forced = self._force_foreground()
            logger.info("召回面板: 抢前台结果=%s | %s", forced, self._diag())
        else:
            logger.info("召回面板: 已在前台, 只需请求输入焦点")
        self._request_input_focus(select_all=True)

    def _native_is_foreground(self) -> bool:
        """以 Win32 的 GetForegroundWindow 为准判断键盘输入是否真的在本窗口。

        ⚠️ 不能用 Qt 的 isActiveWindow(): 后台进程调用 SetForegroundWindow 会被
        Windows 的前台锁静默拒绝, 而 Qt 仍认为窗口已激活——实测 fg 是别的程序、
        isActiveWindow() 却是 True。用它判断会"假成功": 不重试、不记日志, 用户看到
        面板置顶显示却打不了字。
        """
        if not _real_window_backend():
            return True  # 无真实窗口(测试/无头环境), 不做前台判断
        try:
            return win32gui.GetForegroundWindow() == int(self.winId())
        except Exception:
            logger.debug("GetForegroundWindow 失败, 退回 isActiveWindow", exc_info=True)
            return self.isActiveWindow()

    def _force_foreground(self) -> bool:
        """把前台从别的进程抢过来, 让键盘输入真的落到本窗口。

        Windows 的前台锁(foreground lock)规定: 不是前台的进程调用
        SetForegroundWindow 会被拒绝且不报错。AttachThreadInput 是文档认可的合法
        绕过方式——把本线程附加到当前前台线程的输入队列上, 借用它的输入状态取得
        前台权; 用完必须立即解除附加, 否则两个线程的键盘/焦点状态被绑在一起。
        这是一次同步的短操作, 不等待、不睡眠, 失败就交给 _request_input_focus 重试。
        """
        try:
            hwnd = int(self.winId())
            fg = win32gui.GetForegroundWindow()
            my_tid = win32api.GetCurrentThreadId()
            fg_tid = 0
            if fg:
                try:
                    fg_tid = win32process.GetWindowThreadProcessId(fg)[0]
                except Exception:
                    fg_tid = 0
            attached = False
            if fg_tid and fg_tid != my_tid:
                # ⚠️ 不能用返回值判断成败: pywin32 的 AttachThreadInput 成功时返回 None
                # (ctypes 直调同一 API 返回 1)。上一版写成 attached = bool(...), 于是
                # 恒为 False, 下面的 DetachThreadInput 从来没执行过 —— 附加永久悬挂,
                # 本线程的输入状态被绑在别人的输入队列上, 正是"打不了字"的温床。
                # pywin32 失败会抛 pywintypes.error, 所以"没抛异常"就等于附加成功。
                win32process.AttachThreadInput(fg_tid, my_tid, True)
                attached = True
            try:
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
                win32gui.SetActiveWindow(hwnd)
            finally:
                if attached:
                    # 解除失败不能掩盖上面真正的异常, 也不能让调用方以为抢前台失败
                    try:
                        win32process.AttachThreadInput(fg_tid, my_tid, False)
                    except Exception:
                        logger.warning("解除 AttachThreadInput 失败", exc_info=True)
            if win32gui.GetForegroundWindow() == hwnd:
                logger.debug("抢前台成功 (AttachThreadInput attached=%s)", attached)
                return True
            logger.info("抢前台失败: 前台仍是 %s", _window_desc(win32gui.GetForegroundWindow()))
            return False
        except Exception:
            logger.warning("抢前台异常", exc_info=True)
            return False

    def _request_input_focus(self, select_all: bool = False):
        """请求把键盘焦点放到原文输入框, 并在 1.5s 内重试。

        窗口从隐藏/最小化恢复时, Qt 的 setFocus 经常早于 Windows 真正的激活,
        焦点会被系统丢掉, 表现就是"面板能看见但打不了字"。
        """
        self._focus_requested = True
        self._focus_select_all = select_all
        self._focus_started = time.monotonic()
        self._focus_deadline = self._focus_started + 1.5
        self._focus_attempts = 0
        self._key_seen = False
        self._complete_input_focus()
        if self._focus_requested:
            self._focus_timer.start()

    def _complete_input_focus(self):
        if (not self._focus_requested or not self.isVisible()
                or time.monotonic() > self._focus_deadline):
            if self._focus_requested:
                # 旧代码在这里静默放弃: 用户只看到"打不了字", 日志里连"我放弃了"都没有,
                # 于是每次复现都只能靠猜。放弃必须是一条 WARNING + 完整现场。
                logger.warning(
                    "聚焦请求放弃: 超时或窗口不可见 (尝试 %s 次, 耗时 %.2fs) | %s",
                    self._focus_attempts, self._focus_elapsed(), self._diag(),
                )
            self._focus_requested = False
            self._focus_timer.stop()
            return
        if QApplication.activePopupWidget() is not None:
            # 有弹出菜单/对话框时不要抢前台, 等它关闭后的下一次重试
            logger.debug("聚焦重试暂停: 有弹出控件(%s) | %s",
                         type(QApplication.activePopupWidget()).__name__, self._diag())
            return
        if not self._native_is_foreground():
            # 还没有拿到前台: 前几次用 AttachThreadInput 主动抢, 之后只轻推
            self._focus_attempts += 1
            forcing = self._focus_attempts <= _FOCUS_FORCE_ATTEMPTS
            logger.debug("聚焦重试 #%s (%.2fs): 前台仍不属于本窗口, %s | %s",
                         self._focus_attempts, self._focus_elapsed(),
                         "主动抢前台" if forcing else "只轻推 activateWindow", self._diag())
            if forcing:
                self.raise_()
                self.activateWindow()
                self._force_foreground()
            else:
                self.activateWindow()
            return  # 由 1.5s 截止时间兜底, 不再按固定次数提前放弃
        self.input_edit.setFocus(Qt.ActiveWindowFocusReason)
        if self._focus_select_all:
            self.input_edit.selectAll()
            self._focus_select_all = False
        # Alt释放后再次确认焦点,避免系统处理Alt菜单状态时覆盖输入焦点。
        if not (win32api.GetAsyncKeyState(win32con.VK_MENU) & 0x8000):
            self._focus_requested = False
            self._focus_timer.stop()
            logger.info("输入框已聚焦 (尝试 %s 次, 耗时 %.2fs) | %s",
                        self._focus_attempts, self._focus_elapsed(), self._diag())
        elif time.monotonic() > self._focus_deadline:
            self._focus_requested = False
            self._focus_timer.stop()
            logger.info("输入框已聚焦但 Alt 仍被按住, 停止重试 | %s", self._diag())

    def changeEvent(self, event):
        """从最小化恢复时补一次聚焦请求。"""
        if event.type() == QEvent.WindowStateChange and not self.isMinimized():
            self._request_input_focus()
        return super().changeEvent(event)

    def closeEvent(self, event):
        """点右上角 X 时只隐藏(托盘常驻), 并清掉待执行的聚焦请求。"""
        self._focus_requested = False
        self._focus_timer.stop()
        logger.info("面板已关闭到托盘")
        super().closeEvent(event)

    def event(self, event):
        etype = event.type()
        if etype in (QEvent.WindowDeactivate, QEvent.Hide):
            if getattr(self, "_focus_requested", False):
                # 只在真的中断了待完成的聚集请求时记一行, 避免窗口每次隐藏都刷屏。
                logger.info("窗口 %s, 中断聚焦请求 | %s", _event_name(etype), self._diag())
            if hasattr(self, "_focus_timer"):
                self._focus_requested = False
                self._focus_timer.stop()
        elif etype == QEvent.WindowActivate:
            logger.debug("窗口 %s | %s", _event_name(etype), self._diag())
            if getattr(self, "_focus_requested", False):
                QTimer.singleShot(0, self._complete_input_focus)
            QTimer.singleShot(0, self._restore_input_focus_on_activate)
        return super().event(event)

    def eventFilter(self, obj, event):
        """原文输入框的事件过滤器, 干三件事:

        1. 留证: 记录用户敲下的第一个键是否真的到达了输入框。如果日志里"输入框已聚焦"
           成立、却始终没有这一行, 说明按键被别的程序拿走了(前台没抢到)或输给了输入法。
        2. 跟踪输入法组字状态: 组字中的回车属于输入法(上屏), 不是翻译。
        3. 接管回车语义: Enter 翻译, Ctrl+Enter 换行。
        """
        if obj is self.input_edit:
            etype = event.type()
            if etype == QEvent.InputMethod:
                # preedit 非空 = 正在拼写; 收到空 preedit 的提交事件 = 上屏结束。
                self._ime_composing = bool(event.preeditString())
            elif etype == QEvent.KeyPress:
                if not self._key_seen:
                    self._key_seen = True
                    logger.info("键盘输入到达原文输入框: key=0x%X focus=%s | %s",
                                event.key(),
                                type(QApplication.focusWidget()).__name__,
                                self._diag())
                if self._handle_enter_key(event):
                    return True
        return super().eventFilter(obj, event)

    def _handle_enter_key(self, event) -> bool:
        """回车语义: Enter=翻译, Ctrl+Enter=换行(旧版正好相反)。返回 True 表示已消费。

        为什么换行自己插、不交给 QTextEdit 默认行为: Qt 的 Return 分支只看 Shift,
        Ctrl+Return 落到哪个分支随版本而变。用户要的行为不该由框架版本决定,
        所以这里显式判定修饰键, 只把"确定不需要管"的组合放回去。
        """
        if event.key() not in (Qt.Key_Return, Qt.Key_Enter):
            return False
        if self._ime_composing:
            return False        # 输入法正在选词, 这次回车归它(否则会把半截拼音当正文翻译)
        if event.modifiers() & (Qt.AltModifier | Qt.MetaModifier):
            return False        # Alt+回车由 QShortcut 朗读(到不了这里); Meta+回车原样放给系统
        if event.modifiers() & Qt.ShiftModifier:
            return False        # Shift+Enter 保留 QTextEdit 的软换行(段内换行)
        if event.modifiers() & Qt.ControlModifier:
            self.input_edit.textCursor().insertText("\n")
            return True
        if not self.input_edit.toPlainText().strip():
            return False        # 空文本回车保留默认换行, 别让用户觉得键盘坏了
        if self._busy:
            return True         # 翻译中: 既叠不出第二个请求, 也不许往正文里塞换行
        self._translate()
        return True

    def _restore_input_focus_on_activate(self):
        """窗口被激活后, 若焦点落空或停在"置顶"复选框上, 交还给原文输入框。

        点过置顶复选框再关闭重开时, Qt 会把焦点恢复到那个复选框, 键盘事件全被它
        吃掉(回车/空格只会切换勾选), 用户看到的就是"面板能看见但打不了字"。
        这里只接管"落空"和"置顶复选框"两种情况, 不抢用户主动点的其他控件。
        """
        current = QApplication.focusWidget()
        if current is None or current is self.pin_box:
            logger.info("窗口激活后焦点需要交还(当前=%s), 指向原文输入框",
                        type(current).__name__ if current else "None")
            self.input_edit.setFocus(Qt.ActiveWindowFocusReason)
        else:
            logger.debug("窗口激活后焦点在 %s, 不抢", type(current).__name__)

    def _show_vocabulary(self):
        if self._vocabulary_window is None:
            self._vocabulary_window = VocabularyWindow(self._vocabulary)
        self._vocabulary_window.present()

    def _input_changed(self):
        self._revision += 1
        self.save_word_btn.clear_result()
        self.result_edit.clear()
        if hasattr(self, "_dynamic_timer"):
            self._dynamic_timer.start()   # 重启防抖: 连续敲键只在停顿时查一次词库

    def _on_vocabulary_changed(self):
        """词库变了(收藏/删除) → 重查一次当前输入。

        只在"结果区现在挂的本来就是自动查词写的"时才动手: `_dynamic_status` 为 False
        意味着结果区是联网翻译或错误提示, 那是用户按 Enter 显式要的内容,
        不能被一次收藏动作悄悄换成本地释义。
        """
        if self._busy or not self._dynamic_status:
            return
        self._dynamic_lookup()

    def _dynamic_lookup(self):
        """边打字边查词库: 输入正好是一个单词且词库里收藏过, 直接把释义显示出来。

        只读本地 SQLite(已加内存缓存), 不发任何网络请求 —— 这是"只看词库中有的单词"
        的字面含义: 词库里没有的词, 动态阶段什么都不做, 等用户按 Enter 才走联网翻译。
        词库查询失败只记日志, 不能打断打字(异常在 _connection 里已包成 RuntimeError)。
        """
        if self._busy:
            # 翻译中: 结果区和状态栏归翻译流程。防抖定时器可能在按 Enter 之后才到点,
            # 这一行就是拦住那个时间窗的。
            return
        text = self.input_edit.toPlainText().strip()
        # 用 english_word 而不是 is_single_word: 前者会先削掉选区/粘贴带来的边缘标点
        # ("hello!" → "hello"), 后者对 ^[A-Za-z][A-Za-z'-]*$ 严格匹配, 带感叹号就放弃。
        # 两者都拒绝内部含空格的内容, 所以句子不会被误当成单词。
        word = english_word(text)
        if not word:
            # 继续往下打字(单词变句子)时, 上一条"词库中没有…"的提示已经过时, 必须撤掉,
            # 否则用户会以为程序还在盯着那个词。只清"本方法自己写的那条", 不碰翻译结果。
            if self._dynamic_status:
                self._dynamic_status = False
                self.status.setText("")
                self.result_edit.clear()
            return                      # 句子/多词/中文: 动态阶段不猜
        try:
            entry = self._vocabulary.lookup(word)
        except RuntimeError as e:
            logger.warning("词库动态查询失败: %s", e)
            return
        if entry is None:
            # 词被删掉/从没收藏过时, 上一次写进结果区的释义必须一起撤掉:
            # 打字路径有 _input_changed 兜着, 而"删除词条"这条路径没有敲键, 只能在这儿清。
            if self._dynamic_status:
                self.result_edit.clear()
            self._dynamic_status = True
            self.status.setStyleSheet("color: #6c7086; font-size: 15px;")
            self.status.setText(f"词库中没有 “{word}”，按 Enter 联网翻译")
            return
        self._dynamic_status = True
        self.result_edit.setPlainText(entry["meaning"])
        self.status.setStyleSheet("color: #6c7086; font-size: 15px;")
        self.status.setText(f"📖 词库释义 · 本地 · {entry['word']}")

    def _on_pin(self, on: bool):
        """置顶开关。

        ⚠️ 不能用 setWindowFlag() 实现: 对已经显示的窗口改 flags 会让 Qt 销毁并
        重建原生窗口, 焦点、输入法上下文和 Z 序都会被重置——这正是"置顶后关掉
        再打开就输入不了字"的根源。改用 Win32 SetWindowPos 只改 Z 序, 不重建窗口。
        """
        if self._apply_topmost(on):
            logger.info("置顶=%s (Win32 SetWindowPos)", on)
        else:
            # 非 Windows 或调用失败时的兜底: 重建窗口, 并立刻补回焦点
            visible = self.isVisible()
            self.hide()
            self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
            if visible:
                self.present()
            logger.warning("置顶=%s (setWindowFlag 兜底路径)", on)
        self._refresh_pin_state(on)

    def _apply_topmost(self, on: bool) -> bool:
        try:
            win32gui.SetWindowPos(
                int(self.winId()),
                win32con.HWND_TOPMOST if on else win32con.HWND_NOTOPMOST,
                0, 0, 0, 0,
                win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
            )
            return True
        except Exception:
            logger.debug("SetWindowPos 置顶失败", exc_info=True)
            return False

    def _refresh_pin_state(self, on: bool):
        """保持勾选框与真实窗口状态一致(兜底路径重建窗口后勾选状态会被重置)。"""
        if self.pin_box.isChecked() != bool(on):
            self.pin_box.blockSignals(True)
            self.pin_box.setChecked(bool(on))
            self.pin_box.blockSignals(False)
        if self.isMinimized():
            self.showNormal()
        self._request_input_focus()

    def _clear(self):
        self._revision += 1
        self._dynamic_status = False
        self.save_word_btn.clear_result()
        self.input_edit.clear()
        self.result_edit.clear()
        self.status.setText("")
        self.input_edit.setFocus()

    def _copy(self):
        text = self.result_edit.toPlainText()
        if not text:
            return
        pyperclip.copy(text)
        self.copy_btn.setText("✓ 已复制")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText("复制译文"))

    def _speak(self, text: str, btn: QPushButton, idle_text: str):
        if not text.strip():
            return
        TTSEngine().speak(text)
        btn.setText("▶ 朗读中...")
        QTimer.singleShot(1500, lambda: btn.setText(idle_text))

    def _speak_input(self):
        self._speak(self.input_edit.toPlainText(), self.speak_input_btn, "🔊 朗读原文")

    def _speak_result(self):
        self._speak(self.result_edit.toPlainText(), self.speak_result_btn, "🔊 朗读译文")

    def _speak_word_hotkey(self):
        """Alt+Enter: 只念英文单词。原文是英文单词念原文, 否则念译文里的英文单词, 都不是就不出声。"""
        if self._ime_composing:
            return              # 输入法还在选词, 文本框里的不是最终内容
        word = speakable_word(self.input_edit.toPlainText(), self.result_edit.toPlainText())
        if not word:
            self._dynamic_status = False
            self.status.setText("Alt+Enter 只朗读英文单词, 当前内容不是单个英文单词")
            return
        TTSEngine().speak(word)

    def _stop_speak(self):
        TTSEngine().stop()

    def _translate(self):
        text = self.input_edit.toPlainText().strip()
        if not text or self._busy:
            return
        note = ""
        if len(text) > config.MAX_TEXT_LENGTH:
            text = text[: config.MAX_TEXT_LENGTH]
            note = f"（原文过长，只翻译了前 {config.MAX_TEXT_LENGTH} 个字符）"

        self._busy = True
        self._dynamic_status = False     # 状态栏接下来归翻译流程, 打字不再清它
        self.translate_btn.setEnabled(False)
        self.translate_btn.setText("翻译中...")
        self.status.setStyleSheet("color: #6c7086; font-size: 15px;")
        self.status.setText(note)
        self.save_word_btn.clear_result()
        threading.Thread(target=self._work, args=(text, self._revision), daemon=True).start()

    def _work(self, text: str, revision: int):
        try:
            if self._translator is None:
                from translator.factory import create_translator
                self._translator = create_translator()
            result = self._translator.translate(text, "auto")
            from translator.word_dict import enrich
            display = enrich(result["original"], result["translated"])
            self._done.emit(result["original"], display, self._translator.name(), revision)
        except Exception as e:
            logger.warning("面板翻译失败: %s", e, exc_info=True)
            self._failed.emit(str(e), revision)

    def _finish(self):
        self._busy = False
        self.translate_btn.setEnabled(True)
        self.translate_btn.setText("翻译  (Enter)")

    def _on_done(self, original: str, translated: str, engine: str, revision: int):
        self._finish()
        if revision != self._revision:
            return
        self.result_edit.setPlainText(translated)
        self.save_word_btn.set_result(original, translated, engine)
        self.status.setText(f"{self.status.text()} — {engine}".strip())

    def _on_failed(self, error: str, revision: int):
        self._finish()
        if revision != self._revision:
            return
        self.save_word_btn.clear_result()
        self.status.setStyleSheet("color: #f38ba8; font-size: 15px;")
        self.status.setText(f"翻译失败: {error}")
