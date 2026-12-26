# syntax=docker/dockerfile:1
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# The proof service in one container (service/container.py), for linux/amd64. Build it in this folder:
#   docker build --platform linux/amd64 --build-arg TOOLCHAIN=22a629a34 -t rattle-proof-server .
#
# TOOLCHAIN names a release in service/toolchains.json, which has its commit and the SHA-256 of its files. The compiler, the
# logic and the library's contracts come from there. An image has one compiler, and proves only for checkouts that pin it.

FROM alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2 AS toolchain
RUN apk add --no-cache git python3 xz
COPY service/common.py service/toolchain.py service/toolchains.json service/release_toolchain.py /service/
ARG TOOLCHAIN=22a629a34
RUN python3 -B /service/release_toolchain.py "$TOOLCHAIN" /toolchain && chmod -R a+rX,go-w /toolchain

FROM alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2
RUN apk add --no-cache bubblewrap python3 \
 && adduser -D -H -u 1000 proofs \
 && install -d -o proofs -m 700 /work
COPY --from=toolchain /toolchain /toolchain
COPY service/*.py /service/
USER proofs
ENV HOME=/work PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
EXPOSE 8080
ENTRYPOINT ["python3", "/service/container.py"]
