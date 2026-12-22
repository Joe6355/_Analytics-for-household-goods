"""Русские подписи и сообщения для стандартных окон Qt."""
import csv
import errno
import json

from PyQt6.QtCore import QEvent, QLibraryInfo, QObject, Qt, QTranslator
from PyQt6.QtWidgets import (
    QAbstractSpinBox, QApplication, QDialogButtonBox, QFileDialog, QLineEdit,
    QMenu, QMessageBox, QPlainTextEdit, QTextEdit, QWidget,
)


def text_menu(field):
    menu = QMenu(field)
    if isinstance(field, QLineEdit):
        selected = field.hasSelectedText()
        can_copy = field.echoMode() == QLineEdit.EchoMode.Normal and not field.property("secret")
        has_text = bool(field.text())
        can_paste = not field.isReadOnly() and bool(QApplication.clipboard().text())
    else:
        selected = field.textCursor().hasSelection()
        can_copy = True
        has_text = not field.document().isEmpty()
        can_paste = not field.isReadOnly() and field.canPaste()

    def add(label, callback, enabled):
        action = menu.addAction(label)
        action.setEnabled(enabled)
        action.triggered.connect(callback)

    add("Копировать", field.copy, selected and can_copy)
    if not field.isReadOnly():
        add("Вставить", field.paste, can_paste)
        add("Вырезать", field.cut, selected and can_copy)
    add("Выделить всё", field.selectAll, has_text)
    return menu


def show_text_menu(widget, event):
    # У многострочных редакторов событие сначала приходит на viewport.
    if isinstance(widget, QWidget) and isinstance(widget.parentWidget(), (QTextEdit, QPlainTextEdit)):
        if widget is widget.parentWidget().viewport():
            widget = widget.parentWidget()
    if isinstance(widget, QAbstractSpinBox):
        widget = widget.findChild(QLineEdit)
    if not isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit)) or not widget.isEnabled():
        return False
    menu = text_menu(widget)
    menu.aboutToHide.connect(menu.deleteLater)
    menu.popup(event.globalPos())
    return True


class RussianDialogs(QObject):
    """Дополняет перевод Qt, сохраняя исходные роли и коды возврата кнопок."""

    def __init__(self, app):
        super().__init__(app)
        # Системный диалог Windows использует язык ОС и не поддерживает QSS.
        app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
        self.translator = QTranslator(self)
        self.translator.load("qtbase_ru", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
        app.installTranslator(self.translator)
        app.installEventFilter(self)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.ContextMenu:
            return show_text_menu(widget, event)
        if event.type() != QEvent.Type.Show:
            return False
        if isinstance(widget, QFileDialog):
            widget.setLabelText(QFileDialog.DialogLabel.LookIn, "&Папка:")
            widget.setLabelText(QFileDialog.DialogLabel.FileType, "&Тип файлов:")
            # Проверка замены должна учитывать расширение, которое добавляет экспорт.
            if widget.acceptMode() == QFileDialog.AcceptMode.AcceptSave and "*.csv" in widget.selectedNameFilter():
                widget.setDefaultSuffix("csv")
        elif isinstance(widget, QDialogButtonBox):
            # В qtbase_ru кнопка OK осталась латинской.
            ok = widget.button(QDialogButtonBox.StandardButton.Ok)
            if ok is not None:
                ok.setText("ОК")
        elif isinstance(widget, QMessageBox) and isinstance(widget.parentWidget(), QFileDialog):
            # При замене файла Qt проверяет именно ответ No. Сохраняем этот код.
            buttons = QMessageBox.StandardButton
            if widget.standardButtons() == (buttons.Yes | buttons.No):
                cancel = widget.button(buttons.No)
                cancel.setText("Отмена")
                widget.setDefaultButton(cancel)
                widget.setEscapeButton(cancel)
        return False


def file_error_text(error):
    """Не выводить системные сообщения и исключения парсеров на английском."""
    if isinstance(error, UnicodeError):
        return "Проверьте кодировку файла. Нужен текст в UTF-8."
    if isinstance(error, csv.Error):
        return "Нарушена структура CSV. Проверьте разделители и кавычки."
    if isinstance(error, json.JSONDecodeError):
        return "Неверный формат данных об оценках покупателей."
    if isinstance(error, PermissionError):
        return "Нет доступа к файлу. Проверьте права доступа и закройте файл в других программах."
    if isinstance(error, FileNotFoundError):
        return "Файл или папка не найдены."
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "На диске недостаточно свободного места."
    message = str(error)
    if message.startswith("Invalid isoformat"):
        return "Неверная дата загрузки."
    if message.startswith("not enough values to unpack"):
        return "Укажите количество и единицу измерения в столбце «Упаковка»."
    if message and "А" <= message[0] <= "я" and not getattr(error, "filename", None):
        return message
    if isinstance(error, OSError):
        return "Проверьте доступ к файлу и папке."
    return "Проверьте формат данных в файле."
