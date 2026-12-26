# syntax=docker/dockerfile:1
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# The proof service in one container (service/container.py), for linux/amd64. Build it in this folder:
#   docker build --platform linux/amd64 -t rattle-proof-server .
#
# The compiler, the logic and the library's contracts are those of a release of this repository, checked against the
# SHA-256 below. For another release, change its name in both addresses and both sums, which its SHA256SUMS has.

FROM alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2 AS toolchain
RUN apk add --no-cache python3 xz
ADD --checksum=sha256:856fa5e31406f37736581b1db9a3b54c82df782e5ad99349a156cf055c81de72 \
    https://github.com/disturbing/rattle/releases/download/toolchain-22a629a34/rattle-22a629a34-x86_64-linux.tar.xz /archives/
ADD --checksum=sha256:17c342371dac8ebf24bf399f96ace17733589c8d54285ad41e5aad1634e11c86 \
    https://github.com/disturbing/rattle/releases/download/toolchain-22a629a34/rattle-22a629a34-x86_64-linux-proofs.tar.xz /archives/
COPY service/common.py service/toolchain.py service/release_toolchain.py /service/
RUN mkdir /unpacked \
 && for it in /archives/*.tar.xz; do xz -dc "$it" | tar -x -C /unpacked --exclude '*.theorem' || exit 1; done \
 && python3 -B /service/release_toolchain.py /unpacked /toolchain \
 && chmod -R a+rX,go-w /toolchain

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
