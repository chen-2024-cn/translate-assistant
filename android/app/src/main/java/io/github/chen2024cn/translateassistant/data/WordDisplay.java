package io.github.chen2024cn.translateassistant.data;

/**
 * 词条怎么显示, 对齐桌面端 display_entry: 英文词条显示「英文 + 中文释义」;
 * 旧版中文词条(词头「收获」、释义「harvest; gain」)翻过来显示成「harvest + 收获」,
 * 不改库里的原始数据。
 */
public final class WordDisplay {
    public final String headword;
    public final String gloss;

    private WordDisplay(String headword, String gloss) {
        this.headword = headword;
        this.gloss = gloss;
    }

    public static WordDisplay of(String word, String meaning) {
        String english = EnglishWord.of(word);
        if (!english.isEmpty()) {
            return new WordDisplay(english, meaning);
        }
        String legacy = EnglishWord.legacyDisplayWord(word, meaning);
        if (!legacy.isEmpty()) {
            return new WordDisplay(legacy, word);
        }
        return new WordDisplay(word, meaning);
    }
}
