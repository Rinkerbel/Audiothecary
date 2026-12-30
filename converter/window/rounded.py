"""The style of the whole app: Fusion, but with rounded corners and thin lines, like the tiles."""

import math

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen, QRegion
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractScrollArea, QAbstractSpinBox, QComboBox, QDialog, QHeaderView, QLineEdit, QMainWindow,
    QMenu, QProxyStyle, QSlider, QStyle, QStyledItemDelegate, QStyleOptionMenuItem, QStyleOptionTab, QStyleOptionViewItem,
    QTabBar, QTableView, QToolButton, QWidget,
)

from converter.window.curtain import Curtain
from converter.window.look import accent, faint, is_dark, mix, soften_selection

ROUND = 6           # corners of fields, buttons and lists
LARGE = 8           # and of groups
TAB = 0, 0, -4, -5  # what is left free around a tab
ROOM = 5, 4         # beside and above a choice in a list that drops down, as in a menu


def line(palette):
    """The colour of the line around things."""
    return mix(palette.color(QPalette.Active, QPalette.WindowText), palette.color(QPalette.Window), 0.22)


def shape(painter, rect, round_, border=None, fill=None, width=1):
    """A rounded rectangle whose line is inside of rect."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(border, width) if border else Qt.NoPen)
    painter.setBrush(fill if fill is not None else Qt.NoBrush)
    inset = width / 2 if border else 0
    painter.drawRoundedRect(QRectF(rect).adjusted(inset, inset, -inset, -inset), round_, round_)
    painter.restore()


def _heading_colour(palette, share):
    return mix(palette.color(QPalette.Active, QPalette.Text), palette.color(QPalette.Base), share)


def _is(option, state):
    return bool(option.state & state)


def _is_popup(thing):
    """Whether it is a menu, a tooltip or the list of a field, which are small windows of their own."""
    return isinstance(thing, QWidget) and (isinstance(thing, QMenu) or thing.windowType() in (Qt.Popup, Qt.ToolTip)
                                           and (isinstance(thing, QAbstractItemView) or thing.metaObject().className()
                                                in ("QComboBoxPrivateContainer", "QTipLabel")))


def _drops_down(thing):
    """Whether it is a list of choices below a field or a button. Days in a calendar are no list."""
    return (isinstance(thing, QAbstractItemView) and thing.window().windowType() in (Qt.Popup, Qt.ToolTip)
            and not _is_calendar(thing))


def _is_calendar(thing):
    return thing.metaObject().className() == "QCalendarView"


def _soften(area):
    if isinstance(area, QAbstractItemView) and not _is_calendar(area) and not _drops_down(area):
        soften_selection(area)


def _inside(size):
    """The part of a frame of this size where a list can draw without covering the line in the corners."""
    region, side = QRegion(QRect(QPoint(), size)), ROUND
    for y in range(1, side):
        cut = 1 + next(x for x in range(side) if math.hypot(side - 1 - x, side - y) <= side - 0.7)
        for top in (y, size.height() - 1 - y):
            region -= QRegion(0, top, cut, 1)
            region -= QRegion(size.width() - cut, top, cut, 1)
    return region


class _Corners(QObject):
    """Cuts the corners off what is in a list, such as its headings and rows, so that it can touch the line around.
    One does it for all lists. Objects of their own would be lost for lists that Qt made itself."""

    def add(self, area):
        for part in (area, *self._parts(area)):
            part.installEventFilter(self)
        self.cut(area)

    @staticmethod
    def _parts(area):
        # A menu of a list is a window of its own, with its place on the screen instead of in the list.
        return [part for part in area.children() if isinstance(part, QWidget) and not part.isWindow()]

    def cut(self, area):
        if area.isWindow():
            return
        inside = _inside(area.size()) if area.frameWidth() else None
        for part in self._parts(area):
            place = part.geometry()
            if inside is None or QRegion(place).subtracted(inside).isEmpty():
                if not part.mask().isEmpty():
                    part.clearMask()
            else:
                part.setMask(inside.intersected(place).translated(-place.topLeft()))

    def scrolled(self):
        """Qt moves what is shown as a picture, with the bits of the line that are in the cut corners. So everything
        is drawn again, and the frame too, because those bits are missing there."""
        area = self.sender().parentWidget()
        while area and not _is_list(area):
            area = area.parentWidget()
        if area:
            area.viewport().update()
            QWidget.update(area)        # a list has another update, for one cell

    def eventFilter(self, thing, event):
        kind = event.type()
        if kind in (QEvent.Resize, QEvent.Move, QEvent.Show):
            area = thing if _is_list(thing) else thing.parentWidget()
            if _is_list(area):
                self.cut(area)
        elif kind == QEvent.PaletteChange and _is_list(thing):
            _soften(thing)          # for another theme
        elif kind == QEvent.ChildAdded and _is_list(thing) and isinstance(event.child(), QWidget):
            event.child().installEventFilter(self)
        return False


def _is_list(thing):
    return isinstance(thing, QAbstractScrollArea) and not isinstance(thing, QHeaderView)


class Rounded(QProxyStyle):
    def __init__(self):
        super().__init__("Fusion")
        self.corners, self.curtain = _Corners(), Curtain()
        self.simple = {
            QStyle.PE_PanelButtonCommand: self._button, QStyle.PE_PanelButtonTool: self._button,
            QStyle.PE_FrameLineEdit: self._field_line, QStyle.PE_PanelLineEdit: self._field,
            QStyle.PE_FrameGroupBox: self._group, QStyle.PE_IndicatorCheckBox: self._box,
            QStyle.PE_IndicatorRadioButton: self._dot,
            QStyle.PE_FrameTabWidget: self._pages, QStyle.PE_PanelTipLabel: self._tip,
            QStyle.PE_Frame: self._frame, QStyle.PE_PanelMenu: self._menu, QStyle.PE_FrameMenu: self._nothing,
            QStyle.PE_PanelItemViewRow: self._row,
        }
        self.parts = {
            QStyle.CE_ProgressBarGroove: self._groove, QStyle.CE_ProgressBarContents: self._progress,
            QStyle.CE_MenuItem: self._menu_item, QStyle.CE_HeaderSection: self._heading,
            QStyle.CE_ItemViewItem: self._cell, QStyle.CE_HeaderEmptyArea: self._no_heading,
            QStyle.CE_TabBarTabShape: self._tab, QStyle.CE_TabBarTabLabel: self._tab_text,
        }
        self.whole = {QStyle.CC_SpinBox: self._spin, QStyle.CC_ScrollBar: self._scroll,
                      QStyle.CC_Slider: self._slider}

    # ---- what Qt asks for

    def drawPrimitive(self, element, option, painter, widget=None):
        if not (draw := self.simple.get(element)) or draw(option, painter, widget) is False:
            super().drawPrimitive(element, option, painter, widget)

    def drawControl(self, element, option, painter, widget=None):
        if not (draw := self.parts.get(element)) or draw(option, painter, widget) is False:
            super().drawControl(element, option, painter, widget)

    def drawComplexControl(self, control, option, painter, widget=None):
        if not (draw := self.whole.get(control)) or draw(option, painter, widget) is False:
            super().drawComplexControl(control, option, painter, widget)

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PM_DefaultFrameWidth and isinstance(widget, QAbstractScrollArea):
            return 1
        if metric == QStyle.PM_DefaultFrameWidth and _is_popup(widget):
            return 4
        if metric == QStyle.PM_TabBarBaseOverlap:
            return 0            # there is a little room between the tabs and what they show
        if metric == QStyle.PM_TabBarTabShiftVertical:
            return 0
        if metric in (QStyle.PM_MenuHMargin, QStyle.PM_MenuVMargin):
            return 4
        return super().pixelMetric(metric, option, widget)

    def polish(self, thing):
        # Also called with the app and with a palette, which it may change.
        result = super().polish(thing)
        if isinstance(thing, (QDialog, QMainWindow)):
            self.curtain.add(thing)
        if _is_popup(thing):
            # Otherwise the window behind the round corners stays square.
            thing.setWindowFlags(thing.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            thing.setAttribute(Qt.WA_TranslucentBackground)
        elif isinstance(thing, (QComboBox, QAbstractSpinBox)):
            thing.setAttribute(Qt.WA_Hover)
            if isinstance(thing, QComboBox) and thing.isEditable():
                # The usual one of a field to type in does not ask the style, so its list would look like no other.
                thing.setItemDelegate(QStyledItemDelegate(thing))
        elif _is_list(thing):
            self.corners.add(thing)
            _soften(thing)
            if not thing.property("draws_again"):
                thing.setProperty("draws_again", True)
                for bar in (thing.horizontalScrollBar(), thing.verticalScrollBar()):
                    bar.valueChanged.connect(self.corners.scrolled)
            if isinstance(thing, QTableView) and not thing.property("own_lines"):
                thing.setProperty("own_lines", True)
                # The lines are in _cell, but keep their room. What is at the edge has no line, so this also needs
                # that everything is drawn again after scrolling.
                thing.setGridStyle(Qt.NoPen)
        return result

    def subElementRect(self, element, option, widget=None):
        rect = super().subElementRect(element, option, widget)
        if element == QStyle.SE_LineEditContents and isinstance(widget, QLineEdit) and widget.hasFrame():
            rect.adjust(2, 0, -2, 0)
        if element == QStyle.SE_TabWidgetTabContents:
            rect.adjust(2, 2, -2, -2)       # the page is a square, which has to stay inside of the round corners
        if element == QStyle.SE_ItemViewItemText and _drops_down(widget):
            rect.adjust(ROOM[0], 0, -ROOM[0], 0)
        return rect

    def sizeFromContents(self, kind, option, size, widget=None):
        size = super().sizeFromContents(kind, option, size, widget)
        return size + 2 * QSize(*ROOM) if kind == QStyle.CT_ItemViewItem and _drops_down(widget) else size

    # ---- buttons and fields

    def _button(self, option, painter, widget):
        palette = option.palette
        pressed, hover = _is(option, QStyle.State_Sunken) or _is(option, QStyle.State_On), _is(option, QStyle.State_MouseOver)
        enabled = _is(option, QStyle.State_Enabled)
        if isinstance(widget, QToolButton) and widget.autoRaise() and not pressed and not (hover and enabled):
            return
        text, face = palette.color(QPalette.Active, QPalette.WindowText), palette.color(QPalette.Button)
        share = 0.16 if pressed else 0.09 if hover and enabled else 0.04 if enabled else 0
        focus = _is(option, QStyle.State_HasFocus) and _is(option, QStyle.State_KeyboardFocusChange)
        shape(painter, option.rect, ROUND, accent() if focus else line(palette), mix(text, face, share))

    def _field(self, option, painter, widget):
        if isinstance(widget and widget.parentWidget(), (QComboBox, QAbstractSpinBox)):
            return              # those draw the field themselves
        if option.lineWidth > 0:
            shape(painter, option.rect, ROUND, None, option.palette.brush(QPalette.Base))
            self._field_line(option, painter, widget)
        else:
            painter.fillRect(option.rect, option.palette.brush(QPalette.Base))

    def _field_line(self, option, painter, widget):
        shape(painter, option.rect, ROUND,
              accent() if _is(option, QStyle.State_HasFocus) and _is(option, QStyle.State_Enabled) else line(option.palette))

    def _spin(self, option, painter, widget):
        palette = option.palette
        shape(painter, option.rect, ROUND, None, palette.brush(QPalette.Base))
        self._field_line(option, painter, widget)
        if option.buttonSymbols == QAbstractSpinBox.NoButtons:
            return
        for part, able, up in ((QStyle.SC_SpinBoxUp, QAbstractSpinBox.StepUpEnabled, True),
                               (QStyle.SC_SpinBoxDown, QAbstractSpinBox.StepDownEnabled, False)):
            rect = QRectF(self.subControlRect(QStyle.CC_SpinBox, option, part, widget))
            possible = _is(option, QStyle.State_Enabled) and bool(option.stepEnabled & able)
            under = possible and bool(option.activeSubControls & part) and _is(option, QStyle.State_MouseOver)
            if under:
                shape(painter, rect.adjusted(1, 1, -1, -1), 3, None,
                      faint(palette, 0.2 if _is(option, QStyle.State_Sunken) else 0.1))
            self._arrow(painter, rect.center(), up, faint(palette, 0.75 if possible else 0.25))

    @staticmethod
    def _arrow(painter, middle, up, color, size=3):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(color, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        tip = -size / 2 if up else size / 2
        painter.drawPolyline([middle + QPointF(-size, -tip), middle + QPointF(0, tip), middle + QPointF(size, -tip)])
        painter.restore()

    @staticmethod
    def _tick(option, painter, round_):
        """The empty box or ring of something to tick, and the colour of what goes into it. round_ is a share of its side."""
        palette, enabled = option.palette, _is(option, QStyle.State_Enabled)
        side = min(option.rect.width(), option.rect.height())
        box = QRectF(0, 0, side, side)
        box.moveCenter(QRectF(option.rect).center())
        border = line(palette) if not enabled else mix(palette.color(QPalette.Active, QPalette.WindowText),
                                                       palette.color(QPalette.Window), 0.45)
        if enabled and _is(option, QStyle.State_HasFocus) and _is(option, QStyle.State_KeyboardFocusChange):
            border = accent()
        hover = enabled and _is(option, QStyle.State_MouseOver)
        base = palette.color(QPalette.Base)
        shape(painter, box, round_ * side, border,
              mix(palette.color(QPalette.Active, QPalette.Text), base, 0.08) if hover else base)
        color = palette.color(QPalette.Text)
        if not enabled:
            color.setAlphaF(0.4)
        return box, color

    def _dot(self, option, painter, widget):
        ring, color = self._tick(option, painter, 0.5)
        if _is(option, QStyle.State_On):
            room = ring.width() * 0.29
            shape(painter, ring.adjusted(room, room, -room, -room), ring.width() / 2 - room, None, color)

    def _box(self, option, painter, widget):
        box, color = self._tick(option, painter, 0.25)
        side = box.width()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(color, side / 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))

        def at(x, y):
            return QPointF(box.left() + side * x, box.top() + side * y)
        if _is(option, QStyle.State_NoChange):
            painter.drawLine(at(0.3, 0.5), at(0.7, 0.5))
        elif _is(option, QStyle.State_On):
            painter.drawPolyline([at(0.26, 0.52), at(0.43, 0.7), at(0.75, 0.32)])
        painter.restore()

    # ---- frames

    def _frame(self, option, painter, widget):
        if not isinstance(widget, QAbstractScrollArea):
            shape(painter, option.rect, ROUND, line(option.palette),
                  option.palette.brush(QPalette.Window) if _is_popup(widget) else None)
            return
        focus = _is(option, QStyle.State_HasFocus) and widget.focusPolicy() != Qt.NoFocus
        shape(painter, option.rect, ROUND, None, widget.palette().brush(widget.viewport().backgroundRole()))
        # What the headings cannot draw in the corners.
        painter.save()
        whole = QPainterPath()
        whole.addRoundedRect(QRectF(option.rect), ROUND, ROUND)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipPath(whole)
        for heads in widget.findChildren(QHeaderView, options=Qt.FindDirectChildrenOnly):
            if heads.isVisible():
                painter.fillRect(heads.geometry().adjusted(-1, -1, 1, 0), _heading_colour(heads.palette(), 0.05))
        painter.restore()
        shape(painter, option.rect, ROUND, accent() if focus and not isinstance(widget, QAbstractItemView) else
              line(option.palette))

    def _group(self, option, painter, widget):
        shape(painter, option.rect, LARGE, line(option.palette),
              mix(option.palette.color(QPalette.Base), option.palette.color(QPalette.Window), 0.5))

    def _pages(self, option, painter, widget):
        shape(painter, option.rect, LARGE, line(option.palette))

    def _tip(self, option, painter, widget):
        shape(painter, option.rect, ROUND, line(option.palette), option.palette.brush(QPalette.ToolTipBase))

    def _cell(self, option, painter, widget):
        """With the lines after it, except at the edge of the table. Those would be beside the frame, and end at its
        round corner."""
        if _drops_down(widget):
            self._choice(option, painter, widget)
            return
        super().drawControl(QStyle.CE_ItemViewItem, option, painter, widget)
        if isinstance(widget, QTableView) and widget.showGrid() and widget.gridStyle() == Qt.NoPen:
            hint = self.styleHint(QStyle.SH_Table_GridLineColor, QStyleOptionViewItem(), widget)
            color, rect, room = QColor.fromRgb(hint & 0xffffffff), option.rect, widget.viewport().size()
            if rect.right() + 1 < room.width() - 1:
                painter.fillRect(QRect(rect.right() + 1, rect.top(), 1, rect.height() + 1), color)
            if rect.bottom() + 1 < room.height() - 1:
                painter.fillRect(QRect(rect.left(), rect.bottom() + 1, rect.width() + 1, 1), color)

    def _row(self, option, painter, widget):
        return _drops_down(widget)      # there, _choice marks it

    def _choice(self, option, painter, widget):
        """In a list that drops down, marked like an entry of a menu."""
        chosen, row = _is(option, QStyle.State_Selected), QRect(option.rect)
        if chosen or _is(option, QStyle.State_MouseOver) and _is(option, QStyle.State_Enabled):
            if isinstance(widget, QTableView):
                row.setLeft(widget.columnViewportPosition(0))
                row.setWidth(widget.horizontalHeader().length())
            painter.save()
            painter.setClipRect(option.rect)
            shape(painter, row, ROUND - 2, None, faint(option.palette, 0.12 if chosen else 0.05))
            painter.restore()
        plain = QStyleOptionViewItem(option)
        plain.state &= ~(QStyle.State_Selected | QStyle.State_MouseOver | QStyle.State_HasFocus)
        super().drawControl(QStyle.CE_ItemViewItem, plain, painter, widget)

    def _heading(self, option, painter, widget):
        palette, rect = option.palette, option.rect
        shade = 0.12 if _is(option, QStyle.State_Sunken) else 0.09 if _is(option, QStyle.State_MouseOver) else 0.05
        painter.fillRect(rect, _heading_colour(palette, shade))
        if widget is None or rect.right() < widget.width() - 1:
            painter.fillRect(QRect(rect.right(), rect.top(), 1, rect.height()), faint(palette, 0.13))
        painter.fillRect(QRect(rect.left(), rect.bottom(), rect.width(), 1), faint(palette, 0.13))

    def _no_heading(self, option, painter, widget):
        """Below the last row, the numbers of the rows end as well."""
        if isinstance(widget, QHeaderView) and widget.orientation() == Qt.Vertical:
            painter.fillRect(option.rect, option.palette.color(QPalette.Base))
            return True
        return False

    def _tab(self, option, painter, widget):
        if option.shape != QTabBar.RoundedNorth:
            return False
        chosen, palette = _is(option, QStyle.State_Selected), option.palette
        under = _is(option, QStyle.State_MouseOver) and _is(option, QStyle.State_Enabled)
        if chosen or under:
            shape(painter, option.rect.adjusted(*TAB), ROUND, line(palette) if chosen else None,
                  mix(palette.color(QPalette.Active, QPalette.WindowText), palette.color(QPalette.Button),
                      0.04) if chosen else faint(palette, 0.07))
        return True

    def _nothing(self, option, painter, widget):
        pass

    # ---- menus

    def _menu(self, option, painter, widget):
        palette = option.palette
        back = palette.color(QPalette.Window) if is_dark(palette) else palette.color(QPalette.Base)
        shape(painter, option.rect, LARGE, line(palette), back)

    def _menu_item(self, option, painter, widget):
        if option.menuItemType == QStyleOptionMenuItem.Separator:
            middle = option.rect.center().y()
            painter.fillRect(QRect(option.rect.left() + 6, middle, option.rect.width() - 12, 1), faint(option.palette, 0.14))
            return True
        if not _is(option, QStyle.State_Selected):
            return False
        # Only the back is round. The rest is drawn as if it was not selected, with the colours of a selected one.
        enabled = _is(option, QStyle.State_Enabled)
        shape(painter, option.rect, ROUND - 2, None, faint(option.palette, 0.12 if enabled else 0.05))
        plain = QStyleOptionMenuItem(option)
        plain.state &= ~QStyle.State_Selected
        super().drawControl(QStyle.CE_MenuItem, plain, painter, widget)
        return True

    # ---- bars

    def _groove(self, option, painter, widget):
        rect = option.rect
        shape(painter, rect, min(ROUND, rect.height() / 2), None, faint(option.palette, 0.12))

    def _progress(self, option, painter, widget):
        if option.maximum <= option.minimum or not _is(option, QStyle.State_Horizontal):
            return False
        share = (option.progress - option.minimum) / (option.maximum - option.minimum)
        rect = QRectF(option.rect)
        if share <= 0:
            return True
        round_ = min(ROUND, rect.height() / 2)
        whole = QPainterPath()
        whole.addRoundedRect(rect, round_, round_)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipPath(whole)
        rect.setWidth(rect.width() * min(1, share))
        painter.fillRect(rect, accent())
        painter.restore()
        return True

    def _tab_text(self, option, painter, widget):
        if option.shape != QTabBar.RoundedNorth:
            return False
        moved = QStyleOptionTab(option)
        moved.rect = option.rect.translated(TAB[2] // 2, TAB[3] // 2)
        super().drawControl(QStyle.CE_TabBarTabLabel, moved, painter, widget)
        return True

    def _slider(self, option, painter, widget):
        if option.orientation != Qt.Horizontal or option.tickPosition != QSlider.NoTicks:
            return False
        palette, enabled = option.palette, _is(option, QStyle.State_Enabled)
        handle = QRectF(self.subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, widget))
        middle, rect = handle.center(), option.rect
        groove = QRectF(rect.left() + 1, middle.y() - 2, rect.width() - 2, 4)
        shape(painter, groove, 2, None, faint(palette, 0.2))
        color = accent() if enabled else mix(palette.color(QPalette.Text), palette.color(QPalette.Window), 0.35)
        groove.setRight(middle.x())
        shape(painter, groove, 2, None, color)
        size = 14
        under = enabled and (_is(option, QStyle.State_MouseOver) or _is(option, QStyle.State_HasFocus))
        shape(painter, QRectF(middle.x() - size / 2, middle.y() - size / 2, size, size), size / 2,
              color.lighter(115) if under else color, palette.color(QPalette.Active, QPalette.Base), 3.5 if under else 3)

    def _scroll(self, option, painter, widget):
        palette, lies = option.palette, option.orientation == Qt.Horizontal
        slider = QRectF(self.subControlRect(QStyle.CC_ScrollBar, option, QStyle.SC_ScrollBarSlider, widget))
        if option.minimum == option.maximum:
            return
        used = option.activeSubControls & QStyle.SC_ScrollBarSlider and _is(option, QStyle.State_MouseOver)
        thick = 8 if used or _is(option, QStyle.State_Sunken) else 6
        middle = slider.center()
        if lies:
            slider = QRectF(slider.left() + 1, middle.y() - thick / 2, slider.width() - 2, thick)
        else:
            slider = QRectF(middle.x() - thick / 2, slider.top() + 1, thick, slider.height() - 2)
        shape(painter, slider, thick / 2, None, faint(palette, 0.5 if used else 0.3))

    def subControlRect(self, control, option, part, widget=None):
        """Scroll bars without arrows, because nobody clicks on those."""
        if control != QStyle.CC_ScrollBar:
            return super().subControlRect(control, option, part, widget)
        lies, rect = option.orientation == Qt.Horizontal, option.rect
        length, span = rect.width() if lies else rect.height(), option.maximum - option.minimum
        if part in (QStyle.SC_ScrollBarAddLine, QStyle.SC_ScrollBarSubLine):
            return QRect()
        size = length
        if span > 0:
            size = min(length, max(28, int(length * option.pageStep / (span + option.pageStep))))
        first = QStyle.sliderPositionFromValue(option.minimum, option.maximum, option.sliderPosition, length - size,
                                               option.upsideDown)
        start, end = {QStyle.SC_ScrollBarSlider: (first, first + size), QStyle.SC_ScrollBarSubPage: (0, first),
                      QStyle.SC_ScrollBarAddPage: (first + size, length),
                      QStyle.SC_ScrollBarGroove: (0, length)}.get(part, (0, 0))
        place = QRect(start, 0, end - start, rect.height()) if lies else QRect(0, start, rect.width(), end - start)
        return QStyle.visualRect(option.direction, rect, place.translated(rect.topLeft()))
