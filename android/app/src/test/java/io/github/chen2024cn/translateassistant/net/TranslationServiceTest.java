package io.github.chen2024cn.translateassistant.net;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/** 用假的 HttpClient 跑完整查询流程; 响应体是 2026-12-03 用 curl 实测接口后截取的真实结构。 */
public class TranslationServiceTest {
    private static final String BAIDU_TIME = "{\"errno\":0,\"data\":["
            + "{\"k\":\"time\",\"v\":\"n. 时间; 次; 时代; 时刻 vt. 为…安排时间; 测定…的时间\"},"
            + "{\"k\":\"Time\",\"v\":\"[人名] 泰姆; [电影]时间\"},"
            + "{\"k\":\"timer\",\"v\":\"n. 定时器; 计时器\"}]}";
    private static final String BAIDU_SHIJIAN = "{\"errno\":0,\"data\":["
            + "{\"k\":\"时间\",\"v\":\"time; hour; while; [电影]Waati\"},"
            + "{\"k\":\"时间差\",\"v\":\"time difference\"}]}";
    private static final String YOUDAO_TIME = "{\"ec\":{\"word\":[{\"usphone\":\"taɪm\",\"ukphone\":\"taɪm\"}]},"
            + "\"blng_sents_part\":{\"sentence-pair\":["
            + "{\"sentence\":\"In the <b>time</b> of the war, many people who had been living in the city left their homes and never came back again at all.\",\"sentence-translation\":\"太长\"},"
            + "{\"sentence\":\"<b>Time</b> is like a wild donkey.\",\"sentence-translation\":\"时间像一头野驴。\"}]}}";
    private static final String MYMEMORY_OK = "{\"responseData\":{\"translatedText\":\"光阴似箭\",\"match\":0.85},"
            + "\"responseStatus\":200}";

    /** 按 URL 前缀返回预置响应; 没预置的 URL 当作断网。记录调用, 用来断言走了哪条路。 */
    static final class FakeHttp implements HttpClient {
        final List<String> calls = new ArrayList<>();
        String baidu;
        String youdao;
        String mymemory;

        @Override
        public String get(String url) throws IOException {
            calls.add(url);
            if (url.startsWith(YoudaoDictionary.API) && youdao != null) {
                return youdao;
            }
            if (url.startsWith(MyMemoryTranslator.API) && mymemory != null) {
                return mymemory;
            }
            throw new IOException("offline");
        }

        @Override
        public String postForm(String url, String body) throws IOException {
            calls.add(url + "?" + body);
            if (baidu == null) {
                throw new IOException("offline");
            }
            return baidu;
        }
    }

    @Test
    public void englishWordUsesDictionaryPhoneticAndShortExample() throws Exception {
        FakeHttp http = new FakeHttp();
        http.baidu = BAIDU_TIME;
        http.youdao = YOUDAO_TIME;
        TranslationResult r = new TranslationService(http).translate("  time ");

        assertTrue(r.isWord);
        assertEquals("time", r.headword);
        // 只取大小写精确命中的 time, 不混入 Time(人名) 和 timer; 词性各占一行
        assertEquals("n. 时间; 次; 时代; 时刻\nvt. 为…安排时间; 测定…的时间", r.meaning);
        assertEquals("/taɪm/", r.phonetic);
        // 第一条 25 词以上被打分规则压下去, 选短而完整的那条, <b> 标签已去掉
        assertEquals("Time is like a wild donkey.", r.example);
        assertEquals("时间像一头野驴。", r.exampleTranslation);
        assertEquals("百度词典", r.engine);
        assertEquals("time", r.speakable());
    }

    @Test
    public void chineseWordSavesAsChineseHeadwordAndSpeaksFirstEnglishSense() throws Exception {
        FakeHttp http = new FakeHttp();
        http.baidu = BAIDU_SHIJIAN;
        TranslationResult r = new TranslationService(http).translate("时间");

        assertEquals("时间", r.headword);
        assertEquals("time; hour; while; [电影]Waati", r.meaning);
        assertEquals("time", r.speakable());
        // 中文词不查有道(那是英文词典), 也就不会多一次网络请求
        assertEquals(1, http.calls.size());
    }

    @Test
    public void sentenceGoesStraightToMachineTranslationAndIsNotSpoken() throws Exception {
        FakeHttp http = new FakeHttp();
        http.mymemory = MYMEMORY_OK;
        TranslationResult r = new TranslationService(http).translate("time flies like an arrow");

        assertFalse(r.isWord);
        assertEquals("光阴似箭", r.meaning);
        assertEquals("", r.speakable());
        assertEquals(1, http.calls.size());
        assertTrue(http.calls.get(0).contains("langpair=en%7Czh-CN"));
    }

    @Test
    public void dictionaryOutageFallsBackToMachineTranslation() throws Exception {
        FakeHttp http = new FakeHttp();
        http.mymemory = "{\"responseData\":{\"translatedText\":\"时间\"},\"responseStatus\":200}";
        TranslationResult r = new TranslationService(http).translate("time");

        assertEquals("时间", r.meaning);
        assertEquals("MyMemory", r.engine);
        assertEquals("", r.phonetic);   // 有道也断了: 不显示音标, 但不影响出结果
    }

    @Test
    public void totalOutageReportsNetworkError() {
        try {
            new TranslationService(new FakeHttp()).translate("time");
            fail("断网应报错");
        } catch (TranslateException e) {
            assertTrue(e.getMessage().contains("网络"));
        }
    }

    @Test
    public void rejectsEmptyAndOverlongInputWithoutNetwork() {
        FakeHttp http = new FakeHttp();
        TranslationService service = new TranslationService(http);
        for (String bad : new String[]{"   ", "a".repeat(TranslationService.MAX_CHARS + 1)}) {
            try {
                service.translate(bad);
                fail("应拒绝: " + bad.length());
            } catch (TranslateException expected) {
                // ok
            }
        }
        assertEquals(0, http.calls.size());
    }

    /**
     * 桌面端事故复现: 中文句子译英, MyMemory 却回了一段中文翻译记忆。质量门(汉字占比 >= 30%)必须拦下。
     * 注意: 英文原样回显不拦, 与桌面端一致, 因为 "Python" -> "Python" 这类专有名词是合法结果。
     */
    @Test
    public void chineseGarbageForEnglishTargetIsRejectedByQualityGate() {
        FakeHttp http = new FakeHttp();
        http.mymemory = "{\"responseData\":{\"translatedText\":\"时间段为\"},\"responseStatus\":200}";
        try {
            new TranslationService(http).translate("明天预期什么时候");
            fail("译英结果仍是中文, 应拒收");
        } catch (TranslateException e) {
            assertTrue(e.getMessage().contains("可靠"));
        }
        assertTrue(http.calls.get(0).contains("langpair=zh-CN%7Cen"));
    }

    @Test
    public void toEntryUsesDesktopKeyAndTimestamp() throws Exception {
        FakeHttp http = new FakeHttp();
        http.baidu = BAIDU_TIME;
        TranslationResult r = new TranslationService(http).translate("Time");
        // 大写输入: 百度退到忽略大小写的命中, 主键仍是小写, 与桌面端 word_key 一致
        assertEquals("time", r.toEntry("2026-12-03T10:00:00").wordKey);
        assertEquals("2026-12-03T10:00:00", r.toEntry("2026-12-03T10:00:00").createdAt);
    }
}
