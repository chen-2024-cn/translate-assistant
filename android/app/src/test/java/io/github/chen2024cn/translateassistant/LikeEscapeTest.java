package io.github.chen2024cn.translateassistant;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class LikeEscapeTest {
    @Test
    public void escapesWildcards() {
        assertEquals("50\\%", MainActivity.likeEscape("50%"));
        assertEquals("a\\_b", MainActivity.likeEscape("a_b"));
        assertEquals("c\\\\d", MainActivity.likeEscape("c\\d"));
    }
}
