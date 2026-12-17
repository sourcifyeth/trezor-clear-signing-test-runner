"""These tests need the Docker image. They are skipped without the emulator."""

import json
from pathlib import Path

import pytest

from trezor_runner.artifact import check
from trezor_runner.cli import main

if not Path("/opt/trezor-emulators").exists():
    pytest.skip("the emulator is not installed", allow_module_level=True)

FIXTURE = Path(__file__).parent / "fixtures" / "calldata-Vault.tests.json"


@pytest.mark.parametrize("model", ["T3W1", "T3T1"])
def test_run(tmp_path, model):
    output, screens = tmp_path / "out" / "a.json", tmp_path / "out" / "screens"
    args = ["run", str(FIXTURE), "-o", str(output), "--screens", str(screens), "--model", model]
    assert main(args) == 0

    cases = json.loads(output.read_text())["cases"]
    assert [case["status"] for case in cases] == ["pass", "fail", "pass", "skipped"], cases
    assert [case["display"] for case in cases] == ["clear", "clear", "blind", "blind"]
    assert "1501 TST" in cases[1]["message"]
    assert cases[2]["rendered"] == {"match": False}
    assert "nftName" in cases[3]["message"]
    assert all(case["screens"] for case in cases)

    files = sum(len(case["screens"]) for case in cases)
    assert check(tmp_path / "out", tmp_path / "checked") == (1, files)
