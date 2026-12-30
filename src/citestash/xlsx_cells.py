import re
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element

from openpyxl.formula.translate import Translator
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format, is_timedelta_format
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, from_excel

X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def string(node: Element) -> str:
    return "".join(
        child.text or "" if child.tag == X + "t" else child.findtext(X + "t", "")
        for child in node
        if child.tag in (X + "t", X + "r")
    )


def formats(styles: Element) -> list[str]:
    codes = dict(BUILTIN_FORMATS)
    for node in styles.findall(X + "numFmts/" + X + "numFmt"):
        code = node.attrib["formatCode"]
        if len(code) > 1024:
            raise ValueError("oversized format")
        codes[int(node.attrib["numFmtId"])] = code
    return [
        codes.get(int(xf.get("numFmtId", "0")), "")
        for xf in styles.findall(X + "cellXfs/" + X + "xf")
    ]


def _number(raw: str, code: str, mac: bool) -> str:
    if len(raw) > 128:
        raise ValueError("oversized number")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("invalid number") from exc
    if not value.is_finite() or abs(value.as_tuple().exponent) > 400:
        raise ValueError("invalid number")
    if is_date_format(code):
        epoch = MAC_EPOCH if mac else WINDOWS_EPOCH
        if is_timedelta_format(code):
            return f"duration {from_excel(float(value), timedelta=True)} (serial {raw})"
        if not mac and 60 <= value < 61:
            return f"1900-02-29 (Excel leap-year anomaly, serial {raw})"
        stamp = from_excel(float(value), epoch)
        if isinstance(stamp, time) and re.search("[yd]", code, re.IGNORECASE):
            stamp = datetime.combine(epoch.date(), stamp)
        if isinstance(stamp, datetime) and stamp.time() == time():
            stamp = stamp.date()
        return f"{stamp.isoformat()} (serial {raw})"
    if "%" in re.sub(r'"[^"]*"|\\.', "", code.split(";")[0]):
        sign, digits, exponent = value.as_tuple()
        percent = Decimal((sign, digits, exponent + 2))
        return f"{percent:f}% (raw {raw})"
    return raw


@dataclass
class CellReader:
    strings: list[str]
    styles: list[str]
    mac: bool
    shared: dict[str, tuple[str, str]] = field(default_factory=dict)

    def value(self, cell: Element, address: str) -> tuple[str, bool]:
        kind = cell.get("t", "n")
        raw = cell.findtext(X + "v")
        formula = cell.find(X + "f")
        text = ""
        if kind == "inlineStr":
            node = cell.find(X + "is")
            if node is not None:
                text = string(node)
        elif raw:
            if kind == "s":
                if not raw.isdecimal():
                    raise ValueError("invalid string index")
                text = self.strings[int(raw)]
            elif kind == "b":
                text = {"0": "FALSE", "1": "TRUE", "true": "TRUE", "false": "FALSE"}[
                    raw
                ]
            elif kind == "e":
                text = f"error {raw}"
            elif kind in ("d", "str"):
                text = raw
            elif kind == "n":
                style = int(cell.get("s", "0"))
                if style < 0:
                    raise ValueError("invalid style")
                code = self.styles[style] if style or self.styles else ""
                text = _number(raw, code, self.mac)
            else:
                raise ValueError("unknown cell type")
        if formula is None:
            return text, kind in ("s", "inlineStr", "str")
        expression = formula.text or ""
        if formula.get("t") == "shared":
            key = formula.attrib["si"]
            if expression:
                self.shared[key] = (address, expression)
            else:
                origin, base = self.shared[key]
                expression = Translator("=" + base, origin=origin).translate_formula(
                    address
                )[1:]
        if not expression:
            raise ValueError("missing formula")
        cached = f"cached value: {text}" if raw or text else "no cached value"
        return f"formula ={expression} [{cached}]", False
