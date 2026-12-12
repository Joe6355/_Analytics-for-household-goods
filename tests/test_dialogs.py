import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QMessageBox, QPushButton

from main import HouseholdGoodsWindow


def captions(dialog):
    return {button.text().replace("&", "") for button in dialog.findChildren(QPushButton) if button.isVisible()}


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.window = HouseholdGoodsWindow(self.folder / "workspace.json")
        self.window.show()
        self.addCleanup(self.window.close)

    def test_standard_buttons_and_new_comparison(self):
        buttons = QDialogButtonBox.StandardButton
        box = QDialogButtonBox(buttons.Yes | buttons.No | buttons.Cancel | buttons.Ok | buttons.Close
                               | buttons.Save | buttons.Retry | buttons.Open, self.window)
        box.show()
        self.assertEqual(captions(box), {"Да", "Нет", "Отмена", "ОК", "Закрыть", "Сохранить", "Повторить", "Открыть"})
        box.hide()
        shown = []

        def enter_name():
            dialog = self.app.activeModalWidget()
            shown.append(captions(dialog))
            dialog.setTextValue("Для кухни")
            dialog.accept()

        QTimer.singleShot(0, enter_name)
        self.window.create_comparison()
        self.assertEqual(shown, [{"ОК", "Отмена"}])
        self.assertEqual(self.window.comparison.name, "Для кухни")

    def test_file_picker_and_overwrite_default(self):
        path = self.folder / "данные.csv"
        path.write_text("Исходные данные", encoding="utf-8")
        dialog = QFileDialog(self.window, "Сохранить историю", str(path), "CSV-файлы (*.csv)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.selectFile(str(path.with_suffix("")))
        dialog.show()
        self.app.processEvents()
        self.assertEqual(captions(dialog), {"Сохранить", "Отмена"})
        self.assertIn("Папка", dialog.labelText(QFileDialog.DialogLabel.LookIn))
        self.assertIn("Тип файлов", dialog.labelText(QFileDialog.DialogLabel.FileType))
        questions = []

        def answer(yes):
            box = self.app.activeModalWidget()
            questions.append((captions(box), box.defaultButton().text()))
            if yes:
                box.button(QMessageBox.StandardButton.Yes).click()
            else:
                QTest.keyClick(box, Qt.Key.Key_Return)

        QTimer.singleShot(0, lambda: answer(False))
        dialog.accept()
        self.assertEqual(questions, [({"Да", "Отмена"}, "Отмена")])
        self.assertTrue(dialog.isVisible())
        QTimer.singleShot(0, lambda: answer(True))
        dialog.accept()
        self.assertEqual(dialog.result(), QFileDialog.DialogCode.Accepted)
        self.assertEqual(Path(dialog.selectedFiles()[0]), path)
        self.assertEqual(path.read_text(encoding="utf-8"), "Исходные данные")

    def test_failed_save_does_not_close_on_enter(self):
        shown = []

        def cancel():
            box = self.app.activeModalWidget()
            shown.append((captions(box), box.text()))
            QTest.keyClick(box, Qt.Key.Key_Return)

        with patch.object(self.window, "save_workspace", side_effect=PermissionError("Permission denied")):
            QTimer.singleShot(0, cancel)
            self.assertFalse(self.window.close())
        self.assertEqual(shown[0][0], {"Да", "Отмена"})
        self.assertIn("Нет доступа к файлу", shown[0][1])
        self.assertNotIn("Permission denied", shown[0][1])

    def test_csv_errors_stay_in_russian(self):
        path = self.folder / "ошибка.csv"
        path.write_text("Товар;Магазин;Упаковка;Цена, ₽;За 100 мл, ₽\nГель;Тест;500;100;20", encoding="utf-8")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), \
                patch.object(QMessageBox, "warning") as warning:
            self.window.load_offers_csv()
            self.assertIn("Строка 2: Укажите количество", warning.call_args.args[2])
            path.write_bytes(b"\xff\xff")
            self.window.personal_account_csv.load_csv()
            self.assertIn("кодировку", warning.call_args.args[2])
