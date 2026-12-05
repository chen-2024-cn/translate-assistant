package io.github.chen2024cn.translateassistant.net;

import java.io.IOException;

/** 网络访问的接缝: 正式运行用 UrlHttpClient, 单元测试注入假实现, 不碰真网络。 */
public interface HttpClient {
    String get(String url) throws IOException;

    String postForm(String url, String body) throws IOException;

    /** 下载二进制(发音 MP3)。默认不支持: 只为字符串接口写的测试替身不必实现它。 */
    default byte[] getBytes(String url) throws IOException {
        throw new IOException("getBytes not supported");
    }
}
