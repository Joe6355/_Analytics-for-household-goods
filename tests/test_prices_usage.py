import csv
import os
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from core.calculations import read_package, validate_usage
from core.workspace_state import LocalWorkspace, Offer, WorkspaceState
from main import HouseholdGoodsWindow
from services.store_page import ProductPage


class PriceUsageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "workspace.json"
        self.w = HouseholdGoodsWindow(self.path)
        self.addCleanup(lambda: self.w.close())

    def reopen(self):
        self.w.close()
        self.w = HouseholdGoodsWindow(self.path)
        return self.w

    def test_initial_state_delete_and_reopen(self):
        w = self.w
        self.assertEqual([c.name for c in w.workspace_state.comparisons],
                         ["Новое сравнение", "Демонстрационный список"])
        self.assertEqual(w.workspace_state.active, 0)
        self.assertFalse(w.offers)
        hint = ("<b>Добавьте первое предложение</b><br>"
                "Вставьте ссылку на товар или добавьте его вручную.")
        self.assertFalse(w.presentation.offer_hint.isHidden())
        self.assertEqual(w.presentation.offer_hint.text(), hint)
        w.comparisonList.setCurrentRow(1)
        self.assertTrue(w.presentation.offer_hint.isHidden())
        self.assertEqual(len(w.offers), 4)
        self.assertTrue(all(o.composition and o.card_url and not o.loaded_at for o in w.offers))
        self.assertFalse(w.comparison.usage_samples)
        self.assertFalse(w.workspace_state.draft)
        self.assertIsNone(w.selected_offer_id)
        self.assertNotIn("Shift", w.comparisonList.item(1).toolTip())
        original_offers = w.offers[:]
        with patch("screens.prices_screen.QInputDialog.getText", return_value=("Гели для посуды", True)):
            w.rename_comparison()
        w = self.reopen()
        self.assertEqual(w.comparison.name, "Гели для посуды")
        self.assertEqual(w.offers, original_offers)
        self.assertTrue(w.presentation.offer_hint.isHidden())
        w.comparisonList.setCurrentRow(0)
        self.assertFalse(w.presentation.offer_hint.isHidden())
        self.assertEqual(w.presentation.offer_hint.text(), hint)
        w.comparisonList.setCurrentRow(1)
        questions = []

        def answer(key):
            dialog = self.app.activeModalWidget()
            questions.append((dialog.windowTitle(), dialog.deleteMessage.text(),
                              dialog.cancelDeleteButton.isDefault(), dialog.deleteTarget.isVisible()))
            if key:
                QTest.keyClick(dialog, key)
            else:
                dialog.confirmDeleteButton.click()

        for key in (Qt.Key.Key_Escape, Qt.Key.Key_Return, None):
            self.assertEqual(len(w.offers), 4)
            QTimer.singleShot(0, lambda k=key: answer(k))
            w.delete_comparison()
        self.assertEqual(questions, [("Удаление списка сравнения",
                                     "Вы действительно хотите удалить список «Гели для посуды»?",
                                     True, False)] * 3)
        w = self.reopen()
        self.assertEqual(w.comparisonList.count(), 1)
        self.assertFalse(w.presentation.offer_hint.isHidden())
        self.assertEqual(w.presentation.offer_hint.text(), hint)
        w.apply_loaded_product("Тест", ProductPage(Decimal(100), "", "Гель", (Decimal(500), "мл")))
        self.assertTrue(w.presentation.offer_hint.isHidden())
        self.assertEqual(w.offersTable.item(0, 1).toolTip(), "")

    def test_empty_list_also_requires_confirmation(self):
        with patch.object(self.w.presentation, "confirm_removal", return_value=False) as ask:
            self.w.delete_comparison()
        ask.assert_called_once_with("Удаление списка сравнения",
                                    "Вы действительно хотите удалить список «Новое сравнение»?", "")
        self.assertEqual(self.w.comparisonList.count(), 2)

    def test_offer_identity_recalculation_and_forecast(self):
        w = self.w
        w.offers.extend(Offer("Магазин", Decimal(100), Decimal(100), "Гель",
                              card_url=f"https://example.org/{i}") for i in range(3))
        w.update_offers_table()
        a, b, c = [o.offer_id for o in w.offers]
        t = w.offersTable
        self.assertEqual(t.horizontalHeaderItem(5).text(), "За применение, ₽")
        self.assertEqual(t.horizontalHeaderItem(5).toolTip(), t.item(0, 5).toolTip())
        self.assertIn("Рассчитайте расход", t.item(0, 5).toolTip())
        self.assertIn("Дважды щёлкните", t.item(0, 1).toolTip())
        w.choose_offer(a)
        w.measurementsInput.setPlainText("9\n11")
        w.calculateUsageButton.click()
        self.assertEqual(t.item(0, 5).text(), "10,00")
        w.choose_offer(b)
        self.assertEqual(w.measurementsInput.toPlainText(), "")
        self.assertEqual(w.usageCostValue.text(), "—")
        w.measurementsInput.setPlainText(",5\n1.5")
        w.calculateUsageButton.click()
        w.measurementsInput.setPlainText("2")
        w.calculateUsageButton.click()
        w.sort_offers(5)
        self.assertEqual([t.item(i, 5).text() for i in range(3)], ["2,00", "10,00", "—"])
        w.sort_offers(5)
        self.assertEqual([w.offer_id_at(i) for i in range(3)], [a, b, c])
        with patch("screens.prices_screen.QDesktopServices.openUrl", return_value=True) as launch:
            t.cellDoubleClicked.emit(1, 1)
            self.assertEqual(launch.call_args.args[0].toString(), "https://example.org/1")
        with patch("screens.prices_screen.QInputDialog.getText", return_value=("Средства", True)):
            w.rename_comparison()
        w.comparisonList.setCurrentRow(1)
        w.choose_offer(a)
        self.assertEqual(w.measurementsInput.toPlainText(), "9\n11")
        self.assertEqual(w.usageCostValue.text(), "10,00 ₽")
        w.comparisonList.setCurrentRow(0)
        w.refreshing_offer = w.offer_choices[a][1]
        w.apply_refreshed_price(ProductPage(Decimal(200), "https://example.org/0", "Гель", (Decimal(100), "мл")))
        self.assertEqual(t.item(0, 5).text(), "20,00")
        self.assertEqual(w.usageCostValue.text(), "20,00 ₽")
        w = self.reopen()
        self.assertEqual(w.selected_offer_id, a)
        self.assertEqual(w.usageCostValue.text(), "20,00 ₽")
        self.assertEqual(w.averageUsageValue.text(), "10 мл")
        self.assertEqual(w.fullUsesValue.text(), "10")
        self.assertEqual(w.offersTable.item(2, 5).text(), "20,00")
        w.forecastOfferSelector.setCurrentIndex(w.forecastOfferSelector.findData(b))
        self.assertEqual(w.measurementsInput.toPlainText(), "2")
        w.frequencyPeriod.setCurrentText("в месяц")
        w.frequencyInput.setValue(20)
        w.show_forecast(record=False)
        self.assertEqual(w.forecastTable.item(0, 3).text(), "40,00")
        w.choose_offer(c)
        self.assertEqual(w.usageCostValue.text(), "—")
        self.assertEqual(w.forecastTable.item(0, 3).text(), "—")

    def test_import_both_delimiters_and_cancel(self):
        w = self.w
        demo = list(w.workspace_state.comparisons[1].offers)
        path = self.path.with_suffix(".csv")
        for sep in (";", ","):
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=sep)
                writer.writerow(["Товар", "Магазин", "Упаковка", "Цена, ₽", "За 100 мл, ₽", "Примечание к цене"])
                writer.writerow(['Гель, "Яблоко"', "А; Б", ",5 мл", "1,25", "250,00", "Бонус,\nкарта"])
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), \
                    patch.object(w.presentation, "confirm_removal", return_value=False) as ask:
                before = list(w.offers)
                w.load_offers_csv()
                if before:
                    self.assertEqual(w.offers, before)
                    ask.assert_called_once_with("Загрузка CSV",
                                                "Заменить текущие предложения списка «Новое сравнение» данными из CSV-файла?", "")
                    ask.return_value = True
                    w.load_offers_csv()
                    self.assertNotEqual(w.offers[0].offer_id, before[0].offer_id)
                else:
                    ask.assert_not_called()
            offer, = w.offers
            self.assertEqual((offer.product, offer.store, offer.price_note), ('Гель, "Яблоко"', "А; Б", "Бонус,\nкарта"))
            self.assertEqual((offer.amount, offer.price), (Decimal(".5"), Decimal("1.25")))
            self.assertEqual(w.workspace_state.comparisons[1].offers, demo)
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
            w.save_offers_csv()
        self.assertTrue(path.read_text(encoding="utf-8-sig").startswith("Товар;Магазин;"))

    def test_bad_csv_never_prompts_or_replaces(self):
        w = self.w
        w.comparisonList.setCurrentRow(1)
        before = list(w.offers)
        path = self.path.with_suffix(".csv")
        header = "Товар;Магазин;Упаковка;Цена, ₽;За 100 мл, ₽\n"
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")), \
                patch.object(w.presentation, "confirm_removal") as ask, patch.object(QMessageBox, "warning") as warn:
            for data in ("", header, "Товар,Цена\nА,2", header + "А;Б;5 г;1;20", header + 'А;Б;"5 мл;1;20',
                         header + "А;Б;5 мл;1;20\nВ;Г;0 мл;2;3", header + "А;Б;5 мл;100001;20"):
                path.write_text(data, encoding="utf-8")
                warn.reset_mock()
                w.load_offers_csv()
                warn.assert_called_once()
                ask.assert_not_called()
                self.assertEqual(w.offers, before)

    def test_paste_and_invalid_refresh_preserve_values(self):
        w = self.w
        w.comparisonList.setCurrentRow(1)
        original = w.offers[0]
        w.choose_offer(original.offer_id)
        w.measurementsInput.setPlainText("5")
        w.check_usage()
        cost = w.offersTable.item(0, 5).text()
        clipboard = self.app.clipboard()
        clipboard.setText("4\n-9\n6")
        w.measurementsInput.selectAll()
        w.measurementsInput.paste()
        with patch.object(QMessageBox, "warning") as warning:
            w.check_usage()
            self.assertEqual(warning.call_args.args[2], "Введите значение от 0,01 до 100 000")
            self.assertEqual(w.measurementsInput.toPlainText(), "4\n-9\n6")
            self.assertEqual(w.usageCostValue.text(), "—")
            w.refreshing_offer = original
            w.apply_refreshed_price(ProductPage(Decimal("Infinity"), original.card_url, original.product,
                                                (original.amount, "мл")))
            self.assertIs(w.offers[0], original)
            self.assertEqual(w.offersTable.item(0, 5).text(), cost)
            self.assertEqual(w.packageInput.text(), "5000")
            w.storeInput.setText("Тест")
            w.offerUnit.setCurrentText("шт.")
            w.offerPackageInput.setText("1,2")
            w.offerPriceInput.setText("12")
            w.add_offer()
            self.assertEqual(warning.call_args.args[2], "Введите целое число от 1 до 10 000")
            self.assertEqual(w.offerPackageInput.text(), "1,2")
            self.assertEqual(w.offerPriceInput.text(), "12")
            self.assertEqual(w.comparisonList.count(), 2)

    def test_existing_workspace_is_not_seeded(self):
        path = self.path.with_name("old.json")
        workspace = LocalWorkspace(path)
        state = WorkspaceState()
        state.comparisons[0].name = "Мой список"
        workspace.save(state)
        self.assertEqual([c.name for c in workspace.load().comparisons], ["Мой список"])


class ValidationTests(unittest.TestCase):
    def test_decimal_and_piece_limits(self):
        for unit in ("мл", "г"):
            for value in ("0.01", ",5", "100000"):
                validate_usage("А", value, value, value, unit)
            for value in ("0", "0.001", "-1", "100000.01", "NaN", "inf", "1e2", "1,2.3", "текст"):
                with self.assertRaisesRegex(ValueError, "^Введите значение от 0,01 до 100 000$"):
                    read_package(value, "1", unit)
                with self.assertRaises(ValueError):
                    read_package("1", value, unit)
                with self.assertRaises(ValueError):
                    validate_usage("А", "100000", "1", f"1\n{value}\n1", unit)
        for value in ("1", "10000"):
            validate_usage("А", value, ",01", value, "шт.")
        for value in ("1.1", "10001", "0", "-1", "NaN"):
            with self.assertRaisesRegex(ValueError, "^Введите целое число от 1 до 10 000$"):
                validate_usage("А", "10000", "1", value, "шт.")
        with self.assertRaisesRegex(ValueError, "не должен превышать"):
            validate_usage("А", "10", "9", "2\n11", "г")
