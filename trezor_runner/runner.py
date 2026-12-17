"""Run the cases of a test file and write results.json and the screens."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import signal
import sys
import time
import typing as t
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

from trezorlib.exceptions import TrezorFailure

from .compare import Context, compare
from .descriptors import CaseSource, Converted, convert, networks
from .device import Device, Page, Recording
from .screens import build_rendered
from .transaction import Transaction, UnsupportedTransaction, decode_transaction

RUNNER = "trezor-clear-signing-test-runner"

# The spec versions that the Trezor claims. Newer features are `skipped`.
SPEC_VERSIONS = ["2.0.0"]

# The firmware does not clear-sign longer calldata.
MAX_CALLDATA = 6144

# The converter writes the label with repr().
OPTIONAL_LABEL = re.compile(r"""\(label ('.*'|".*")\)$""")

# Seconds. A usual case is shorter than one second.
CASE_TIMEOUT = 120

Json = dict[str, t.Any]


@dataclass
class Skip(Exception):
    """The Trezor cannot give a result for this case."""

    reason: str


def run_file(device: Device, test_file: Path, screens: Path | None, log: t.Callable[[str], None]):
    """Run all cases of a test file. Return the content of results.json."""
    data = json.loads(test_file.read_text())
    cases = []
    for number, case in enumerate(data["tests"]):
        start = time.monotonic()
        result: Json = {"id": case["id"]} if "id" in case else {}
        result["description"] = case.get("description", "")
        recording = Recording(address="")
        try:
            with time_limit(CASE_TIMEOUT):
                result |= run_case(device, test_file, data, case, recording)
        except Skip as e:
            result |= {"status": "skipped", "message": e.reason}
        except Exception as e:
            # The emulator can be in the middle of a flow. Start it again.
            result |= {"status": "error", "message": f"{type(e).__name__}: {e}"}
            device.restart()
        result["durationMs"] = round((time.monotonic() - start) * 1000)
        if recording.pages:
            result["display"] = _display(recording)
            if screens is not None:
                result["screens"] = save_screens(recording.pages, screens, number)
        log(f"{result['status']:<8} {result['description']}" + _note(result))
        cases.append(result)
    return {
        "runner": f"{RUNNER}@{version(RUNNER)}",
        "implementation": f"trezor-firmware-{device.model}@{device.version}",
        "specVersions": SPEC_VERSIONS,
        "cases": cases,
    }


@contextmanager
def time_limit(seconds: int) -> t.Iterator[None]:
    """Stop a case when the emulator does not answer."""

    def stop(*_: object) -> None:
        raise TimeoutError(f"The emulator gave no result in {seconds} seconds.")

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def _note(result: Json) -> str:
    return f"\n         {result['message']}" if result.get("message") else ""


def _display(recording: Recording) -> str:
    if recording.blind_signed:
        return "blind"
    if any(page.name.startswith("ethereum/clear_signing") for page in recording.pages):
        return "clear"
    return "builtin"


def save_screens(pages: list[Page], folder: Path, number: int) -> list[Json]:
    folder.mkdir(parents=True, exist_ok=True)
    result = []
    for i, page in enumerate(pages):
        name = f"{number:03}-{i:02}.png"
        shutil.copyfile(page.image, folder / name)
        result.append(
            {
                "file": f"{folder.name}/{name}",
                "title": page.layout.title(),
                "text": page.layout.text_content(),
            }
        )
    return result


def run_case(device: Device, test_file: Path, data: Json, case: Json, recording: Recording) -> Json:
    expected = case["expected"]
    if "valid" in expected:
        raise Skip("The Trezor does not validate descriptors.")
    if "data" in case:
        raise Skip("The Trezor does not support EIP-712 descriptors.")
    until = case.get("until")
    if until and _version(until) <= max(map(_version, SPEC_VERSIONS)):
        raise Skip(f"The case applies only to spec versions before {until}.")
    try:
        tx = decode_transaction(case["rawTx"])
    except UnsupportedTransaction as e:
        raise Skip(f"The Trezor cannot sign this transaction: {e}.") from None

    descriptor = (test_file.parent / data["descriptor"]).resolve()
    converted = convert(descriptor)
    provider = data.get("dataProvider") or {}
    source = CaseSource(descriptor, provider, (tx.chain_id, tx.to, tx.selector))
    key = converted.format_key(tx.selector)
    no_match = expected.get("match") is False

    try:
        device.sign(tx, source, recording)
    except TrezorFailure as e:
        # The firmware cancels when a `mustMatch` value is not in the list.
        if no_match and source.format_found:
            return {"status": "pass", "rendered": {"match": False}}
        # The firmware checks vault calls itself, also when it has the format.
        own_check = not source.format_requested or "vault transaction" in str(e)
        if own_check and not recording.pages:
            raise Skip(f"The Trezor refuses this transaction without the descriptor: {e}") from e
        raise

    if not source.format_requested or _display(recording) == "builtin":
        raise Skip(_why_not_requested(tx, recording))
    if not source.format_found:
        problems = converted.problems(key) if key else []
        if problems:
            raise Skip("The Trezor does not support this format: " + "; ".join(problems))
        if no_match:
            return {"status": "pass", "rendered": {"match": False}}
        return {
            "status": "fail",
            "rendered": {"intent": "", "fields": []},
            "message": "The descriptor has no format for the contract and function of the "
            "transaction, so the Trezor shows the raw data.",
        }
    if recording.blind_signed:
        if no_match:
            return {"status": "pass", "rendered": {"match": False}}
        return {
            "status": "fail",
            "rendered": {"intent": "", "fields": []},
            "message": "The Trezor refused the format and shows the raw data. A frequent reason "
            "is a value that the format cannot show, such as an unknown enum key.",
        }

    rendered = build_rendered([(p.name, p.layout) for p in recording.pages], source.labels)
    if no_match:
        return {
            "status": "fail",
            "rendered": rendered.as_json(),
            "message": "The descriptor must not match, but the Trezor uses it.",
        }

    adjustments = _adjustments(converted, key)
    comparison = compare(expected, rendered, _context(data, case, tx, recording, adjustments))
    result: Json = {
        "status": "fail" if comparison.differences else "pass",
        "rendered": rendered.as_json(),
        "format": key,
        "chainId": tx.chain_id,
    }
    if comparison.differences:
        result["message"] = "; ".join(comparison.differences)
    warnings = comparison.warnings + [f"the Trezor also shows: {row}" for row in rendered.extra]
    warnings += [f"converter: {text}" for text in adjustments]
    if warnings:
        result["warnings"] = warnings
    return result


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("-")[0].split("."))


def _why_not_requested(tx: Transaction, recording: Recording) -> str:
    if len(tx.data) < 4:
        return "The transaction calls no function, so the Trezor uses no descriptor."
    if len(tx.data) > MAX_CALLDATA:
        return (
            f"The calldata has {len(tx.data)} bytes. The Trezor shows the raw data "
            f"when it has more than {MAX_CALLDATA} bytes."
        )
    if recording.blind_signed:
        return "The Trezor did not ask for a descriptor and shows the raw data."
    return "The Trezor has its own screens for this function and does not use the descriptor."


def _adjustments(converted: Converted, key: str | None) -> list[str]:
    prefix = f": {key}: "
    return [a.replace(prefix, ": ", 1) for a in converted.adjustments if prefix in a]


def _context(
    data: Json, case: Json, tx: Transaction, recording: Recording, adjustments: list[str]
) -> Context:
    context = Context(sender=case.get("from", ""), device_address=recording.address)
    provider = data.get("dataProvider") or {}
    for address, token in (provider.get("tokens") or {}).items():
        context.decimals[token["symbol"]] = token["decimals"]
        context.token_names.setdefault(token["symbol"], set()).add(token["name"])
        context.names.setdefault(address.split(":")[-1].lower(), set()).add(token["name"])
    for block in ("addressNames", "ensNames"):
        for address, name in (provider.get(block) or {}).items():
            context.names.setdefault(address.split(":")[-1].lower(), set()).add(name)
    if network := networks().get(tx.chain_id):
        context.decimals[network["shortcut"]] = 18
    for text in adjustments:
        if text.startswith("optional-field-hidden") and (match := OPTIONAL_LABEL.search(text)):
            context.optional.add(ast.literal_eval(match[1]))
    return context


def write_json(path: Path, content: Json) -> None:
    """Write the file in one step, so that a stop leaves no half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n")
    os.replace(temporary, path)


def stderr_log(text: str) -> None:
    print(text, file=sys.stderr, flush=True)
