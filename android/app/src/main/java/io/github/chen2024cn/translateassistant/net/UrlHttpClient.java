package io.github.chen2024cn.translateassistant.net;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** 只用平台自带的 HttpURLConnection: 三个接口都是简单 GET/POST, 不值得为此引入 OkHttp。 */
public final class UrlHttpClient implements HttpClient {
    private static final int DEFAULT_TIMEOUT_MS = 6000;
    private static final int MAX_BYTES = 1 << 20;   // 1MB: 正常响应只有几 KB, 防止异常响应撑爆内存
    private final int timeoutMs;

    public UrlHttpClient() {
        this(DEFAULT_TIMEOUT_MS);
    }

    /** 发音用更短的超时: 网络差时尽快退回系统语音, 不让用户点了按钮干等 6 秒。 */
    public UrlHttpClient(int timeoutMs) {
        this.timeoutMs = timeoutMs;
    }

    @Override
    public String get(String url) throws IOException {
        return new String(send(url, null), StandardCharsets.UTF_8);
    }

    @Override
    public String postForm(String url, String body) throws IOException {
        return new String(send(url, body), StandardCharsets.UTF_8);
    }

    @Override
    public byte[] getBytes(String url) throws IOException {
        return send(url, null);
    }

    private byte[] send(String url, String body) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setConnectTimeout(timeoutMs);
            c.setReadTimeout(timeoutMs);
            c.setRequestProperty("User-Agent", "Mozilla/5.0");
            if (body != null) {
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
                try (OutputStream out = c.getOutputStream()) {
                    out.write(body.getBytes(StandardCharsets.UTF_8));
                }
            }
            int code = c.getResponseCode();
            if (code / 100 != 2) {
                throw new IOException("HTTP " + code);
            }
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (InputStream in = c.getInputStream()) {
                byte[] buffer = new byte[16 * 1024];
                int n;
                while ((n = in.read(buffer)) != -1) {
                    out.write(buffer, 0, n);
                    if (out.size() > MAX_BYTES) {
                        throw new IOException("响应过大");
                    }
                }
            }
            return out.toByteArray();
        } finally {
            c.disconnect();
        }
    }
}
