from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk


def _alive(dropdowns):
    dropdowns[:] = [d for d in dropdowns if d.panel.winfo_exists()]
    return dropdowns


def _registry(window):
    """All dropdowns of a window, which shares one handler that closes them on outside clicks."""
    found = getattr(window, "_dropdowns", None)
    if found is None:
        found = window._dropdowns = []

        def clicked(event):
            for dropdown in _alive(found):
                if dropdown.is_open() and not dropdown.contains(event.widget):
                    dropdown.hide()

        window.bind("<Button-1>", clicked, add="+")
    return found


class DropdownList:
    """A floating, scrollable list drawn over the window of the control that owns it."""

    MAX_ROWS = 6
    ROW_HEIGHT = 38

    def __init__(self, theme, anchor, on_choose, min_width=220):
        self.min_width = min_width
        self.theme = theme
        self.anchor = anchor
        self.on_choose = on_choose
        self.rows = []
        self.highlighted = -1
        self.selected = -1
        self.row_height = theme.px(self.ROW_HEIGHT)
        colors = theme.colors
        window = anchor.winfo_toplevel()
        self.panel = tk.Frame(
            window, background=colors["surface"], highlightthickness=1,
            highlightbackground=colors["control"], highlightcolor=colors["control"])
        self.canvas = tk.Canvas(
            self.panel, background=colors["surface"], borderwidth=0, highlightthickness=0,
            takefocus=False, yscrollincrement=self.row_height)
        self.scrollbar = ttk.Scrollbar(self.panel, command=self.canvas.yview,
                                       style="Slim.Vertical.TScrollbar", takefocus=False)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        # Built from family and size: copying a font description rounds the size down on some
        # display densities.
        self.font, self.detail_font = (
            tkfont.Font(root=anchor, family=family, size=size)
            for family, size in (theme.body, theme.small)
        )
        self.canvas.bind("<Motion>", lambda event: self.highlight(self._row_at(event.y)))
        self.canvas.bind("<Button-1>", self._clicked)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(sequence, self._wheel)
        self._siblings = _registry(window)
        self._siblings.append(self)
        # The panel belongs to the window, so it has to go when its control does.
        anchor.bind("<Destroy>", lambda _event: self.panel.destroy(), add="+")

    def retheme(self, theme):
        self.hide()
        self.theme = theme
        colors = theme.colors
        self.panel.configure(
            background=colors["surface"], highlightbackground=colors["control"],
            highlightcolor=colors["control"])
        self.canvas.configure(background=colors["surface"])

    def is_open(self):
        return bool(self.rows)

    def scrollable(self):
        return len(self.rows) > self._visible

    def show(self, rows, selected=-1):
        if not rows:
            self.hide()
            return
        for other in _alive(self._siblings):
            if other is not self:
                other.hide()
        self.rows = list(rows)
        self.selected = selected
        self.highlighted = -1
        self._place()
        self._draw()
        self.canvas.yview_moveto(0)
        if selected >= 0:
            self.highlight(selected)

    def hide(self):
        self.rows = []
        self.highlighted = -1
        self.panel.place_forget()

    def _place(self):
        anchor, window = self.anchor, self.panel.master
        window.update_idletasks()
        gap = self.theme.px(4)
        x = anchor.winfo_rootx() - window.winfo_rootx()
        top = anchor.winfo_rooty() - window.winfo_rooty()
        bottom = top + anchor.winfo_height()
        wanted = min(len(self.rows), self.MAX_ROWS)
        below = window.winfo_height() - bottom - 2 * gap
        above = top - 2 * gap
        upward = below < wanted * self.row_height + 2 and above > below
        space = above if upward else below
        self._visible = max(1, min(wanted, (space - 2) // self.row_height))
        height = self._visible * self.row_height + 2
        self._width = max(anchor.winfo_width(), self.theme.px(self.min_width))
        if x + self._width > window.winfo_width() - self.theme.px(30):
            x += anchor.winfo_width() - self._width
        x = max(0, x)
        y = top - gap - height if upward else bottom + gap
        self.panel.place(x=x, y=y, width=self._width, height=height)
        self.panel.lift()
        # Packed afresh each time: a scrollbar added after the canvas would get no room.
        self.canvas.pack_forget()
        self.scrollbar.pack_forget()
        if self.scrollable():
            self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

    def _fit(self, text, font, width):
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def _draw(self):
        canvas, px, colors = self.canvas, self.theme.px, self.theme.colors
        canvas.delete("all")
        width = self._width - 2 - (px(12) if self.scrollable() else 0)
        for index, (text, detail) in enumerate(self.rows):
            top = index * self.row_height
            middle = top + self.row_height // 2
            tag = f"row{index}"
            canvas.create_rectangle(
                px(4), top + px(2), width - px(4), top + self.row_height - px(2),
                fill=colors["surface"], outline=colors["surface"], width=px(2),
                tags=(tag, f"back{index}"))
            left = px(14)
            if self.selected >= 0:
                if index == self.selected:
                    canvas.create_text(left, middle, text="✓", anchor="w",
                                       font=self.font, fill=colors["text"], tags=(tag,))
                left += px(22)
            room = width - left - px(14)
            detail_width = 0
            if detail:
                detail = self._fit(detail, self.detail_font, room // 2)
                detail_width = self.detail_font.measure(detail) + px(12)
                canvas.create_text(width - px(14), middle, text=detail, anchor="e",
                                   font=self.detail_font, fill=colors["muted"],
                                   tags=(tag, f"detail{index}"))
            canvas.create_text(left, middle, anchor="w", font=self.font, fill=colors["text"],
                               text=self._fit(text, self.font, room - detail_width),
                               tags=(tag,))
        canvas.configure(scrollregion=(0, 0, width, len(self.rows) * self.row_height))

    def highlight(self, index):
        if not 0 <= index < len(self.rows) or index == self.highlighted:
            return
        colors = self.theme.colors
        for row, active in ((self.highlighted, False), (index, True)):
            if row < 0:
                continue
            self.canvas.itemconfigure(
                f"back{row}", fill=colors["selection" if active else "surface"],
                outline=colors["accent" if active else "surface"])
            self.canvas.itemconfigure(
                f"detail{row}", fill=colors["text" if active else "muted"])
        self.highlighted = index

    def move(self, step):
        if not self.rows:
            return
        if self.highlighted < 0:
            index = 0 if step > 0 else len(self.rows) - 1
        else:
            index = (self.highlighted + step) % len(self.rows)
        self.highlight(index)
        first = round(self.canvas.yview()[0] * len(self.rows))
        if index < first:
            self.canvas.yview_moveto(index / len(self.rows))
        elif index >= first + self._visible:
            self.canvas.yview_moveto((index - self._visible + 1) / len(self.rows))

    def row_center(self, index):
        return int(index * self.row_height + self.row_height / 2 - self.canvas.canvasy(0))

    def _row_at(self, y):
        return int(self.canvas.canvasy(y) // self.row_height)

    def _clicked(self, event):
        index = self._row_at(event.y)
        if 0 <= index < len(self.rows):
            self.on_choose(index)
        return "break"

    def _wheel(self, event):
        if self.scrollable():
            up = event.num == 4 or event.delta > 0
            self.canvas.yview_scroll(-1 if up else 1, "units")
        return "break"

    def contains(self, widget):
        path = str(widget)
        return any(
            path == str(owner) or path.startswith(str(owner) + ".")
            for owner in (self.panel, self.anchor.master)
        )


class SelectButton:
    """A button that opens a dropdown to pick one value of a variable."""

    def __init__(self, theme, parent, variable, choices, in_dialog=False):
        self.variable = variable
        self.choices = choices
        self.details = [""] * len(choices)
        prefix = "Dialog" if in_dialog else ""
        self.frame = ttk.Frame(parent, style="Surface.TFrame" if in_dialog else "TFrame")
        self.button = ttk.Button(self.frame, style=f"{prefix}Select.TButton",
                                 command=self.toggle, image=theme.chevron(), compound="right")
        self.button.pack()
        self.dropdown = DropdownList(theme, self.button, self.choose)
        self.button.bind("<Down>", lambda _event: self.move(1))
        self.button.bind("<Up>", lambda _event: self.move(-1))
        self.button.bind("<Return>", lambda _event: self.accept() or self.toggle() or "break")
        self.button.bind("<Escape>", lambda _event: self.dropdown.hide())
        self.button.bind("<FocusOut>", lambda _event: self.dropdown.hide())

    def update(self, details):
        self.details = details
        for text, value in self.choices:
            if value == self.variable.get():
                self.button.configure(text=f"{text}  ")

    def retheme(self, theme):
        self.dropdown.retheme(theme)
        self.button.configure(image=theme.chevron())

    def open(self):
        self.button.focus_set()
        current = [value for _text, value in self.choices].index(self.variable.get())
        pairs = zip(self.choices, self.details, strict=True)
        rows = [(text, detail) for (text, _), detail in pairs]
        self.dropdown.show(rows, current)

    def toggle(self):
        if self.dropdown.is_open():
            self.dropdown.hide()
        else:
            self.open()

    def move(self, step):
        if self.dropdown.is_open():
            self.dropdown.move(step)
        else:
            self.open()
        return "break"

    def accept(self):
        if not self.dropdown.is_open():
            return None
        self.choose(self.dropdown.highlighted)
        return "break"

    def choose(self, index):
        self.dropdown.hide()
        if index >= 0:
            self.variable.set(self.choices[index][1])
