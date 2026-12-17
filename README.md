# Trezor clear signing test runner

This runner takes [ERC-7730](https://eips.ethereum.org/EIPS/eip-7730) test files and signs each
transaction on the Trezor emulator. For each case it writes the result and saves the screens
that a user of the device sees.

It reads the test files of two repositories:

- [clear-signing-erc7730-registry](https://github.com/ethereum/clear-signing-erc7730-registry)
- [erc7730-spec-tests](https://github.com/sourcifyeth/erc7730-spec-tests)

## Use it

You need only Docker. The runner uses no network.

```bash
docker build -t trezor-runner .
```

Run one test file from the root of the registry:

```bash
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD:/work" trezor-runner run registry/lido/testsv2/calldata-wstETH.tests.json -o out/lido.json --screens out/screens -v
```

Then write `out/index.html`, a page with the screens:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" trezor-runner page out
```

| Command | Purpose |
|---|---|
| `run <test file> -o <results.json>` | Run one test file |
| `matrix <JSON> --registry-root <dir> -o <dir>` | Run many files with one emulator. The JSON is the test matrix of the registry workflow |
| `check <source> <target>` | Copy the valid files of an artifact that is not trusted |
| `page <folder>` | Write `index.html` with the screens |

`run` and `matrix` also have `--screens <folder>`, `--model T3W1` (Safe 7, default) or
`--model T3T1` (Safe 5), and `--verbose`. They exit with 0 when each file has a result, also when
a case fails.

## How it works

1. The converter of [trezor/definitions](https://github.com/trezor/definitions) changes the
   descriptor into the binary format of the Trezor.
2. The runner signs this data, and the tokens and networks of the test, with the public
   development keys of Trezor. The emulator accepts these keys. A real device does not.
3. The emulator of the released firmware asks for the data that it needs, and shows the screens.
4. The runner confirms each screen, saves it, and compares the text with `expected`.

The Dockerfile pins the firmware, the converter and all packages.

## Results

The output is the `results.json` format of the registry. These keys are additions:

| Key of a case | Meaning |
|---|---|
| `display` | `clear`: the Trezor used the descriptor. `blind`: it showed the raw data. `builtin`: it used its own screens |
| `screens` | The PNG file, title and text of each screen |
| `format`, `chainId` | The format key and the chain of the transaction |

| Status | Meaning |
|---|---|
| `pass` | The Trezor shows all expected values, or it does not use a descriptor that must not match |
| `fail` | A value is different or missing, or the Trezor refused the format |
| `skipped` | The Trezor cannot give a result. `message` tells why. The screens are also saved |
| `error` | The emulator stopped or gave no answer |

The usual reasons for `skipped`:

- The descriptor is for EIP-712, or the converter does not support one of its features.
- The Trezor has its own screens for the function, for example ERC-20 `transfer` and `approve`.
- The calldata has more than 6144 bytes.

### Comparison

The Trezor does not use the exact text form of the test files. The runner accepts these
differences and writes a warning for most of them:

- `1,234.5` for `1234.5`, `5 Wei ETH` for a very small amount, hex without `0x`, another date form.
- `ETH #1` or the address of the test device for the sender.
- A token name that the firmware knows for an address, and an address for a name.
- `UNKN` as the symbol of an unknown token, and a test network symbol, such as `tSEP`.
- The elements of an array in one field.
- A missing field with `visible: optional`.

The order of the fields must be the same. The Trezor shows bundled arrays one after the other, so a
test that expects them interleaved fails.

The Trezor does not show `interpolatedIntent`, so the runner does not compare it.

## In a GitHub workflow

The composite action has the same inputs as the other runner actions of the registry:

```yaml
- uses: sourcifyeth/trezor-clear-signing-test-runner@<commit>
  with:
    test-matrix: ${{ needs.detect.outputs.matrix }}
    registry-root: ${{ github.workspace }}
    output-dir: ${{ runner.temp }}/trezor
    image: ghcr.io/sourcifyeth/trezor-clear-signing-test-runner@sha256:<digest>
```

It needs no secrets, so it also works for a pull request from a fork.

A workflow with write access must not trust the artifact of such a run. Use `check` first. It
accepts only results files and PNG files with the size of a Trezor screen, and writes them again
without other data. The module has no dependencies: `python3 trezor_runner/artifact.py check in out`.

## Development

```bash
docker build --target test -t runner-test . && docker run --rm --network none runner-test
```

To use a new firmware version, change `FIRMWARE_VERSION` and the checksums in the `Dockerfile`.
Change `DEFINITIONS_COMMIT` at the same time, because the firmware and the converter use the same
binary format.
Change the versions in `THIRD_PARTY_NOTICES.md` too.

## License

No license is chosen yet. The Docker image contains software of other projects. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
