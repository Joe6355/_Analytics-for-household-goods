"""Qt presentation helpers. Calculations and saved snapshots stay in their modules."""
from fractions import Fraction
from html import escape
from PyQt6 import uic
from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QSignalBlocker, QTimer
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QButtonGroup,
    QDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from PyQt6.QtWidgets import QToolButton, QWidget
from core.calculations import format_number
from gui.theme import COLORS, ROOT, apply_theme, mark_error, set_role
HINT_ROLE = int(Qt.ItemDataRole.UserRole) + 1

class ComparisonDelegate(QStyledItemDelegate):

    def sizeHint(self, option, index):
        width = max(100, self.parent().viewport().width() - 24)
        font = QFont(option.font)
        font.setWeight(QFont.Weight.Medium)
        rect = QFontMetrics(font).boundingRect(QRect(0, 0, width, 1000), Qt.TextFlag.TextWordWrap, index.data() or '')
        return QSize(width, max(56, rect.height() + 31))

    def paint(self, painter, option, index):
        painter.save()
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.fillRect(r, QColor(COLORS['selected' if selected else 'hover' if hover else 'side']))
        if selected:
            painter.fillRect(QRect(r.left(), r.top() + 7, 3, r.height() - 14), QColor(COLORS['action']))
        font = QFont(option.font)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(COLORS['ink']))
        painter.drawText(r.adjusted(10, 6, -10, -21), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, index.data() or '')
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(COLORS['muted']))
        painter.drawText(r.adjusted(10, r.height() - 22, -10, -5), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, index.data(HINT_ROLE) or '')
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setPen(QColor(COLORS['focus']))
            painter.drawRect(r.adjusted(1, 1, -2, -2))
        painter.restore()

class OfferDelegate(QStyledItemDelegate):

    @staticmethod
    def wrap_mode(text, metrics, width):
        if any(metrics.horizontalAdvance(word) > width for word in text.split()):
            return Qt.TextFlag.TextWrapAnywhere
        return Qt.TextFlag.TextWordWrap

    def sizeHint(self, option, index):
        width = max(40, self.parent().columnWidth(index.column()) - 16)
        fm = QFontMetrics(index.data(Qt.ItemDataRole.FontRole) or option.font)
        text = index.data() or ''
        height = fm.boundingRect(QRect(0, 0, width - 1, 10000), self.wrap_mode(text, fm, width - 1), text).height()
        return QSize(width + 16, max(48, height + 16 + (15 if index.data(HINT_ROLE) else 0)))

    def paint(self, painter, option, index):
        hint = index.data(HINT_ROLE)
        if not hint:
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            text = opt.text
            opt.text = ''
            self.parent().style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, self.parent())
            painter.save()
            painter.setFont(opt.font)
            painter.setPen(QColor(COLORS['ink']))
            painter.drawText(option.rect.adjusted(8, 6, -8, -6), opt.displayAlignment | self.wrap_mode(text, painter.fontMetrics(), option.rect.width() - 16), text)
            painter.restore()
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ''
        if index.column() == 4:
            opt.state &= ~QStyle.StateFlag.State_Selected
            opt.backgroundBrush = QColor(COLORS['bestBg'])
        self.parent().style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, self.parent())
        painter.save()
        painter.setFont(opt.font)
        painter.setPen(QColor(COLORS['best'] if index.column() == 4 else COLORS['ink']))
        alignment = Qt.AlignmentFlag.AlignRight if index.column() == 4 else Qt.AlignmentFlag.AlignLeft
        painter.drawText(option.rect.adjusted(8, 4, -8, -18), alignment | Qt.AlignmentFlag.AlignVCenter | self.wrap_mode(text, painter.fontMetrics(), option.rect.width() - 16), text)
        font = QFont(opt.font)
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(COLORS['best'] if index.column() == 4 else COLORS['action']))
        painter.drawText(option.rect.adjusted(8, option.rect.height() - 19, -8, -4), alignment | Qt.AlignmentFlag.AlignVCenter, hint)
        painter.restore()

class WrappedTableDelegate(QStyledItemDelegate):

    def __init__(self, parent, minimum=40):
        super().__init__(parent)
        self.minimum = minimum

    def sizeHint(self, option, index):
        width = max(40, self.parent().columnWidth(index.column()) - 20)
        rect = QFontMetrics(option.font).boundingRect(QRect(0, 0, width, 10000), Qt.TextFlag.TextWordWrap, index.data() or '')
        return QSize(width + 20, max(self.minimum, rect.height() + 16))

class CompositionDelegate(OfferDelegate):

    @staticmethod
    def mark_layout(base_font, mark, width):
        font = QFont(base_font)
        font.setPixelSize(11)
        height = QFontMetrics(font).boundingRect(QRect(0, 0, width, 1000), Qt.TextFlag.TextWordWrap, mark).height()
        return font, height

    def sizeHint(self, option, index):
        if index.column() != 3 or not index.data(HINT_ROLE):
            return super().sizeHint(option, index)
        note = (index.data() or '').split('\n', 1)[-1]
        width = max(40, self.parent().columnWidth(3) - 20)
        height = QFontMetrics(option.font).boundingRect(QRect(0, 0, width, 10000), Qt.TextFlag.TextWordWrap, note).height()
        _, mark_height = self.mark_layout(option.font, index.data(HINT_ROLE)[0], width)
        return QSize(width + 20, height + mark_height + 21)

    def paint(self, painter, option, index):
        metadata = index.data(HINT_ROLE)
        if index.column() != 3 or not metadata:
            super().paint(painter, option, index)
            return
        mark, category = metadata
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ''
        opt.state &= ~QStyle.StateFlag.State_Selected
        self.parent().style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, self.parent())
        painter.save()
        font, mark_height = self.mark_layout(option.font, mark, option.rect.width() - 16)
        painter.setFont(font)
        painter.setPen(QColor(COLORS['best' if category == 'attention' else 'error' if category == 'label' else 'muted']))
        painter.drawText(option.rect.adjusted(8, 6, -8, -6), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, mark)
        painter.setFont(option.font)
        painter.setPen(QColor(COLORS['ink']))
        painter.drawText(option.rect.adjusted(8, 10 + mark_height, -8, -6), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, (index.data() or '').split('\n', 1)[-1])
        painter.restore()

class SavedValuesTable(QTableWidget):

    def __init__(self, rows, parent):
        super().__init__(len(rows), 2, parent)
        self.setObjectName('savedValuesTable')
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setMinimumSectionSize(32)
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.setItem(i, j, item)
        self.setWordWrap(True)
        self.setItemDelegate(WrappedTableDelegate(self, 32))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setColumnWidth(0, max(96, round(self.viewport().width() * 0.43)))
        self.resizeRowsToContents()
        height = sum((self.rowHeight(i) for i in range(self.rowCount()))) + 2 * self.frameWidth()
        if height != self.height():
            self.setFixedHeight(height)

class ModalScrim(QWidget):
    """The approved 13% dimming layer, sized from the parent rather than pixels."""

    def __init__(self, parent, dialog):
        super().__init__(parent)
        self.dialog = dialog
        self.setObjectName('modalScrim')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        parent.installEventFilter(self)
        dialog.installEventFilter(self)
        dialog.finished.connect(lambda _result: self.close())
        self.hide()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        elif watched is self.dialog:
            if event.type() == QEvent.Type.Show:
                self.setGeometry(self.parentWidget().rect())
                self.show()
                self.raise_()
            elif event.type() == QEvent.Type.Hide:
                self.hide()
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        painter = QPainter(self)
        color = QColor(COLORS['ink'])
        color.setAlphaF(.13)
        painter.fillRect(event.rect(), color)
        painter.end()


class AuthDialog(QDialog):

    def __init__(self, kind, parent):
        super().__init__(parent)
        self.kind = kind
        self.confirm_password = kind in ('register', 'change', 'recover')
        template = 'register.ui' if self.confirm_password else 'login.ui'
        uic.loadUi(str(ROOT / 'ui' / template), self)
        self.submitButton = self.registerButton if self.confirm_password else self.signInButton
        self.extraInput = None
        if kind in ('change', 'recover', 'code', 'delete'):
            self.setup_management(kind)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.scrim = ModalScrim(parent, self)
        self.closeDialogButton.setFixedSize(28, 28)
        self.closeDialogButton.setIcon(QIcon(str(ROOT / 'assets/icons/close.svg')))
        self.closeDialogButton.setAccessibleName('Закрыть окно')
        self.closeDialogButton.clicked.connect(self.reject)
        self.password_actions = []
        self.secret_fields = [self.passwordInput]
        if self.confirm_password:
            self.secret_fields.append(self.passwordConfirmInput)
        if self.extraInput:
            self.secret_fields.append(self.extraInput)
        for field in self.secret_fields:
            field.setProperty("secret", True)
            action = field.addAction(QIcon(str(ROOT / 'assets/icons/eye.svg')), QLineEdit.ActionPosition.TrailingPosition)
            action.setText('Показать пароль')
            action.setToolTip('Показать пароль')
            action.triggered.connect(lambda _checked=False, f=field, a=action: self.toggle_password(f, a))
            for icon_button in field.findChildren(QToolButton):
                icon_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                icon_button.setAccessibleName(action.text())
            self.password_actions.append(action)
        self.submitButton.setDefault(True)
        self.accountStatus.setWordWrap(True)
        self.accountStatus.setMinimumHeight(max(30, self.accountStatus.minimumHeight()))
        if self.emailInput.isReadOnly():
            (self.extraInput or self.passwordInput).setFocus()
        else:
            self.emailInput.setFocus()

    def setup_management(self, kind):
        title, action, hint = {
            'change': ('Смена пароля', 'Сменить пароль', 'От 15 до 128 символов. Все сеансы завершатся, старый код восстановления перестанет действовать.'),
            'recover': ('Восстановление пароля', 'Сохранить пароль', 'Нужен код, заранее полученный в личном кабинете. Новый пароль — от 15 до 128 символов.'),
            'code': ('Код восстановления', 'Получить код', 'Сохраните код отдельно. После выдачи нового кода предыдущий перестанет действовать.'),
            'delete': ('Удаление аккаунта', 'Удалить навсегда', 'Аккаунт и его история будут удалены безвозвратно. Общий черновик и экспортированные файлы сохранятся.'),
        }[kind]
        self.setWindowTitle(title)
        self.signInTitle.setText(title)
        self.submitButton.setText(action)
        self.accountStatus.setText(hint)
        self.accountStatus.setMinimumHeight(54)
        self.emailInput.setReadOnly(kind != 'recover')
        if self.confirm_password:
            self.setFixedHeight(498 if kind == 'recover' else 462)
            self.passwordLabel.setText('Новый пароль')
            self.passwordConfirmLabel.setText('Повторите новый пароль')
            label = QLabel('Код восстановления' if kind == 'recover' else 'Текущий пароль')
            self.extraInput = QLineEdit()
            self.extraInput.setObjectName('extraInput')
            self.extraInput.setEchoMode(QLineEdit.EchoMode.Password)
            label.setBuddy(self.extraInput)
            self.extraInput.setAccessibleName(label.text())
            field = QWidget()
            layout = QVBoxLayout(field)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(6)
            layout.addWidget(label)
            layout.addWidget(self.extraInput)
            self.dialogLayout.insertWidget(2, field)
            self.setTabOrder(self.emailInput, self.extraInput)
            self.setTabOrder(self.extraInput, self.passwordInput)
            self.authSwitch.setVisible(kind == 'recover')
            if kind == 'recover':
                self.alreadyRegisteredLabel.setText('Вспомнили пароль?')
        else:
            self.setFixedHeight(334)
            self.passwordLabel.setText('Текущий пароль')
            self.forgotButton.hide()
            self.orRow.hide()
            self.switchAuthButton.hide()
            if kind == 'delete':
                set_role(self.submitButton, 'danger')

    def toggle_password(self, field, action):
        visible = field.echoMode() == QLineEdit.EchoMode.Password
        field.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        action.setIcon(QIcon(str(ROOT / 'assets/icons' / ('eye-off.svg' if visible else 'eye.svg'))))
        action.setText('Скрыть пароль' if visible else 'Показать пароль')
        action.setToolTip(action.text())
        for icon_button in field.findChildren(QToolButton):
            icon_button.setAccessibleName(action.text())

    def set_busy(self, busy):
        if busy:
            mark_error(self.accountStatus, False)
        if self.kind == 'login':
            self.forgotButton.setEnabled(not busy)
        for w in [self.emailInput, self.submitButton, self.switchAuthButton, *self.secret_fields]:
            w.setEnabled(not busy)
        for action in self.password_actions:
            action.setEnabled(not busy)

    def reject(self):
        if self.kind in ('login', 'register') or self.submitButton.isEnabled():
            super().reject()

    def set_error(self, message):
        self.accountStatus.setText(message)
        mark_error(self.accountStatus, True)

    def showEvent(self, event):
        self.move(self.parentWidget().mapToGlobal(self.parentWidget().rect().center()) - self.rect().center())
        super().showEvent(event)

class AccountMenu(QObject):

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.button = window.accountButton
        self.menu = QMenu(window)
        self.menu.setObjectName('accountMenu')
        self.menu.setMinimumWidth(208)
        for label, kind in (('Сменить пароль', 'change'), ('Код восстановления', 'code'),
                            ('Удалить аккаунт', 'delete')):
            action = self.menu.addAction(label)
            action.triggered.connect(
                lambda _checked=False, k=kind: window.run_screen_action('Личный кабинет', window.account.open_auth, k)
            )
        action = self.menu.addAction('Выйти из аккаунта')
        action.triggered.connect(lambda: window.run_screen_action('Личный кабинет', window.account.sign_in_or_out))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.close_if_outside)
        self.button.installEventFilter(self)
        self.menu.installEventFilter(self)
        self.button.clicked.connect(lambda: self.open_menu(keyboard=True))

    def open_menu(self, keyboard=False):
        if not self.button.isEnabled():
            return
        self.timer.stop()
        width = max(208, self.menu.sizeHint().width())
        self.menu.popup(self.button.mapToGlobal(QPoint(self.button.width() - width, self.button.height() + 2)))
        if keyboard:
            self.menu.setActiveAction(self.menu.actions()[0])

    def close_if_outside(self):
        br = QRect(self.button.mapToGlobal(QPoint(0, 0)), self.button.size())
        if self.menu.isVisible() and (not br.united(self.menu.frameGeometry()).contains(QCursor.pos())):
            self.menu.close()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Enter:
            self.timer.stop()
            if watched is self.button:
                self.open_menu()
        elif event.type() == QEvent.Type.Leave:
            self.timer.start()
        return super().eventFilter(watched, event)

def saved_groups(details):
    """View-only parsing. Unknown text is retained in full; raw copy is separate."""
    result = []
    for block in details.split('\n\n'):
        rows = []
        for line in block.splitlines():
            if ' — ' in line:
                rows.append(line.split(' — ', 1))
            elif line.startswith('Упаковки хватит '):
                rows.append(['Упаковки хватит', line.removeprefix('Упаковки хватит ')])
            elif line.startswith('Замеры ('):
                rows.append([line, ''])
            elif rows:
                rows[-1][1] += ('\n' if rows[-1][1] else '') + line
            else:
                rows.append(['Сохранённые сведения', line])
        for pair in rows:
            if pair[0].startswith('Замеры ('):
                pair[1] = pair[1].replace('\n', '; ')
        if rows:
            result.append(rows)
    return result

class Presentation(QObject):

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.table_resize_pending = False
        apply_theme(window)
        window.setWindowIcon(QIcon(str(ROOT / "assets/icons/household.ico")))
        self.nav = QButtonGroup(window)
        self.nav.setExclusive(True)
        for i, name in enumerate(['Prices', 'Usage', 'Forecast', 'Characteristics', 'Account']):
            button = getattr(window, 'nav' + name + 'Button')
            self.nav.addButton(button, i)
            button.clicked.connect(lambda _checked=False, index=i: window.sectionList.setCurrentRow(index))
        self.nav.button(0).setChecked(True)
        window.sectionStack.currentChanged.connect(lambda index: self.nav.button(index).setChecked(True))
        window.manualOfferToggle.setCheckable(True)
        window.manualOfferToggle.toggled.connect(window.manualOfferPanel.setVisible)
        window.comparisonList.setItemDelegate(ComparisonDelegate(window.comparisonList))
        window.comparisonList.setMouseTracking(True)
        window.comparisonList.setWordWrap(True)
        window.comparisonList.currentRowChanged.connect(lambda i: window.comparisonSelector.setCurrentIndex(i) if i >= 0 else None)
        window.comparisonList.customContextMenuRequested.connect(self.comparison_menu)
        self.comparison_shortcuts = []
        for key in ['Menu', 'Shift+F10']:
            shortcut = QShortcut(QKeySequence(key), window.comparisonList)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda: self.comparison_menu(None))
            self.comparison_shortcuts.append(shortcut)
        window.comparisonList.setToolTip('Нажмите правую кнопку мыши, чтобы переименовать или удалить список.')
        window.newComparisonButton.setToolTip('Новое сравнение')
        window.newComparisonButton.setAccessibleName('Новое сравнение')
        window.offersTable.setItemDelegate(OfferDelegate(window.offersTable))
        window.offersTable.setMouseTracking(True)
        self.offer_hint = QLabel(
            '<b>Добавьте первое предложение</b><br>'
            'Вставьте ссылку на товар или добавьте его вручную.',
            window.offersTable.viewport(),
        )
        hint_layout = QVBoxLayout(window.offersTable.viewport())
        hint_layout.setContentsMargins(8, 0, 8, 0)
        hint_layout.addWidget(self.offer_hint)
        self.offer_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.offer_hint.setWordWrap(True)
        self.offer_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        set_role(self.offer_hint, 'muted')
        window.historyTable.setMouseTracking(True)
        window.historyTable.setTextElideMode(Qt.TextElideMode.ElideNone)
        window.compositionTable.setTextElideMode(Qt.TextElideMode.ElideNone)
        window.historyTable.setItemDelegate(WrappedTableDelegate(window.historyTable))
        window.compositionTable.setItemDelegate(CompositionDelegate(window.compositionTable))
        for table in [window.offersTable, window.historyTable, window.compositionTable]:
            table.viewport().installEventFilter(self)
        self.account_menu = AccountMenu(window)
        pix = QPixmap(str(ROOT / 'assets/icons/guest-window.svg'))
        window.guestIllustration.setPixmap(pix.scaled(160, 112, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        for button in [window.openLoginButton, window.openRegisterButton]:
            button.setMinimumWidth(144)
        for name in ['usagePriceNote', 'compositionNotice', 'measurementsHint', 'forecastCostNote', 'compositionHint', 'historyHint', 'customerRatingPositive', 'customerRatingSource']:
            getattr(window, name).setWordWrap(True)
        window.statusBar().messageChanged.connect(lambda message: window.statusBar().setVisible(bool(message) or window.workspace_notice is not None))
        for name in ['usageTitle', 'forecastTitle', 'characteristicsTitle', 'accountTitle']:
            getattr(window, name).setText({'usageTitle': 'Расход товара', 'forecastTitle': 'Прогноз расходов', 'characteristicsTitle': 'Характеристики', 'accountTitle': 'Личный кабинет'}[name])
        for label in [window.pricesTitle, window.bestStoreValue, window.differenceCaption]:
            label.setTextFormat(Qt.TextFormat.PlainText)
        for field in [window.packageInput, window.packagePriceInput]:
            field.setAlignment(Qt.AlignmentFlag.AlignRight)
        for field in [window.packageUnit, window.offerUnit]:
            field.setMinimumContentsLength(2)
            field.setFixedWidth(72)
        for table in [window.offersTable, window.historyTable, window.compositionTable, window.forecastTable]:
            table.verticalHeader().hide()
        window.forecastTable.verticalHeader().setMinimumSectionSize(32)
        for i in range(window.forecastTable.rowCount()):
            window.forecastTable.setRowHeight(i, 36)
            font = QFont(window.forecastTable.font())
            font.setWeight(QFont.Weight.Medium)
            cost = window.forecastTable.item(i, 3)
            font.setPixelSize(14)
            cost.setFont(font)
            cost.setForeground(QColor(COLORS['action']))
            cost.setBackground(QColor(COLORS['hover']))
        for table in [window.historyTable, window.compositionTable, window.forecastTable]:
            table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in range(window.offersTable.columnCount()):
            window.offersTable.horizontalHeaderItem(col).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        window.pricesTitle.setWordWrap(True)
        window.bestStoreValue.setWordWrap(True)
        window.productInput.textChanged.connect(lambda text: window.productInput.setToolTip('<qt>' + escape(text) + '</qt>' if text else ''))
        for label in [window.forecastGraphTitle, window.durationLabel, window.durationValue, window.forecastDurationCaption]:
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for name, text in [('fullUsesLabel', 'Полных применений'), ('sampleCountLabel', 'Количество замеров'), ('sampleRangeLabel', 'Диапазон замеров')]:
            getattr(window, name).setText(text)
        for name in ['averageUsageLabel', 'fullUsesLabel', 'sampleCountLabel', 'sampleRangeLabel']:
            getattr(window, name).setWordWrap(False)
        for col, text in enumerate(['Период', 'Применений', 'Расход', 'Затраты, ₽']):
            window.forecastTable.horizontalHeaderItem(col).setText(text)
        for col, text in enumerate(['Компонент', 'Доля', 'Роль', 'Пояснение']):
            window.compositionTable.horizontalHeaderItem(col).setText(text)
        self.resize()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and (not self.table_resize_pending):
            self.table_resize_pending = True
            QTimer.singleShot(0, self.resize_tables)
        return super().eventFilter(watched, event)

    def resize_tables(self):
        self.table_resize_pending = False
        w = self.window
        if hasattr(w, 'price_sort_column'):
            w.resize_price_table(w.offersTable.viewport().width())
        table = w.compositionTable
        width = table.viewport().width()
        for col, fraction, minimum in [(0, 0.29, 132), (1, 0.16, 92), (2, 0.21, 108)]:
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(col, max(minimum, round(width * fraction)))
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        table.resizeRowsToContents()
        w.historyTable.resizeRowsToContents()

    def show_offer_hint(self):
        self.offer_hint.setVisible(not self.window.offers)

    def sync_comparisons(self):
        w = self.window
        with QSignalBlocker(w.comparisonList):
            w.comparisonList.clear()
            for c in w.workspace_state.comparisons:
                count = len(c.offers)
                noun = 'предложений' if 11 <= count % 100 <= 14 else 'предложение' if count % 10 == 1 else 'предложения' if 2 <= count % 10 <= 4 else 'предложений'
                item = QListWidgetItem(c.name)
                item.setData(HINT_ROLE, f'{count} {noun} · {c.unit}')
                item.setToolTip(w.comparisonList.toolTip())
                w.comparisonList.addItem(item)
            w.comparisonList.setCurrentRow(w.workspace_state.active)
        w.pricesTitle.setText(w.comparison.name)

    def comparison_menu(self, pos):
        w = self.window
        index = w.comparisonList.currentIndex() if pos is None else w.comparisonList.indexAt(pos)
        if not index.isValid():
            return
        w.comparisonList.setCurrentRow(index.row())
        menu = QMenu(w)
        rename = menu.addAction('Переименовать')
        delete = menu.addAction('Удалить')
        delete.setEnabled(len(w.workspace_state.comparisons) > 1 and (not w.price_loading))
        rename.setEnabled(not w.price_loading)
        rename.triggered.connect(lambda: w.run_screen_action('Цены', w.rename_comparison))
        delete.triggered.connect(lambda: w.run_screen_action('Цены', w.delete_comparison))
        point = w.comparisonList.visualRect(index).center() if pos is None else pos
        menu.exec(w.comparisonList.viewport().mapToGlobal(point))

    def deletion_dialog(self, target, *, title=None, question=None):
        """Общий диалог удаления. Текст по умолчанию относится к истории."""
        dialog = QDialog(self.window)
        uic.loadUi(str(ROOT / 'ui/delete-history.ui'), dialog)
        dialog.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        dialog.setModal(True)
        dialog.scrim = ModalScrim(self.window, dialog)
        if title:
            dialog.setWindowTitle(title)
            dialog.deleteTitle.setText(title)
        if question:
            dialog.deleteMessage.setTextFormat(Qt.TextFormat.PlainText)
            dialog.deleteMessage.setText(question)
        dialog.deleteTarget.setVisible(bool(target))
        dialog.deleteTarget.setTextFormat(Qt.TextFormat.PlainText)
        dialog.deleteTarget.setText(target)
        dialog.cancelDeleteButton.setDefault(True)
        dialog.cancelDeleteButton.setFocus()
        dialog.cancelDeleteButton.clicked.connect(dialog.reject)
        dialog.confirmDeleteButton.clicked.connect(dialog.accept)
        dialog.adjustSize()
        dialog.move(self.window.mapToGlobal(self.window.rect().center()) - dialog.rect().center())
        dialog.finished.connect(dialog.deleteLater)
        return dialog

    def confirm_removal(self, title, question, target):
        dialog = self.deletion_dialog(target, title=title, question=question)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def show_record(self, record):
        w = self.window
        layout = w.historyValuesLayout
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        if record is None:
            placeholder = QLabel(w.historyDetails.placeholderText())
            placeholder.setWordWrap(True)
            set_role(placeholder, 'muted')
            layout.addWidget(placeholder)
            layout.addStretch()
            return
        for text, role in [(record.action, 'sectionTitle'), (record.product, 'sectionTitle'), (record.date.replace(' ', ' · ', 1), 'meta')]:
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            set_role(label, role)
            layout.addWidget(label)
        for group in saved_groups(record.details or 'В записи сохранились дата, товар и действие.'):
            layout.addSpacing(4)
            layout.addWidget(SavedValuesTable(group, w.historyDetailsDocument))
        layout.addStretch()
        w.historyDetailsViewport.verticalScrollBar().setValue(0)

    def resize(self):
        w = self.window
        width = w.width()
        small = width < 800
        w.accountStateStack.refresh_current_geometry()
        w.measurementsInput.setMaximumHeight(max(138, min(200, w.height() - 560)))
        w.forecastGraphPreview.setMinimumHeight(210 if small else max(190, min(280, w.height() - 505)))
        w.compositionTable.setMinimumHeight(260 if small else max(220, min(620, w.height() - 365)))
        w.navigationLayout.setSpacing(0 if small else 12)
        for name, standard, compact in zip(['Prices', 'Usage', 'Forecast', 'Characteristics', 'Account'], [72, 82, 88, 145, 153], [62, 70, 88, 134, 148]):
            getattr(w, 'nav' + name + 'Button').setFixedWidth(compact if small else standard)
        note_width = min(360, width - 48)
        w.guestNote.setFixedWidth(note_width)
        w.guestNote.setMinimumHeight(w.guestNote.fontMetrics().boundingRect(QRect(0, 0, note_width, 1000), Qt.TextFlag.TextWordWrap, w.guestNote.text()).height())
        w.comparisonSidebar.setFixedWidth(176 if small else 224)
        for name in ['usageColumns', 'forecastColumns', 'characteristicsColumns', 'accountColumns']:
            layout = getattr(w, name)
            direction = QBoxLayout.Direction.TopToBottom if small else QBoxLayout.Direction.LeftToRight
            layout.setDirection(direction)
        w.accountDivider.setVisible(not small)
        for name in ['prices', 'usage', 'forecast', 'characteristics', 'account']:
            layout = getattr(w, name + 'PageLayout', None)
            if layout:
                layout.setContentsMargins(*([16] * 4 if small else [20, 16, 20, 16] if name == 'prices' else [24] * 4))
        w.priceResultColumns.setDirection(QBoxLayout.Direction.TopToBottom if width < 1000 else QBoxLayout.Direction.LeftToRight)
        if small:
            w.usageResults.setMinimumHeight(300)
            w.historyArea.setMinimumHeight(340)
            w.historyDetailArea.setMinimumHeight(340)
        else:
            w.usageResults.setMinimumHeight(0)
            w.historyArea.setMinimumHeight(0)
            w.historyDetailArea.setMinimumHeight(0)
        self.resize_tables()
