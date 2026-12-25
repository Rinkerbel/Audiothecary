"""The button that says which sites are asked together, with a menu to choose them."""

from PySide6.QtWidgets import QCheckBox, QMenu, QPushButton, QWidgetAction

from converter.online import combine


class SitesButton(QPushButton):
    """For a combine.Several or something with the same possible, sources and leave_out(), and hidden for any other source. The menu stays open until all are chosen.

    closed is called when the menu closes with another choice. Nothing has changed then until it calls use().
    """

    def __init__(self, online, closed):
        super().__init__()
        self.online, self.closed, self.source, self.boxes = online, closed, None, {}
        self.setAutoDefault(False)
        self.setAccessibleName("Sites to ask together")
        self.setMenu(QMenu(self))
        self.menu().aboutToHide.connect(self.finish)

    def show_source(self, source):
        self.source, self.boxes = source, {}
        self.menu().clear()
        several = hasattr(source, "possible")
        for name in source.possible if several else ():
            box = self.boxes[name] = QCheckBox(name)
            box.setContentsMargins(8, 2, 8, 2)
            box.setChecked(name in source.sources)
            box.toggled.connect(self._keep_enough)
            action = QWidgetAction(self.menu())
            action.setDefaultWidget(box)
            self.menu().addAction(action)
        self.setVisible(several)
        self._keep_enough()

    def _chosen(self):
        return {name for name, box in self.boxes.items() if box.isChecked()}

    def _keep_enough(self, *_):
        """The last ones cannot be left out. Fewer than two are no combination, unless the source needs fewer."""
        chosen = self._chosen()
        for box in self.boxes.values():
            box.setEnabled(not box.isChecked() or len(chosen) > getattr(self.source, "fewest", combine.FEWEST))
        self.setText(f"{len(chosen)} of {len(self.boxes)}")

    def finish(self):
        chosen = self._chosen()
        if chosen and chosen != set(self.source.sources):
            self.closed()

    def use(self):
        """Takes the choice over into the source, and into online for the next time."""
        # A source that is not there now, such as one without its key, stays as it was.
        self.online.left_out = (self.online.left_out - set(self.boxes)) | (set(self.boxes) - self._chosen())
        self.source.leave_out(self.online.left_out)
