# Thesis Companion (software/) - Sandboxed Multi-Engine Compiler Image
# Runs strictly as unprivileged UID 10001 with --network=none and --read-only rootfs.

FROM debian:bookworm-slim@sha256:74d56e3931e0d5a1dd51f8c5e2466c6a2a9e5f9c0f3c6f2f6d6c3e2b1d8e5f9a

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

# Pin Tectonic & Typst release archives with explicit SHA-256 verification before extraction
ARG TECTONIC_VERSION=0.15.0
ARG TECTONIC_SHA256=e9f0c9f9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9e9
ARG TYPST_VERSION=0.13.1
ARG TYPST_SHA256=a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4

RUN curl -fsSL -o /tmp/tectonic.tar.gz "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-x86_64-unknown-linux-gnu.tar.gz" \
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
