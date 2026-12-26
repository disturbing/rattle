#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""balance.py LISTEN FRONT...: one address for many fronts, for a trial. In production use any balancer; see the README.

It passes each connection to the next front that accepts it. No front keeps anything, so any may answer any request.
"""
import itertools
import socket
import socketserver
import sys
import threading


def copy(source, sink):
    try:
        while data := source.recv(65536):
            sink.sendall(data)
    except OSError:
        pass
    for end in (source, sink):
        try:
            end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Balancer(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True
    request_queue_size = 256

    def __init__(self, listen, fronts):
        self.fronts, self.turn = [tuple(it.rsplit(":", 1)) for it in fronts], itertools.count()
        host, port = listen.rsplit(":", 1)
        super().__init__((host, int(port)), None)

    def finish_request(self, request, client_address):
        first = next(self.turn)
        for at in range(len(self.fronts)):
            host, port = self.fronts[(first + at) % len(self.fronts)]
            try:
                front = socket.create_connection((host, int(port)), timeout=2)
            except OSError:
                continue
            with front:
                front.settimeout(None)
                for end in (front, request):
                    end.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                back = threading.Thread(target=copy, args=(front, request), daemon=True)
                back.start()
                copy(request, front)
                back.join()
            return


if __name__ == "__main__":
    Balancer(sys.argv[1], sys.argv[2:]).serve_forever()
