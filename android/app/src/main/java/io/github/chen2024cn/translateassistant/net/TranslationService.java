package io.github.chen2024cn.translateassistant.net;

import java.io.IOException;
import java.io.UnsupportedEncodingException;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.List;

import io.github.chen2024cn.translateassistant.data.EnglishWord;
import io.github.chen2024cn.translateassistant.data.Text;

/**
 * 查询流程(与桌面端一致):
 * <ol>
 *   <li>单词 → 百度词典取词性和多词义; 英文单词再去有道取音标和例句(取不到不影响结果);</li>
 *   <li>词典没命中、或者是句子 → MyMemory 机翻, 并过质量门。</li>
 * </ol>
 * 三个接口都免费且不需要密钥, APK 被反编译也泄露不了任何凭据。
 */
public final class TranslationService {
    public static final int MAX_CHARS = 2000;
    private final HttpClient http;

    public TranslationService(HttpClient http) {
        this.http = http;
    }

    public TranslationResult translate(String input) throws TranslateException {
        String text = Text.strip(input);
        if (text.isEmpty()) {
            throw new TranslateException("请输入要翻译的内容");
        }
        if (text.length() > MAX_CHARS) {
            throw new TranslateException("一次最多翻译 " + MAX_CHARS + " 字");
        }
        if (!BaiduDictionary.isSingleWord(text)) {
            return new TranslationResult(text, false, text, machine(text), "", "", "", "MyMemory");
        }
        String meaning = null;
        try {
            meaning = BaiduDictionary.parse(http.postForm(BaiduDictionary.API, "kw=" + encode(text)), text);
        } catch (IOException ignored) {
            // 词典失败不阻断: 下面退到机翻, 机翻也连不上才报网络错误
        }
        String engine = "百度词典";
        if (meaning == null) {
            meaning = machine(text);
            engine = "MyMemory";
        }
        String english = EnglishWord.of(text);
        YoudaoDictionary.Info info = new YoudaoDictionary.Info();
        if (!english.isEmpty()) {
            try {
                info = YoudaoDictionary.parse(http.get(YoudaoDictionary.API + "?q=" + encode(english)), english);
            } catch (IOException ignored) {
                // 音标和例句是锦上添花, 失败就不显示
            }
        }
        return new TranslationResult(text, true, english.isEmpty() ? text : english, meaning, info.phonetic,
                info.example, info.exampleTranslation, engine);
    }

    private String machine(String text) throws TranslateException {
        String[] pair = LangUtil.langPair(text);
        List<String> out = new ArrayList<>();
        try {
            for (String chunk : MyMemoryTranslator.split(text, MyMemoryTranslator.CHUNK)) {
                String url = MyMemoryTranslator.API + "?q=" + encode(chunk) + "&langpair=" + encode(pair[0] + "|" + pair[1]);
                out.add(MyMemoryTranslator.parse(http.get(url)));
            }
        } catch (IOException e) {
            throw new TranslateException("网络连接失败, 请检查网络后重试");
        }
        String result = String.join(pair[1].startsWith("en") ? " " : "", out).trim();
        // 质量门: 宁可报错, 也不把翻译记忆里的垃圾片段当译文给用户看
        if (!LangUtil.resultMatchesTarget(result, pair[1]) || LangUtil.isNoopTranslation(text, result, pair[1])) {
            throw new TranslateException("没有得到可靠的译文, 换个说法再试");
        }
        return result;
    }

    static String encode(String s) {
        try {
            return URLEncoder.encode(s, "UTF-8");
        } catch (UnsupportedEncodingException e) {
            throw new IllegalStateException(e);
        }
    }
}
