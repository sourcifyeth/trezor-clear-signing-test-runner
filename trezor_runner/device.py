"""Run the Trezor emulator and sign transactions on it."""

from __future__ import annotations

import os
import tempfile
import typing as t
from dataclasses import dataclass, field
from pathlib import Path

from trezorlib import ethereum, messages
from trezorlib._internal.emulator import CoreEmulator, TropicModel
from trezorlib.debuglink import LayoutContent, LayoutType, TrezorTestContext, load_device
from trezorlib.tools import parse_path

from .descriptors import CaseSource
from .transaction import Transaction

EMULATORS_DIR = Path(os.environ.get("TREZOR_EMULATORS_DIR", "/opt/trezor-emulators"))
TROPIC_CONFIG = Path(os.environ.get("TREZOR_TROPIC_CONFIG", "/opt/trezor-emulators/tropic.yml"))

MODELS = ("T3W1", "T3T1")

# Trezor's public test seed.
MNEMONIC = " ".join(["all"] * 12)
PATH = parse_path("m/44h/60h/0h/0/0")

# The ButtonRequest of the first blind signing screen.
BLIND_SIGNING = "confirm_data"


@dataclass
class Page:
    name: str  # the name of the ButtonRequest
    layout: LayoutContent
    image: Path


@dataclass
class Recording:
    address: str
    pages: list[Page] = field(default_factory=list)

    @property
    def blind_signed(self) -> bool:
        return any(page.name == BLIND_SIGNING for page in self.pages)


class Device:
    """An emulator that stays on for many cases."""

    def __init__(self, model: str) -> None:
        self.model = model
        self._dir = tempfile.TemporaryDirectory(prefix="trezor-")
        self._tropic: TropicModel | None = None
        self._emulator: CoreEmulator | None = None
        self._case = 0

    def __enter__(self) -> t.Self:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()
        self._dir.cleanup()

    def start(self) -> None:
        profile = Path(tempfile.mkdtemp(dir=self._dir.name))
        executable = EMULATORS_DIR / self.model
        options: dict[str, t.Any] = {}
        if CoreEmulator(executable, str(profile)).properties().get("tropic"):
            self._tropic = TropicModel(str(profile), TROPIC_CONFIG)
            self._tropic.start()
            options["tropic_model_port"] = self._tropic.port
        self._emulator = CoreEmulator(executable, str(profile), headless=True, **options)
        self._emulator.start()
        load_device(
            self.context.get_seedless_session(),
            mnemonic=MNEMONIC,
            pin=None,
            passphrase_protection=False,
            label="ERC-7730",
        )

    def stop(self) -> None:
        if self._emulator:
            self._emulator.stop()
        if self._tropic:
            self._tropic.stop()
        self._emulator = self._tropic = None

    def restart(self) -> None:
        self.stop()
        self.start()

    @property
    def context(self) -> TrezorTestContext:
        assert self._emulator is not None
        return self._emulator.client

    @property
    def version(self) -> str:
        return ".".join(str(part) for part in self.context.version)

    def sign(self, tx: Transaction, source: CaseSource, recording: Recording | None = None):
        """Sign a transaction, confirm each screen, and record the screens."""
        context = self.context
        self._case += 1
        images = Path(self._dir.name) / f"case-{self._case}"
        images.mkdir()

        session = context.get_session()
        network = source.get_eth_network(tx.chain_id)
        definitions = messages.EthereumDefinitions(encoded_network=network)
        if recording is None:
            recording = Recording(address="")
        recording.address = ethereum.get_address(session, PATH, encoded_network=network)

        def on_page(name: str, layout: LayoutContent) -> None:
            newest = max(images.rglob("*.png"))
            recording.pages.append(Page(name, layout, newest))

        common = {
            "nonce": tx.nonce,
            "gas_limit": tx.gas_limit,
            "to": tx.to,
            "value": tx.value,
            "data": tx.data,
            "chain_id": tx.chain_id,
            "definitions": definitions,
            "supports_definition_request": True,
            "definition_source": source,
        }
        context.debug.start_recording(str(images))
        try:
            with context:
                context.set_input_flow(_confirm_all(context, on_page))
                if tx.max_gas_fee is not None:
                    ethereum.sign_tx_eip1559(
                        session,
                        PATH,
                        max_gas_fee=tx.max_gas_fee,
                        max_priority_fee=tx.max_priority_fee,
                        **common,
                    )
                else:
                    ethereum.sign_tx(session, PATH, gas_price=tx.gas_price, **common)
        finally:
            context.debug.stop_recording()
        return recording


def _confirm_all(
    context: TrezorTestContext, on_page: t.Callable[[str, LayoutContent], None]
) -> t.Generator[None, messages.ButtonRequest, None]:
    debug = context.debug
    buttons = debug.screen_buttons
    eckhart = context.layout_type is LayoutType.Eckhart
    request = yield
    while True:
        name = request.name or ""
        for _ in range((request.pages or 1) - 1):
            on_page(name, debug.read_layout())
            if eckhart:
                debug.click(buttons.ok())
            else:
                debug.swipe_up()
        layout = debug.read_layout()
        on_page(name, layout)

        # The main button of a warning cancels. The menu has the way forward.
        main_button = layout.action_bar() if eckhart else layout.footer()
        if "cancel" in main_button.lower():
            debug.click(buttons.menu())
            debug.synchronize_at("VerticalMenu")
            debug.button_actions.navigate_to_menu_item(1)
        elif eckhart:
            debug.click(buttons.ok())
        elif "SwipeContent" in layout.all_components() and (
            "PromptScreen" not in layout.all_components()
        ):
            debug.swipe_up()
        else:
            debug.press_yes()
        request = yield
