from trezor_runner.screens import Labels, build_rendered


class Layout:
    def __init__(self, *paragraphs):
        self.paragraphs = list(paragraphs)

    def find_unique_value_by_key(self, key, default, only_type):
        assert key == "paragraphs"
        return self.paragraphs


def build(labels, *pages, provider=("Acme: Vault",), intent=("Pay",)):
    start = [
        ("ethereum/clear_signing/provider", Layout(list(provider))),
        ("ethereum/clear_signing/intent", Layout(list(intent))),
    ]
    return build_rendered(start + [("ethereum/clear_signing", Layout(*p)) for p in pages], labels)


def test_value_over_two_pages():
    labels = Labels({"Beneficiary", "Share"})
    result = build(
        labels,
        [["Beneficiary"], ["0x12", "-", "\n", "34", "..."]],
        [["...", "56"], ["Share"], ["70%", "\n", "30%"]],
    )
    assert result.as_json() == {
        "intent": "Pay",
        "owner": "Acme: Vault",
        "fields": [
            {"label": "Beneficiary", "value": "0x123456"},
            {"label": "Share", "value": "70% 30%"},
        ],
    }


def test_value_that_is_also_a_label():
    result = build(Labels({"Type", "Share"}), [["Type"], ["Share"], ["Share"], ["1"]])
    assert result.fields == [("Type", "Share"), ("Share", "1")]


def test_empty_array():
    result = build(Labels({"To", "Share"}, {"To"}), [["To"], ["Share"], ["1"]])
    assert result.fields == [("To", ""), ("Share", "1")]


def test_nested_calls():
    labels = Labels({"Calls", "Amount"}, calldata=["Calls"])
    result = build(
        labels,
        [["(Subcall #1) To"], ["0xaa"], ["(Subcall #1) Call"], ["ffff"]],
        [["(Subcall #2) Provider"], ["Acme"], ["(Subcall #2) Intent"], ["Amount"]],
        [["(Subcall #2) Amount"], ["1"]],
    )
    assert result.extra == ["(Subcall #1) To: 0xaa"]
    nested = result.fields[-1][1]
    assert (nested.intent, nested.owner, nested.fields) == ("Amount", "Acme", [("Amount", "1")])
