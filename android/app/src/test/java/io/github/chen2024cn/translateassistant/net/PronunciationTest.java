package io.github.chen2024cn.translateassistant.net;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;
import static org.junit.Assume.assumeTrue;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public class PronunciationTest {
    @Rule
    public TemporaryFolder tmp = new TemporaryFolder();

    /** 一段以 ID3 开头的假 MP3, 长度超过 MIN_BYTES。 */
    static byte[] fakeMp3() {
        byte[] d = new byte[2048];
        d[0] = 'I';
        d[1] = 'D';
        d[2] = '3';
        return d;
    }

    static final class FakeAudio implements HttpClient {
        final List<String> calls = new ArrayList<>();
        byte[] body = fakeMp3();
        boolean offline;

        @Override
        public String get(String url) throws IOException {
            throw new IOException("unused");
        }

        @Override
        public String postForm(String url, String body) throws IOException {
            throw new IOException("unused");
        }

        @Override
        public byte[] getBytes(String url) throws IOException {
            calls.add(url);
            if (offline) {
                throw new IOException("offline");
            }
            return body;
        }
    }

    @Test
    public void urlSelectsAccentAndEncodesApostrophe() {
        assertEquals(Pronunciation.API + "?audio=time&type=1", Pronunciation.url("time", Pronunciation.Accent.UK));
        assertEquals(Pronunciation.API + "?audio=time&type=2", Pronunciation.url("time", Pronunciation.Accent.US));
        assertTrue(Pronunciation.url("don't", Pronunciation.Accent.US).contains("audio=don%27t&"));
    }

    @Test
    public void downloadsOnceThenPlaysFromCache() throws Exception {
        FakeAudio http = new FakeAudio();
        Pronunciation p = new Pronunciation(tmp.getRoot(), http);
        File first = p.resolve("Time", Pronunciation.Accent.US);
        http.offline = true;   // 第二次断网也要能念
        File second = p.resolve("time", Pronunciation.Accent.US);

        assertEquals(first, second);
        assertEquals(1, http.calls.size());
        assertTrue(http.calls.get(0).endsWith("audio=time&type=2"));   // 大小写不同仍是同一个缓存
        assertArrayEquals(fakeMp3(), Files.readAllBytes(second.toPath()));
    }

    @Test
    public void ukAndUsAreCachedSeparately() throws Exception {
        FakeAudio http = new FakeAudio();
        Pronunciation p = new Pronunciation(tmp.getRoot(), http);
        File uk = p.resolve("time", Pronunciation.Accent.UK);
        File us = p.resolve("time", Pronunciation.Accent.US);
        assertFalse(uk.equals(us));
        assertEquals(2, http.calls.size());
    }

    /** 接口挂了返回 HTML 错误页时不能缓存, 否则这个词以后永远念不出来。 */
    @Test
    public void errorPageIsRejectedAndNotCached() throws Exception {
        FakeAudio http = new FakeAudio();
        byte[] html = new byte[1024];
        byte[] head = "<html><body>503</body></html>".getBytes(StandardCharsets.UTF_8);
        System.arraycopy(head, 0, html, 0, head.length);
        http.body = html;
        Pronunciation p = new Pronunciation(tmp.getRoot(), http);
        try {
            p.resolve("time", Pronunciation.Accent.US);
            fail("HTML 不是音频");
        } catch (IOException expected) {
            // ok
        }
        assertEquals(0, tmp.getRoot().listFiles().length);

        http.body = fakeMp3();   // 接口恢复后能正常下载
        assertTrue(p.resolve("time", Pronunciation.Accent.US).isFile());
        assertEquals(2, http.calls.size());
    }

    @Test
    public void offlineFailsWithoutLeavingFiles() {
        FakeAudio http = new FakeAudio();
        http.offline = true;
        try {
            new Pronunciation(tmp.getRoot(), http).resolve("time", Pronunciation.Accent.US);
            fail("断网应抛 IOException, 让调用方退回系统语音");
        } catch (IOException expected) {
            // ok
        }
        assertEquals(0, tmp.getRoot().listFiles().length);
    }

    @Test
    public void chineseAndPhrasesNeverHitNetwork() {
        FakeAudio http = new FakeAudio();
        Pronunciation p = new Pronunciation(tmp.getRoot(), http);
        for (String bad : new String[]{"时间", "time flies", "../etc", ""}) {
            try {
                p.resolve(bad, Pronunciation.Accent.US);
                fail(bad);
            } catch (IOException expected) {
                // ok
            }
        }
        assertEquals(0, http.calls.size());
    }

    @Test
    public void audioHeaderCheck() {
        assertTrue(Pronunciation.isAudio(fakeMp3()));
        byte[] sync = new byte[2048];
        sync[0] = (byte) 0xFF;
        sync[1] = (byte) 0xFB;   // MPEG-1 Layer III 帧头
        assertTrue(Pronunciation.isAudio(sync));
        assertFalse(Pronunciation.isAudio(new byte[0]));
        assertFalse(Pronunciation.isAudio(Arrays.copyOf(fakeMp3(), 64)));                       // 太短
        assertFalse(Pronunciation.isAudio(Arrays.copyOf(fakeMp3(), Pronunciation.MAX_BYTES + 1))); // 太大
        assertFalse(Pronunciation.isAudio(null));
    }

    @Test
    public void trimDropsLeastRecentlyUsed() throws Exception {
        File dir = tmp.getRoot();
        int n = Pronunciation.MAX_FILES + 5;
        for (int i = 0; i < n; i++) {
            File f = new File(dir, "us_w" + i + ".mp3");
            Files.write(f.toPath(), fakeMp3());
            f.setLastModified(1_000_000_000_000L + i * 1000L);
        }
        Files.write(new File(dir, "us_x.mp3.part").toPath(), new byte[10]);
        new Pronunciation(dir, new FakeAudio()).trim();

        assertEquals(Pronunciation.MAX_FILES, dir.listFiles().length);
        for (int i = 0; i < 5; i++) {
            assertFalse("最旧的应被删: " + i, new File(dir, "us_w" + i + ".mp3").exists());
        }
        assertTrue(new File(dir, "us_w" + (n - 1) + ".mp3").exists());
        assertFalse(new File(dir, "us_x.mp3.part").exists());
    }

    /** 不用替身, 真连有道: 只在 -PliveNetwork 时运行, 证明真实接口返回的确实能通过校验。 */
    @Test
    public void liveYoudaoReturnsPlayableMp3() throws Exception {
        assumeTrue(Boolean.getBoolean("live.network"));
        Pronunciation p = new Pronunciation(tmp.getRoot(), new UrlHttpClient(8000));
        for (String word : new String[]{"time", "record", "don't", "ice-cream"}) {
            for (Pronunciation.Accent a : Pronunciation.Accent.values()) {
                File f = p.resolve(word, a);
                System.out.println("live " + word + " " + a + " " + f.length() + " bytes");
                assertTrue(f.length() > 1000);
            }
        }
    }
}
