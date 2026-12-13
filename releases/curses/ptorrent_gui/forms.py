"""A form is a list of fields; the cursor is on a field; Enter edits it (a prompt, a choice, a toggle, or the user's own editor for long text). Every edit goes through
``store.act`` so a slow or failing daemon never freezes the keys."""
from __future__ import annotations

from .common import theme
from .ui import LoadedList


class Field:
    """kind: text | secret | lines | area | choice | bool | ro | action.  ``get()`` -> the shown value; ``set(v)`` -> applies an edit (calls the daemon through the screen's app)."""

    def __init__(self, label, kind="ro", get=None, set=None, choices=None, help="", section=False):
        self.label, self.kind, self.get, self.set, self.choices, self.help, self.section = label, kind, get or (lambda: ""), set, choices, help, section


def section(title: str) -> Field:
    return Field(title, "ro", section=True)


def show(f: Field) -> str:
    v = f.get()
    if f.kind == "secret":
        return "(set)" if v else "(not set)"
    if f.kind == "bool":
        return "yes" if v else "no"
    if f.kind in ("lines",) or isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in (v or [])) or "–"
    if f.kind == "area":
        return " ".join(str(v or "").split()) or "–"
    if v is None or v == "":
        return "–"
    return str(v)


class FormScreen(LoadedList):
    """Subclass: ``fetch(d)`` loads the document, ``fields()`` builds the Field list from ``self.data``. Edits call ``f.set(value)``."""
    columns = [("Field", 28), ("Value", 0)]
    searchable = False

    def fields(self) -> list[Field]:
        return []

    def view(self, data) -> list:
        return self.fields()

    def key_of(self, f):
        return f.label

    def cells(self, f) -> list[str]:
        return [("── " + f.label + " ──") if f.section else f.label, "" if f.section else show(f)]

    def row_attr(self, f) -> int:
        if f.section:
            return theme.attr(theme.ACCENT, bold=True)
        return theme.attr(theme.BASE if f.kind not in ("ro",) else theme.DIM)

    def hint(self) -> str:
        f = self.row
        return (f.help or {"ro": "read-only", "bool": "Enter toggles", "choice": "Enter chooses", "action": "Enter runs it"}.get(f.kind, "Enter edits")) if f and not f.section else ""

    def commands(self) -> dict:
        c = dict(super().commands())
        c["enter"] = ("edit", self._open)
        c["right"] = ("edit", self._open)
        return c

    def open_row(self, f: Field) -> None:
        a = self.app
        if f.section:
            return
        if f.kind == "ro":
            v = f.get()
            a.popup(f.label, str(v if not isinstance(v, (list, tuple)) else "\n".join(map(str, v))).splitlines() or ["–"])
        elif f.kind == "action":
            if f.set:
                f.set(None)
        elif f.set is None:
            a.flash("read-only here", bad=False)
        elif f.kind == "bool":
            f.set(not f.get())
        elif f.kind == "choice":
            opts = list(f.choices() if callable(f.choices) else f.choices)
            cur = f.get()
            i = a.choose(f.label, [str(o) for o in opts], start=opts.index(cur) if cur in opts else 0, filterable=len(opts) > 12)
            if i is not None:
                f.set(opts[i])
        elif f.kind in ("text", "secret"):
            v = a.prompt(f"{f.label}: ", "" if f.kind == "secret" else str(f.get() or ""), mask=f.kind == "secret")
            if v is not None:
                f.set(v)
        elif f.kind in ("lines", "area"):
            cur = f.get()
            text = "\n".join(cur) if isinstance(cur, (list, tuple)) else str(cur or "")
            out = a.editor(text, ".txt")
            if out is not None and out != text:
                f.set([x.strip() for x in out.replace(",", "\n").splitlines() if x.strip()] if f.kind == "lines" else out.rstrip("\n"))
