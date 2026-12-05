package io.github.chen2024cn.translateassistant.net;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

/** MyMemory 会把引号、撇号转成 HTML 实体返回, 每条机翻结果都要经过 unescape。 */
public class MyMemoryUnescapeTest {
    @Test
    public void decodesNamedAndNumericEntities() {
        assertEquals("He said \"Hello.\"", MyMemoryTranslator.unescape("He said &quot;Hello.&quot;"));
        assertEquals("don't", MyMemoryTranslator.unescape("don&#39;t"));
        assertEquals("don't", MyMemoryTranslator.unescape("don&#x27;t"));
        assertEquals("Tom & Jerry <3", MyMemoryTranslator.unescape("Tom &amp; Jerry &lt;3"));
        assertEquals("\ud83d\ude00", MyMemoryTranslator.unescape("&#128512;"));   // 补充平面字符(emoji)
    }

    @Test
    public void leavesDollarAndBackslashAlone() {
        // 替换串里的 $ 和 \ 在 appendReplacement 里有特殊含义, 必须 quoteReplacement
        assertEquals("$1 \\ &x;", MyMemoryTranslator.unescape("$1 \\ &x;"));
        assertEquals("plain", MyMemoryTranslator.unescape("plain"));
    }
}
