from __future__ import annotations

import base64
import tkinter as tk
from functools import lru_cache
from math import hypot
from tkinter import font as tkfont
from tkinter import ttk


def load_image(master, path):
    """A PhotoImage from a PNG file, read here and handed to Tk as data."""
    data = base64.b64encode(path.read_bytes())
    try:
        return tk.PhotoImage(master=master, data=data)
    except tk.TclError as error:
        # Tk has been seen to fail with an empty message, so say all that is known.
        try:
            details = master.tk.eval("set errorInfo")
        except tk.TclError:
            details = ""
        raise tk.TclError(f"Cannot show {path.name}: {error} {details}".strip()) from error


PALETTES = {
    "light": {
        "background": "#f0fcf7", "surface": "#ffffff",
        "stripe": "#f6fdfa", "hover": "#daf6eb", "border": "#c5eddd", "control": "#537a6c",
        "text": "#08241a", "muted": "#325747",
        "accent": "#007a5e", "accent_hover": "#006951", "accent_pressed": "#005844",
        "on_accent": "#ffffff", "soft": "#c2f2df", "soft_text": "#004433",
        "selection": "#b6efd9", "danger": "#a81c12", "danger_soft": "#fcebe9",
        "on_danger": "#ffffff", "warning": "#8a4b08", "success": "#166534",
        "focus": "#006951",
    },
    "dark": {
        "background": "#1c1c1e", "surface": "#252528",
        "stripe": "#2b2b2f", "hover": "#38383c", "border": "#3a3a3f", "control": "#85858c",
        "text": "#f5f5f7", "muted": "#bcbcc2",
        "accent": "#ffd60a", "accent_hover": "#ffe04d", "accent_pressed": "#e6c000",
        "on_accent": "#1d1600", "soft": "#4a3b00", "soft_text": "#ffeea3",
        "selection": "#4a3b00", "danger": "#ff9d94", "danger_soft": "#43201d",
        "on_danger": "#2a0503", "warning": "#fbbf24", "success": "#4ade80",
        "focus": "#ffd60a",
    },
    "contrast": {
        "background": "#000000", "surface": "#000000",
        "stripe": "#141414", "hover": "#2b2b2b", "border": "#8c8c8c", "control": "#ffffff",
        "text": "#ffffff", "muted": "#e8e8e8",
        "accent": "#ffd60a", "accent_hover": "#ffe45c", "accent_pressed": "#e6c000",
        "on_accent": "#000000", "soft": "#3a3000", "soft_text": "#ffe45c",
        "selection": "#584700", "danger": "#ffb3ab", "danger_soft": "#3a0000",
        "on_danger": "#000000", "warning": "#ffd60a", "success": "#6dff9d",
        "focus": "#ffd60a",
    },
}


def contrast(first, second):
    """WCAG 2 contrast ratio between two #rrggbb colours."""
    def luminance(colour):
        linear = [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            for c in (v / 255 for v in _channels(colour))
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


SAMPLES = 4


def _channels(colour):
    return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]


def _inside(x, y, size, inset, radius):
    low, high = inset, size - inset
    if not (low <= x <= high and low <= y <= high):
        return False
    near_x = min(max(x, low + radius), high - radius)
    near_y = min(max(y, low + radius), high - radius)
    return (x - near_x) ** 2 + (y - near_y) ** 2 <= radius ** 2


def _signed_distance(x, y, size, radius):
    """Distance to the edge of a rounded square: negative inside, positive outside."""
    qx = abs(x - size / 2) - (size / 2 - radius)
    qy = abs(y - size / 2) - (size / 2 - radius)
    outside = hypot(max(qx, 0), max(qy, 0))
    return outside + min(max(qx, qy), 0) - radius


@lru_cache(maxsize=512)
def rounded_pixels(size, radius, fill, border, background, width=1):
    """Pixel rows of a smooth rounded square with a border.

    Only pixels crossed by an edge are sampled, and one quarter is mirrored onto the rest, which
    keeps theme changes quick.
    """
    palette = [_channels(c) for c in (fill, border, background)]
    solid = [fill.lower(), border.lower(), background.lower()]
    inner = max(radius - width, 0)
    clear = 0.75

    def sampled(column, row):
        total = [0, 0, 0]
        for sy in range(SAMPLES):
            for sx in range(SAMPLES):
                x = column + (sx + 0.5) / SAMPLES
                y = row + (sy + 0.5) / SAMPLES
                if _inside(x, y, size, width, inner):
                    colour = palette[0]
                elif _inside(x, y, size, 0, radius):
                    colour = palette[1]
                else:
                    colour = palette[2]
                total = [a + b for a, b in zip(total, colour, strict=True)]
        return "#" + "".join(f"{round(v / SAMPLES ** 2):02x}" for v in total)

    def pixel(column, row):
        if radius >= width:
            distance = _signed_distance(column + 0.5, row + 0.5, size, radius)
            if distance < -width - clear:
                return solid[0]
            if distance > clear:
                return solid[2]
            if -width + clear < distance < -clear:
                return solid[1]
        return sampled(column, row)

    half = (size + 1) // 2
    quarter = [[pixel(column, row) for column in range(half)] for row in range(half)]
    top = [tuple(line + line[: size - half][::-1]) for line in quarter]
    return tuple(top + top[: size - half][::-1])


def ringed_pixels(size, radius, fill, ink, background, gap, ring):
    """A filled rounded square with a ring drawn inside it, for focus on filled buttons."""
    rows = [list(row) for row in rounded_pixels(size, radius, fill, fill, background)]
    for inset, colour, behind in ((gap, ink, fill), (gap + ring, fill, ink)):
        inner = rounded_pixels(size - 2 * inset, max(radius - inset, 1), colour, colour, behind)
        for number, row in enumerate(inner):
            rows[inset + number][inset:size - inset] = row
    return rows


def _distance(x, y, start, end):
    (ax, ay), (bx, by) = start, end
    dx, dy = bx - ax, by - ay
    along = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return ((x - ax - along * dx) ** 2 + (y - ay - along * dy) ** 2) ** 0.5


def chevron_pixels(width, height, stroke, colour, background):
    half = stroke / 2
    tip = (width / 2, height - half - 0.5)
    arms = ((half + 0.5, half + 0.5), (width - half - 0.5, half + 0.5))
    front, back = _channels(colour), _channels(background)
    rows = []
    for row in range(height):
        pixels = []
        for column in range(width):
            hits = sum(
                min(_distance(column + (sx + 0.5) / SAMPLES, row + (sy + 0.5) / SAMPLES,
                              arm, tip) for arm in arms) <= half
                for sy in range(SAMPLES) for sx in range(SAMPLES)
            )
            share = hits / SAMPLES ** 2
            mixed = [round(f * share + b * (1 - share)) for f, b in zip(front, back, strict=True)]
            pixels.append("#" + "".join(f"{v:02x}" for v in mixed) if hits else None)
        rows.append(pixels)
    return rows


def _font_family(root):
    if root.tk.call("tk", "windowingsystem") == "aqua":
        return tkfont.nametofont("TkDefaultFont", root=root).actual("family")
    available = set(tkfont.families(root))
    for family in ("Inter", "Segoe UI", "Ubuntu Sans", "Ubuntu", "Noto Sans", "DejaVu Sans"):
        if family in available:
            return family
    return tkfont.nametofont("TkDefaultFont", root=root).actual("family")


class Theme:
    def __init__(self, root, name="light", zoom=100):
        self.root = root
        self.name = name
        self.zoom = zoom
        self.colors = c = PALETTES[name]
        aqua = root.tk.call("tk", "windowingsystem") == "aqua"
        display = 1.0 if aqua else max(1.0, root.winfo_fpixels("1i") / 96)
        self.scale = display * zoom / 100
        base = round((13 if aqua else 10) * zoom / 100)
        family = _font_family(root)
        self.body = (family, base)
        self.small = (family, base - 1)
        self.fine = (family, base - 2)
        self.bold = (family, base, "bold")
        self.heading = (family, base + 3, "bold")
        self.title = (family, base + 7, "bold")
        self.style = ttk.Style(root)
        # Image elements cannot be redefined, so each look gets its own ttk theme, built once.
        ttk_name = f"hosts-{name}-{zoom}"
        self._new = ttk_name not in self.style.theme_names()
        if self._new:
            self.style.theme_create(ttk_name, parent="clam")
        self.style.theme_use(ttk_name)
        if not hasattr(root, "_theme_images"):
            root._theme_images = []
        root.configure(background=c["background"])
        root.option_add("*Toplevel.background", c["surface"])
        if self._new:
            self._configure()

    def px(self, value):
        return round(value * self.scale)

    def chevron(self):
        """A smooth downward chevron; pixels outside the stroke stay transparent."""
        name = f"{self.name}-{self.scale}"
        cache = self.root.__dict__.setdefault("_chevrons", {})
        if name not in cache:
            width, height = self.px(14), self.px(9)
            image = tk.PhotoImage(master=self.root, width=width, height=height)
            rows = chevron_pixels(width, height, self.px(2) * 0.9,
                                  self.colors["muted"], self.colors["surface"])
            for y, row in enumerate(rows):
                for x, colour in enumerate(row):
                    if colour:
                        image.put(colour, (x, y))
            cache[name] = image
        return cache[name]

    def _image(self, fill, border, background, radius=8, width=1):
        radius = self.px(radius)
        size = radius * 2 + self.px(8)
        return self._photo(rounded_pixels(size, radius, fill, border, background, width))

    def _ringed_image(self, fill, ink, background, radius=8):
        radius = self.px(radius)
        size = radius * 2 + self.px(8)
        return self._photo(ringed_pixels(
            size, radius, fill, ink, background, self.px(2), self.px(2)))

    def _photo(self, rows):
        image = tk.PhotoImage(master=self.root, width=len(rows[0]), height=len(rows))
        image.put(" ".join("{" + " ".join(row) + "}" for row in rows))
        self.root._theme_images.append(image)
        return image

    def _surface(self, style, element, normal, *states, radius=8):
        name = f"{style}.surface"
        self.style.element_create(
            name, "image", normal, *states,
            border=self.px(radius) + 1, padding=0, sticky="nswe",
        )
        self.style.layout(style, [(name, {"sticky": "nswe", "children": [
            (f"{element}.padding", {"sticky": "nswe", "children": [
                (f"{element}.{'textarea' if element == 'Entry' else 'label'}",
                 {"sticky": "nswe"})]})]})])

    def _button(self, name, behind, text, fill, border, hover, pressed):
        c, ring = self.colors, self.px(2)
        style = f"{name}.TButton"
        # A ring in the focus colour would vanish on a button filled with that colour, so
        # filled buttons show it inside, in their text colour.
        if fill in (c["accent"], c["danger"]):
            focused = self._ringed_image(fill, text, behind)
        else:
            focused = self._image(fill, c["focus"], behind, width=ring + 1)
        self._surface(
            style, "Button",
            self._image(fill, border, behind),
            ("disabled", self._image(behind, c["border"], behind)),
            ("pressed", self._image(pressed, border, behind)),
            ("focus", focused),
            ("active", self._image(hover, border, behind)),
        )
        self.style.configure(style, font=self.bold, foreground=text, background=behind,
                             padding=(self.px(16), self.px(8)), anchor="center")
        self.style.map(style, foreground=[("disabled", c["muted"])],
                       background=[("active", behind)])

    def _tabs(self):
        c, px = self.colors, self.px
        behind, name = c["background"], "Tab.TRadiobutton"

        def image(fill, ring=None, bar=False):
            radius = px(8)
            size = radius * 2 + px(8)
            rows = [list(row) for row in rounded_pixels(
                size, radius, fill, ring or fill, behind, px(2) if ring else 1)]
            if bar:
                for row in rows[-px(3):]:
                    row[:] = [c["accent"]] * size
            return self._photo(rows)

        self._surface(
            name, "Radiobutton", image(behind),
            (("selected", "focus"), image(behind, c["focus"], bar=True)),
            ("selected", image(behind, bar=True)),
            ("focus", image(behind, c["focus"])),
            ("active", image(c["hover"])),
        )
        self.style.configure(name, font=self.bold, foreground=c["muted"], background=behind,
                             padding=(px(16), px(8)), anchor="center")
        self.style.map(name, foreground=[("selected", c["text"]), ("active", c["text"])],
                       background=[("active", behind)])

    def _configure(self):
        style, c, px = self.style, self.colors, self.px
        ring = px(2)
        style.configure(".", font=self.body, background=c["background"], foreground=c["text"],
                        troughcolor=c["surface"], focuscolor=c["focus"])

        for prefix, behind in (("", c["background"]), ("Dialog", c["surface"])):
            self._button(f"{prefix}Primary", behind, c["on_accent"], c["accent"], c["accent"],
                         c["accent_hover"], c["accent_pressed"])
            self._button(f"{prefix}Secondary", behind, c["text"], c["surface"], c["control"],
                         c["hover"], c["hover"])
            self._button(f"{prefix}Danger", behind, c["danger"], c["surface"], c["danger"],
                         c["danger_soft"], c["danger_soft"])
        self._button("DialogDestroy", c["surface"], c["on_danger"], c["danger"], c["danger"],
                     c["danger"], c["danger"])
        for full, element, behind, idle, anchor, padding in (
            ("Segment.TRadiobutton", "Radiobutton", c["background"], c["control"], "center",
             (px(14), px(6))),
            ("DialogSegment.TRadiobutton", "Radiobutton", c["surface"], c["control"], "center",
             (px(14), px(5))),
            ("Option.TRadiobutton", "Radiobutton", c["surface"], c["border"], "w",
             (px(18), px(14))),
        ):
            self._surface(
                full, element,
                self._image(c["surface"], idle, behind),
                (("selected", "focus"),
                 self._image(c["soft"], c["focus"], behind, width=ring + 1)),
                ("selected", self._image(c["soft"], c["accent"], behind, width=ring)),
                ("focus", self._image(c["surface"], c["focus"], behind, width=ring + 1)),
                ("active", self._image(c["hover"], idle, behind)),
            )
            style.configure(full, font=self.body, foreground=c["text"], background=behind,
                            padding=padding, anchor=anchor)
            style.map(full, foreground=[("selected", c["soft_text"])],
                      background=[("active", behind)])

        for prefix, behind in (("", c["background"]), ("Dialog", c["surface"])):
            self._button(f"{prefix}Select", behind, c["text"], c["surface"], c["control"],
                         c["hover"], c["hover"])
            style.configure(f"{prefix}Select.TButton", font=self.body, padding=(px(14), px(6)))

        self._button("Footer", c["background"], c["text"], c["surface"], c["control"],
                     c["hover"], c["hover"])
        style.configure("Footer.TButton", font=self.small, padding=(px(12), px(3)))
        self._tabs()

        for prefix, behind, font in (("", c["background"], self.fine),
                                     ("Dialog", c["surface"], self.body)):
            name = f"{prefix}Link.TButton"
            self._surface(
                name, "Button",
                self._image(behind, behind, behind),
                ("pressed", self._image(c["hover"], c["hover"], behind)),
                ("focus", self._image(behind, c["focus"], behind, width=ring)),
                ("active", self._image(c["hover"], c["hover"], behind)),
            )
            style.configure(name, font=(*font, "underline"), foreground=c["accent"],
                            background=behind, padding=(px(6), px(2)), anchor="w")
            style.map(name, background=[("active", behind)])

        for name, behind in (
            ("Search", c["background"]), ("Combo", c["surface"]), ("Form", c["surface"]),
        ):
            full = f"{name}.TEntry"
            self._surface(
                full, "Entry",
                self._image(c["surface"], c["control"], behind),
                ("disabled", self._image(c["stripe"], c["border"], behind)),
                ("focus", self._image(c["surface"], c["focus"], behind, width=ring)),
            )
            right = px(38) if name == "Combo" else px(12)
            style.configure(full, padding=(px(12), px(9), right, px(9)), foreground=c["text"],
                            insertcolor=c["text"], selectbackground=c["selection"],
                            selectforeground=c["text"], background=behind)
            style.map(full, foreground=[("disabled", c["muted"])])

        style.configure("Chevron.TLabel", background=c["surface"], padding=0)

        style.element_create(
            "Editor.TFrame.surface", "image",
            self._image(c["surface"], c["control"], c["surface"]),
            ("focus", self._image(c["surface"], c["focus"], c["surface"], width=ring)),
            border=px(8) + 1, padding=0, sticky="nswe",
        )
        style.layout("Editor.TFrame", [("Editor.TFrame.surface", {"sticky": "nswe"})])
        style.configure("Editor.TFrame", background=c["surface"])

        style.element_create(
            "Card.surface", "image",
            self._image(c["surface"], c["border"], c["background"], radius=12),
            ("focus", self._image(c["surface"], c["focus"], c["background"],
                                  radius=12, width=ring)),
            border=px(12) + 1, padding=0, sticky="nswe",
        )
        style.layout("Card.TFrame", [("Card.surface", {"sticky": "nswe"})])
        style.configure("Card.TFrame", background=c["background"])

        style.configure("Surface.TFrame", background=c["surface"])
        labels = {
            "Title": (self.title, c["text"], c["background"]),
            "Muted": (self.small, c["muted"], c["background"]),
            "Fine": (self.fine, c["muted"], c["background"]),
            "Tone": (self.body, c["text"], c["background"]),
            "Heading": (self.heading, c["text"], c["surface"]),
            "Field": (self.bold, c["text"], c["surface"]),
            "Body": (self.body, c["text"], c["surface"]),
            "Hint": (self.small, c["muted"], c["surface"]),
            "Error": (self.small, c["danger"], c["surface"]),
            "Warning": (self.small, c["warning"], c["surface"]),
            "Placeholder": (self.body, c["muted"], c["surface"]),
            "Empty": (self.body, c["muted"], c["surface"]),
        }
        for name, (font, foreground, background) in labels.items():
            style.configure(f"{name}.TLabel", font=font, foreground=foreground,
                            background=background)

        style.layout("Hosts.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Hosts.Treeview", background=c["surface"],
                        fieldbackground=c["surface"], foreground=c["text"],
                        borderwidth=0, rowheight=px(40), font=self.body)
        style.map("Hosts.Treeview", background=[("selected", c["selection"])],
                  foreground=[("selected", c["text"])])
        style.configure("Hosts.Treeview.Cell", padding=(px(10), 0))
        style.configure("Hosts.Treeview.Item", padding=(px(2), 0))
        style.configure(
            "Hosts.Treeview.Heading", font=(self.small[0], self.small[1], "bold"),
            foreground=c["muted"], background=c["surface"], relief="flat", borderwidth=1,
            bordercolor=c["surface"], lightcolor=c["surface"], darkcolor=c["border"],
            padding=(px(10), px(10)),
        )
        style.map("Hosts.Treeview.Heading", background=[("active", c["surface"])])

        style.layout("Slim.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
            "sticky": "ns", "children": [
                ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        thumb = c["control"]
        style.configure(
            "Slim.Vertical.TScrollbar", troughcolor=c["surface"], background=thumb,
            bordercolor=c["surface"], lightcolor=thumb, darkcolor=thumb,
            gripcount=0, width=px(10), arrowsize=px(10),
        )
        style.map("Slim.Vertical.TScrollbar", background=[("active", c["text"])])
