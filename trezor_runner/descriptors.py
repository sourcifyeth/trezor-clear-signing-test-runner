"""Convert ERC-7730 descriptors to the binary definitions that the Trezor reads.

The conversion is the code of trezor/definitions. This module adds the lookup, the
mock data of the test file, and the signature with Trezor's public development keys.
"""

from __future__ import annotations

import functools
import json
import os
import sys
import time
import typing as t
from dataclasses import dataclass, field
from pathlib import Path

from trezorlib.definitions import Source
from trezorlib.merkle_tree import MerkleTree

from .screens import Labels

DEFINITIONS_DIR = Path(os.environ.get("TREZOR_DEFINITIONS_DIR", "/opt/trezor-definitions"))
sys.path.insert(0, str(DEFINITIONS_DIR))

from definitions import crypto  # noqa: E402
from definitions.ethereum import serialize  # noqa: E402
from definitions.ethereum.erc7730 import UnsupportedFeature  # noqa: E402
from definitions.ethereum.erc7730.erc7730 import (  # noqa: E402
    build_display_formats,
    load_descriptor,
)

# The definition format that firmware 2.13 reads.
FORMAT_VERSION = 2

# The Trezor rejects definitions that are older than its firmware.
TIMESTAMP = int(time.time())

# The Trezor asks for this selector when it wants only the name of an address.
NAME_SELECTOR = bytes(8)

# The converter drops all formats of a file for these reasons.
WHOLE_FILE = ("metadata-maps", "descriptor-skipped")

FormatKey = tuple[int, str, str]  # chain id, address, selector


@functools.cache
def networks() -> dict[int, dict[str, t.Any]]:
    data = json.loads((DEFINITIONS_DIR / "definitions-latest.json").read_text())
    return {n["chain_id"]: n for n in data["networks"] if not n.get("deleted")}


@functools.cache
def _sign(payload: bytes) -> bytes:
    tree = MerkleTree([payload])
    signature = crypto.sign_with_dev_keys(tree.get_root_hash())
    return payload + crypto.make_proof(payload, tree, signature)


@dataclass
class Converted:
    """One descriptor after the conversion."""

    formats: dict[FormatKey, t.Any] = field(default_factory=dict)
    # Why the converter dropped a format: (feature, "<format key>: <detail>")
    unsupported: list[tuple[str, str]] = field(default_factory=list)
    adjustments: list[str] = field(default_factory=list)
    descriptor: dict[str, t.Any] = field(default_factory=dict)

    def problems(self, format_key: str) -> list[str]:
        """Return why the format has no definition."""
        result = []
        for feature, detail in self.unsupported:
            if detail == format_key:
                result.append(feature)
            elif detail.startswith(f"{format_key}: "):
                result.append(f"{feature} ({detail.removeprefix(f'{format_key}: ')})")
            elif feature in WHOLE_FILE:
                result.append(f"{feature} ({detail})")
        return result

    def format_key(self, selector: bytes) -> str | None:
        """Return the `display.formats` key of a selector."""
        for key in (self.descriptor.get("display") or {}).get("formats") or {}:
            if selector_of(key) == selector.hex():
                return key
        return None


def selector_of(format_key: str) -> str | None:
    from erc7730.common.abi import compute_signature, parse_signature, signature_to_selector

    if format_key.startswith("0x"):
        return format_key[2:].lower()
    try:
        return signature_to_selector(compute_signature(parse_signature(format_key)))[2:]
    except Exception:
        return None


@functools.cache
def convert(path: Path) -> Converted:
    descriptor = load_descriptor(path)
    result = Converted(descriptor=descriptor)
    unsupported: list[tuple[str, str, str]] = []
    adjustments: list[tuple[str, str, str]] = []
    try:
        records = build_display_formats(
            descriptor, f"{path.parent.name}/{path.name}", unsupported, adjustments
        )
    except UnsupportedFeature as e:
        records = []
        if not unsupported:
            unsupported.append(("", e.feature, e.detail))
    for record in records:
        key = (record["chain_id"], record["address"].lower(), record["func_sig"][2:].lower())
        result.formats[key] = record
    result.unsupported = [(feature, detail) for _, feature, detail in unsupported]
    result.adjustments = [f"{kind}: {detail}" for _, kind, detail in adjustments]
    return result


def find_root(descriptor: Path) -> Path:
    """Return the folder to search for the descriptors of nested calls."""
    for parent in descriptor.parents:
        if parent.name == "registry":
            return parent
    return descriptor.parent


@functools.cache
def _deployments(root: Path) -> dict[tuple[int, str], list[Path]]:
    index: dict[tuple[int, str], list[Path]] = {}
    for path in sorted(root.rglob("*.json")):
        if path.name.endswith(".tests.json") or path.name.startswith("eip712-"):
            continue
        try:
            contract = load_descriptor(path)["context"]["contract"]
            for d in contract["deployments"]:
                key = (int(d["chainId"]), str(d["address"]).lower())
                index.setdefault(key, []).append(path)
        except Exception:
            # Not a contract descriptor, or a file that is not valid.
            continue
    return index


def _lookup(entries: dict[str, t.Any], chain_id: int, address: str) -> t.Any | None:
    """Find an address in a `dataProvider` block. A key can start with the chain."""
    lower = {key.lower(): value for key, value in entries.items()}
    return lower.get(f"eip155:{chain_id}:{address}", lower.get(address))


class CaseSource(Source):
    """Answers the questions of the Trezor about one test case."""

    def __init__(
        self,
        descriptor: Path,
        data_provider: dict[str, t.Any],
        outer_call: tuple[int, str, bytes],
    ) -> None:
        self.descriptor = descriptor
        self.data = data_provider
        self.outer_call = outer_call
        self.format_requested = False
        self.format_found = False
        self.labels = Labels()

    def get_eth_network(self, chain_id: int) -> bytes | None:
        network = networks().get(chain_id)
        if network is None:
            return None
        return _sign(serialize.serialize_network(network, TIMESTAMP, FORMAT_VERSION))

    def get_eth_token(self, chain_id: int, address: bytes | str) -> bytes | None:
        hex_address = _hex(address)
        token = _lookup(self.data.get("tokens") or {}, chain_id, hex_address)
        if token is None:
            return None
        record = {
            "address": hex_address,
            "chain_id": chain_id,
            "shortcut": token["symbol"],
            "decimals": token["decimals"],
            "name": token["name"],
        }
        return _sign(serialize.serialize_token(record, TIMESTAMP, FORMAT_VERSION))

    def get_eth_display_format(
        self, chain_id: int, address: bytes | str, func_sig: bytes
    ) -> bytes | None:
        hex_address = _hex(address)
        if len(func_sig) != 4:
            return self._name(chain_id, hex_address)

        record = convert(self.descriptor).formats.get((chain_id, hex_address, func_sig.hex()))
        if (chain_id, hex_address, func_sig) == self.outer_call:
            # Only the descriptor under test can answer for the transaction itself.
            self.format_requested = True
            self.format_found = record is not None
            if record is not None:
                self.labels.add(record, outer=True)
        else:
            record = record or self._nested(chain_id, hex_address, func_sig.hex())
            if record is not None:
                self.labels.add(record, outer=False)
        if record is None:
            return None
        return _sign(serialize.serialize_display_format(record, TIMESTAMP, FORMAT_VERSION))

    def _nested(self, chain_id: int, address: str, selector: str) -> t.Any | None:
        index = _deployments(find_root(self.descriptor))
        for path in index.get((chain_id, address), []):
            record = convert(path).formats.get((chain_id, address, selector))
            if record is not None:
                return record
        return None

    def _name(self, chain_id: int, address: str) -> bytes | None:
        for block in ("addressNames", "ensNames"):
            name = _lookup(self.data.get(block) or {}, chain_id, address)
            if name is not None:
                break
        else:
            return None
        record = {
            "chain_id": chain_id,
            "address": address,
            "func_sig": "0x" + NAME_SELECTOR.hex(),
            "intent": "",
            "provider_name": name,
            "parameter_definitions": [],
            "field_definitions": [],
        }
        return _sign(serialize.serialize_display_format(record, TIMESTAMP, FORMAT_VERSION))


def _hex(address: bytes | str) -> str:
    if isinstance(address, bytes):
        return "0x" + address.hex()
    return "0x" + address.removeprefix("0x").lower()
