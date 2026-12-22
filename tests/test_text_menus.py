import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu

from main import HouseholdGoodsWindow


class TextMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "workspace.json"
        self.w = HouseholdGoodsWindow(self.path)
        self.addCleanup(lambda: self.w.close())
        self.w.show()
        self.app.processEvents()

    def popup(self, field):
        target = field.viewport() if hasattr(field, "viewport") else field
        point = target.rect().center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, target.mapToGlobal(point))
        self.app.sendEvent(target, event)
        menu = self.app.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        self.assertTrue(all(not a.isSeparator() and a.icon().isNull() and a.shortcut().isEmpty()
                            for a in menu.actions()))
        return menu

    def test_selected_offer_and_manual_mode(self):
        w = self.w
        w.comparisonList.setCurrentRow(1)
        w.offersTable.selectRow(0)
        w.useOfferButton.click()
        self.app.processEvents()
        offer = w.offers[0]
        self.assertEqual(w.productInput.text(), offer.product)
        self.assertEqual(w.packageInput.text(), "5000")
        self.assertEqual(w.packagePriceInput.text(), "334")
        self.assertEqual(w.packageUnit.currentText(), "мл")
        self.assertFalse(w.packageUnit.isEnabled())
        for field in (w.productInput, w.packageInput, w.packagePriceInput):
            self.assertTrue(field.isReadOnly())
            self.assertTrue(field.isEnabled())
            text = field.text()
            field.selectAll()
            QTest.keyClicks(field, "345")
            self.assertEqual(field.text(), text)
            menu = self.popup(field)
            self.assertEqual([a.text() for a in menu.actions()], ["Копировать", "Выделить всё"])
            menu.close()
        self.assertFalse(w.measurementsInput.isReadOnly())
        w.measurementsInput.setPlainText("10")
        w.calculateUsageButton.click()
        self.assertEqual(w.usageCostValue.text(), "0,67 ₽")
        self.assertEqual(w.offersTable.item(0, 5).text(), "0,67")
        w.close()
        self.w = w = HouseholdGoodsWindow(self.path)
        self.assertTrue(w.packagePriceInput.isReadOnly())
        self.assertFalse(w.packageUnit.isEnabled())
        self.assertEqual(w.usageCostValue.text(), "0,67 ₽")
        w.usageOfferSelector.setCurrentIndex(0)
        self.assertTrue(w.packageUnit.isEnabled())
        for field in (w.productInput, w.packageInput, w.packagePriceInput):
            self.assertFalse(field.isReadOnly())
        w.packageUnit.setCurrentText("г")
        w.productInput.setText("Порошок")
        w.packageInput.setText("500")
        w.packagePriceInput.setText("100")
        w.measurementsInput.setPlainText("20")
        w.calculateUsageButton.click()
        self.assertEqual(w.usageCostValue.text(), "4,00 ₽")
        self.assertEqual(w.offersTable.item(0, 5).text(), "0,67")
        w.choose_offer(offer.offer_id)
        self.assertEqual(w.measurementsInput.toPlainText(), "10")
        self.assertEqual(w.usageCostValue.text(), "0,67 ₽")

    def test_older_draft_cannot_override_offer(self):
        w = self.w
        w.comparisonList.setCurrentRow(1)
        offer = w.offers[0]
        w.choose_offer(offer.offer_id)
        w.measurementsInput.setPlainText("10")
        w.check_usage()
        w.close()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["draft"].update(product="Черновик", package="9000", price="90")
        saved = data["comparisons"][1]["usage_samples"][offer.offer_id]
        saved.update(product="Черновик", amount_override="9000", price_override="90")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.w = w = HouseholdGoodsWindow(self.path)
        self.assertEqual(w.productInput.text(), offer.product)
        self.assertEqual(w.packageInput.text(), "5000")
        self.assertEqual(w.packagePriceInput.text(), "334")
        self.assertEqual(w.usageCostValue.text(), "0,67 ₽")
        self.assertEqual(w.offersTable.item(0, 5).text(), "0,67")

    def test_no_product_name_and_removal(self):
        w = self.w
        w.storeInput.setText("Магазин")
        w.offerPackageInput.setText("200")
        w.offerPriceInput.setText("100")
        w.add_offer()
        w.choose_offer(w.offers[0].offer_id)
        self.assertEqual(w.productInput.text(), w.comparison.name)
        w.measurementsInput.setPlainText("2")
        w.check_usage()
        self.assertEqual(w.usageCostValue.text(), "1,00 ₽")
        with patch.object(w.presentation, "confirm_removal", return_value=True):
            w.remove_offer(w.offers[0])
        self.assertFalse(w.productInput.isReadOnly())
        self.assertTrue(w.packageUnit.isEnabled())
        self.assertEqual(w.measurementsInput.toPlainText(), "")

    def test_edit_actions_and_shortcuts(self):
        w = self.w
        ctrl = Qt.KeyboardModifier.ControlModifier
        for page, field in ((0, w.productLinkInput), (1, w.measurementsInput), (3, w.compositionInput)):
            with self.subTest(field=field.objectName()):
                w.sectionList.setCurrentRow(page)
                field.setFocus()
                self.app.processEvents()
                read = field.text if isinstance(field, QLineEdit) else field.toPlainText
                field.clear()
                self.app.clipboard().clear()
                menu = self.popup(field)
                self.assertEqual([a.text() for a in menu.actions()],
                                 ["Копировать", "Вставить", "Вырезать", "Выделить всё"])
                self.assertFalse(any(a.isEnabled() for a in menu.actions()))
                menu.close()
                self.app.clipboard().setText("abc")
                for i in (1, 3, 0, 2):
                    menu = self.popup(field)
                    action = menu.actions()[i]
                    self.assertTrue(action.isEnabled())
                    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
                    self.app.processEvents()
                self.assertEqual(read(), "")
                self.assertEqual(self.app.clipboard().text(), "abc")
                QTest.keyClick(field, Qt.Key.Key_V, ctrl)
                self.assertEqual(read(), "abc")
                QTest.keyClick(field, Qt.Key.Key_A, ctrl)
                self.app.clipboard().clear()
                QTest.keyClick(field, Qt.Key.Key_C, ctrl)
                self.assertEqual(self.app.clipboard().text(), "abc")
                QTest.keyClick(field, Qt.Key.Key_X, ctrl)
                self.assertEqual(read(), "")
                QTest.keyClick(field, Qt.Key.Key_Z, ctrl)
                self.assertEqual(read(), "abc")
                QTest.keyClick(field, Qt.Key.Key_Y, ctrl)
                self.assertEqual(read(), "")

    def test_password_actions(self):
        self.w.account.open_auth("login")
        dialog = self.w.account.auth_dialog
        field = dialog.passwordInput
        field.setText("test")
        self.app.clipboard().setText("sample")
        for _ in range(2):
            field.selectAll()
            menu = self.popup(field)
            self.assertEqual([a.isEnabled() for a in menu.actions()], [False, True, False, True])
            menu.close()
            dialog.password_actions[0].trigger()
        field.selectAll()
        QTest.keyClick(field, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.app.clipboard().text(), "sample")
        dialog.reject()
