from __future__ import annotations

from tkinter import ttk

from .dropdown import DropdownList


class SuggestField:
    """Entry with a built-in arrow that offers earlier values in a dropdown."""

    def __init__(self, theme, parent, variable, fetch, on_choose=None, enabled=True,
                 width=44, list_width=220):
        self.variable = variable
        self._fetch = fetch
        self._on_choose = on_choose
        self._items = []
        self._last = variable.get()
        self.frame = ttk.Frame(parent, style="Surface.TFrame")
        self.entry = ttk.Entry(self.frame, textvariable=variable, width=width,
                               style="Combo.TEntry", font=theme.body)
        self.entry.pack(fill="x")
        self.button = ttk.Label(self.entry, image=theme.chevron(), style="Chevron.TLabel",
                                cursor="hand2")
        if enabled:
            self.button.place(relx=1.0, rely=0.5, anchor="e", x=-theme.px(10))
            self.button.bind("<Button-1>", lambda _event: self.toggle())
        else:
            self.entry.state(["disabled"])
        self.dropdown = DropdownList(theme, self.entry, self.choose, list_width)

        self.entry.bind("<KeyRelease>", lambda _event: self.typed())
        self.entry.bind("<Down>", lambda _event: self.move(1))
        self.entry.bind("<Up>", lambda _event: self.move(-1))
        self.entry.bind("<Return>", lambda _event: self.accept())
        self.entry.bind("<Escape>", lambda _event: self.dismiss())
        self.entry.bind("<Tab>", lambda _event: self.close())
        self.entry.bind("<FocusOut>", lambda _event: self.close())

    def values(self):
        return [value for value, _detail, _data in self._items]

    def is_open(self):
        return self.dropdown.is_open()

    def open(self, query=None):
        if self.entry.instate(["disabled"]):
            return
        self._items = self._fetch(self.variable.get() if query is None else query)
        self.dropdown.show([(value, detail) for value, detail, _data in self._items])

    def close(self):
        self._items = []
        self.dropdown.hide()

    def toggle(self):
        if self.is_open():
            self.close()
        else:
            self.entry.focus_set()
            self.open("")

    def typed(self):
        value = self.variable.get()
        if value == self._last:
            return
        self._last = value
        if value.strip():
            self.open()
        else:
            self.close()

    def move(self, step):
        if not self.is_open():
            self.open("")
        self.dropdown.move(step)
        return "break"

    def accept(self):
        if not (self.is_open() and self.dropdown.highlighted >= 0):
            self.close()
            return None
        self.choose(self.dropdown.highlighted)
        return "break"

    def dismiss(self):
        if not self.is_open():
            return None
        self.close()
        return "break"

    def choose(self, index):
        value, _detail, data = self._items[index]
        self.variable.set(value)
        self._last = value
        self.close()
        self.entry.icursor("end")
        if self._on_choose:
            self._on_choose(data)
