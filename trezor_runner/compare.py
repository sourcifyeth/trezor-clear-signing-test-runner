"""Compare what the Trezor shows with the `expected` block of a test case.

The Trezor does not use the exact text form of the test files. The rules here accept
a different form of the same value, and report it as a warning.
"""

from __future__ import annotations

import re
import typing as t
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .screens import PAGE_BREAK, Rendered

# The firmware has its own symbols for the Ethereum test networks.
TEST_SYMBOLS = {"tETH", "tSEP", "tHOL", "tHOD"}

ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
HEX = re.compile(r"^0x[0-9a-f]*$")
DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:Z| UTC)?$")
AMOUNT = re.compile(r"^(-?[\d,]+(?:\.\d+)?)( Wei)?(?: (.+))?$")


@dataclass
class Context:
    """The facts of the test case that the comparison needs."""

    sender: str = ""  # the `from` of the case
    device_address: str = ""
    # symbol -> decimals, from `dataProvider` and the network
    decimals: dict[str, int] = field(default_factory=dict)
    # address -> names, from `dataProvider`
    names: dict[str, set[str]] = field(default_factory=dict)
    # token symbol -> token names, from `dataProvider`
    token_names: dict[str, set[str]] = field(default_factory=dict)
    # labels of the fields with `visible: optional`
    optional: set[str] = field(default_factory=set)


@dataclass
class Comparison:
    differences: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def squash(text: str) -> str:
    return re.sub(rf"[\s{PAGE_BREAK}]+", "", text)


def _amount(text: str, context: Context) -> tuple[Decimal, str] | None:
    """Read "1,000.5 USDC" or "20 Wei ETH" as a number and a symbol."""
    match = AMOUNT.match(text)
    if not match:
        return None
    try:
        number = Decimal(match[1].replace(",", ""))
    except InvalidOperation:
        return None
    symbol = match[3] or ""
    if match[2] and symbol in context.decimals:
        number = number.scaleb(-context.decimals[symbol])
    return number, symbol


def same_value(expected: str, shown: str, context: Context) -> str | None:
    """Return "" for the same text, a note for the same value, and None if it differs."""
    if PAGE_BREAK in shown:
        # The screens do not tell if the page break is at a space.
        note = same_value(expected, shown.replace(PAGE_BREAK, ""), context)
        return (
            note
            if note is not None
            else same_value(expected, shown.replace(PAGE_BREAK, " "), context)
        )
    if squash(expected) == squash(shown):
        return ""

    if expected.lower() in (context.sender.lower(), context.device_address.lower()) and (
        shown.lower() == context.device_address.lower() or re.match(r"^\S+ #\d+$", shown)
    ):
        return "the Trezor shows its own account for the sender"

    if note := _name_note(expected, shown, context):
        return note

    if HEX.match(expected.lower()) and expected.lower()[2:] == squash(shown).lower():
        return "the Trezor shows no 0x prefix"

    expected_date, shown_date = DATE.match(expected), DATE.match(shown)
    if expected_date and shown_date and expected_date.groups() == shown_date.groups():
        return "the Trezor shows another date form"

    if expected.lower() in ("true", "false") and expected.lower() == shown.lower():
        return "the Trezor shows another boolean form"

    left, right = _amount(expected, context), _amount(shown, context)
    if left and right:
        if left == right:
            return "the Trezor shows another number form"
        if left[0] == right[0] and left[1].lower() == right[1].lower():
            return f"the Trezor shows the symbol as {right[1]}"
        tokens = context.token_names
        if left[0] == right[0] and left[1] == "ETH" and right[1] in TEST_SYMBOLS - set(tokens):
            return f"the Trezor shows {right[1]} as the native symbol of the test network"
        raw_expected = left[1] == "" and left[0] == left[0].to_integral_value()
        if raw_expected and right[1] == "UNKN" and left[0] == right[0]:
            return "the Trezor shows UNKN as the symbol of an unknown token"
        digits = re.sub(r"\D", "", shown.split(" ")[0])
        if raw_expected and right[1] and digits.strip("0") == str(left[0]).strip("0"):
            return f"the Trezor knows the token {right[1]}, but the test file does not"
    return None


def _name_note(expected: str, shown: str, context: Context) -> str | None:
    """Accept a name for an address, and an address for a name."""
    if ADDRESS.match(shown):
        if expected in context.names.get(shown.lower(), ()):
            return "the Trezor shows the address and not the name"
        return None
    if ADDRESS.match(expected):
        owners = {a for a, names in context.names.items() if shown in names}
        # A name of another address is an error. An unknown name comes from the firmware.
        if (not owners or expected.lower() in owners) and not HEX.match(shown.lower()):
            return f"the Trezor shows the name {shown!r} and not the address"
        return None
    if shown in context.token_names.get(expected, ()):
        return "the Trezor shows the token name and not the ticker"
    return None


def _text(intent: t.Any) -> str:
    """Return the text of an intent. The converter uses "en", else the first text."""
    if isinstance(intent, dict):
        return intent.get("en") or next(iter(intent.values()), "")
    return intent or ""


def _by_label(fields: t.Iterable[tuple[str, t.Any]]) -> dict[str, list[t.Any]]:
    groups: dict[str, list[t.Any]] = {}
    for label, value in fields:
        groups.setdefault(squash(label), []).append(value)
    return groups


def _split(shown: str, expected: list[str], context: Context) -> list[str] | None:
    """Split the one value that the Trezor shows for an array."""
    # Keep the separators, because the page break can be inside an element.
    words = re.split(rf"([ {PAGE_BREAK}])", shown)
    dead_ends: set[tuple[int, int]] = set()

    def split_from(item: int, word: int) -> list[str] | None:
        if item == len(expected):
            return [] if word >= len(words) else None
        if (item, word) in dead_ends:
            return None
        for end in range(word + 1, len(words) + 1, 2):
            candidate = "".join(words[word:end])
            if same_value(expected[item], candidate, context) is not None:
                rest = split_from(item + 1, end + 1)
                if rest is not None:
                    return [candidate, *rest]
        dead_ends.add((item, word))
        return None

    return split_from(0, 0)


def compare(expected: dict[str, t.Any], rendered: Rendered, context: Context) -> Comparison:
    result = Comparison()
    _compare(expected, rendered, context, "", result)
    result.warnings = list(dict.fromkeys(result.warnings))
    return result


def _compare(
    expected: dict[str, t.Any],
    rendered: Rendered,
    context: Context,
    where: str,
    result: Comparison,
) -> None:
    def differ(name: str, want: object, got: object) -> None:
        text = f"{where}{name}: expected {want!r}, the Trezor shows {got!r}"
        result.differences.append(text.replace(repr(PAGE_BREAK)[1:-1], ""))

    intent = _text(expected.get("intent"))
    if squash(intent) != squash(rendered.intent):
        differ("intent", intent, rendered.intent)

    # The Trezor shows "<owner>: <contract name>".
    owner = expected.get("owner")
    if owner and not squash(rendered.owner or "").lower().startswith(squash(owner).lower()):
        differ("owner", owner, rendered.owner)

    wanted = _by_label((f.get("label", ""), f.get("value")) for f in expected.get("fields", []))
    shown = _by_label(rendered.fields)
    names = {squash(label): label for label, _ in rendered.fields}
    names |= {squash(f.get("label", "")): f.get("label", "") for f in expected.get("fields", [])}

    for key, values in wanted.items():
        name = names[key]
        got = shown.pop(key, [])
        if not got and name in context.optional:
            result.warnings.append(f"the Trezor does not show the optional field {name!r}")
            continue
        if len(got) == 1 and len(values) > 1 and isinstance(got[0], str):
            if all(isinstance(v, str) for v in values):
                parts = _split(got[0], values, context)
                if parts is None:
                    differ(name, values, got[0])
                    continue
                result.warnings.append("the Trezor shows the elements of an array in one field")
                _expand(rendered, name, parts)
                got = parts
        if len(got) != len(values):
            differ(name, values, got if got else None)
            continue
        for want, have in zip(values, got, strict=True):
            if isinstance(want, dict) and isinstance(have, Rendered):
                _compare(want, have, context, f"{where}{name} > ", result)
            elif isinstance(want, str) and isinstance(have, str):
                note = same_value(want, have, context)
                if note is None:
                    differ(name, want, have)
                elif note:
                    result.warnings.append(note)
            elif isinstance(want, str) and HEX.match(want.lower()):
                result.warnings.append("the Trezor decodes a nested call that has no descriptor")
            else:
                differ(name, want, have.as_json() if isinstance(have, Rendered) else have)
    for key, values in shown.items():
        # An array without elements has a label and no value.
        if any(values):
            differ(names[key], None, values)

    # Compare the order of the labels that have the same number of values on both sides.
    want_order = [squash(f.get("label", "")) for f in expected.get("fields", [])]
    shown_order = [squash(label) for label, _ in rendered.fields]
    common = {k for k in want_order if want_order.count(k) == shown_order.count(k)}
    want_order = [names[k] for k in want_order if k in common]
    shown_order = [names[k] for k in shown_order if k in common]
    if want_order != shown_order:
        differ("order of the fields", want_order, shown_order)


def _expand(rendered: Rendered, name: str, parts: list[str]) -> None:
    """Write each element of an array as its own field, as the test files do."""
    fields: list[tuple[str, str | Rendered]] = []
    for label, value in rendered.fields:
        if squash(label) == squash(name):
            fields.extend((label, part) for part in parts)
        else:
            fields.append((label, value))
    rendered.fields = fields
