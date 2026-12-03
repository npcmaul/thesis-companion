# Thesis Companion (software/) - Sandboxed Multi-Engine Compiler Image
# Runs strictly as unprivileged UID 10001 with --network=none and --read-only rootfs.
# Pin BASE_IMAGE digest and supply verified upstream SHA-256 checksums via --build-arg at build time.

ARG BASE_IMAGE=debian:bookworm-slim
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    XDG_CACHE_HOME=/tmp/.cache \
    HOME=/tmp

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        pandoc \
        tar \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Require explicit verified SHA-256 checksums via --build-arg (fail-fast if omitted)
ARG TECTONIC_VERSION=0.15.0
ARG TECTONIC_SHA256=""
ARG TYPST_VERSION=0.13.1
ARG TYPST_SHA256=""

RUN test -n "${TECTONIC_SHA256}" \
    && test -n "${TYPST_SHA256}" \
    && curl -fsSL -o /tmp/tectonic.tar.gz "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-x86_64-unknown-linux-gnu.tar.gz" \
    && echo "${TECTONIC_SHA256}  /tmp/tectonic.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/tectonic.tar.gz -C /usr/local/bin \
    && rm -f /tmp/tectonic.tar.gz \
    && curl -fsSL -o /tmp/typst.tar.xz "https://github.com/typst/typst/releases/download/v${TYPST_VERSION}/typst-x86_64-unknown-linux-musl.tar.xz" \
    && echo "${TYPST_SHA256}  /tmp/typst.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/typst.tar.xz --strip-components=1 -C /usr/local/bin "typst-x86_64-unknown-linux-musl/typst" \
    && rm -f /tmp/typst.tar.xz \
    && chmod 0755 /usr/local/bin/tectonic /usr/local/bin/typst

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin compiler \
    && mkdir -p /work /opt/tectonic-cache \
    && chown 10001:10001 /work /opt/tectonic-cache

USER 10001:10001
WORKDIR /work
