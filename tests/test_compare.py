import pytest

from trezor_runner.compare import Context, compare, same_value
from trezor_runner.screens import PAGE_BREAK, Rendered

ALICE = "0x1111111111111111111111111111111111111111"
BOB = "0x2222222222222222222222222222222222222222"
TOKEN = "0x3333333333333333333333333333333333333333"

CONTEXT = Context(
    sender=ALICE,
    device_address=BOB,
    decimals={"ETH": 18, "USDC": 6},
    names={TOKEN: {"USD Coin"}},
    token_names={"USDC": {"USD Coin"}},
    optional={"Memo"},
)


@pytest.mark.parametrize(
    ("expected", "shown"),
    [
        ("1234.5 USDC", "1,234.5 USDC"),
        ("0.000000000000000001 ETH", "1 Wei ETH"),
        ("5000", "5,000 Wei UNKN"),
        ("0x00ff", "00ff"),
        ("2026-01-02T03:04:05Z", "2026-01-02 03:04:05"),
        ("true", "True"),
        (ALICE, "ETH #1"),
        (ALICE, BOB),
        (TOKEN, "USD Coin"),
        ("USD Coin", TOKEN),
        ("USDC", "USD Coin"),
        ("0.1 ETH", "0.1 tSEP"),
        ("Long text", f"Long{PAGE_BREAK}text"),
    ],
)
def test_same_value(expected, shown):
    assert same_value(expected, shown, CONTEXT) is not None


@pytest.mark.parametrize(
    ("expected", "shown"),
    [
        ("1234.5 USDC", "1,234.6 USDC"),
        ("1 USDC", "1 DAI"),
        ("1 ETH", "1 Wei ETH"),
        ("Unlimited USDC", "Unlimited"),
        ("0x00ff", "00fe"),
        ("2026-01-02T03:04:05Z", "2026-01-02 03:04:06"),
        (TOKEN, ALICE),
        (ALICE, "USD Coin"),
        ("Sender", "0x0000000000000000000000000000000000000000"),
        ("0.1 USDC", "0.1 tSEP"),
    ],
)
def test_other_value(expected, shown):
    assert same_value(expected, shown, CONTEXT) is None


def fields(*pairs):
    return [{"label": label, "value": value} for label, value in pairs]


def test_array_in_one_field():
    expected = {"intent": "Pay", "fields": fields(("To", ALICE), ("To", TOKEN), ("Share", "1"))}
    rendered = Rendered(
        "Pay", None, [("To", f"{BOB[:20]}{PAGE_BREAK}{BOB[20:]} USD Coin"), ("Share", "1")]
    )
    assert compare(expected, rendered, CONTEXT).differences == []


def test_array_with_another_number_of_elements():
    expected = {"intent": "Pay", "fields": fields(("To", ALICE), ("To", ALICE))}
    assert compare(expected, Rendered("Pay", None, [("To", ALICE)]), CONTEXT).differences


def test_missing_and_additional_fields():
    expected = {"intent": "Pay", "fields": fields(("To", ALICE), ("Memo", "x"))}
    result = compare(expected, Rendered("Pay", None, [("Fee", "1")]), CONTEXT)
    assert len(result.differences) == 2
    assert result.warnings == ["the Trezor does not show the optional field 'Memo'"]


def test_owner_and_intent():
    expected = {"intent": "Pay", "owner": "Acme", "fields": []}
    assert not compare(expected, Rendered("Pay", "Acme: Vault"), CONTEXT).differences
    assert compare(expected, Rendered("Pay", None), CONTEXT).differences
    assert compare(expected, Rendered("Send", "Acme"), CONTEXT).differences


def test_nested_call():
    inner = {"intent": "Swap", "owner": "Acme", "fields": fields(("Amount", "1 USDC"))}
    expected = {"intent": "Run", "fields": [{"label": "Call", "value": inner}]}
    good = Rendered(
        "Run", None, [("Call", Rendered("Swap", "Acme: Router", [("Amount", "1 USDC")]))]
    )
    bad = Rendered(
        "Run", None, [("Call", Rendered("Swap", "Acme: Router", [("Amount", "2 USDC")]))]
    )
    assert compare(expected, good, CONTEXT).differences == []
    assert "Call > Amount" in compare(expected, bad, CONTEXT).differences[0]


def test_message_has_no_page_break():
    expected = {"intent": "Pay", "fields": fields(("To", "a"))}
    rendered = Rendered("Pay", None, [("To", f"b{PAGE_BREAK}c")])
    assert compare(expected, rendered, CONTEXT).differences == [
        "To: expected 'a', the Trezor shows 'bc'"
    ]


def test_array_elements_that_are_not_interleaved():
    expected = {
        "intent": "Pay",
        "fields": fields(("To", ALICE), ("Share", "1"), ("To", ALICE), ("Share", "2")),
    }
    rendered = Rendered("Pay", None, [("To", f"{BOB} {BOB}"), ("Share", "1 2")])
    [difference] = compare(expected, rendered, CONTEXT).differences
    assert difference.startswith("order of the fields")
