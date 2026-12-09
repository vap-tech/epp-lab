#!/usr/bin/env python3
"""Создание тестового регистратора, сертификата, зоны и двух объектов.

Только для новой выделенной тестовой БД. Настройки: EPP_LOAD_*.
"""
from gevent import monkey
monkey.patch_all()

import http.cookiejar
import json
import os
import ssl
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import epp_smoke as protocol


def main():
    context = ssl.create_default_context(cafile=os.environ['EPP_LOAD_CA'])
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )
    csrf = None

    def request(path, payload=None, method='POST'):
        headers = {'Content-Type': 'application/json'}
        if csrf:
            headers['X-CSRF-Token'] = csrf
        req = urllib.request.Request(os.environ['EPP_LOAD_ADMIN_URL'] + path,
            data=json.dumps(payload).encode() if payload is not None else None, headers=headers, method=method)
        with opener.open(req, timeout=15) as response:
            return json.load(response)

    session = request('/api/auth/login', {
        'username': os.environ['EPP_LOAD_ADMIN_USER'],
        'password': os.environ['EPP_LOAD_ADMIN_PASSWORD'],
    })
    csrf = session['csrf_token']
    existing = request('/api/registrars', method='GET')
    registrar = next((r for r in existing if r['client_id'] == os.environ['EPP_LOAD_CLIENT_ID']), None)
    registrar = registrar or request('/api/registrars', {
        'handle': 'load', 'name': 'Local Load Test',
        'client_id': os.environ['EPP_LOAD_CLIENT_ID'],
        'password': os.environ['EPP_LOAD_PASSWORD'],
    })
    if not request('/api/registrars/' + registrar['id'] + '/certificates', method='GET'):
        request('/api/registrars/' + registrar['id'] + '/certificates', {
            'pem': Path(os.environ['EPP_LOAD_CERT']).read_text(),
        })
    zones = request('/api/zones', method='GET')
    zone = next((z for z in zones if z['ascii_name'] == 'com'), None)
    zone = zone or request('/api/zones', {'name': 'com'})
    request('/api/zones/' + zone['id'] + '/contact-policy',
        {role: 'forbidden' for role in ['registrant', 'admin', 'tech', 'billing']}, 'PATCH')
    # Для подготовки используется тот же EPP-транспорт, что и в нагрузочных сценариях.
    from scenarios import EppClient
    from types import SimpleNamespace
    class RequestEvent:
        def fire(self, **kwargs):
            if kwargs.get('exception'):
                raise kwargs['exception']
    context.load_cert_chain(os.environ['EPP_LOAD_CERT'], os.environ['EPP_LOAD_KEY'])
    client = EppClient(SimpleNamespace(epp_tls_context=context,
        events=SimpleNamespace(request=RequestEvent())))
    try:
        client.connect()
        client.command('contact:create', contact=protocol.ContactFixture('LOAD-SEED', 'seed-secret'))
        client.command('domain:create', domain=protocol.DomainFixture('load-seed.com', 'seed-secret', 'updated-seed'))
        client.command('logout')
    finally:
        client.close()
    print('Тестовый регистратор, зона и объекты созданы.')


if __name__ == '__main__':
    main()
