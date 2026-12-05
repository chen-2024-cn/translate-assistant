package io.github.chen2024cn.translateassistant.data;

import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;

/** 库里时间统一格式: 本地时间、无时区、精确到秒, 与桌面端 isoformat(timespec="seconds") 相同。 */
public final class Timestamps {
    private static final DateTimeFormatter SECONDS = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss");

    private Timestamps() {
    }

    public static String now() {
        return LocalDateTime.now().truncatedTo(ChronoUnit.SECONDS).format(SECONDS);
    }

    /** 列表里显示的短日期: 今年只显示月-日, 往年带上年份。 */
    public static String shortDate(String createdAt, int currentYear) {
        if (createdAt == null || createdAt.length() < 10) {
            return "";
        }
        String year = createdAt.substring(0, 4);
        return year.equals(String.valueOf(currentYear)) ? createdAt.substring(5, 10) : createdAt.substring(0, 10);
    }
}
