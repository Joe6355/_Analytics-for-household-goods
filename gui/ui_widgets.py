"""The few custom painted widgets promoted in Qt Designer."""
from fractions import Fraction
from PyQt6.QtCore import QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QTextBlockFormat,
    QTextCursor,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QComboBox,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyleOption,
    QStyleOptionComboBox,
    QTextEdit,
    QWidget,
)
from core.calculations import format_quantity
from gui.theme import COLORS, ROOT

def draw_chevron(painter, renderer, x, y, turn=1, size=12):
    painter.save()
    painter.translate(x, y)
    painter.rotate(90 * turn)
    renderer.render(painter, QRectF(-size / 2, -size / 2, size, size))
    painter.restore()

class ChevronComboBox(QComboBox):
    """Standard QComboBox behavior with the approved SVG arrow on every OS."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.arrow = QSvgRenderer(str(ROOT / 'assets/icons/chevron.svg'))
        self.setMinimumContentsLength(8)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

    wrap_flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter

    def update_offer_height(self):
        width = max(1, self.width() - 48)
        bounds = self.fontMetrics().boundingRect(QRect(0, 0, width, 10000), self.wrap_flags, self.currentText().replace(" ₽", "\u00a0₽"))
        self.setMinimumHeight(max(32, bounds.height() + 14))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.objectName().endswith('OfferSelector') and event.size().width() != event.oldSize().width():
            self.update_offer_height()

    def paintEvent(self, event):
        if self.objectName().endswith('OfferSelector'):
            opt = QStyleOptionComboBox()
            self.initStyleOption(opt)
            p = QPainter(self)
            self.style().drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt, p, self)
            p.setPen(opt.palette.text().color())
            p.drawText(self.rect().adjusted(11, 0, -37, 0), self.wrap_flags, self.currentText().replace(" ₽", "\u00a0₽"))
        else:
            super().paintEvent(event)
            p = QPainter(self)
        background = 'field' if self.isEnabled() else 'disabled'
        if not self.isEnabled() and self.objectName() == 'packageUnit':
            background = 'surface'
        p.fillRect(QRect(self.width() - 27, 2, 25, self.height() - 4), QColor(COLORS[background]))
        if not self.isEnabled():
            p.setOpacity(0.5)
        draw_chevron(p, self.arrow, self.width() - 15, self.height() / 2)
        p.end()

class CompactSpinBox(QSpinBox):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.arrow = QSvgRenderer(str(ROOT / 'assets/icons/chevron.svg'))
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.fillRect(QRect(self.width() - 21, 2, 19, self.height() - 4), QColor(COLORS['field' if self.isEnabled() else 'disabled']))
        if not self.isEnabled():
            p.setOpacity(0.5)
        draw_chevron(p, self.arrow, self.width() - 11, self.height() / 4 + 1, 3, 10)
        draw_chevron(p, self.arrow, self.width() - 11, self.height() * 3 / 4 - 1, 1, 10)
        p.end()

class DisclosureButton(QPushButton):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.arrow = QSvgRenderer(str(ROOT / 'assets/icons/chevron.svg'))

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        draw_chevron(p, self.arrow, self.width() - 16, self.height() / 2, 3 if self.isChecked() else 1)
        p.end()

class NumberedMeasurements(QTextEdit):
    """The gutter is painted separately: toPlainText() contains only measurements."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gutter = QWidget(self)
        self.gutter.paintEvent = self.paint_gutter
        self.setAcceptRichText(False)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.document().blockCountChanged.connect(self.update_gutter)
        self.document().documentLayout().documentSizeChanged.connect(self.update_gutter)
        self.verticalScrollBar().valueChanged.connect(self.update_gutter)
        self.textChanged.connect(self.update_gutter)
        self.document().setDocumentMargin(2)
        self.format_lines()
        self.update_gutter()

    def format_lines(self):
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(26, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        fmt.setLeftMargin(8)
        cursor.mergeBlockFormat(fmt)

    def setPlainText(self, text):
        undo = self.isUndoRedoEnabled()
        self.setUndoRedoEnabled(False)
        super().setPlainText(text)
        self.format_lines()
        self.setUndoRedoEnabled(undo)

    def clear(self):
        self.setPlainText('')

    def gutter_width(self):
        return max(40, self.fontMetrics().horizontalAdvance(str(self.document().blockCount())) + 20)

    def update_gutter(self, *_):
        width = self.gutter_width()
        self.setViewportMargins(width, 0, 0, 0)
        self.gutter.setGeometry(self.contentsRect().left(), self.contentsRect().top(), width, self.contentsRect().height())
        self.gutter.update()
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_gutter()

    def paint_gutter(self, event):
        p = QPainter(self.gutter)
        p.fillRect(event.rect(), QColor(COLORS['side']))
        p.setPen(QColor(COLORS['muted']))
        block = self.cursorForPosition(QPoint(0, 0)).block()
        layout = self.document().documentLayout()
        while block.isValid():
            top = layout.blockBoundingRect(block).top() - self.verticalScrollBar().value()
            if top > event.rect().bottom():
                break
            if block.isVisible():
                line = block.layout().lineAt(0)
                baseline = top + line.y() + line.ascent()
                value = str(block.blockNumber() + 1)
                p.drawText(self.gutter.width() - 10 - p.fontMetrics().horizontalAdvance(value), round(baseline), value)
            block = block.next()
        p.end()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        p.setPen(QColor(COLORS['line']))
        block = self.cursorForPosition(QPoint(0, 0)).block()
        layout = self.document().documentLayout()
        while block.isValid():
            top = layout.blockBoundingRect(block).top() - self.verticalScrollBar().value()
            if top > self.viewport().height():
                break
            nxt = block.next()
            bottom = layout.blockBoundingRect(nxt).top() - self.verticalScrollBar().value() if nxt.isValid() else top + 26
            p.drawLine(0, round(bottom), self.viewport().width(), round(bottom))
            block = block.next()
        p.end()

class ActiveStateStack(QWidget):
    """A Designer-authored layout with only the active Account state visible.

    QStackedLayout uses the maximum height-for-width of hidden pages, which
    gives the compact guest screen the height of the signed-in document.
    Keeping the two Designer pages in an ordinary layout avoids that limit.
    """
    currentChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current = 0

    def count(self):
        return self.layout().count() if self.layout() else 0

    def widget(self, index):
        return self.layout().itemAt(index).widget()

    def currentIndex(self):
        return self._current

    def currentWidget(self):
        return self.widget(self._current) if self.count() else None

    def setCurrentIndex(self, index):
        changed = index != self._current
        self._current = index
        self.refresh_current_geometry()
        if changed:
            self.currentChanged.emit(index)

    def refresh_current_geometry(self, _index=None):
        for i in range(self.count()):
            child = self.widget(i)
            child.setVisible(i == self._current)
        if self.layout():
            self.layout().invalidate()
        self.updateGeometry()

class AccountButton(QPushButton):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.renderer = QSvgRenderer(str(ROOT / 'assets/icons/user.svg'))
        self.arrow = QSvgRenderer(str(ROOT / 'assets/icons/chevron.svg'))
        self.setFixedSize(56, 32)
        self.setAccessibleName('Аккаунт')
        self.set_signed_in(False)

    def set_signed_in(self, signed):
        self.setProperty('signedIn', bool(signed))
        self.setEnabled(bool(signed))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if signed else Qt.FocusPolicy.NoFocus)
        self.setToolTip('Меню аккаунта' if signed else '')
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        self.renderer.render(p, QRectF(8, 6, 20, 20))
        if self.property('signedIn'):
            draw_chevron(p, self.arrow, 42, 16)
        p.end()

class RemainingGraph(QLabel):
    """Render exact integer-day values; hover never interpolates or recomputes them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.remaining = []
        self.unit = 'мл'
        self.hover_day = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Остаток содержимого упаковки за первые 30 дней')
        self.setMinimumSize(240, 230)

    def set_remaining(self, remaining, unit):
        self.remaining = list(remaining)
        self.unit = unit
        self.hover_day = None
        self.setText('')
        self.setAccessibleDescription('; '.join((f'День {i}: {format_quantity(v)} {unit}' for i, v in enumerate(remaining))))
        self.update()

    def clear_graph(self):
        self.remaining = []
        self.hover_day = None
        self.setText('График появится после расчёта')
        self.setAccessibleDescription('')
        self.update()

    def axis_font(self):
        font = QFont(self.font())
        font.setPixelSize(11)
        return font

    def axis_labels(self):
        total = self.remaining[0] if self.remaining else Fraction(0)
        return [format_quantity(total * i / 3) for i in range(4)]

    def plot_rect(self):
        metrics = QFontMetrics(self.axis_font())
        left = max(48, max(map(metrics.horizontalAdvance, self.axis_labels())) + 12)
        return QRectF(left, 30, max(1, self.width() - left - 14), max(1, self.height() - 74))

    def mouseMoveEvent(self, event):
        r = self.plot_rect()
        self.hover_day = max(0, min(len(self.remaining) - 1, round((event.position().x() - r.left()) / r.width() * (len(self.remaining) - 1)))) if self.remaining and r.contains(event.position()) else None
        self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover_day = None
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if self.remaining and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.hover_day = max(0, min(len(self.remaining) - 1, (self.hover_day or 0) + (1 if event.key() == Qt.Key.Key_Right else -1)))
            self.update()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        if not self.remaining:
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.plot_rect()
        total = self.remaining[0] if self.remaining[0] > 0 else Fraction(1)
        days = len(self.remaining) - 1

        def xy(day):
            return (r.left() + r.width() * day / days, r.bottom() - r.height() * float(self.remaining[day] / total))
        p.setFont(self.axis_font())
        p.setPen(QColor(COLORS['muted']))
        p.drawText(QRectF(0, 0, self.width(), 20), Qt.AlignmentFlag.AlignLeft, f'Остаток, {self.unit}')
        for i, label in enumerate(self.axis_labels()):
            y = r.bottom() - r.height() * i / 3
            p.setPen(QColor(COLORS['line']))
            p.drawLine(round(r.left()), round(y), round(r.right()), round(y))
            p.setPen(QColor(COLORS['muted']))
            p.drawText(QRectF(2, y - 9, r.left() - 10, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)
        for d in range(0, days + 1, 5):
            x, _ = xy(d)
            p.drawText(QRectF(x - 14, r.bottom() + 8, 28, 18), Qt.AlignmentFlag.AlignCenter, str(d))
        p.drawText(QRectF(r.right() - 45, r.bottom() + 27, 45, 18), Qt.AlignmentFlag.AlignRight, 'Дни')
        path = QPainterPath()
        x, y = xy(0)
        path.moveTo(x, y)
        for d in range(1, days + 1):
            x, y = xy(d)
            _, prev = xy(d - 1)
            path.lineTo(x, prev)
            path.lineTo(x, y)
        area = QPainterPath(path)
        area.lineTo(r.right(), r.bottom())
        area.lineTo(r.left(), r.bottom())
        area.closeSubpath()
        color = QColor(COLORS['action'])
        color.setAlpha(10)
        p.fillPath(area, color)
        p.setPen(QPen(QColor(COLORS['action']), 2))
        p.drawPath(path)
        x, y = xy(days)
        p.setBrush(QColor(COLORS['action']))
        p.drawEllipse(QRectF(x - 3, y - 3, 6, 6))
        end = f'{format_quantity(self.remaining[-1])} {self.unit}'
        fm = p.fontMetrics()
        ew = fm.horizontalAdvance(end) + 16
        er = QRectF(max(r.left(), x - ew), max(r.top(), y - 29), ew, 23)
        p.setPen(QColor(COLORS['line']))
        p.setBrush(QColor(COLORS['surface']))
        p.drawRoundedRect(er, 4, 4)
        p.setPen(QColor(COLORS['action']))
        p.drawText(er, Qt.AlignmentFlag.AlignCenter, end)
        if self.hover_day is not None:
            d = self.hover_day
            x, y = xy(d)
            p.setPen(QPen(QColor(COLORS['action']), 1, Qt.PenStyle.DashLine))
            p.drawLine(round(x), round(r.top()), round(x), round(r.bottom()))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(COLORS['action']))
            p.drawEllipse(QRectF(x - 4, y - 4, 8, 8))
            text = f'День: {d}\nОстаток: {format_quantity(self.remaining[d])} {self.unit}'
            tw = max((fm.horizontalAdvance(t) for t in text.splitlines())) + 20
            box = QRectF(min(max(r.left(), x + 12), r.right() - tw), max(r.top() + 4, y - 64), tw, 50)
            p.setBrush(QColor(COLORS['field']))
            p.setPen(QColor(COLORS['line']))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QColor(COLORS['ink']))
            p.drawText(box.adjusted(10, 6, -6, -6), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(COLORS['focus']), 1))
            p.drawRect(self.rect().adjusted(1, 1, -2, -2))
        p.end()
