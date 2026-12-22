import logging
import re
import sqlite3
from dataclasses import dataclass
from functools import partial
from html import escape

from PyQt6.QtCore import QCoreApplication, QDateTime, QEvent, QObject, QRunnable, QSignalBlocker, QThreadPool, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QHeaderView, QLabel, QLineEdit,
    QMenu, QTableWidgetItem, QVBoxLayout,
)
from PyQt6.QtGui import QKeySequence, QShortcut

from accounts.account_storage import RequestError
from accounts.account_files import FileAccountStorage
from gui.presentation import AuthDialog
from gui.theme import mark_error, set_role


LOGGER = logging.getLogger(__name__)
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class HistoryRow:
    date: str
    product: str
    action: str
    details: str
    entry_id: int | None = None
    snapshot: dict | None = None


class AccountJob(QRunnable):
    def __init__(self, request, finished, callback):
        super().__init__()
        self.request = request
        self.finished = finished
        self.callback = callback

    def run(self):
        error = ""
        try:
            status, data = self.request()
        except RequestError as failure:
            status, data, error = failure.status, {}, str(failure)
        except (OSError, sqlite3.Error):
            LOGGER.exception("Не удалось открыть локальные файлы аккаунта")
            status, data, error = 503, {}, "Локальные файлы недоступны. Проверьте доступ к папке data."
        except Exception:
            LOGGER.exception("Не удалось выполнить действие в личном кабинете")
            status, data, error = 500, {}, "Не удалось прочитать данные личного кабинета."
        self.finished.emit(self.callback, status, data, error)


class AccountController(QObject):
    result_ready = pyqtSignal(object, int, dict, str)

    def __init__(self, window, database_path):
        super().__init__(window)
        self.window = window
        self.storage = FileAccountStorage(database_path)
        self.jobs = QThreadPool(self)
        self.jobs.setMaxThreadCount(1)
        self.result_ready.connect(self.finish_request)
        self.token = None
        self.email = ''
        self.history_request = 0
        self.auth_generation = 0
        self.auth_dialog = None
        self.deleting = False
        self.account_rows = []
        self.csv_rows = None
        self.displayed_rows = []
        window.historyHint.setTextFormat(Qt.TextFormat.PlainText)
        window.openLoginButton.clicked.connect(lambda: self.open_auth('login'))
        window.openRegisterButton.clicked.connect(lambda: self.open_auth('register'))
        menu = QMenu(window.manageAccountButton)
        for title, kind in [('Сменить пароль', 'change'), ('Код восстановления', 'code'),
                            ('Удалить аккаунт', 'delete')]:
            menu.addAction(title).triggered.connect(lambda _checked=False, k=kind: self.open_auth(k))
        window.manageAccountButton.setMenu(menu)
        table = window.historyTable
        table.horizontalHeader().setStretchLastSection(False)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.verticalHeader().setMinimumSectionSize(40)
        table.setColumnWidth(0, 132)
        table.setColumnWidth(2, 144)
        table.itemSelectionChanged.connect(self.show_selected_record)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(self.show_history_menu)
        self.context_shortcuts = []
        for key in ('Shift+F10', 'Menu'):
            shortcut = QShortcut(QKeySequence(key), table)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda: self.show_history_menu(None))
            self.context_shortcuts.append(shortcut)
        self.empty_label = QLabel(table.viewport())
        self.empty_label.setWordWrap(True)
        self.empty_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        empty_layout = QVBoxLayout(table.viewport())
        empty_layout.setContentsMargins(12, 20, 12, 12)
        empty_layout.addWidget(self.empty_label)
        empty_layout.addStretch()
        window.historySearchInput.textChanged.connect(self.filter_history)
        window.connect_screen_action(window.copyHistoryButton.clicked, 'Личный кабинет', self.copy_selected_record)
        window.connect_screen_action(window.openHistoryButton.clicked, 'Личный кабинет', self.open_selected_record)
        self.show_session()

    def send(self, path, on_finished, *, data=None, token=None):
        request = partial(self.storage.request, path, data=data, token=token)
        self.jobs.start(AccountJob(request, self.result_ready, on_finished))

    def finish_pending_jobs(self):
        self.auth_generation += 1
        self.jobs.waitForDone()
        QCoreApplication.sendPostedEvents(self, QEvent.Type.MetaCall)
        self.jobs.waitForDone()
        QCoreApplication.sendPostedEvents(self, QEvent.Type.MetaCall)

    @pyqtSlot(object, int, dict, str)
    def finish_request(self, callback, status, data, error):
        self.window.run_screen_action('Личный кабинет', callback, status, data, error)

    def open_auth(self, kind):
        if bool(self.token) != (kind in ('change', 'code', 'delete')):
            return
        if self.auth_dialog is not None:
            self.email = self.auth_dialog.emailInput.text().strip()
            self.auth_dialog.reject()
        self.auth_generation += 1
        dialog = AuthDialog(kind, self.window)
        self.auth_dialog = dialog
        dialog.emailInput.setText(self.email)
        dialog.submitButton.clicked.connect(lambda: self.authenticate('/' + kind))
        if kind == 'login':
            dialog.forgotButton.clicked.connect(lambda: self.open_auth('recover'))
        dialog.switchAuthButton.clicked.connect(lambda: self.open_auth('register' if kind == 'login' else 'login'))
        dialog.finished.connect(lambda _result, d=dialog: self.auth_closed(d))
        dialog.open()

    def auth_closed(self, dialog):
        if dialog is self.auth_dialog:
            self.auth_generation += 1
            self.auth_dialog = None
        for field in dialog.secret_fields:
            field.clear()
        dialog.deleteLater()

    def authenticate(self, path):
        dialog = self.auth_dialog
        if dialog is None or not dialog.submitButton.isEnabled():
            return
        email = dialog.emailInput.text().strip()
        password = dialog.passwordInput.text()
        for field in [dialog.emailInput, *dialog.secret_fields]:
            mark_error(field, False)
        if not email or not password:
            dialog.set_error('Введите почту и пароль.')
            mark_error(dialog.emailInput, not email)
            mark_error(dialog.passwordInput, not password)
            return
        if dialog.extraInput and not dialog.extraInput.text():
            dialog.set_error('Введите код восстановления.' if dialog.kind == 'recover' else 'Введите текущий пароль.')
            mark_error(dialog.extraInput, True)
            dialog.extraInput.setFocus()
            return
        if dialog.confirm_password and password != dialog.passwordConfirmInput.text():
            dialog.set_error('Пароли не совпадают.')
            mark_error(dialog.passwordConfirmInput, True)
            dialog.passwordConfirmInput.setFocus()
            return
        generation = self.auth_generation
        self.email = email
        dialog.set_busy(True)
        dialog.accountStatus.setText('Проверяю локальный аккаунт…')
        data = {'email': email, 'password': password}
        if dialog.extraInput:
            data['code' if dialog.kind == 'recover' else 'current'] = dialog.extraInput.text()
        if dialog.kind in ('login', 'register'):
            self.send(path, partial(self.finish_authentication, generation, dialog), data=data)
        else:
            self.send(path, partial(self.finish_management, generation, dialog), data=data, token=self.token)

    def finish_management(self, generation, dialog, status, data, error):
        if generation != self.auth_generation or dialog is not self.auth_dialog:
            return
        dialog.set_busy(False)
        if status == 401:
            dialog.reject()
            self.end_expired_session()
            return
        if error:
            dialog.set_error(error)
            return
        kind = dialog.kind
        dialog.accept()
        if kind == 'code':
            self.show_recovery_code(data['code'])
            return
        self.token = None
        self.history_request += 1
        if kind == 'delete':
            self.email = ''
        self.show_session()
        if kind == 'delete':
            self.window.statusBar().showMessage('Аккаунт и история удалены.', 6000)
        else:
            self.open_auth('login')
            self.auth_dialog.accountStatus.setText('Пароль изменён. Войдите и получите новый код восстановления.')

    def show_recovery_code(self, code):
        dialog = QDialog(self.window)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle('Код восстановления')
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        hint = QLabel('Сохраните одноразовый код. Повторно посмотреть его нельзя.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        field = QLineEdit(code)
        field.setReadOnly(True)
        field.setAccessibleName('Код восстановления')
        field.setMinimumWidth(max(330, field.fontMetrics().horizontalAdvance(code) + 40))
        layout.addWidget(field)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        copy_button = buttons.addButton('Скопировать код', QDialogButtonBox.ButtonRole.ActionRole)
        set_role(copy_button, 'primary')

        def copy_code():
            clipboard = QApplication.clipboard()
            clipboard.setText(code)
            copy_button.setText('Скопировано' if clipboard.text() == code else 'Повторить копирование')

        copy_button.clicked.connect(copy_code)
        layout.addWidget(buttons)
        dialog.open()
        field.setFocus()
        field.selectAll()

    def finish_authentication(self, generation, dialog, _status, data, error):
        token = data.get('token')
        if generation != self.auth_generation or dialog is not self.auth_dialog:
            if isinstance(token, str) and TOKEN_PATTERN.fullmatch(token):
                self.send('/logout', lambda *_: None, data={}, token=token)
            return
        dialog.set_busy(False)
        email = data.get('email')
        if error or not isinstance(token, str) or (not TOKEN_PATTERN.fullmatch(token)) or (not isinstance(email, str)):
            dialog.set_error(error or 'Получены некорректные данные аккаунта.')
            return
        self.token = token
        self.email = email
        if dialog.kind == 'register':
            self.window.statusBar().showMessage('Получите код восстановления в меню «Управление аккаунтом».', 12000)
        dialog.accept()
        self.show_session()
        self.refresh_history()

    def sign_in_or_out(self):
        if not self.token:
            self.open_auth('login')
            return
        token = self.token
        self.token = None
        self.history_request += 1
        self.show_session()
        self.send('/logout', self.finish_logout, data={}, token=token)

    def finish_logout(self, _status, _data, error):
        self.window.statusBar().showMessage('Сеанс закрыт в приложении. Не удалось обновить файл сеансов.' if error else 'Вы вышли из аккаунта.', 6000)

    def show_session(self):
        window = self.window
        signed = self.token is not None
        window.accountStateStack.setCurrentIndex(1 if signed else 0)
        window.manageAccountButton.setVisible(signed)
        window.accountButton.set_signed_in(signed)
        window.presentation.account_menu.menu.close()
        window.presentation.account_menu.timer.stop()
        self.account_rows = []
        self.csv_rows = None
        window.historySearchInput.clear()
        self.display_history([])
        self.set_history_hint('')

    def end_expired_session(self):
        self.token = None
        self.show_session()
        self.window.statusBar().showMessage('Сеанс завершён. Войдите снова.', 6000)

    def set_history_hint(self, text):
        self.window.historyHint.setText(text)
        self.window.historyHint.setVisible(bool(text))

    def refresh_history(self, *, announce=False):
        token = self.token
        if not token or self.csv_rows is not None:
            return
        self.history_request += 1
        request_number = self.history_request
        self.set_history_hint("Загружаю историю…")

        def display(status, data, error):
            if token != self.token or request_number != self.history_request:
                return
            if status == 401:
                self.end_expired_session()
            elif error:
                if self.csv_rows is None:
                    self.set_history_hint(error)
            else:
                self.show_history(data.get("entries"))
                if announce and self.csv_rows is None:
                    self.set_history_hint(f"История обновлена. Записей — {len(self.account_rows)}.")
                    if self.account_rows:
                        self.window.historyTable.selectRow(0)

        self.send("/history", display, token=token)

    def show_history(self, entries):
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            if self.csv_rows is None:
                self.set_history_hint("История имеет неизвестный формат.")
            return

        rows = []
        for entry in entries:
            created_at = QDateTime.fromString(str(entry.get("created_at", "")), Qt.DateFormat.ISODate)
            date = created_at.toLocalTime().toString("dd.MM.yyyy HH:mm") if created_at.isValid() else "—"
            product = str(entry.get("product", "—"))
            action = str(entry.get("action", "—"))
            details = str(entry.get("details", ""))
            entry_id = entry.get("id")
            snapshot = entry.get("snapshot")
            rows.append(HistoryRow(
                date, product, action, details,
                entry_id if type(entry_id) is int else None,
                snapshot if isinstance(snapshot, dict) else None,
            ))
        self.account_rows = rows
        if self.csv_rows is None:
            self.display_history(rows)
            self.set_history_hint("")

    def display_history(self, rows):
        table = self.window.historyTable
        previous = self.selected_record()
        self.displayed_rows = rows
        with QSignalBlocker(table):
            table.clearSelection()
            table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                for column, text in enumerate((row.date, row.product, row.action)):
                    item = QTableWidgetItem(text)
                    preview = row.details if column == 2 and row.details else text
                    if column == 2 and len(preview) > 200:
                        preview = preview[:199] + "…"
                    item.setToolTip("<qt>" + escape(preview).replace("\n", "<br>") + "</qt>")
                    if column == 2:
                        item.setData(Qt.ItemDataRole.UserRole, row.details)
                    table.setItem(index, column, item)
                if previous and (row == previous or row.entry_id is not None and row.entry_id == previous.entry_id):
                    table.selectRow(index)
        self.filter_history()
        table.resizeRowsToContents()

    def selected_record(self):
        selected = self.window.historyTable.selectionModel().selectedRows()
        if selected:
            index = selected[0].row()
            if 0 <= index < len(self.displayed_rows) and not self.window.historyTable.isRowHidden(index):
                return self.displayed_rows[index]
        return None

    def filter_history(self):
        table = self.window.historyTable
        query = self.window.historySearchInput.text().strip().casefold()
        matching = 0
        with QSignalBlocker(table):
            for index, row in enumerate(self.displayed_rows):
                match = query in " ".join((row.date, row.product, row.action, row.details)).casefold()
                matching += match
                table.setRowHidden(index, not match)
            if self.selected_record() is None:
                table.clearSelection()
        self.window.historyDetails.setPlaceholderText(
            "По этому запросу ничего не найдено." if query and not matching
            else "Выберите запись, чтобы увидеть подробности"
        )
        self.empty_label.setText('По этому запросу ничего не найдено.' if query and not matching else 'История действий пока пуста\nЗдесь будут отображаться выполненные расчёты и другие сохранённые действия')
        self.empty_label.setVisible(not matching)
        self.show_selected_record()

    def show_selected_record(self):
        window = self.window
        row = self.selected_record()
        if row is None:
            window.historyDetails.clear()
            window.copyHistoryButton.setEnabled(False)
            window.openHistoryButton.setEnabled(False)
            window.presentation.show_record(None)
            return

        details = row.details or "В записи сохранились дата, товар и действие."
        window.historyDetails.setPlainText(f"{row.action} — {row.date}\n{row.product}\n\n{details}")
        window.presentation.show_record(row)
        window.copyHistoryButton.setEnabled(True)
        can_open = window.can_open_history_record(row.action, row.snapshot)
        window.openHistoryButton.setEnabled(can_open)
        window.openHistoryButton.setToolTip(
            "Открыть экран с сохранёнными параметрами" if can_open else "Для этой записи сохранены только подробности"
        )

    def copy_selected_record(self):
        if self.selected_record() is not None:
            QApplication.clipboard().setText(self.window.historyDetails.toPlainText())
            self.window.statusBar().showMessage("Запись скопирована.", 3000)

    def open_selected_record(self):
        row = self.selected_record()
        if row is not None:
            self.window.open_history_record(row.action, row.snapshot)

    def show_csv_history(self, rows):
        self.csv_rows = [HistoryRow(*row) for row in rows]
        self.display_history(self.csv_rows)
        self.set_history_hint(
            f"История из CSV: {len(rows)} записей. Для возврата нажмите «История аккаунта»."
        )

    def restore_history(self):
        self.csv_rows = None
        self.window.historySearchInput.clear()
        self.display_history(self.account_rows)
        if not self.token:
            self.set_history_hint("Войдите в аккаунт, чтобы открыть историю.")
            return
        self.refresh_history(announce=True)

    def record(self, action, product, details, *, snapshot=None):
        token = self.token
        if not token:
            return
        payload = {"action": action, "product": product.strip() or "Без названия", "details": details}
        if snapshot is not None:
            payload["snapshot"] = snapshot

        def saved(status, _data, error):
            if token != self.token:
                return
            if status == 401:
                self.end_expired_session()
                self.window.statusBar().showMessage("Сеанс завершён. Войдите снова, чтобы сохранять историю.", 8000)
            elif error:
                self.window.statusBar().showMessage(f"Не удалось сохранить действие. {error}", 8000)
            elif self.window.sectionStack.currentWidget() is self.window.accountPage:
                self.refresh_history()

        self.send("/history", saved, data=payload, token=token)

    def show_history_menu(self, pos):
        table = self.window.historyTable
        index = table.currentIndex() if pos is None else table.indexAt(pos)
        if not index.isValid() or table.isRowHidden(index.row()):
            return
        record = self.displayed_rows[index.row()]
        table.selectRow(index.row())
        menu = QMenu(table)
        action = menu.addAction('Удалить запись')
        action.setEnabled(bool(self.token) and self.csv_rows is None and (record.entry_id is not None) and (not self.deleting))
        if self.csv_rows is not None:
            menu.setToolTipsVisible(True)
            action.setToolTip('Удаление доступно в истории аккаунта')
        action.triggered.connect(lambda: self.confirm_delete(record))
        point = table.visualRect(index).center() if pos is None else pos
        menu.exec(table.viewport().mapToGlobal(point))

    def confirm_delete(self, record):
        if not self.token or self.csv_rows is not None or record.entry_id is None or self.deleting:
            return
        dialog = self.window.presentation.deletion_dialog(f'{record.product} · {record.action}\n{record.date}')
        token = self.token
        dialog.accepted.connect(lambda: self.delete_record(record.entry_id, token))
        dialog.open()

    def delete_record(self, entry_id, token):
        if self.deleting or token != self.token:
            return
        self.deleting = True
        self.set_history_hint('Удаляю запись…')

        def deleted(status, _data, error):
            self.deleting = False
            if token != self.token:
                return
            if status == 401:
                self.end_expired_session()
            elif error:
                self.set_history_hint('Не удалось удалить запись. ' + error)
            else:
                self.refresh_history()
                self.window.statusBar().showMessage('Запись удалена.', 3000)
        self.send('/history/delete', deleted, data={'entry_id': entry_id}, token=token)
