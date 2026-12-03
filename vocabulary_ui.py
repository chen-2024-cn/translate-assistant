"""词库浏览窗口与复用收藏按钮。只收藏现有翻译结果,不增加网络请求。

例外是例句: 打开词条详情时按需向有道词典取一条例句并落库, 每个词最多一次,
取到之后离线可读。取不到就显示"未找到例句", 不影响单词朗读与删除。
"""
from datetime import date
from pathlib import Path
import threading

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QTextEdit, QPushButton, QSplitter, QMessageBox, QCheckBox, QFileDialog,
    QShortcut,
)

from vocabulary_entry import english_word, display_entry
from vocabulary_export import FORMATS, export_vocabulary, file_filter
from vocabulary_import import ImportFormatError, import_file_filter, import_vocabulary
from translator.example_sentence import lookup_example
from tts_engine import TTSEngine

import win32gui


# Return 是主键盘回车, Enter 是小键盘回车; 两个都要, 否则笔记本外接小键盘的人按了没反应
SPEAK_KEYS = ("Alt+Return", "Alt+Enter")


def add_speak_shortcuts(window, slot):
    """给窗口挂 Alt+Enter 朗读。WindowShortcut: 窗口内任何控件有焦点都生效(搜索框、列表)。

    能用 QShortcut 是因为 Alt+Enter 在这些窗口里没有别的含义; 面板的 Enter/Ctrl+Enter
    不能这么做(见 panel_ui 注释), 两者不矛盾。
    """
    shortcuts = []
    for key in SPEAK_KEYS:
        sc = QShortcut(QKeySequence(key), window)
        sc.setContext(Qt.WindowShortcut)
        sc.activated.connect(slot)
        shortcuts.append(sc)
    return shortcuts


class VocabularySaveButton(QPushButton):
    feedback = pyqtSignal(str)

    def __init__(self, store, parent=None):
        super().__init__("加入词库", parent)
        self._store = store
        self._entry = None
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._save)
        self.clear_result()

    def clear_result(self):
        self._entry = None
        self.setEnabled(False)
        self.hide()
        self.setText("加入词库")
        self.setToolTip("")

    def set_result(self, word: str, meaning: str, engine: str):
        self.clear_result()
        word = english_word(word)
        if word and meaning.strip():
            self._entry = (word, meaning, engine)
            self.setEnabled(True)
            self.show()

    def _save(self):
        if self._entry is None:
            return
        try:
            added = self._store.add(*self._entry)
            self.setText("✓ 已加入词库" if added else "已在词库")
            self.setToolTip("词库已保存,重启后仍保留" if added else "未重复添加或覆盖原有释义")
            self.feedback.emit(f"{self._entry[0]} 已加入词库" if added else
                               f"{self._entry[0]} 已在词库,未重复添加")
        except (RuntimeError, ValueError) as e:
            self.setText("保存失败,点击重试")
            self.setToolTip(str(e))
            self.feedback.emit(f"保存失败: {e}")


def with_format_suffix(path: str, chosen_filter: str) -> str:
    """用户在「保存类型」里选了格式却把后缀删了(或改成别的)时, 按所选格式补后缀。

    文件名后缀已是支持的格式就以文件名为准: 用户手打 "a.md" 显然想要 Markdown。
    """
    if not path or Path(path).suffix.casefold() in FORMATS:
        return path
    for suffix in FORMATS:
        if f"(*{suffix})" in (chosen_filter or ""):
            return path + suffix
    return path


class VocabularyWindow(QWidget):
    # 例句是工作线程取回来的: 用信号回主线程, 保证 set_example / setPlainText 都发生在 GUI 线程
    example_ready = pyqtSignal(str, object)

    def __init__(self, store, fetcher=None, ask_save_path=None, ask_open_path=None):
        super().__init__(None)
        self._store = store
        # 选保存路径的函数可注入: 测试里返回固定路径, 不弹真实对话框(会阻塞 offscreen 测试)
        self._ask_save_path = ask_save_path or self._dialog_save_path
        self._ask_open_path = ask_open_path or self._dialog_open_path
        # 取例句的函数可注入, 测试里换成假函数就不会真的联网
        self._fetcher = fetcher or (lambda word: lookup_example(word))
        self._pending = set()  # 正在取例句的 word_key
        self._failed = set()   # 取过但没取到的 word_key, 避免每次刷新都重试
        self.setWindowTitle("翻译助手 - 词库")
        self.resize(880, 600)
        self.setMinimumSize(560, 400)
        self.setStyleSheet("""
            QWidget { background: #1e1e2e; color: #cdd6f4; font-size: 18px; }
            QLineEdit, QListWidget, QTextEdit {
                background: #313244; border: 1px solid #45475a;
                border-radius: 6px; padding: 8px; selection-background-color: #585b70;
            }
            QTextEdit { color: #a6e3a1; font-size: 22px; }
            QPushButton { background: #313244; border: 1px solid #45475a;
                border-radius: 6px; padding: 8px 16px; }
            QPushButton:hover { color: #89b4fa; }
            QPushButton:disabled { color: #6c7086; }
        """)
        layout = QVBoxLayout(self)
        title_row = QHBoxLayout()
        title_row.addWidget(QLabel("我的词库"))
        hint = QLabel("点击单词即可朗读, 例句点按钮朗读")
        hint.setStyleSheet("color: #6c7086; font-size: 15px;")
        title_row.addWidget(hint)
        title_row.addStretch()
        layout.addLayout(title_row)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索单词或释义")
        layout.addWidget(self.search_edit)
        self.legacy_box = QCheckBox("查看无法确定英文词头的旧词条")
        self.legacy_box.toggled.connect(self.refresh)
        layout.addWidget(self.legacy_box)
        self.word_list = QListWidget()
        self.detail_edit = QTextEdit()
        self.detail_edit.setReadOnly(True)
        self.detail_edit.setPlaceholderText("选择一个单词查看完整词性与释义")
        # 详情区 = 只读文本 + 一行例句操作按钮。按钮放在窗口里而不是文本里,
        # 因为 QTextEdit 里的"链接"要处理 anchorClicked, 而朗读必须由用户主动点击触发。
        detail_box = QWidget()
        detail_layout = QVBoxLayout(detail_box)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.addWidget(self.detail_edit, 1)
        example_row = QHBoxLayout()
        self.example_btn = QPushButton("重新获取例句")
        self.example_btn.setVisible(False)
        self.example_btn.setToolTip("向有道词典再取一次例句")
        self.speak_example_btn = QPushButton("🔊 朗读例句")
        self.speak_example_btn.setEnabled(False)
        self.speak_example_btn.setToolTip("只朗读例句, 不会自动播放")
        example_row.addStretch()
        example_row.addWidget(self.example_btn)
        example_row.addWidget(self.speak_example_btn)
        detail_layout.addLayout(example_row)
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.word_list)
        splitter.addWidget(detail_box)
        splitter.setSizes([250, 600])
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)
        bottom = QHBoxLayout()
        self.status = QLabel("")
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)
        self.speak_btn = QPushButton("🔊 朗读选中词")
        self.speak_btn.setEnabled(False)
        bottom.addWidget(self.speak_btn)
        self.export_btn = QPushButton("导出词库")
        self.export_btn.setToolTip("把全部词条导出为 Excel / CSV / Markdown / 网页 / Anki / JSON / TXT,\n"
                                   "在保存对话框的「保存类型」里选格式; 不受搜索框过滤影响")
        bottom.addWidget(self.export_btn)
        self.import_btn = QPushButton("导入词库")
        self.import_btn.setToolTip("导入本程序导出的 JSON 或 CSV。已有的词保留本地释义,\n"
                                   "只补上本地为空的例句; 不会删除任何词条")
        bottom.addWidget(self.import_btn)
        self.delete_btn = QPushButton("删除选中词条")
        self.delete_btn.setEnabled(False)
        bottom.addWidget(self.delete_btn)
        layout.addLayout(bottom)
        self.search_edit.textChanged.connect(self.refresh)
        self.word_list.currentItemChanged.connect(self._show_detail)
        # itemClicked 只在鼠标点击时发, 且点已选中项也会发:
        # 用 currentItemChanged 会把刷新/搜索/键盘移动都变成发声, 用 itemClicked 才能反复听同一个词。
        self.word_list.itemClicked.connect(self._speak_entry)
        self.speak_btn.clicked.connect(self._speak_selected)
        self.example_btn.clicked.connect(self._refetch_example)
        self.speak_example_btn.clicked.connect(self._speak_example)
        self.example_ready.connect(self._on_example_ready)
        self.delete_btn.clicked.connect(self._delete)
        self.export_btn.clicked.connect(self._export)
        self.import_btn.clicked.connect(self._import)
        self.speak_shortcuts = add_speak_shortcuts(self, self._speak_selected)
        self._store.changed.connect(self.refresh)

    def present(self):
        self.refresh()
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        try:
            win32gui.SetForegroundWindow(int(self.winId()))
        except win32gui.error:
            pass
        self.search_edit.setFocus(Qt.ActiveWindowFocusReason)

    def refresh(self):
        current = self.word_list.currentItem()
        selected = current.data(Qt.UserRole)["word_key"] if current else None
        try:
            entries = [display_entry(entry) for entry in self._store.search()]
            unresolved = [entry for entry in entries if not entry["display_word"]]
            self.legacy_box.setVisible(bool(unresolved))
            words = unresolved if self.legacy_box.isChecked() else [
                entry for entry in entries if entry["display_word"]
            ]
            query = self.search_edit.text().strip().casefold()
            words = [entry for entry in words if query in (
                entry["display_word"] + " " + entry["word"] + " " + entry["meaning"]
            ).casefold()]
        except RuntimeError as e:
            self.status.setText(str(e))
            self.word_list.clear()
            return
        self.word_list.clear()
        for entry in words:
            item = QListWidgetItem(entry["display_word"] or entry["word"])
            if entry["legacy"]:
                item.setToolTip("旧词条按原数据展示,未修改数据库")
            item.setData(Qt.UserRole, entry)
            self.word_list.addItem(item)
            if entry["word_key"] == selected:
                self.word_list.setCurrentItem(item)
        if self.word_list.currentItem() is None and words:
            self.word_list.setCurrentRow(0)
        self.speak_btn.setEnabled(bool(self._entry_word(self.word_list.currentItem())))
        self.status.setText(f"共 {len(words)} 个词条" if words else
                            ("未找到匹配词条" if self.search_edit.text().strip() else
                             "词库为空,翻译单词后点击‘加入词库’"))

    @staticmethod
    def _entry_word(item) -> str:
        """取可朗读的英文词头; 旧词条没解析出词头时返回空串。"""
        if item is None:
            return ""
        return (item.data(Qt.UserRole) or {}).get("display_word", "")

    def _speak_entry(self, item):
        word = self._entry_word(item)
        if not word:
            self.status.setText("该词条没有可用的英文词头, 无法朗读")
            return
        TTSEngine().speak(word)

    def _speak_selected(self):
        self._speak_entry(self.word_list.currentItem())

    def _show_detail(self, current, previous=None):
        self.delete_btn.setEnabled(current is not None)
        self.speak_btn.setEnabled(bool(self._entry_word(current)))
        if current is None:
            self.detail_edit.clear()
            self.speak_example_btn.setEnabled(False)
            self.example_btn.setVisible(False)
            return
        entry = current.data(Qt.UserRole)
        state = self._example_state(entry)
        self._render_detail(entry, state)

    def _example_state(self, entry) -> str:
        """决定详情页例句区的状态, 顺手触发一次后台取例句。返回 ""/"loading"/"failed"。"""
        word = (entry or {}).get("display_word", "")
        key = (entry or {}).get("word_key", "")
        if not word or (entry.get("example") or "").strip():
            return ""
        if key in self._pending:
            return "loading"
        if key in self._failed:
            return "failed"
        # 只有"选中一条没有例句的词"才发请求: 搜索/刷新复用了同一个详情函数,
        # 所以判断条件放在这里而不是绑在 currentItemChanged 上。
        self._pending.add(key)
        self._start_fetch(key, word)
        return "loading"

    def _render_detail(self, entry, state: str = ""):
        word = entry["display_word"] or "旧词条 (英文词头待确认)"
        extra = f"\n\n旧记录中的英文译词: {entry['meaning']}" if entry["legacy"] else ""
        example = (entry.get("example") or "").strip()
        lines = [word, "", f"中文释义:\n{entry['chinese_meaning']}{extra}", ""]
        if example:
            lines.append(f"例句:\n{example}")
            if (entry.get("example_translation") or "").strip():
                lines.append(entry["example_translation"].strip())
        elif state == "loading":
            lines.append("例句:\n正在获取…")
        elif state == "failed":
            lines.append("例句:\n未找到例句")
        lines += ["", f"来源: {entry['engine']}", f"加入时间: {entry['created_at']}"]
        self.detail_edit.setPlainText("\n".join(lines))
        self.speak_example_btn.setEnabled(bool(example))
        # 只有英文词头、且还没有例句时, 才给"重新获取"这个出口
        self.example_btn.setVisible(bool(entry["display_word"]) and not example)
        self.example_btn.setEnabled(state != "loading")

    def _start_fetch(self, key: str, word: str):
        threading.Thread(target=self._fetch_example, args=(key, word), daemon=True).start()

    def _fetch_example(self, key: str, word: str):
        """工作线程: 只发请求, 不碰界面对象。"""
        try:
            result = self._fetcher(word)
        except Exception:
            result = None
        try:
            self.example_ready.emit(key, result)
        except RuntimeError:
            pass  # 窗口已销毁, 信号发不出去属于正常收尾

    def _on_example_ready(self, key: str, result):
        """GUI 线程: 落库 + 只重画当前选中项, 不重建列表。"""
        self._pending.discard(key)
        sentence = (result or {}).get("sentence") if isinstance(result, dict) else ""
        if sentence:
            try:
                self._store.set_example(key, sentence, (result or {}).get("translation", ""))
            except RuntimeError as e:
                self.status.setText(str(e))
                return
        else:
            self._failed.add(key)
        current = self.word_list.currentItem()
        if current is None:
            return
        entry = current.data(Qt.UserRole) or {}
        if entry.get("word_key") != key:
            return  # 用户已经换到别的词, 这次结果只落库不显示
        if sentence:
            entry["example"] = sentence
            entry["example_translation"] = (result or {}).get("translation", "")
            # data() 返回副本: 不 setData 写回, item 里存的 example 永远是空串,
            # _speak_example 读到空字符串会直接 return, 表现为"点了没声音"。
            current.setData(Qt.UserRole, entry)
            self._render_detail(entry)
        else:
            self._render_detail(entry, "failed")

    def _refetch_example(self):
        current = self.word_list.currentItem()
        if current is None:
            return
        entry = current.data(Qt.UserRole)
        word, key = entry["display_word"], entry["word_key"]
        if not word or key in self._pending:
            return
        self._failed.discard(key)
        self._pending.add(key)
        self._render_detail(entry, "loading")
        self._start_fetch(key, word)

    def _speak_example(self):
        """例句只在用户点按钮时朗读; 选中/刷新/取回例句都不出声。"""
        current = self.word_list.currentItem()
        entry = (current.data(Qt.UserRole) if current is not None else None) or {}
        text = (entry.get("example") or "").strip()
        if not text:
            self.status.setText("该词条还没有例句, 无法朗读")
            return
        TTSEngine().speak(text)

    def _delete(self):
        current = self.word_list.currentItem()
        if current is None:
            return
        entry = current.data(Qt.UserRole)
        answer = QMessageBox.question(self, "删除词条", f"确认从词库删除 ‘{entry['word']}’ 吗?",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            self._store.remove(entry["word_key"])
        except RuntimeError as e:
            self.status.setText(str(e))


    def _dialog_save_path(self) -> str:
        default = Path.home() / "Desktop" / f"我的词库-{date.today():%Y%m%d}{next(iter(FORMATS))}"
        path, chosen = QFileDialog.getSaveFileName(self, "导出词库", str(default), file_filter())
        return with_format_suffix(path, chosen)

    def _dialog_open_path(self) -> str:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入词库", str(Path.home() / "Desktop"), import_file_filter())
        return path

    def _export(self):
        path = self._ask_save_path()
        if not path:
            return  # 用户取消: 不提示、不写文件
        try:
            count = export_vocabulary(self._store, path)
        except ImportError:
            # 源码环境没重装依赖时导出 Excel 会缺 openpyxl; 不捕获的话按钮点了毫无反应
            self.status.setText("导出失败: 缺少 openpyxl, 请重新运行 run.bat 安装依赖, 或改选 CSV")
            return
        except (RuntimeError, OSError) as e:
            # 最常见: 目标 CSV 正被 Excel 打开, Windows 拒绝覆盖(PermissionError)
            self.status.setText(f"导出失败: {e}")
            return
        # 状态栏只放文件名: 完整路径会被右侧按钮挤得在盘符处折行; 全路径放 tooltip
        self.status.setText(f"已导出 {count} 个词条 → {Path(path).name}")
        self.status.setToolTip(str(path))

    def _import(self):
        path = self._ask_open_path()
        if not path:
            return
        try:
            result = import_vocabulary(self._store, path)
        except (ImportFormatError, RuntimeError, OSError) as e:
            # 文件级错误发生在写库之前, 或在事务里整批回滚: 词库保持原样
            self.status.setText(f"导入失败: {e}")
            return
        parts = [f"新增 {result['added']} 个", f"补充例句 {result['filled']} 个",
                 f"已存在 {result['unchanged']} 个"]
        if result["skipped"]:
            parts.append(f"跳过 {result['skipped']} 行(重复或格式不对)")
        # merge 触发的 refresh 已同步跑完, 这里再写状态栏, 不会被"共 N 个词条"盖掉
        self.status.setText(f"已导入 {Path(path).name}: " + ", ".join(parts))
        self.status.setToolTip(str(path))
