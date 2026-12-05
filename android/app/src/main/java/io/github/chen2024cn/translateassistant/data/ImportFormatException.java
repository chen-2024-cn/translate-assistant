package io.github.chen2024cn.translateassistant.data;

/** 整个文件不能导入。单条问题不抛它, 而是计入 skipped。消息直接显示给用户。 */
public class ImportFormatException extends Exception {
    public ImportFormatException(String message) {
        super(message);
    }
}
