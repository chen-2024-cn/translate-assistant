package io.github.chen2024cn.translateassistant.data;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

import java.util.Locale;

public class WordKeyTest {
    @Test
    public void lowercasesAndTrimsLikeDesktop() {
        assertEquals("time", WordKey.of("  Time "));
        assertEquals("o'clock", WordKey.of("O'Clock"));
        assertEquals("", WordKey.of(null));
    }

    @Test
    public void ignoresTurkishDefaultLocale() {
        Locale before = Locale.getDefault();
        try {
            Locale.setDefault(Locale.forLanguageTag("tr-TR"));
            assertEquals("india", WordKey.of("INDIA"));   // 默认 Locale 下会变成 "ındıa"
        } finally {
            Locale.setDefault(before);
        }
    }
}
