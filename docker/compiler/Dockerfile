# Thesis Companion (software/) - Sandboxed Multi-Engine Compiler Image
# Runs strictly as unprivileged UID 10001 with --network=none and --read-only rootfs.

FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        pandoc \
        tar \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Install Tectonic (LaTeX + SyncTeX) and Typst into /usr/local/bin
ARG TECTONIC_VERSION=0.15.0
ARG TYPST_VERSION=0.13.1
RUN curl -fsSL "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-x86_64-unknown-linux-gnu.tar.gz" \
      | tar -xz -C /usr/local/bin \
    && curl -fsSL "https://github.com/typst/typst/releases/download/v${TYPST_VERSION}/typst-x86_64-unknown-linux-musl.tar.xz" \
      | tar -xJ --strip-components=1 -C /usr/local/bin "typst-x86_64-unknown-linux-musl/typst" \
    && chmod 0755 /usr/local/bin/tectonic /usr/local/bin/typst

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin compiler \
    && mkdir -p /work \
    && chown 10001:10001 /work

USER 10001:10001
WORKDIR /work
