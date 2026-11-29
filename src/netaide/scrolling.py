"""A frame that scrolls vertically when its content is taller than the space for it."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


def _inside(widget, owner):
    path, prefix = str(widget), str(owner)
    return path == prefix or path.startswith(prefix + ".")


def _registry(window):
    """One pair of window-wide handlers serves every scrolling frame, across rebuilds."""
    found = getattr(window, "_scrolls", None)
    if found is None:
        found = window._scrolls = []

        def alive():
            found[:] = [s for s in found if s.canvas.winfo_exists()]
            return found

        def wheel(event):
            for scroll in alive():
                if _inside(event.widget, scroll.canvas):
                    scroll.wheel(event)

        def focused(event):
            for scroll in alive():
                if _inside(event.widget, scroll.content):
                    scroll.see(event.widget)

        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            window.bind_all(sequence, wheel, add="+")
        window.bind_all("<FocusIn>", focused, add="+")
    return found


class ScrollFrame:
    def __init__(self, theme, parent):
        self.frame = ttk.Frame(parent, style="Surface.TFrame")
        self.canvas = tk.Canvas(
            self.frame, background=theme.colors["surface"], borderwidth=0,
            highlightthickness=0, yscrollincrement=theme.px(30), takefocus=False, height=1)
        self.scrollbar = ttk.Scrollbar(
            self.frame, command=self.canvas.yview, style="Slim.Vertical.TScrollbar",
            takefocus=False)
        self.content = ttk.Frame(self.canvas, style="Surface.TFrame")
        window = self.canvas.create_window(0, 0, window=self.content, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)

        def resized(event):
            self.canvas.itemconfigure(window, width=event.width)
            self._update()

        self.canvas.bind("<Configure>", resized)
        self.content.bind("<Configure>", lambda _event: self._update())
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        _registry(self.canvas.winfo_toplevel()).append(self)

    def retheme(self, theme):
        self.canvas.configure(background=theme.colors["surface"])

    def scrollable(self):
        return self.content.winfo_reqheight() > self.canvas.winfo_height()

    def _update(self):
        height = max(self.content.winfo_reqheight(), 1)
        self.canvas.configure(scrollregion=(0, 0, 1, height))
        if self.scrollable():
            self.scrollbar.pack(side="right", fill="y", before=self.canvas)
        else:
            self.scrollbar.pack_forget()
            self.canvas.yview_moveto(0)

    def wheel(self, event):
        if self.scrollable():
            up = event.num == 4 or event.delta > 0
            self.canvas.yview_scroll(-1 if up else 1, "units")

    def see(self, widget):
        """Bring a control that received keyboard focus into view."""
        if not self.scrollable():
            return
        total = self.content.winfo_reqheight()
        top = widget.winfo_rooty() - self.content.winfo_rooty()
        bottom = top + widget.winfo_height()
        first, last = (share * total for share in self.canvas.yview())
        if top < first:
            self.canvas.yview_moveto(top / total)
        elif bottom > last:
            self.canvas.yview_moveto((bottom - (last - first)) / total)
