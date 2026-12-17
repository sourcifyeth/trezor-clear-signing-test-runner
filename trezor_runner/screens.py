"""Turn the pages of a clear signing flow into the `rendered` form of results.json."""

from __future__ import annotations

import re
import typing as t
from dataclasses import dataclass, field

PROVIDER_PAGE = "ethereum/clear_signing/provider"
INTENT_PAGE = "ethereum/clear_signing/intent"
FIELDS_PAGE = "ethereum/clear_signing"

SUBCALL = re.compile(r"^\(Subcall(?: #(\d+))?\) (.*)$")
SUBCALL_TO = "Subcall to"
UNKNOWN_TOKEN = "Address (Unknown token)"

# An invisible mark for a value that goes on in the next page. The screens do not tell
# if there is a space at this place.
PAGE_BREAK = "\u2063"


@dataclass
class Row:
    label: str
    value: str
    can_be_empty: bool = False


@dataclass
class Rendered:
    intent: str = ""
    owner: str | None = None
    # A value is a string, or a nested call.
    fields: list[tuple[str, str | Rendered]] = field(default_factory=list)
    # Rows that the Trezor adds and that the descriptor does not have.
    extra: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, t.Any]:
        result: dict[str, t.Any] = {"intent": self.intent}
        if self.owner is not None:
            result["owner"] = self.owner
        result["fields"] = [
            {
                "label": label,
                "value": value.replace(PAGE_BREAK, "")
                if isinstance(value, str)
                else value.as_json(),
            }
            for label, value in self.fields
        ]
        return result


def _join_lines(tokens: list[str]) -> str:
    """Join the lines of a paragraph. A "-" before a line break is a hyphen of the screen."""
    text = ""
    for i, token in enumerate(tokens):
        if token == "\n":
            text += "" if i and tokens[i - 1] == "-" else " "
        elif not (token == "-" and i + 1 < len(tokens) and tokens[i + 1] == "\n"):
            text += token
    return text.strip()


def _paragraphs(layout: t.Any) -> list[str]:
    """Read the paragraphs of a page. PAGE_BREAK shows where a text goes on."""
    result = []
    for tokens in layout.find_unique_value_by_key("paragraphs", default=[], only_type=list):
        starts, ends = tokens[:1] == ["..."], len(tokens) > 1 and tokens[-1] == "..."
        text = _join_lines(tokens[starts : len(tokens) - ends])
        result.append(PAGE_BREAK * starts + text)
    return result


def _page_text(layouts: t.Iterable[t.Any]) -> str:
    return " ".join(p for layout in layouts for p in _paragraphs(layout)).replace(
        " " + PAGE_BREAK, ""
    )


@dataclass
class Labels:
    """The labels of the formats that the Trezor received."""

    known: set[str] = field(default_factory=set)
    # Labels of arrays, bytes and strings. Such a field can have no value.
    can_be_empty: set[str] = field(default_factory=set)
    # Labels of the calldata fields of the outer call, in order.
    calldata: list[str] = field(default_factory=list)

    def add(self, record: dict[str, t.Any], outer: bool) -> None:
        for definition in record["field_definitions"]:
            label = definition["label"]
            self.known.add(_squash(label))
            if _can_be_empty(record["parameter_definitions"], definition["path"]):
                self.can_be_empty.add(_squash(label))
            if outer and definition["formatter"] == "FORMATTER_CALLDATA":
                self.calldata.append(label)


def _can_be_empty(parameters: list[t.Any], path: dict[str, t.Any]) -> bool:
    if "slice_start" in path or "slice_end" in path:
        return True
    nodes: t.Any = {"tuple": {"fields": parameters}}
    for step in path.get("path") or []:
        if "tuple" in nodes:
            nodes = nodes["tuple"]["fields"][step]
        elif "array" in nodes:
            nodes = nodes["array"]
    return "path" in path and ("array" in nodes or "dynamic" in nodes)


def _read_rows(layouts: list[t.Any], labels: Labels) -> list[Row]:
    """Read the label and value pairs of the field pages.

    The pages do not tell a label from a value. So the labels of the descriptor are
    necessary to find the rows.
    """
    rows: list[Row] = []
    for layout in layouts:
        for text in _paragraphs(layout):
            match = SUBCALL.match(text)
            name = _squash(match[2] if match else text)
            # A value can have the same text as a label.
            waits = bool(rows) and not rows[-1].value
            if waits and rows[-1].can_be_empty:
                waits = text == rows[-1].label
            is_label = match or name in labels.known or text in (UNKNOWN_TOKEN, SUBCALL_TO)
            if is_label and not waits:
                rows.append(Row(text, "", name in labels.can_be_empty))
            elif text.startswith(PAGE_BREAK) and rows:
                rows[-1].value += text if rows[-1].value else text[1:]
            elif rows:
                rows[-1].value += (" " if rows[-1].value else "") + text
            else:
                rows.append(Row("", text))
    return rows


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def build_rendered(pages: list[tuple[str, t.Any]], labels: Labels) -> Rendered:
    """Build the output. `pages` are (ButtonRequest name, layout) pairs."""

    def text_of(name: str) -> str:
        return _page_text(layout for page, layout in pages if page == name)

    result = Rendered(intent=text_of(INTENT_PAGE), owner=text_of(PROVIDER_PAGE) or None)
    rows = _read_rows([layout for page, layout in pages if page == FIELDS_PAGE], labels)

    waiting = list(labels.calldata)
    calldata_label = waiting[0] if waiting else ""
    nested: Rendered | None = None
    nested_index: str | None = None
    for row in rows:
        match = SUBCALL.match(row.label)
        index, name = (match[1], match[2]) if match else (None, row.label)
        # A nested call starts with its provider. Without a format, it starts with its target.
        is_target = row.label == SUBCALL_TO or (
            name == "To" and index is not None and (nested is None or index != nested_index)
        )
        if row.label == UNKNOWN_TOKEN or (match and name == SUBCALL_TO):
            result.extra.append(f"{row.label}: {row.value}")
        elif is_target or (match and name == "Provider"):
            if waiting and index in (None, "1"):
                calldata_label = waiting.pop(0)
            nested_index = index
            if is_target:
                nested = None
                result.extra.append(f"{row.label}: {row.value}")
            else:
                nested = Rendered(owner=row.value)
                result.fields.append((calldata_label, nested))
        elif match and nested is not None:
            if name == "Intent" and not nested.intent:
                nested.intent = row.value
            else:
                nested.fields.append((name, row.value))
        else:
            nested = None
            result.fields.append((name, row.value))
    return result
