import os
import unittest
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QTimer, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from main import HouseholdGoodsWindow
from core.product_rating import CustomerRating
from services.store_page import ProductPage
from core.workspace_state import LocalWorkspace, Offer


CARD_URL = "https://market.yandex.ru/card/gel/123456?do-waremd5=abc123"


@contextmanager
def open_window(path):
    window = HouseholdGoodsWindow(state_path=path)
    try:
        yield window
    finally:
        window.close()


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def new_comparison(self, window, name):
        with patch("screens.prices_screen.QInputDialog.getText", return_value=(name, True)):
            window.newComparisonButton.click()

    def offer_menu(self, window, row, command=None):
        table = window.offersTable
        actions = {}

        def choose(menu, _pos):
            items = {action.text(): action for action in menu.actions()}
            actions.update({name: action.isEnabled() for name, action in items.items()})
            return items[command] if actions.get(command) else None

        with patch("screens.prices_screen.QMenu.exec", new=choose):
            table.customContextMenuRequested.emit(table.visualItemRect(table.item(row, 1)).center())
        self.assertEqual(list(actions), ["Обновить цену", "Удалить предложение"])
        return actions

    def test_separate_comparisons_and_draft_survive_reopening(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            window = HouseholdGoodsWindow(state_path=path)
            self.new_comparison(window, "Гель для посуды")
            gel = ProductPage(Decimal("199.99"), CARD_URL, "Гель", (Decimal(500), "мл"), "Цена с Яндекс Пэй")
            window.apply_loaded_product("Маркет", gel)
            self.new_comparison(window, "Губки")
            sponges = ProductPage(Decimal(70), "", "Губки", (Decimal(5), "шт."))
            window.apply_loaded_product("Супермаркет", sponges)
            self.assertEqual(window.offersTable.rowCount(), 1)
            self.assertEqual(window.offerUnit.currentText(), "шт.")

            window.comparisonSelector.setCurrentText("Гель для посуды")
            self.assertEqual(window.offersTable.rowCount(), 1)
            self.assertEqual(window.offerUnit.currentText(), "мл")
            self.assertIn("Цена с Яндекс Пэй", window.offersTable.item(0, 6).text())
            window.productInput.setText("Гель")
            window.packageInput.setText("500")
            window.packagePriceInput.setText("199,99")
            window.measurementsInput.setPlainText("8,5\n9,5")
            window.frequencyPeriod.setCurrentText("в год")
            window.frequencyInput.setValue(180)
            window.close()

            restored = HouseholdGoodsWindow(state_path=path)
            try:
                self.assertEqual(restored.comparisonSelector.currentText(), "Гель для посуды")
                self.assertEqual(restored.offers[0].card_url, CARD_URL)
                self.assertEqual(restored.offers[0].price, Decimal("199.99"))
                self.assertEqual(restored.measurementsInput.toPlainText(), "8,5\n9,5")
                self.assertEqual((restored.frequencyPeriod.currentText(), restored.frequencyInput.value()), ("в год", 180))
                restored.comparisonSelector.setCurrentText("Губки")
                self.assertEqual((restored.offerUnit.currentText(), restored.offers[0].product), ("шт.", "Губки"))
                self.assertEqual(restored.offersTable.rowCount(), 1)
            finally:
                restored.close()

    def test_refresh_replaces_selected_price_and_refuses_changed_package(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        window.apply_loaded_product("Маркет", ProductPage(Decimal(260), CARD_URL, "Гель", (Decimal(500), "мл")))
        window.apply_loaded_product("Супермаркет", ProductPage(Decimal(230), "", "Гель", (Decimal(500), "мл")))
        self.assertFalse(self.offer_menu(window, 0)["Обновить цену"])
        with patch.object(window.price_loader, "load") as load:
            self.offer_menu(window, 1, "Обновить цену")
            load.assert_called_once_with(CARD_URL)
        window.price_loader.started.emit()
        self.assertFalse(window.comparisonSelector.isEnabled())
        self.assertFalse(any(self.offer_menu(window, 0).values()))
        window.price_loader.loaded.emit(
            "Маркет", ProductPage(Decimal(199), CARD_URL, "Гель", (Decimal(500), "мл"), "Цена с Яндекс Пэй"),
        )
        self.assertEqual(window.offersTable.rowCount(), 2)
        self.assertEqual(window.offersTable.item(0, 3).text(), "199,00")
        self.assertIn("Цена с Яндекс Пэй", window.offersTable.item(0, 6).text())
        self.assertEqual(window.selected_offer_index(), 0)
        self.assertEqual(window.bestPriceValue.text(), "39,80 ₽ / 100 мл")
        self.assertEqual(window.differenceValue.text(), "0,00 ₽")

        with patch.object(window.price_loader, "load"), patch("main.QMessageBox.warning") as warning:
            self.offer_menu(window, 0, "Обновить цену")
            window.price_loader.loaded.emit("Маркет", ProductPage(Decimal(80), CARD_URL, "Гель", (Decimal(250), "мл")))
            warning.assert_called_once()
        self.assertEqual(window.offers[0].price, Decimal(199))
        self.assertTrue(self.offer_menu(window, 0)["Обновить цену"])

    def test_offer_menu_after_sort_cancel_delete_and_reopen(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            with open_window(path) as window:
                window.show()
                table = window.offersTable
                for store, price in (("А", 100), ("Б", 150), ("В", 200)):
                    window.apply_loaded_product(store, ProductPage(Decimal(price), "", "Гель", (Decimal(500), "мл")))
                window.sort_offers(4)
                self.app.processEvents()
                table.selectRow(0)
                self.assertEqual(table.item(2, 1).text(), "А")
                with patch("screens.prices_screen.QMenu.exec") as popup:
                    empty = QPoint(5, table.viewport().height() - 2)
                    self.assertFalse(table.indexAt(empty).isValid())
                    table.customContextMenuRequested.emit(empty)
                    popup.assert_not_called()

                targets = []

                def answer(confirm):
                    dialog = self.app.activeModalWidget()
                    targets.append(dialog.deleteTarget.text())
                    (dialog.confirmDeleteButton if confirm else dialog.cancelDeleteButton).click()

                QTimer.singleShot(0, lambda: answer(False))
                self.offer_menu(window, 2, "Удалить предложение")
                self.assertEqual(table.selectionModel().selectedRows()[0].row(), 2)
                self.assertEqual(len(window.offers), 3)
                self.assertEqual(window.bestPriceValue.text(), "20,00 ₽ / 100 мл")
                table.selectRow(0)
                QTimer.singleShot(0, lambda: answer(True))
                self.offer_menu(window, 2, "Удалить предложение")
                self.assertEqual(targets, ["Гель · А\n500 мл · 100,00 ₽"] * 2)
                self.assertEqual(window.bestPriceValue.text(), "30,00 ₽ / 100 мл")
                self.assertEqual(window.bestStoreValue.text(), "Б")
                self.assertEqual(window.differenceValue.text(), "—")
                self.assertEqual(table.rowCount(), 2)
            with open_window(path) as restored:
                self.assertEqual([offer.store for offer in restored.offers], ["Б", "В"])

    def test_autosave_records_edits_before_the_window_is_closed(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            window = HouseholdGoodsWindow(state_path=path)
            try:
                self.new_comparison(window, "Fairy")
                window.apply_loaded_product("Магазин", ProductPage(Decimal(239), CARD_URL, "Fairy", (Decimal(900), "мл")))
                window.measurementsInput.setPlainText("8,5\n9,5")
                QTest.qWait(window.workspace_save_timer.interval() + 250)

                saved = LocalWorkspace(path).load()
                active = saved.comparisons[saved.active]
                self.assertEqual((active.name, active.offers[0].price), ("Fairy", Decimal(239)))
                self.assertEqual(saved.draft["measurements"], "8,5\n9,5")

                window.measurementsInput.setPlainText("9\n10")
                QTest.qWait(window.workspace_save_timer.interval() + 250)
                self.assertEqual(LocalWorkspace(path).load().draft["measurements"], "9\n10")
            finally:
                window.close()

    def test_refresh_fills_in_the_composition_without_replacing_manual_text(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        package = (Decimal(1000), "мл")
        window.apply_loaded_product("Ozon", ProductPage(Decimal(238), CARD_URL, "Гель", package))
        window.offersTable.selectRow(0)
        window.useOfferButton.click()

        with patch.object(window.price_loader, "load"):
            self.offer_menu(window, 0, "Обновить цену")
            window.price_loader.loaded.emit(
                "Ozon", ProductPage(Decimal(240), CARD_URL, "Гель", package, composition="Вода; экстракт алоэ"),
            )
            self.assertEqual(window.offers[0].composition, "Вода; экстракт алоэ")
            self.assertEqual(window.compositionTable.rowCount(), 2)

            window.compositionInput.setPlainText("Состав с этикетки")
            self.offer_menu(window, 0, "Обновить цену")
            window.price_loader.loaded.emit(
                "Ozon", ProductPage(Decimal(241), CARD_URL, "Гель", package, composition="Вода; отдушка"),
            )
            self.assertEqual(window.offers[0].composition, "Вода; отдушка")
            self.assertEqual(window.compositionInput.toPlainText(), "Состав с этикетки")

    def test_list_actions_keep_other_lists_and_respect_cancel(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        self.new_comparison(window, "Fairy")
        window.apply_loaded_product("Первый магазин", ProductPage(Decimal(239), CARD_URL, "Fairy", (Decimal(900), "мл")))
        self.new_comparison(window, "Губки")
        window.apply_loaded_product("Второй магазин", ProductPage(Decimal(80), "", "Губки", (Decimal(4), "шт.")))
        window.comparisonSelector.setCurrentText("Fairy")
        window.offersTable.selectRow(0)

        rename = window.manageComparisonButton.menu().actions()[0]
        with patch("screens.prices_screen.QInputDialog.getText", return_value=("  Fairy Лимон   ", True)):
            rename.trigger()
        self.assertEqual(window.comparisonSelector.currentText(), "Fairy Лимон")
        self.assertEqual(window.offers[0].store, "Первый магазин")
        self.assertEqual(window.selected_offer_index(), 0)
        with patch("screens.prices_screen.QInputDialog.getText", return_value=("губки", True)):
            rename.trigger()
        self.assertEqual(window.comparisonSelector.currentText(), "Fairy Лимон")

        QTimer.singleShot(0, lambda: QTest.keyClick(self.app.activeModalWidget(), Qt.Key.Key_Return))
        window.delete_comparison_action.trigger()
        self.assertEqual(window.comparisonSelector.count(), 4)
        QTimer.singleShot(0, lambda: self.app.activeModalWidget().confirmDeleteButton.click())
        window.delete_comparison_action.trigger()
        self.assertEqual(window.comparisonSelector.count(), 3)
        self.assertEqual(window.comparisonSelector.currentText(), "Губки")
        self.assertEqual((window.offerUnit.currentText(), window.offers[0].store), ("шт.", "Второй магазин"))

    def test_success_cost_uses_total_spent_on_trials(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        window.packageInput.setText("400")
        window.packagePriceInput.setText("80")
        window.measurementsInput.setPlainText("8\n12")
        window.testCountInput.setValue(10)
        window.successCountInput.setValue(8)
        self.assertEqual(window.effectivenessValue.text(), "80 %")
        self.assertEqual(window.successCostValue.text(), "2,50 ₽")
        self.assertTrue(window.effectivenessSheet.isHidden())
        window.open_history_record("Оценка эффективности", window.draft_values())
        self.assertFalse(window.effectivenessSheet.isHidden())
        self.assertTrue(window.testCountInput.isReadOnly())
        window.successCountInput.setValue(0)
        self.assertEqual(window.successCostValue.text(), "—")

    def test_price_headers_sort_numbers_and_double_click_uses_the_displayed_offer(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        for store, amount, price in (("Первый", 50, 99), ("Второй", 600, 300), ("Третий", 1000, 120)):
            window.apply_loaded_product(
                store, ProductPage(Decimal(price), CARD_URL + "#o" + str(amount), "Гель", (Decimal(amount), "мл")),
            )
        table = window.offersTable
        header = table.horizontalHeader()
        def order():
            return [table.item(row, 1).text() for row in range(table.rowCount())]
        self.assertEqual(order(), ["Третий", "Второй", "Первый"])
        header.sectionClicked.emit(2)
        self.assertEqual(order(), ["Первый", "Второй", "Третий"])
        header.sectionClicked.emit(3)
        self.assertEqual(order(), ["Первый", "Третий", "Второй"])
        header.sectionClicked.emit(3)
        self.assertEqual(order(), ["Второй", "Третий", "Первый"])
        with patch("screens.prices_screen.QDesktopServices.openUrl", return_value=True) as open_url:
            table.cellDoubleClicked.emit(0, 0)
            self.assertTrue(open_url.call_args.args[0].toString().endswith("#o600"))
        table.selectRow(0)
        window.useOfferButton.click()
        self.assertEqual(window.packageInput.text(), "600")

    def test_manual_unit_can_be_selected_with_existing_offers(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        first = window.comparison
        for unit in ("мл", "г", "шт."):
            self.assertTrue(window.offerUnit.isEnabled())
            window.offerUnit.setCurrentText(unit)
            window.storeInput.setText("Магазин")
            window.offerPackageInput.setText("2")
            window.offerPriceInput.setText("50")
            window.addOfferButton.click()
            self.assertEqual(window.comparison.unit, unit)
            self.assertEqual(window.offersTable.item(0, 2).text(), f"2 {unit}")
        self.assertEqual(len(window.workspace_state.comparisons), 4)
        self.assertEqual((first.unit, len(first.offers)), ("мл", 1))

    def test_selected_rating_is_restored_and_updated_with_the_offer(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            package = (Decimal(500), "мл")
            rating = CustomerRating(Decimal("4.89"), review_count=1234)
            with open_window(path) as window:
                window.apply_loaded_product("Магазин", ProductPage(Decimal(200), CARD_URL, "Гель", package, rating=rating))
                offer_id = window.offers[0].offer_id
                window.apply_loaded_product("Другой магазин", ProductPage(Decimal(230), "", "Гель", package))
                selector = window.characteristicsOfferSelector
                selector.setCurrentIndex(selector.findData(offer_id))
                self.assertEqual(window.customerRatingValue.text(), "4,89 из 5")
                self.assertEqual(window.customerRatingCount.text(), "Отзывов — 1 234")
                self.assertEqual(window.customerRatingPositive.text(), "")
                selector.setCurrentIndex(selector.findData(window.offers[1].offer_id))
                self.assertEqual(window.customerRatingSource.text(), "Нет данных об оценках")
                selector.setCurrentIndex(selector.findData(offer_id))

            with open_window(path) as window:
                self.assertEqual(window.customerRatingValue.text(), "4,89 из 5")
                self.assertEqual(window.offers[0].rating, rating)
                window.offersTable.selectRow(0)
                refreshed = CustomerRating(Decimal("4.8"), rating_count=100, star_counts=(1, 3, 4, 12, 80))
                with patch.object(window.price_loader, "load"):
                    self.offer_menu(window, 0, "Обновить цену")
                    window.price_loader.loaded.emit("Магазин", ProductPage(Decimal(205), CARD_URL, "Гель", package,
                                                                          rating=refreshed))
                self.assertEqual(window.customerRatingCount.text(), "Оценок — 100")
                self.assertEqual(window.customerRatingPositive.text(), "92 % оценок — 4 или 5 звёзд")

    def test_old_window_cannot_overwrite_newer_local_state(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            first, second = LocalWorkspace(path), LocalWorkspace(path)
            old, new = first.load(), second.load()
            new.draft["measurements"] = "9,5"
            second.save(new)
            old.draft["measurements"] = "5"
            with self.assertRaises(OSError):
                first.save(old)
            self.assertEqual(LocalWorkspace(path).load().draft["measurements"], "9,5")

    def test_user_unit_change_discards_quantities_and_restores_new_values(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            window = HouseholdGoodsWindow(state_path=path)
            window.packageInput.setText("500")
            window.measurementsInput.setPlainText("8,5\n9,5")
            window.packageUnit.setCurrentText("г")
            self.assertEqual(window.packageInput.text(), "")
            self.assertEqual(window.measurementsInput.toPlainText(), "")
            window.packageInput.setText("250")
            window.measurementsInput.setPlainText("10")
            window.close()

            restored = HouseholdGoodsWindow(state_path=path)
            self.addCleanup(restored.close)
            self.assertEqual(restored.packageUnit.currentText(), "г")
            self.assertEqual(restored.packageInput.text(), "250")
            self.assertEqual(restored.measurementsInput.toPlainText(), "10")

    def test_offer_transfers_quantity_when_unit_changes(self):
        window = HouseholdGoodsWindow()
        self.addCleanup(window.close)
        window.measurementsInput.setPlainText("9")
        product = ProductPage(Decimal(49), CARD_URL, "Губки", (Decimal(5), "шт."))
        window.apply_loaded_product("Магазин", product)
        window.offersTable.selectRow(0)
        window.useOfferButton.click()
        self.assertEqual(window.packageUnit.currentText(), "шт.")
        self.assertEqual(window.packageInput.text(), "5")
        self.assertEqual(window.measurementsInput.toPlainText(), "")

    def test_switching_stores_isolates_samples_and_keeps_price_condition_after_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            with open_window(path) as window:
                self.new_comparison(window, "Fairy Лимон")
                window.apply_loaded_product(
                    "Магнит", ProductPage(Decimal(279), "", "Fairy Лимон 900 мл", (Decimal(900), "мл")),
                )
                window.apply_loaded_product(
                    "Маркет", ProductPage(Decimal(219), CARD_URL, "Fairy / Средство Лимон, 900 мл",
                                          (Decimal(900), "мл"), "Цена с Яндекс Пэй"),
                )
                self.assertIn("Цена с Яндекс Пэй", window.bestPriceLabel.text())
                window.offersTable.selectRow(1)
                window.useOfferButton.click()
                window.measurementsInput.setPlainText("8\n10")
                window.testCountInput.setValue(10)
                window.successCountInput.setValue(8)
                window.offersTable.selectRow(0)
                window.useOfferButton.click()
                self.assertEqual(window.packagePriceInput.text(), "219")
                self.assertEqual(window.measurementsInput.toPlainText(), "")
                self.assertEqual((window.testCountInput.value(), window.successCountInput.value()), (0, 0))
                window.measurementsInput.setPlainText("9")
                self.assertIn("Цена с Яндекс Пэй", window.usagePriceNote.text())
                window.frequencyPeriod.setCurrentText("в месяц")
                window.frequencyInput.setValue(20)
                window.calculateForecastButton.click()
                self.assertIn("Цена с Яндекс Пэй", window.forecastProduct.text())
                self.assertEqual(window.forecastTable.item(0, 3).text(), "43,80")

            with open_window(path) as window:
                self.assertIn("Цена с Яндекс Пэй", window.usagePriceNote.text())
                self.assertEqual(window.measurementsInput.toPlainText(), "9")
                window.packagePriceInput.setText("225")
                self.assertEqual(window.usagePriceNote.text(), "")

                self.new_comparison(window, "Другой товар")
                window.apply_loaded_product(
                    "Магазин", ProductPage(Decimal(230), "", "Гель", (Decimal(700), "мл")),
                )
                window.offersTable.selectRow(0)
                window.useOfferButton.click()
                self.assertEqual(window.measurementsInput.toPlainText(), "")
                self.assertEqual(window.testCountInput.value(), 0)
                window.measurementsInput.setPlainText("15")

            with open_window(path) as window:
                self.assertEqual(window.measurementsInput.toPlainText(), "15")
                window.comparisonSelector.setCurrentText("Fairy Лимон")
                window.offersTable.selectRow(1)
                window.useOfferButton.click()
                self.assertEqual(window.measurementsInput.toPlainText(), "8\n10")
                self.assertEqual((window.testCountInput.value(), window.successCountInput.value()), (10, 8))
                self.assertEqual(window.usagePriceNote.text(), "")

    def test_legacy_draft_only_restores_samples_for_unique_matching_offer(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            workspace = LocalWorkspace(path)
            state = workspace.load()
            state.comparisons[0].offers = [
                Offer("Первый магазин", Decimal(900), Decimal(279), "Fairy Лимон"),
                Offer("Второй магазин", Decimal(900), Decimal(219), "Fairy / Лимон"),
            ]
            state.draft = {"product": "Fairy Лимон", "unit": "мл", "measurements": "8\n10"}
            workspace.save(state)

            with open_window(path) as window:
                window.offersTable.selectRow(0)
                window.useOfferButton.click()
                self.assertEqual(window.productInput.text(), "Fairy / Лимон")
                self.assertEqual(window.measurementsInput.toPlainText(), "")
                window.offersTable.selectRow(1)
                window.useOfferButton.click()
                self.assertEqual(window.measurementsInput.toPlainText(), "8\n10")

    def test_product_selectors_share_the_offer_without_mixing_measurements(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            with open_window(path) as window:
                self.assertIs(window.sectionStack.currentWidget(), window.pricesPage)
                self.assertEqual(window.sectionList.item(0).text(), "Цены")
                self.assertEqual(window.sectionList.item(1).text(), "Расход")
                self.new_comparison(window, "Гель Алоэ")
                window.apply_loaded_product(
                    "Маркет", ProductPage(Decimal(250), CARD_URL, "Гель 500 мл", (Decimal(500), "мл"),
                                         composition="Вода; анионные ПАВ 5-15%; Отдушка"),
                )
                gel_id = window.offers[0].offer_id
                window.sectionList.setCurrentRow(window.sectionStack.indexOf(window.usagePage))
                window.usageOfferSelector.setCurrentIndex(window.usageOfferSelector.findData(gel_id))
                window.measurementsInput.setPlainText("8\n10")

                self.new_comparison(window, "Губки")
                window.apply_loaded_product("Магазин", ProductPage(Decimal(70), "", "Губки", (Decimal(5), "шт.")))
                sponges_id = window.offers[0].offer_id
                window.sectionList.setCurrentRow(window.sectionStack.indexOf(window.forecastPage))
                window.forecastOfferSelector.setCurrentIndex(window.forecastOfferSelector.findData(sponges_id))
                self.assertIs(window.sectionStack.currentWidget(), window.forecastPage)
                self.assertEqual(window.packageUnit.currentText(), "шт.")
                self.assertEqual(window.measurementsInput.toPlainText(), "")
                window.measurementsInput.setPlainText("1")
                window.calculateForecastButton.click()
                self.assertIn("Губки", window.forecastProduct.text())

                window.sectionList.setCurrentRow(window.sectionStack.indexOf(window.characteristicsPage))
                window.characteristicsOfferSelector.setCurrentIndex(window.characteristicsOfferSelector.findData(gel_id))
                self.assertEqual(window.measurementsInput.toPlainText(), "8\n10")
                self.assertEqual(window.compositionTable.rowCount(), 3)
                self.assertEqual(window.compositionTable.item(1, 1).text(), "5-15%")
                self.assertEqual(window.usageOfferSelector.currentData(), gel_id)
                self.assertEqual(window.forecastOfferSelector.currentData(), gel_id)

            with open_window(path) as window:
                self.assertEqual(window.forecastOfferSelector.currentData(), gel_id)
                self.assertEqual(window.measurementsInput.toPlainText(), "8\n10")
                window.forecastOfferSelector.setCurrentIndex(window.forecastOfferSelector.findData(sponges_id))
                self.assertEqual(window.measurementsInput.toPlainText(), "1")

    def test_corrupt_workspace_is_backed_up_before_saving_new_draft(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            original = b'{"version": 1,'
            path.write_bytes(original)
            with patch("main.LOGGER.exception"):
                window = HouseholdGoodsWindow(state_path=path)
            self.assertIsNotNone(window.workspace_notice)
            window.productInput.setText("Новый черновик")
            window.close()
            backups = list(path.parent.glob("workspace.backup-*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), original)
            self.assertEqual(LocalWorkspace(path).load().draft["product"], "Новый черновик")
