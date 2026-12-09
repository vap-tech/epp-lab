#!/usr/bin/env python3
"""Ограниченный open-loop EPP-тест: фиксированная частота, ограниченная очередь.

Запускать через bounded_local.py. Ошибки отправки и неотправленная нагрузка
считаются отдельно. Профиль — равная смесь contact/domain check и info.
"""
from gevent import monkey
monkey.patch_all()

import argparse
import json
import math
import os
import ssl
import statistics
import time
from pathlib import Path
from types import SimpleNamespace

import gevent
from gevent.queue import Queue, Empty, Full
import requests

from scenarios import EppClient, available, value, protocol


def distribution(values):
    if not values:
        return {'count': 0, 'mean': None, 'p50': None, 'p95': None, 'p99': None, 'max': None}
    ordered = sorted(values)
    return {'count': len(values), 'mean': statistics.mean(values),
            'p50': statistics.median(values),
            'p95': ordered[math.ceil(.95 * len(values)) - 1],
            'p99': ordered[math.ceil(.99 * len(values)) - 1], 'max': max(values)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=30)
    parser.add_argument('--workers', type=int, default=256)
    parser.add_argument('--queue-size', type=int, default=512)
    parser.add_argument('--rates', default='100,200,400,600,800,1000,1200,1500')
    parser.add_argument('--recovery-seconds', type=int, default=60)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    stages = []
    worker_objects = []
    queue = Queue(maxsize=args.queue_size)
    context = ssl.create_default_context(cafile=os.environ['EPP_LOAD_CA'])
    context.load_cert_chain(os.environ['EPP_LOAD_CERT'], os.environ['EPP_LOAD_KEY'])
    contact = protocol.ContactFixture('LOAD-SEED', 'unused')
    domain = protocol.DomainFixture('load-seed.com', 'unused', 'unused')
    operations = [
        ('contact:check', {'contact': contact, 'verify': available(protocol.CONTACT_NS, 'id', contact.contact_id, False)}),
        ('contact:info', {'contact': contact, 'verify': value(protocol.CONTACT_NS, 'id', contact.contact_id)}),
        ('domain:check', {'domain': domain, 'verify': available(protocol.DOMAIN_NS, 'name', domain.name, False)}),
        ('domain:info', {'domain': domain, 'verify': value(protocol.DOMAIN_NS, 'name', domain.name)}),
    ]
    phase = {'name': 'startup'}
    health = []
    stop_reason = None

    def state(name, **extra):
        phase['name'] = name
        (args.output / 'state.json').write_text(json.dumps({'phase': name, 'time': time.time(), **extra}) + '\n')

    def save():
        (args.output / 'stages.json').write_text(json.dumps(stages, ensure_ascii=False, indent=2) + '\n')
        (args.output / 'health.json').write_text(json.dumps(health, ensure_ascii=False, indent=2) + '\n')

    class Worker:
        def __init__(self):
            self.job = None
            self.ready = False
            self.error = None
            self.client = EppClient(SimpleNamespace(epp_tls_context=context,
                events=SimpleNamespace(request=SimpleNamespace(fire=self.record))))

        def record(self, **event):
            if self.job is not None:
                self.job['stage']['latencies'].append(event['response_time'])

        def run(self):
            try:
                self.client.connect()
                self.ready = True
                while True:
                    job = queue.get()
                    self.job = job
                    stage = job['stage']
                    stage['dispatched'] += 1
                    stage['queue_ms'].append((time.perf_counter() - job['due']) * 1000)
                    name, parameters = operations[job['index'] % len(operations)]
                    try:
                        self.client.command(name, **parameters)
                        stage['successes'] += 1
                    except gevent.GreenletExit:
                        stage['cancelled'] += 1
                        raise
                    except Exception as error:
                        stage['errors'] += 1
                        if len(stage['examples']) < 5:
                            stage['examples'].append(str(error))
                        raise
                    finally:
                        stage['completed'] += 1
                        stage['end_to_end_ms'].append((time.perf_counter() - job['due']) * 1000)
                        self.job = None
            except Exception as error:
                self.error = str(error)
                self.ready = False
            finally:
                self.ready = False
                self.client.close()

    def monitor_health():
        session = requests.Session()
        session.trust_env = False
        session.verify = os.environ['EPP_LOAD_CA']
        while True:
            start = time.perf_counter()
            row = {'time': time.time(), 'phase': phase['name'], 'ok': False}
            try:
                response = session.get(os.environ['EPP_LOAD_ADMIN_URL'] + '/api/health', timeout=2)
                row['ok'] = response.status_code == 200 and response.json().get('status') == 'ok'
                row['status'] = response.status_code
            except Exception as error:
                row['error'] = str(error)
            row['ms'] = (time.perf_counter() - start) * 1000
            health.append(row)
            gevent.sleep(1)

    def probe(seconds, label):
        latencies = []
        errors = []
        client = EppClient(SimpleNamespace(epp_tls_context=context,
            events=SimpleNamespace(request=SimpleNamespace(fire=lambda **event: None))))
        try:
            client.connect()
            for i in range(seconds):
                start = time.perf_counter()
                try:
                    name, parameters = operations[i % len(operations)]
                    client.command(name, **parameters)
                    latencies.append((time.perf_counter() - start) * 1000)
                except Exception as error:
                    errors.append(str(error))
                gevent.sleep(max(0, 1 - (time.perf_counter() - start)))
        except Exception as error:
            errors.append(str(error))
        finally:
            client.close()
        row = {'response_ms':distribution(latencies),'errors':errors}
        (args.output / f'{label}.json').write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n')
        return row

    health_task = gevent.spawn(monitor_health)
    tasks = []
    try:
        state('baseline')
        probe(10, 'baseline')
        state('startup', workers=args.workers)
        # Ограничиваем и подготовку: TLS/login не запускаются залпом.
        for _ in range(args.workers):
            worker = Worker()
            worker_objects.append(worker)
            tasks.append(gevent.spawn(worker.run))
            gevent.sleep(.125)
        deadline = time.perf_counter() + 60
        while time.perf_counter() < deadline:
            if any(w.error for w in worker_objects):
                raise RuntimeError(next(w.error for w in worker_objects if w.error))
            if all(w.ready for w in worker_objects):
                break
            gevent.sleep(.1)
        else:
            raise RuntimeError('Не все EPP-сессии готовы')
        gevent.sleep(3)
        for rate in map(int, args.rates.split(',')):
            state('load', rate=rate)
            stage = {'target_rps': rate, 'planned': rate * args.seconds,
                     'offered': 0, 'accepted': 0, 'dropped': 0,
                     'dispatched': 0, 'completed': 0, 'successes': 0, 'errors': 0, 'cancelled': 0,
                     'latencies': [], 'queue_ms': [], 'end_to_end_ms': [], 'lag_ms': [],
                     'examples': [], 'queue_peak': 0, 'started_at': time.time()}
            start = time.perf_counter()
            checkpoint = start
            while stage['offered'] < stage['planned']:
                now = time.perf_counter()
                due_count = min(stage['planned'], int((now - start) * rate) + 1)
                while stage['offered'] < due_count:
                    index = stage['offered']
                    due = start + index / rate
                    stage['lag_ms'].append(max(0, (now - due) * 1000))
                    stage['offered'] += 1
                    try:
                        queue.put_nowait({'stage': stage, 'due': due, 'index': index})
                        stage['accepted'] += 1
                    except Full:
                        stage['dropped'] += 1
                stage['queue_peak'] = max(stage['queue_peak'], queue.qsize())
                if now-checkpoint >= 1:
                    (args.output/'live.json').write_text(json.dumps({
                        'time':time.time(),'target_rps':rate,'offering_seconds':now-start,
                        **{key:stage[key] for key in ['offered','accepted','dropped','dispatched','completed','successes','errors']},
                        'queue':queue.qsize(),
                    })+'\n')
                    checkpoint=now
                gevent.sleep(.002)
            elapsed = time.perf_counter() - start
            stage['offering_seconds'] = elapsed
            stage['completed_during_offering'] = stage['completed']
            stage['completion_rps_during_offering'] = stage['completed'] / elapsed
            stage['queue_at_end'] = queue.qsize()
            stage['inflight_at_end'] = sum(w.job is not None for w in worker_objects)
            state('drain', rate=rate)
            deadline = time.perf_counter() + 15
            while stage['completed'] < stage['accepted'] and time.perf_counter() < deadline:
                gevent.sleep(.1)
            stage['undrained'] = stage['accepted'] - stage['completed']
            if stage['undrained']:
                for task in tasks: task.kill(block=False)
                gevent.joinall(tasks, timeout=2)
            stage['ready_workers'] = sum(w.ready for w in worker_objects)
            for key, name in [('latencies','response_ms'), ('queue_ms','queue_wait_ms'),
                              ('end_to_end_ms','end_to_end_ms'), ('lag_ms','scheduler_lag_ms')]:
                stage[name] = distribution(stage.pop(key))
            stages.append(stage)
            save()
            print(json.dumps({key:stage[key] for key in ['target_rps','completion_rps_during_offering','successes','errors','dropped','response_ms','queue_wait_ms','scheduler_lag_ms']},ensure_ascii=False),flush=True)
            # Отсечки заданы до прогона и относятся к этому ограниченному стенду.
            if stage['undrained']:
                stop_reason = 'accepted_queue_did_not_drain'
            elif stage['scheduler_lag_ms']['p95'] > 25:
                stop_reason = 'generator_pacing_lag'
            elif stage['ready_workers'] < args.workers:
                stop_reason = 'lost_epp_sessions'
            elif stage['errors'] / max(1, stage['dispatched']) > .01:
                stop_reason = 'error_rate_over_1pct'
            elif stage['response_ms']['p95'] is not None and stage['response_ms']['p95'] > 500:
                stop_reason = 'response_p95_over_500ms'
            elif stage['dropped'] or stage['completed_during_offering'] < stage['planned'] * .95:
                stop_reason = 'offered_rate_not_sustained_with_bounded_queue'
            if stop_reason:
                break
            gevent.sleep(3)
        state('recovery', reason=stop_reason)
        while True:
            try:
                queue.get_nowait()
            except Empty:
                break
        for task in tasks:
            task.kill(block=False)
        gevent.joinall(tasks, timeout=2)
        for worker in worker_objects:
            worker.client.close()
        recovery = probe(args.recovery_seconds, 'recovery')
        (args.output / 'verdict.json').write_text(json.dumps({
            'stop_reason':stop_reason or 'all_planned_rates_completed',
            'load_sessions_closed':args.workers,
            'workers':args.workers,'pending_jobs':queue.qsize(),
            'recovery':recovery,
            'profile':'equal contact/domain check/info; original seeded objects',
            'cutoffs':{'response_p95_ms':500,'error_fraction':.01,'scheduler_lag_p95_ms':25,
                       'completion_fraction':.95,'queue_size':args.queue_size},
        },ensure_ascii=False,indent=2)+'\n')
        save()
        state('completed')
    finally:
        health_task.kill()
        for task in tasks:
            task.kill(block=False)
        gevent.joinall(tasks,timeout=2)
        for worker in worker_objects:
            worker.client.close()
        save()


if __name__ == '__main__':
    main()
