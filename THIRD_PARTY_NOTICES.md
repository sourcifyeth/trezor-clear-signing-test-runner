# Third-party notices

The Docker image of this runner contains software of other projects. This repository does not
contain their code. In the image, this file and the license texts are in `/usr/share/doc/trezor-runner`.

| Part | Version | License | Source |
|---|---|---|---|
| Trezor emulator (T3W1, T3T1) and `tropic.yml` | `core/v2.13.2` | GPL-3.0 | [trezor/trezor-firmware](https://github.com/trezor/trezor-firmware/tree/core/v2.13.2) |
| trezorlib | `python/v0.20.3` | LGPL-3.0 | [trezor/trezor-firmware](https://github.com/trezor/trezor-firmware/tree/python/v0.20.3/python) |
| trezor/definitions | `7faaf1d5e1bfa86ad6e2239d933caa43ff1870fa` | No license file | [trezor/definitions](https://github.com/trezor/definitions/tree/7faaf1d5e1bfa86ad6e2239d933caa43ff1870fa) |
| python-erc7730 | see `uv.lock` | Apache-2.0 | [sourcifyeth/python-erc7730](https://github.com/sourcifyeth/python-erc7730) |
| ts-tvl | `c28a7d8865866baf442d53e01559e6d3fa87b9e4` | BSD-3-Clause-Clear | [tropicsquare/ts-tvl](https://github.com/tropicsquare/ts-tvl/tree/c28a7d8865866baf442d53e01559e6d3fa87b9e4) |

The emulator files come from `data.trezor.io`. The `Dockerfile` changes only the path of the dynamic
linker and removes the library search path (`patchelf`). The links above give the source code.

The image also has Debian packages and other Python packages. Their licenses are in
`/usr/share/doc` and in the `.dist-info` folders of the packages.

This project is not a product of Trezor, and Trezor does not endorse it.
