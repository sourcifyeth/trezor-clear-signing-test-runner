# syntax=docker/dockerfile:1
FROM debian:trixie-slim AS base

ARG FIRMWARE_VERSION=2.13.2
ARG DEFINITIONS_COMMIT=7faaf1d5e1bfa86ad6e2239d933caa43ff1870fa
ARG EMULATORS=https://data.trezor.io/dev/firmware/releases/emulators-new

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates git patchelf libsdl3-0 libsdl3-image0 libjpeg62-turbo \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9.17 /uv /usr/local/bin/uv

WORKDIR /opt/trezor-emulators
ADD --checksum=sha256:49c74dff627f3c7a0fb85620043a4435a13ff603a6e26f07eb64955188b1c1ef \
    ${EMULATORS}/T3W1/trezor-emu-core-T3W1-v${FIRMWARE_VERSION} T3W1
ADD --checksum=sha256:d77c7699d66edd3c70c7134bba3e5d0aeea3d04bc57e4a8786901ef5c6abd806 \
    ${EMULATORS}/T3T1/trezor-emu-core-T3T1-v${FIRMWARE_VERSION} T3T1
ADD --checksum=sha256:deae849d718309600696201a74c6013e772798b74ebd3ded640f02a2264109e3 \
    https://raw.githubusercontent.com/trezor/trezor-firmware/core/v${FIRMWARE_VERSION}/tests/tropic_model/firmware_config/current.yml tropic.yml
# The published files are linked to a Nix store. Link them to this system.
RUN for model in T3W1 T3T1; do \
      patchelf --set-interpreter /lib64/ld-linux-x86-64.so.2 --remove-rpath "$model"; \
    done \
 && chmod 755 T3W1 T3T1 && chmod 644 tropic.yml

RUN git init -q /opt/trezor-definitions \
 && cd /opt/trezor-definitions \
 && git fetch -q --depth 1 https://github.com/trezor/definitions.git ${DEFINITIONS_COMMIT} \
 && git checkout -q FETCH_HEAD \
 && rm -rf .git

WORKDIR /opt/runner
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
COPY THIRD_PARTY_NOTICES.md /usr/share/doc/trezor-runner/
RUN cp -L /usr/share/common-licenses/GPL-3 /usr/share/common-licenses/LGPL-3 /usr/share/doc/trezor-runner/
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY trezor_runner trezor_runner
RUN uv sync --frozen --no-dev --no-cache
# The container must also work for a user id that does not exist in the image.
ENV PATH=/opt/runner/.venv/bin:$PATH HOME=/tmp PYTHONDONTWRITEBYTECODE=1

FROM base AS test
RUN uv sync --frozen --no-cache
COPY tests tests
WORKDIR /opt/runner
ENTRYPOINT []
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base

WORKDIR /work
ENTRYPOINT ["trezor-runner"]
