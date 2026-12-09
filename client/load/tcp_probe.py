#!/usr/bin/env python3
"""Диагностика задержек TCP на Linux без изменения сервера.

Сравнивает обычный клиент, TCP_NODELAY и подтверждение после заголовка кадра.
TCP_QUICKACK меняет поведение клиента; результат не входит в основной benchmark.
"""
from gevent import monkey
monkey.patch_all()

import argparse
import json
import os
import socket
import ssl
import statistics
import struct
import time
from types import MethodType, SimpleNamespace

from scenarios import EppClient, available, protocol


class RequestEvent:
    def fire(self, **kwargs):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--requests', type=int, default=30)
    args = parser.parse_args()
    if not hasattr(socket, 'TCP_QUICKACK'):
        parser.error('Для пробы нужен Linux с TCP_QUICKACK')
    context = ssl.create_default_context(cafile=os.environ['EPP_LOAD_CA'])
    context.load_cert_chain(os.environ['EPP_LOAD_CERT'], os.environ['EPP_LOAD_KEY'])
    environment = SimpleNamespace(epp_tls_context=context,
        events=SimpleNamespace(request=RequestEvent()))
    fixture = protocol.DomainFixture('load-seed.com', 'unused', 'unused')
    results = []
    for mode in ['default', 'nodelay', 'quickack', 'default-repeat']:
        client = EppClient(environment)
        client.connect()
        if mode == 'nodelay':
            client.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if mode == 'quickack':
            def read(self):
                def exact(size):
                    buf = bytearray()
                    while len(buf) < size:
                        part = self.sock.recv(size - len(buf))
                        if not part:
                            raise EOFError('EPP: соединение закрыто')
                        buf.extend(part)
                    return bytes(buf)
                length = struct.unpack('>I', exact(4))[0]
                if not 4 < length <= 1048576:
                    raise ValueError('Некорректный размер кадра')
                self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_QUICKACK, 1)
                return exact(length - 4).decode()
            client.read = MethodType(read, client)
        values = []
        try:
            for i in range(args.requests + 3):
                start = time.perf_counter()
                client.command('domain:check', domain=fixture,
                    verify=available(protocol.DOMAIN_NS, 'name', fixture.name, False))
                elapsed = (time.perf_counter() - start) * 1000
                if i >= 3:
                    values.append(elapsed)
            client.command('logout')
        finally:
            client.close()
        row = {'mode': mode, 'requests': len(values), 'mean_ms': statistics.mean(values),
               'median_ms': statistics.median(values), 'min_ms': min(values),
               'max_ms': max(values), 'samples_ms': values}
        results.append(row)
        print(json.dumps({k: v for k, v in row.items() if k != 'samples_ms'}), flush=True)
    from pathlib import Path
    Path(args.output).write_text(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
