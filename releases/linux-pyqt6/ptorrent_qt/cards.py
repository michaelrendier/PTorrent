"""Cards: every window is a card, and a detail opens as a card ON TOP of it, with a way back.

The stack is the navigation. A root card is one of the sidebar windows; ``push`` lays a detail card over the current one (a job's information, a chat,
a request); ``pop`` returns to what was under it. The header of every card names where you are (``Jobs › Probe › Items``) and carries ``‹ Back`` when there is
somewhere to go back to. Esc, Alt+Left and the mouse's back button all pop. Choosing a window in the sidebar starts a fresh stack at that window.

Design after the clients that came first: LibreTorrent shows each torrent as a card and opens its details as a screen with a toolbar back arrow and tabs;
Transmission, qBittorrent and Deluge open the same information in a tabbed Details area. Here the detail is a card with the same tabs, and the same Back.
"""
from .qt import (PButton, PFrame, PHBoxLayout, PLabel, PStackedWidget, PVBoxLayout, PWidget, Qt)

CARD_QSS = """
QFrame#card {{ background: {panel}; border: 1px solid {border}; border-radius: 6px; }}
QFrame#cardhead {{ background: {raised}; border: none; border-top-left-radius: 6px; border-top-right-radius: 6px; border-bottom: 1px solid {border}; }}
QLabel#crumbs {{ background: transparent; color: {accent}; font-weight: bold; }}
QLabel#hint {{ background: transparent; color: {muted}; }}
"""


class Card(PFrame):
    """A framed window with a header. ``body`` is the widget it shows; ``title`` is its name in the breadcrumb; ``on_snapshot`` may be defined to stay live."""

    def __init__(self, title, body=None, hint="", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.title = title
        self.stack = None                       # set by the CardStack when pushed
        lay = PVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.head = PFrame()
        self.head.setObjectName("cardhead")
        hl = PHBoxLayout(self.head)
        hl.setContentsMargins(8, 4, 8, 4)
        self.back = PButton("‹ Back")
        self.back.setToolTip("Back to the card under this one (Esc, Alt+Left)")
        self.back.clicked.connect(lambda: self.stack and self.stack.pop())
        self.crumbs = PLabel(title)
        self.crumbs.setObjectName("crumbs")
        self.hint = PLabel(hint)
        self.hint.setObjectName("hint")
        self.actions = PHBoxLayout()
        hl.addWidget(self.back)
        hl.addWidget(self.crumbs)
        hl.addStretch(1)
        hl.addWidget(self.hint)
        hl.addLayout(self.actions)
        lay.addWidget(self.head)
        self.body = body
        if body is not None:
            lay.addWidget(body, 1)
        self.back.setVisible(False)

    def add_action(self, button):
        self.actions.addWidget(button)
        return button

    def set_trail(self, trail):
        self.crumbs.setText(" › ".join(trail))
        self.back.setVisible(len(trail) > 1)

    # a card may override these
    def refresh(self):
        if self.body is not None and hasattr(self.body, "refresh"):
            self.body.refresh()

    def closed(self):
        """Called when the card is popped."""


class CardStack(PWidget):
    """The stack of cards. ``depth`` is how many are laid on each other; the top one is shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = PVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.view = PStackedWidget()
        lay.addWidget(self.view)
        self.cards = []

    @property
    def depth(self):
        return len(self.cards)

    @property
    def top(self):
        return self.cards[-1] if self.cards else None

    def trail(self):
        return [c.title for c in self.cards]

    def _retitle(self):
        t = self.trail()
        for i, c in enumerate(self.cards):
            c.set_trail(t[: i + 1])

    def set_root(self, card):
        """Start a new stack at ``card`` (a sidebar window). Cards that were on top are closed."""
        while len(self.cards) > 0:
            self._drop(self.cards.pop())
        self._add(card)

    def push(self, card):
        self._add(card)
        return card

    def pop(self):
        """Return to the card under the top one. The root card cannot be popped (there is nothing to go back to). Returns the popped card or None."""
        if len(self.cards) <= 1:
            return None
        card = self.cards.pop()
        self._drop(card)
        self.view.setCurrentWidget(self.cards[-1])
        self._retitle()
        self.cards[-1].refresh()
        return card

    def pop_to(self, depth):
        while len(self.cards) > max(1, depth):
            self.pop()

    def _add(self, card):
        card.stack = self
        if self.view.indexOf(card) < 0:
            self.view.addWidget(card)
        self.cards.append(card)
        self.view.setCurrentWidget(card)
        self._retitle()

    def _drop(self, card):
        if getattr(card, "_root", False):
            card.stack = None
            return                              # a sidebar window is kept (it is only hidden) so its state survives
        self.view.removeWidget(card)
        card.closed()
        card.deleteLater()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape or (ev.key() == Qt.Key.Key_Left and ev.modifiers() & Qt.KeyboardModifier.AltModifier):
            if self.pop():
                ev.accept()
                return
        super().keyPressEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.BackButton and self.pop():
            ev.accept()
            return
        super().mousePressEvent(ev)
