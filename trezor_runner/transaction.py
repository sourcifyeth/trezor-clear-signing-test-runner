"""Decode the `rawTx` of a test case."""

from __future__ import annotations

from dataclasses import dataclass

RlpItem = bytes | list["RlpItem"]


class UnsupportedTransaction(ValueError):
    """A valid transaction that the Trezor cannot sign."""


@dataclass(frozen=True)
class Transaction:
    chain_id: int
    nonce: int
    gas_limit: int
    to: str  # lowercase, with 0x
    value: int
    data: bytes
    gas_price: int = 0
    max_gas_fee: int | None = None  # EIP-1559 only
    max_priority_fee: int = 0

    @property
    def selector(self) -> bytes:
        return self.data[:4]


def _read_item(data: bytes, pos: int) -> tuple[RlpItem, int]:
    if pos >= len(data):
        raise ValueError("truncated RLP")
    prefix = data[pos]
    if prefix < 0x80:
        return data[pos : pos + 1], pos + 1
    is_list = prefix >= 0xC0
    size = prefix - (0xC0 if is_list else 0x80)
    pos += 1
    if size > 55:
        size_end = pos + size - 55
        if size_end > len(data):
            raise ValueError("truncated RLP")
        size, pos = int.from_bytes(data[pos:size_end], "big"), size_end
    end = pos + size
    if end > len(data):
        raise ValueError("truncated RLP")
    if not is_list:
        return data[pos:end], end
    items: list[RlpItem] = []
    while pos < end:
        item, pos = _read_item(data, pos)
        items.append(item)
    if pos != end:
        raise ValueError("an RLP item is longer than its list")
    return items, end


def decode_rlp(data: bytes) -> RlpItem:
    item, end = _read_item(data, 0)
    if end != len(data):
        raise ValueError("there is data after the RLP item")
    return item


def _int(item: RlpItem) -> int:
    if not isinstance(item, bytes):
        raise ValueError("expected an RLP string")
    return int.from_bytes(item, "big")


def _target(item: RlpItem) -> str:
    if not isinstance(item, bytes):
        raise ValueError("expected an RLP string")
    if not item:
        raise UnsupportedTransaction("the transaction creates a contract")
    if len(item) != 20:
        raise ValueError(f"the target address has {len(item)} bytes")
    return "0x" + item.hex()


def _fields(data: bytes) -> list[RlpItem]:
    item = decode_rlp(data)
    if not isinstance(item, list):
        raise ValueError("the transaction is not an RLP list")
    return item


def decode_transaction(raw_tx: str) -> Transaction:
    """Decode a signed or unsigned transaction of type 0, 1 or 2.

    The Trezor cannot sign type 1. It shows no access list, so a type 1
    transaction becomes a legacy transaction with the same screens.
    """
    raw = bytes.fromhex(raw_tx.removeprefix("0x"))
    if not raw:
        raise ValueError("rawTx is empty")

    if raw[0] >= 0xC0:
        fields = _fields(raw)
        if len(fields) not in (6, 9):
            raise ValueError(f"a legacy transaction with {len(fields)} fields")
        v, r, s = (_int(f) for f in fields[6:9]) if len(fields) == 9 else (0, 0, 0)
        if v and not r and not s:
            chain_id = v
        elif v >= 35:
            chain_id = (v - 35) // 2
        else:
            raise UnsupportedTransaction("the transaction has no chain id")
        nonce, gas_price, gas_limit, to, value, data = fields[:6]
    elif raw[0] == 1:
        fields = _fields(raw[1:])
        if len(fields) not in (8, 11):
            raise ValueError(f"a type 1 transaction with {len(fields)} fields")
        chain_id = _int(fields[0])
        nonce, gas_price, gas_limit, to, value, data = fields[1:7]
    elif raw[0] == 2:
        fields = _fields(raw[1:])
        if len(fields) not in (9, 12):
            raise ValueError(f"a type 2 transaction with {len(fields)} fields")
        chain_id, nonce, priority_fee, max_fee, gas_limit, to, value, data = fields[:8]
        if not isinstance(data, bytes):
            raise ValueError("expected an RLP string")
        return Transaction(
            chain_id=_int(chain_id),
            nonce=_int(nonce),
            gas_limit=_int(gas_limit),
            to=_target(to),
            value=_int(value),
            data=data,
            max_gas_fee=_int(max_fee),
            max_priority_fee=_int(priority_fee),
        )
    else:
        raise UnsupportedTransaction(f"transaction type {raw[0]} is not supported")

    if not isinstance(data, bytes):
        raise ValueError("expected an RLP string")
    return Transaction(
        chain_id=chain_id,
        nonce=_int(nonce),
        gas_limit=_int(gas_limit),
        to=_target(to),
        value=_int(value),
        data=data,
        gas_price=_int(gas_price),
    )
