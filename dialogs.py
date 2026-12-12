"""Русские подписи и сообщения для стандартных окон Qt."""
import csv
import errno
import json

from PyQt6.QtCore import QEvent, QLibraryInfo, QObject, Qt, QTranslator
from PyQt6.QtWidgets import QDialogButtonBox, QFileDialog, QMessageBox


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
