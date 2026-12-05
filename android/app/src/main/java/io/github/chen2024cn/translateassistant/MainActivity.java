package io.github.chen2024cn.translateassistant;

import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.KeyEvent;
import android.view.LayoutInflater;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.PopupMenu;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.bottomnavigation.BottomNavigationView;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.button.MaterialButtonToggleGroup;
import com.google.android.material.snackbar.Snackbar;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import io.github.chen2024cn.translateassistant.data.AppDatabase;
import io.github.chen2024cn.translateassistant.data.EnglishWord;
import io.github.chen2024cn.translateassistant.data.ImportFormatException;
import io.github.chen2024cn.translateassistant.data.QueryHistory;
import io.github.chen2024cn.translateassistant.data.Timestamps;
import io.github.chen2024cn.translateassistant.data.VocabularyDao;
import io.github.chen2024cn.translateassistant.data.VocabularyEntry;
import io.github.chen2024cn.translateassistant.data.VocabularyExporter;
import io.github.chen2024cn.translateassistant.data.VocabularyImporter;
import io.github.chen2024cn.translateassistant.data.VocabularyJson;
import io.github.chen2024cn.translateassistant.data.WordDisplay;
import io.github.chen2024cn.translateassistant.data.WordKey;
import io.github.chen2024cn.translateassistant.net.Pronunciation;
import io.github.chen2024cn.translateassistant.net.TranslateException;
import io.github.chen2024cn.translateassistant.net.TranslationResult;
import io.github.chen2024cn.translateassistant.net.TranslationService;
import io.github.chen2024cn.translateassistant.net.UrlHttpClient;

public class MainActivity extends AppCompatActivity {
    // 查库和网络都不能放主线程: 库操作单线程串行(避免读写交错), 网络单独一个线程(慢请求不堵查库)
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final ExecutorService net = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final TranslationService translator = new TranslationService(new UrlHttpClient());
    private VocabularyDao dao;
    private Speaker speaker;
    private WordPlayer player;
    private SharedPreferences prefs;
    private static final String PREF_ACCENT = "accent";
    private static final String PREF_HISTORY = "history";
    private List<QueryHistory.Item> history = Collections.emptyList();
    private View historyGroup;
    private LinearLayout historyList;

    // 翻译页
    private EditText input;
    private Button translateButton;
    private Button clearButton;
    private TextView charCount;
    private View progress;
    private TextView error;
    private View result;
    private TextView headword;
    private TextView phonetic;
    private TextView meaning;
    private View exampleGroup;
    private TextView example;
    private TextView exampleTranslation;
    private TextView engine;
    private MaterialButton saveButton;
    private View speakButton;
    private TranslationResult current;
    private int translateTicket;   // 只认最后一次翻译, 连点两次时先发的慢请求不能盖掉后发的

    // 词库页
    private View pageTranslate;
    private View pageVocabulary;
    private EditText search;
    private TextView status;
    private View empty;
    private TextView emptyTitle;
    private TextView emptyHint;
    private VocabularyAdapter adapter;
    private int listTicket;        // 同理: 快速输入时旧的查询结果后到, 不能覆盖新结果

    // 系统文件选择器(SAF): 不需要存储权限, 用户选哪个文件就只能读写哪个
    private final ActivityResultLauncher<String[]> pickImport = registerForActivityResult(
            new ActivityResultContracts.OpenDocument(), uri -> {
                if (uri != null) {
                    importFrom(uri);
                }
            });
    private final ActivityResultLauncher<String> pickExport = registerForActivityResult(
            new ActivityResultContracts.CreateDocument("application/json"), uri -> {
                if (uri != null) {
                    exportTo(uri);
                }
            });

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        setupWindow();
        dao = AppDatabase.get(this).vocabulary();
        speaker = new Speaker(this);
        prefs = getSharedPreferences("settings", MODE_PRIVATE);
        // 发音用 3 秒超时的独立客户端: 拿不到就尽快退回系统语音
        player = new WordPlayer(new Pronunciation(new File(getCacheDir(), "voice"), new UrlHttpClient(3000)), speaker);
        history = QueryHistory.fromJson(prefs.getString(PREF_HISTORY, ""));
        bindTranslatePage();
        bindVocabularyPage();
        renderHistory();

        BottomNavigationView nav = findViewById(R.id.nav);
        nav.setOnItemSelectedListener(item -> {
            boolean vocabulary = item.getItemId() == R.id.nav_vocabulary;
            pageTranslate.setVisibility(vocabulary ? View.GONE : View.VISIBLE);
            pageVocabulary.setVisibility(vocabulary ? View.VISIBLE : View.GONE);
            hideKeyboard();
            if (vocabulary) {
                load(search.getText().toString());
            }
            return true;
        });
        load("");
    }

    /**
     * targetSdk 35 起系统强制全面屏(edge-to-edge): 内容会画到状态栏下面,
     * adjustResize 也不再自动给键盘让位。所以手动按 insets 留出状态栏和键盘的高度。
     */
    private void setupWindow() {
        View root = findViewById(R.id.root);
        View nav = findViewById(R.id.nav);
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        boolean night = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
        WindowCompat.getInsetsController(getWindow(), root).setAppearanceLightStatusBars(!night);
        WindowCompat.getInsetsController(getWindow(), root).setAppearanceLightNavigationBars(!night);
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            Insets ime = insets.getInsets(WindowInsetsCompat.Type.ime());
            boolean typing = ime.bottom > bars.bottom;
            v.setPadding(bars.left, bars.top, bars.right, typing ? ime.bottom : 0);
            // 键盘弹出时收起底部导航, 把空间留给输入框和结果
            nav.setVisibility(typing ? View.GONE : View.VISIBLE);
            return insets;
        });
    }

    // ───────────────────────── 翻译 ─────────────────────────

    private void bindTranslatePage() {
        pageTranslate = findViewById(R.id.page_translate);
        input = findViewById(R.id.input);
        translateButton = findViewById(R.id.translate_button);
        clearButton = findViewById(R.id.clear);
        charCount = findViewById(R.id.char_count);
        progress = findViewById(R.id.progress);
        error = findViewById(R.id.error);
        result = findViewById(R.id.result);
        headword = findViewById(R.id.headword);
        phonetic = findViewById(R.id.phonetic);
        meaning = findViewById(R.id.meaning);
        exampleGroup = findViewById(R.id.example_group);
        example = findViewById(R.id.example);
        exampleTranslation = findViewById(R.id.example_translation);
        engine = findViewById(R.id.engine);
        saveButton = findViewById(R.id.save);
        speakButton = findViewById(R.id.speak);
        historyGroup = findViewById(R.id.history_group);
        historyList = findViewById(R.id.history_list);
        findViewById(R.id.history_clear).setOnClickListener(v -> clearHistory());

        translateButton.setOnClickListener(v -> translate());
        clearButton.setOnClickListener(v -> {
            input.setText("");
            input.requestFocus();
        });
        input.setOnEditorActionListener((v, actionId, event) -> {
            boolean enter = event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER
                    && event.getAction() == KeyEvent.ACTION_DOWN;
            if (actionId == EditorInfo.IME_ACTION_SEARCH || enter) {
                translate();
                return true;
            }
            return false;
        });
        input.addTextChangedListener(new SimpleWatcher(s -> {
            int n = s.length();
            charCount.setText(n == 0 ? "" : getString(R.string.char_count, n));
            clearButton.setVisibility(n == 0 ? View.INVISIBLE : View.VISIBLE);
            translateButton.setEnabled(!s.toString().trim().isEmpty());
            if (s.toString().trim().isEmpty()) {
                resetResult();
            }
        }));
        translateButton.setEnabled(false);
        speakButton.setOnClickListener(v -> speak(current == null ? "" : current.speakable()));
        MaterialButtonToggleGroup accentGroup = findViewById(R.id.accent);
        accentGroup.check(accent() == Pronunciation.Accent.UK ? R.id.accent_uk : R.id.accent_us);
        accentGroup.addOnButtonCheckedListener((group, id, checked) -> {
            if (!checked) {
                return;
            }
            Pronunciation.Accent chosen = id == R.id.accent_uk ? Pronunciation.Accent.UK : Pronunciation.Accent.US;
            if (chosen != accent()) {
                prefs.edit().putString(PREF_ACCENT, chosen.name()).apply();
                // 切换口音即试听, 用户马上能比较两种读法
                speak(current == null ? "" : current.speakable());
            }
        });
        saveButton.setOnClickListener(v -> save());
    }

    private void translate() {
        String text = input.getText().toString().trim();
        if (text.isEmpty()) {
            return;
        }
        hideKeyboard();
        final int ticket = ++translateTicket;
        progress.setVisibility(View.VISIBLE);
        error.setVisibility(View.GONE);
        translateButton.setEnabled(false);
        net.execute(() -> {
            TranslationResult r = null;
            String failure = null;
            try {
                r = translator.translate(text);
            } catch (TranslateException e) {
                failure = e.getMessage();
            } catch (RuntimeException e) {
                failure = "翻译出错: " + e.getClass().getSimpleName();
            }
            boolean stored = false;
            if (r != null && r.isWord) {
                stored = dao.find(r.wordKey()) != null;
            }
            final TranslationResult done = r;
            final String message = failure;
            final boolean inVocabulary = stored;
            main.post(() -> {
                if (ticket != translateTicket || isDestroyed()) {
                    return;
                }
                progress.setVisibility(View.GONE);
                // 翻译途中用户可能清空了输入框, 按钮状态要跟当前输入走, 不能一律恢复可点
                translateButton.setEnabled(!input.getText().toString().trim().isEmpty());
                if (done == null) {
                    error.setText(message);
                    error.setVisibility(View.VISIBLE);
                    return;
                }
                show(done, inVocabulary);
                // 只记成功的查询: 失败的(断网、没有可靠译文)点回去大概率还是失败
                remember(done);
            });
        });
    }

    private void show(TranslationResult r, boolean inVocabulary) {
        current = r;
        result.setVisibility(View.VISIBLE);
        historyGroup.setVisibility(View.GONE);
        if (r.isWord) {
            headword.setText(r.headword);
            headword.setTextSize(32);
        } else {
            headword.setText(r.source);
            headword.setTextSize(19);
        }
        phonetic.setText(r.phonetic);
        // 能念的英文单词才显示英/美切换; 句子和念不出的词整行隐藏
        findViewById(R.id.phonetic_row).setVisibility(
                r.phonetic.isEmpty() && r.speakable().isEmpty() ? View.GONE : View.VISIBLE);
        findViewById(R.id.accent).setVisibility(r.speakable().isEmpty() ? View.GONE : View.VISIBLE);
        meaning.setText(r.meaning);
        boolean hasExample = !r.example.isEmpty();
        exampleGroup.setVisibility(hasExample ? View.VISIBLE : View.GONE);
        example.setText(r.example);
        exampleTranslation.setText(r.exampleTranslation);
        exampleTranslation.setVisibility(r.exampleTranslation.isEmpty() ? View.GONE : View.VISIBLE);
        engine.setText(getString(R.string.engine, r.engine));
        speakButton.setVisibility(r.speakable().isEmpty() ? View.GONE : View.VISIBLE);
        // 与桌面端一致: 词库只收藏英文单词, 中文词和句子不显示收藏按钮
        boolean savable = r.isWord && !EnglishWord.of(r.headword).isEmpty();
        saveButton.setVisibility(savable ? View.VISIBLE : View.GONE);
        markSaved(inVocabulary);
    }

    /**
     * 输入框清空 = 开始新的查询: 收起上一次的结果, 露出最近查询。
     * 同时作废还在路上的请求(票号 +1), 否则它回来后会把刚清掉的结果又显示出来。
     */
    private void resetResult() {
        translateTicket++;
        current = null;
        progress.setVisibility(View.GONE);
        error.setVisibility(View.GONE);
        result.setVisibility(View.GONE);
        renderHistory();
    }

    // ───────────────────────── 最近查询 ─────────────────────────

    private void remember(TranslationResult r) {
        history = QueryHistory.add(history, r.source, r.meaning);
        saveHistory();
    }

    private void saveHistory() {
        // apply 是异步落盘, 不卡主线程; 20 条记录只有几 KB
        prefs.edit().putString(PREF_HISTORY, QueryHistory.toJson(history)).apply();
    }

    /** 只在没有显示结果时出现; 最多 20 行, 直接 inflate 进 LinearLayout, 不需要 RecyclerView。 */
    private void renderHistory() {
        historyList.removeAllViews();
        boolean visible = !history.isEmpty() && result.getVisibility() != View.VISIBLE;
        historyGroup.setVisibility(visible ? View.VISIBLE : View.GONE);
        if (!visible) {
            return;
        }
        LayoutInflater inflater = getLayoutInflater();
        for (QueryHistory.Item item : history) {
            View row = inflater.inflate(R.layout.item_history, historyList, false);
            ((TextView) row.findViewById(R.id.history_query)).setText(item.query);
            TextView gloss = row.findViewById(R.id.history_gloss);
            gloss.setText(item.gloss);
            gloss.setVisibility(item.gloss.isEmpty() ? View.GONE : View.VISIBLE);
            row.setOnClickListener(v -> {
                input.setText(item.query);
                input.setSelection(input.length());
                translate();
            });
            historyList.addView(row);
        }
    }

    /** 和删除词条一样: 不弹确认框, 给撤销。 */
    private void clearHistory() {
        List<QueryHistory.Item> before = history;
        history = Collections.emptyList();
        saveHistory();
        renderHistory();
        Snackbar bar = Snackbar.make(findViewById(R.id.root), R.string.history_cleared, Snackbar.LENGTH_LONG)
                .setAction(R.string.undo, v -> {
                    history = before;
                    saveHistory();
                    renderHistory();
                });
        View nav = findViewById(R.id.nav);
        if (nav.getVisibility() == View.VISIBLE) {
            bar.setAnchorView(nav);
        }
        bar.show();
    }

    private void markSaved(boolean saved) {
        saveButton.setEnabled(!saved);
        saveButton.setText(saved ? R.string.saved : R.string.save);
        saveButton.setIconResource(saved ? R.drawable.ic_bookmark_filled : R.drawable.ic_bookmark);
    }

    private void save() {
        TranslationResult r = current;
        if (r == null) {
            return;
        }
        saveButton.setEnabled(false);
        VocabularyEntry entry = r.toEntry(Timestamps.now());
        io.execute(() -> {
            String failure = null;
            try {
                dao.insertIgnore(entry);   // 已有就不动: 不覆盖原来的释义和收藏时间
            } catch (RuntimeException e) {
                failure = e.getMessage();
            }
            final String message = failure;
            main.post(() -> {
                if (isDestroyed()) {
                    return;
                }
                if (message != null) {
                    saveButton.setEnabled(true);
                    snack(getString(R.string.save_failed, message));
                    return;
                }
                if (current == r) {
                    markSaved(true);
                }
                snack(getString(R.string.saved_toast, r.headword));
            });
        });
    }

    private void speak(String word) {
        player.play(word, accent(), () -> snack(getString(R.string.tts_unavailable)));
    }

    /** 默认美音: 国内教材和多数词典 App 默认美式。选择存在本机, 重启后保留。 */
    private Pronunciation.Accent accent() {
        return "UK".equals(prefs.getString(PREF_ACCENT, "US")) ? Pronunciation.Accent.UK : Pronunciation.Accent.US;
    }

    // ───────────────────────── 词库 ─────────────────────────

    private void bindVocabularyPage() {
        pageVocabulary = findViewById(R.id.page_vocabulary);
        search = findViewById(R.id.search);
        status = findViewById(R.id.status);
        empty = findViewById(R.id.empty);
        emptyTitle = findViewById(R.id.empty_title);
        emptyHint = findViewById(R.id.empty_hint);
        adapter = new VocabularyAdapter(this::showEntry);
        RecyclerView list = findViewById(R.id.list);
        list.setLayoutManager(new LinearLayoutManager(this));
        list.setAdapter(adapter);
        search.addTextChangedListener(new SimpleWatcher(s -> load(s.toString())));
        View more = findViewById(R.id.more);
        more.setOnClickListener(v -> {
            PopupMenu menu = new PopupMenu(this, more);
            menu.inflate(R.menu.vocabulary_more);
            menu.setOnMenuItemClickListener(item -> {
                if (item.getItemId() == R.id.action_import) {
                    // 微信/QQ 收到的 .json 常被标成 octet-stream, 只认 application/json 会选不到
                    pickImport.launch(new String[]{"application/json", "application/octet-stream", "text/plain"});
                } else {
                    pickExport.launch(VocabularyExporter.fileName(LocalDate.now()));
                }
                return true;
            });
            menu.show();
        });
    }

    private void load(String query) {
        final int ticket = ++listTicket;
        final String text = query.trim();
        io.execute(() -> {
            List<VocabularyEntry> rows = text.isEmpty()
                    ? dao.all()
                    : dao.search(likeEscape(WordKey.of(text)), likeEscape(text));
            int total = dao.count();
            main.post(() -> {
                if (ticket != listTicket || isDestroyed()) {
                    return;
                }
                adapter.submitList(rows);
                status.setText(text.isEmpty() ? getString(R.string.count_all, total)
                        : getString(R.string.count_found, rows.size(), total));
                boolean none = rows.isEmpty();
                empty.setVisibility(none ? View.VISIBLE : View.GONE);
                emptyTitle.setText(total == 0 ? R.string.empty_title : R.string.no_match_title);
                emptyHint.setText(total == 0 ? R.string.empty_hint : R.string.no_match_hint);
            });
        });
    }

    private void showEntry(VocabularyEntry entry) {
        BottomSheetDialog sheet = new BottomSheetDialog(this);
        View view = getLayoutInflater().inflate(R.layout.sheet_word, null);
        WordDisplay shown = WordDisplay.of(entry.word, entry.meaning);
        String spoken = EnglishWord.speakable(entry.word, entry.meaning);
        ((TextView) view.findViewById(R.id.sheet_word)).setText(shown.headword);
        ((TextView) view.findViewById(R.id.sheet_meaning)).setText(shown.gloss);
        ((TextView) view.findViewById(R.id.sheet_date)).setText(getString(R.string.saved_on,
                entry.createdAt.replace('T', ' ')));
        view.findViewById(R.id.sheet_example_group).setVisibility(entry.example.isEmpty() ? View.GONE : View.VISIBLE);
        ((TextView) view.findViewById(R.id.sheet_example)).setText(entry.example);
        TextView translation = view.findViewById(R.id.sheet_example_translation);
        translation.setText(entry.exampleTranslation);
        translation.setVisibility(entry.exampleTranslation.isEmpty() ? View.GONE : View.VISIBLE);
        View speak = view.findViewById(R.id.sheet_speak);
        speak.setVisibility(spoken.isEmpty() ? View.GONE : View.VISIBLE);
        speak.setOnClickListener(v -> speak(spoken));
        view.findViewById(R.id.sheet_delete).setOnClickListener(v -> {
            sheet.dismiss();
            delete(entry, shown.headword);
        });
        sheet.setContentView(view);
        sheet.show();
    }

    /** 删除不弹确认框, 改为「删了再给撤销」: 少一次打断, 误删也能找回(插回原记录, 收藏时间不变)。 */
    private void delete(VocabularyEntry entry, String shownWord) {
        io.execute(() -> {
            dao.delete(entry.wordKey);
            main.post(() -> {
                if (isDestroyed()) {
                    return;
                }
                load(search.getText().toString());
                refreshSavedState(entry.wordKey, false);
                Snackbar.make(findViewById(R.id.root), getString(R.string.deleted, shownWord), Snackbar.LENGTH_LONG)
                        .setAnchorView(findViewById(R.id.nav))
                        .setAction(R.string.undo, v -> io.execute(() -> {
                            dao.insertIgnore(entry);
                            main.post(() -> {
                                load(search.getText().toString());
                                refreshSavedState(entry.wordKey, true);
                            });
                        }))
                        .show();
            });
        });
    }

    private void refreshSavedState(String key, boolean saved) {
        if (current != null && current.isWord && current.wordKey().equals(key)) {
            markSaved(saved);
        }
    }

    private void importFrom(Uri uri) {
        status.setText(R.string.importing);
        io.execute(() -> {
            String message;
            try {
                String text = readUtf8(uri);
                VocabularyImporter.Result r = VocabularyImporter.importJson(AppDatabase.get(this), text);
                message = getString(R.string.import_done, r.added, r.filled, r.unchanged, r.skipped);
            } catch (ImportFormatException e) {
                message = getString(R.string.import_failed, e.getMessage());
            } catch (IOException | RuntimeException e) {
                // RuntimeException 包括 SQLiteException: 事务已回滚, 词库一条没改
                message = getString(R.string.import_failed, e.getClass().getSimpleName() + ": " + e.getMessage());
            }
            final String shown = message;
            main.post(() -> {
                if (isDestroyed()) {
                    return;
                }
                snack(shown);
                load(search.getText().toString());
            });
        });
    }

    private void exportTo(Uri uri) {
        io.execute(() -> {
            String message;
            List<VocabularyEntry> rows = Collections.emptyList();
            try {
                rows = dao.all();
                String json = VocabularyExporter.toJson(rows, OffsetDateTime.now());
                // "wt": 覆盖已有文件时先截断, 否则新内容比旧文件短会在末尾残留旧数据
                try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                    if (out == null) {
                        throw new IOException("无法写入这个位置");
                    }
                    out.write(json.getBytes(StandardCharsets.UTF_8));
                }
                message = rows.isEmpty() ? getString(R.string.export_empty) : getString(R.string.export_done, rows.size());
            } catch (IOException | RuntimeException e) {
                message = getString(R.string.export_failed, e.getMessage());
            }
            final String shown = message;
            main.post(() -> {
                if (!isDestroyed()) {
                    snack(shown);
                }
            });
        });
    }

    /** 读文件: 先看大小再读, 读的时候也数字节, 防止选错一个几百 MB 的视频把内存撑爆。 */
    private String readUtf8(Uri uri) throws IOException, ImportFormatException {
        try (Cursor c = getContentResolver().query(uri, new String[]{OpenableColumns.SIZE}, null, null, null)) {
            if (c != null && c.moveToFirst() && !c.isNull(0) && c.getLong(0) > VocabularyJson.MAX_FILE_BYTES) {
                throw new ImportFormatException("文件超过 20MB, 不像是词库文件");
            }
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            if (in == null) {
                throw new IOException("打不开这个文件");
            }
            byte[] buffer = new byte[64 * 1024];
            int n;
            while ((n = in.read(buffer)) != -1) {
                out.write(buffer, 0, n);
                if (out.size() > VocabularyJson.MAX_FILE_BYTES) {
                    throw new ImportFormatException("文件超过 20MB, 不像是词库文件");
                }
            }
        }
        try {
            // REPORT 而非默认的 REPLACE: 编码不对要明确报错, 不能把乱码当释义存进库
            return StandardCharsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(out.toByteArray())).toString();
        } catch (CharacterCodingException e) {
            throw new ImportFormatException("文件不是 UTF-8 编码, 请用电脑端「导出词库 → JSON」重新导出");
        }
    }

    // ───────────────────────── 杂项 ─────────────────────────

    private void snack(String message) {
        View nav = findViewById(R.id.nav);
        Snackbar bar = Snackbar.make(findViewById(R.id.root), message, Snackbar.LENGTH_LONG);
        if (nav.getVisibility() == View.VISIBLE) {
            bar.setAnchorView(nav);
        }
        bar.show();
    }

    private void hideKeyboard() {
        InputMethodManager imm = getSystemService(InputMethodManager.class);
        View focus = getCurrentFocus();
        if (imm != null && focus != null) {
            imm.hideSoftInputFromWindow(focus.getWindowToken(), 0);
            focus.clearFocus();
        }
    }

    /** 转义 LIKE 通配符: 用户搜 "50%" 时 % 应当是字面量, 不是"任意字符"。 */
    static String likeEscape(String value) {
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_");
    }

    @Override
    protected void onDestroy() {
        player.release();
        speaker.shutdown();
        io.shutdown();
        net.shutdownNow();
        super.onDestroy();
    }

    private static final class SimpleWatcher implements TextWatcher {
        private final java.util.function.Consumer<Editable> after;

        SimpleWatcher(java.util.function.Consumer<Editable> after) {
            this.after = after;
        }

        @Override
        public void beforeTextChanged(CharSequence s, int start, int count, int after) {
        }

        @Override
        public void onTextChanged(CharSequence s, int start, int before, int count) {
        }

        @Override
        public void afterTextChanged(Editable s) {
            after.accept(s);
        }
    }
}
