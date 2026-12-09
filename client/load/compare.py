#!/usr/bin/env python3
"""A/B: старый и новый release-бинарники на двух заранее клонированных БД.

Нужны переменные из инструкции нагрузочного стенда. БД создаются отдельно;
скрипт их не удаляет. Оба backend запускаются последовательно на тех же портах.
"""
import argparse
import hashlib
import json
import math
import os
import re
import ssl
import socket
import statistics
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path


def api_comparison(directory):
    # requests импортируется только здесь; Locust запускается в отдельных процессах.
    import requests
    session = requests.Session()
    session.trust_env = False
    session.verify = os.environ['EPP_LOAD_CA']
    base = os.environ['EPP_LOAD_ADMIN_URL']
    response = session.post(base + '/api/auth/login', json={
        'username': os.environ['EPP_LOAD_ADMIN_USER'],
        'password': os.environ['EPP_LOAD_ADMIN_PASSWORD'],
    }, timeout=10)
    response.raise_for_status()
    assert response.json()['authenticated']
    results = []
    expected_ids = None
    exact_total = None
    for mode in ['exact', 'without_count', 'exact', 'without_count']:
        params = {'page': 1, 'page_size': 50}
        if mode == 'without_count':
            params['include_total'] = 'false'
        values = []
        for i in range(103):
            start = time.perf_counter()
            response = session.get(base + '/api/epp/transactions', params=params, timeout=10)
            elapsed = (time.perf_counter() - start) * 1000
            response.raise_for_status()
            body = response.json()
            ids = [row['id'] for row in body['items']]
            if expected_ids is None:
                expected_ids = ids
            assert ids == expected_ids
            assert body['has_next_page']
            assert all(row['request_xml'] is None and row['response_xml'] is None for row in body['items'])
            if mode == 'exact':
                assert isinstance(body['total'], int) and body['total_pages'] > 0
                exact_total = body['total'] if exact_total is None else exact_total
                assert body['total'] == exact_total
            else:
                assert body['total'] is None and body['total_pages'] is None
            if i >= 3:
                values.append(elapsed)
        ordered = sorted(values)
        row = {'mode': mode, 'requests': len(values), 'journal_rows': exact_total,
               'mean_ms': statistics.mean(values), 'p50_ms': statistics.median(values),
               'p95_ms': ordered[math.ceil(.95 * len(values)) - 1],
               'p99_ms': ordered[math.ceil(.99 * len(values)) - 1],
               'max_ms': max(values), 'samples_ms': values}
        results.append(row)
        print(json.dumps({k:v for k,v in row.items() if k != 'samples_ms'}), flush=True)
    (directory / 'api-count.json').write_text(json.dumps(results, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before-binary', type=Path, required=True)
    parser.add_argument('--after-binary', type=Path, required=True)
    parser.add_argument('--before-db', required=True)
    parser.add_argument('--after-db', required=True)
    parser.add_argument('--postgres-pid', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=20)
    args = parser.parse_args()
    if args.before_db == args.after_db:
        parser.error('Для сравнения нужны разные копии исходной БД')
    args.output.mkdir(parents=True, exist_ok=True)
    settings = dict(os.environ)
    connection = urllib.parse.urlsplit(settings['DATABASE_URL'])
    context = ssl.create_default_context(cafile=settings['EPP_LOAD_CA'])
    metadata = {'date': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'seconds': args.seconds,
                'same_source_database_cloned_before_run': True, 'variants': []}
    for variant, binary, db in [('before', args.before_binary, args.before_db),
                                ('after', args.after_binary, args.after_db)]:
        if not re.fullmatch('[a-z][a-z0-9_]*', db):
            parser.error('Неверное имя БД')
        directory = args.output / variant
        directory.mkdir(exist_ok=True)
        env = {**settings, 'DATABASE_URL': urllib.parse.urlunsplit(connection._replace(path='/' + db))}
        metadata['variants'].append({'variant': variant, 'database': db,
            'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest()})
        (args.output / 'comparison-metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
        admin = urllib.parse.urlsplit(settings['EPP_LOAD_ADMIN_URL'])
        for host, port in [(admin.hostname, admin.port or 443),
                           (settings['EPP_LOAD_HOST'], int(settings['EPP_LOAD_PORT']))]:
            try:
                connection_probe = socket.create_connection((host, port), timeout=.5)
            except OSError:
                pass
            else:
                connection_probe.close()
                raise RuntimeError(f'Тестовый порт {port} уже занят')
        with (directory / 'backend.log').open('w') as log:
            server = subprocess.Popen([str(binary.resolve())], env=env,
                                      stdout=log, stderr=log, start_new_session=True)
        try:
            for i in range(50):
                if server.poll() is not None:
                    raise RuntimeError(f'{variant}: backend завершился при запуске')
                try:
                    with urllib.request.urlopen(settings['EPP_LOAD_ADMIN_URL'] + '/api/health', context=context, timeout=2) as response:
                        if json.load(response)['status'] == 'ok':
                            break
                except OSError:
                    time.sleep(.2)
            else:
                raise RuntimeError('Backend не готов')
            subprocess.run([sys.executable, 'client/load/tcp_probe.py', '--output', str(directory / 'tcp-probe.json')], env=env, check=True)
            subprocess.run([sys.executable, 'client/load/run.py', '--suite', 'focused',
                '--seconds', str(args.seconds), '--backend-pid', str(server.pid),
                '--postgres-pid', str(args.postgres_pid), '--output', str(directory)], env=env, check=True)
            if variant == 'after':
                api_comparison(directory)
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
        (directory / 'sql-warnings.txt').write_text((directory / 'backend.log').read_text())
    print('A/B завершён, оба backend остановлены.', flush=True)


if __name__ == '__main__':
    main()
