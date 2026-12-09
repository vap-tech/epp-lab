#!/usr/bin/env python3
"""Локальные ступенчатые измерения. Запускать через uv с зависимостями из requirements.txt."""
from gevent import monkey
monkey.patch_all()

import argparse
import json
import os
import ssl
import statistics
import time
from pathlib import Path

import gevent
import psutil
from locust.env import Environment

from scenarios import AdminUser, ApiUser, ChurnUser, HealthUser, IdleUser, ReadUser, WriteUser


def entry_data(entry, seconds):
    return {
        'type': entry.method, 'name': entry.name,
        'requests': entry.num_requests, 'failures': entry.num_failures,
        'rps': entry.num_requests / seconds,
        'mean_ms': entry.avg_response_time,
        'p50_ms': entry.get_response_time_percentile(0.5),
        'p95_ms': entry.get_response_time_percentile(0.95),
        'p99_ms': entry.get_response_time_percentile(0.99),
        'max_ms': entry.max_response_time,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend-pid', type=int, required=True)
    parser.add_argument('--postgres-pid', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=20)
    parser.add_argument('--suite', choices=['smoke', 'main', 'api', 'extended', 'focused'], default='main')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    required = ['HOST', 'PORT', 'CA', 'CERT', 'KEY', 'CLIENT_ID', 'PASSWORD',
                'ADMIN_URL', 'ADMIN_USER', 'ADMIN_PASSWORD']
    for key in required:
        if not os.environ.get('EPP_LOAD_' + key):
            parser.error('Не задан EPP_LOAD_' + key)
    context = ssl.create_default_context(cafile=os.environ['EPP_LOAD_CA'])
    context.load_cert_chain(os.environ['EPP_LOAD_CERT'], os.environ['EPP_LOAD_KEY'])
    # Без повторного использования SSL-сессий: стоимость полного handshake измеряется явно.
    backend = psutil.Process(args.backend_pid)
    generator = psutil.Process()
    postgres = psutil.Process(args.postgres_pid)
    results = []
    samples = []
    current = {'phase': 'startup'}
    stopped = []

    def monitor():
        previous = {}
        psutil.cpu_percent()
        while True:
            now = time.monotonic()
            row = {'time': time.time(), 'phase': current['phase'],
                   'host_cpu_pct': psutil.cpu_percent(),
                   'available_mb': psutil.virtual_memory().available / 1048576,
                   'swap_used_mb': psutil.swap_memory().used / 1048576}
            for name, processes in [('backend', [backend]), ('generator', [generator]),
                                    ('postgres', [postgres, *postgres.children(recursive=True)])]:
                cpu = 0
                rss = 0
                for process in processes:
                    try:
                        times = process.cpu_times()
                        total = times.user + times.system
                        old = previous.get(process.pid)
                        if old:
                            cpu += max(0, total - old[1]) / (now - old[0]) * 100
                        previous[process.pid] = (now, total)
                        rss += process.memory_info().rss
                    except psutil.NoSuchProcess:
                        pass
                row[name + '_cpu_pct'] = cpu
                row[name + '_rss_mb'] = rss / 1048576
            samples.append(row)
            if row['available_mb'] < 500:
                stopped.append('Доступная память ниже 500 МБ')
            gevent.sleep(1)

    sampler = gevent.spawn(monitor)
    if args.suite == 'smoke':
        plan = [('read', [ReadUser], 1, 5), ('write', [WriteUser], 1, 5),
                ('churn', [ChurnUser], 1, 5), ('mixed', [ReadUser, AdminUser], 3, 5)]
    elif args.suite == 'focused':
        plan = [('read', [ReadUser], n, args.seconds) for n in [1, 10, 50]]
        plan += [('write', [WriteUser], 10, args.seconds), ('churn_health', [ChurnUser, HealthUser], 11, args.seconds),
                 ('mixed', [ReadUser, AdminUser], 12, args.seconds)]
    elif args.suite == 'api':
        plan = [('api', [ApiUser], n, args.seconds) for n in [1, 5, 10, 25]]
    elif args.suite == 'extended':
        plan = [('read', [ReadUser], n, args.seconds) for n in [50, 75, 100]]
        plan += [('idle', [IdleUser], 200, 30), ('soak', [ReadUser, AdminUser], 27, 120),
                 ('recovery', [ReadUser], 1, 20)]
    else:
        plan = [('read', [ReadUser], n, args.seconds) for n in [1, 5, 10, 25, 50, 100]]
        plan += [('write', [WriteUser], n, args.seconds) for n in [1, 10, 50]]
        plan += [('churn', [ChurnUser], n, args.seconds) for n in [1, 5, 10, 25]]
        plan += [('mixed', [ReadUser, AdminUser], 52, 30), ('recovery', [ReadUser], 1, 20)]
    try:
        for index, (name, classes, users, duration) in enumerate(plan):
            if stopped:
                break
            label = f'{index + 1:02d}-{name}-{users}'
            print(f'Подготовка {label}', flush=True)
            current['phase'] = label + '-warmup'
            env = Environment(user_classes=classes, stop_timeout=10)
            env.epp_tls_context = context
            runner = env.create_local_runner()
            try:
                runner.start(users, spawn_rate=3)
                deadline = time.monotonic() + 100
                while time.monotonic() < deadline:
                    actual = list(runner.user_greenlets)
                    ready = sum(bool(g.args and getattr(g.args[0], 'ready', True)) for g in actual)
                    if runner.user_count == users and ready == users:
                        break
                    if stopped:
                        raise RuntimeError(stopped[-1])
                    gevent.sleep(0.25)
                else:
                    raise RuntimeError(f'Не удалось запустить {users} пользователей')
                gevent.sleep(3)
                warmup_failures = env.stats.total.num_failures
                if warmup_failures:
                    raise RuntimeError(f'Ошибок при подготовке: {warmup_failures}')
                env.stats.reset_all()
                start = time.monotonic()
                current['phase'] = label
                while time.monotonic() - start < duration and not stopped:
                    gevent.sleep(0.2)
                elapsed = time.monotonic() - start
                row = {'stage': label, 'scenario': name, 'users': users,
                       'seconds': elapsed, 'users_at_end': runner.user_count,
                       'entries': [entry_data(e, elapsed) for e in env.stats.entries.values()],
                       'total': entry_data(env.stats.total, elapsed),
                       'errors': [e.to_dict() for e in env.stats.errors.values()]}
                phase_samples = [s for s in samples if s['phase'] == label]
                row['resources'] = {
                    key: {'mean': statistics.mean(s[key] for s in phase_samples),
                          'max': max(s[key] for s in phase_samples),
                          'min': min(s[key] for s in phase_samples)}
                    for key in phase_samples[0] if key not in ['time', 'phase']
                } if phase_samples else {}
                results.append(row)
                print(json.dumps({k: row[k] for k in ['stage', 'users_at_end', 'total']}, ensure_ascii=False), flush=True)
            finally:
                current['phase'] = label + '-stop'
                runner.quit()
            (args.output / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
            (args.output / 'resources.json').write_text(json.dumps(samples, indent=2))
            gevent.sleep(2)
    finally:
        sampler.kill()
        (args.output / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
        (args.output / 'resources.json').write_text(json.dumps(samples, indent=2))
        (args.output / 'stop-reasons.json').write_text(json.dumps(stopped, ensure_ascii=False))
    if stopped or any(r['total']['failures'] or r['users_at_end'] != r['users'] for r in results):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
