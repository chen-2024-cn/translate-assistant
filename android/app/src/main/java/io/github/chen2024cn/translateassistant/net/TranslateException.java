package io.github.chen2024cn.translateassistant.net;

/** 翻译失败, 消息直接显示给用户。 */
public class TranslateException extends Exception {
    public TranslateException(String message) {
        super(message);
    }
}
