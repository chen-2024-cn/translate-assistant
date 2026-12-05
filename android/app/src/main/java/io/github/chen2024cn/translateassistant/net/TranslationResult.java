package io.github.chen2024cn.translateassistant.net;

import io.github.chen2024cn.translateassistant.data.EnglishWord;
import io.github.chen2024cn.translateassistant.data.VocabularyEntry;
import io.github.chen2024cn.translateassistant.data.WordKey;

public final class TranslationResult {
    public final String source;
    /** 单词才能收藏进词库; 句子只显示译文。 */
    public final boolean isWord;
    public final String headword;
    public final String meaning;
    public final String phonetic;
    public final String example;
    public final String exampleTranslation;
    public final String engine;

    public TranslationResult(String source, boolean isWord, String headword, String meaning, String phonetic,
                             String example, String exampleTranslation, String engine) {
        this.source = source;
        this.isWord = isWord;
        this.headword = headword;
        this.meaning = meaning;
        this.phonetic = phonetic;
        this.example = example;
        this.exampleTranslation = exampleTranslation;
        this.engine = engine;
    }

    public String wordKey() {
        return WordKey.of(headword);
    }

    /** 能念的英文单词, 规则同桌面端 Alt+Enter: 只念英文单词, 中文和句子不念。 */
    public String speakable() {
        return isWord ? EnglishWord.speakable(headword, meaning) : "";
    }

    /** 存法与桌面端收藏一致: 中文词条存成「词头=中文, 释义=英文」。 */
    public VocabularyEntry toEntry(String now) {
        VocabularyEntry e = new VocabularyEntry();
        e.wordKey = wordKey();
        e.word = headword;
        e.meaning = meaning;
        e.example = example;
        e.exampleTranslation = exampleTranslation;
        e.engine = engine;
        e.createdAt = now;
        e.updatedAt = now;
        return e;
    }
}
