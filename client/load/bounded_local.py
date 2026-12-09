#!/usr/bin/env python3
"""Изолированный локальный стресс: cgroup v2, ограниченный Docker и внешний watchdog.

Без root-настроек хоста. Нужны systemd --user, Docker, release-бинарники,
uv-окружение requirements.txt и сертификаты в EPP_LOAD_*.
"""
import argparse
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import psutil

BACKEND = 'epp-stress-backend'
GENERATOR = 'epp-stress-generator'
CONTAINER = 'epp-lab-stress-db'


def command(args, **kwargs):
    return subprocess.run(args, text=True, capture_output=True, check=True, **kwargs)


def service_info(unit):
    r = subprocess.run(['systemctl','--user','show',unit,
        '--property=ActiveState,SubState,Result,ExecMainStatus,ControlGroup,MainPID'],
        text=True,capture_output=True)
    return dict(line.split('=',1) for line in r.stdout.splitlines() if '=' in line)


def group_path(unit):
    value = service_info(unit).get('ControlGroup')
    return Path('/sys/fs/cgroup') / value.lstrip('/') if value else None


def cgroup_data(path):
    result = {}
    if path is None or not path.exists():
        return result
    for name in ['cpu.max','cpu.stat','memory.max','memory.current','memory.swap.max',
                 'memory.swap.current','memory.events','pids.max','io.max','io.stat']:
        p = path / name
        if p.exists():
            value = p.read_text().strip()
            if name in ['cpu.stat','memory.events']:
                result[name] = {line.split()[0]:int(line.split()[1]) for line in value.splitlines()}
            else:
                result[name] = value
    return result


def psi(kind):
    rows = {}
    for line in Path(f'/proc/pressure/{kind}').read_text().splitlines():
        parts = line.split()
        rows[parts[0]] = {k:float(v) for k,v in (part.split('=') for part in parts[1:])}
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = Path.cwd()
    output = args.output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    runtime = Path(tempfile.mkdtemp(prefix='epp-bounded-'))
    if psutil.virtual_memory().available < 2 * 1024**3:
        raise SystemExit('Для запуска нужно не меньше 2 ГиБ доступной памяти')
    if subprocess.run(['docker','inspect',CONTAINER],capture_output=True).returncode == 0:
        raise SystemExit('Контейнер теста уже существует; сначала проверьте его состояние')
    for unit in [BACKEND,GENERATOR,'epp-stress-smoke']:
        if service_info(unit).get('ActiveState') in ['active','activating']:
            raise SystemExit(f'Уже работает {unit}')
    for port in [1702,18082,55435]:
        sock = socket.socket()
        try:
            sock.bind(('127.0.0.1',port))
        except OSError:
            raise SystemExit(f'Порт {port} занят')
        finally:
            sock.close()
    settings = {k:v for k,v in os.environ.items() if k.startswith('EPP_LOAD_')}
    for key in ['EPP_LOAD_CA','EPP_LOAD_CERT','EPP_LOAD_KEY']:
        if not Path(settings[key]).is_file():
            raise SystemExit(f'Нет файла {key}')
    cert_dir = Path(settings['EPP_LOAD_CA']).parent
    settings.update({
        'APP_ENV':'development','RUST_LOG':'warn',
        'DATABASE_URL':'postgres://epp_stress:local-stress-only@127.0.0.1:55435/epp_stress',
        'ADMIN_BIND':'127.0.0.1:18082','EPP_BIND':'127.0.0.1:1702',
        'ADMIN_TLS_CERT':str(cert_dir/'server.crt'),'ADMIN_TLS_KEY':str(cert_dir/'server.key'),
        'EPP_TLS_CERT':str(cert_dir/'server.crt'),'EPP_TLS_KEY':str(cert_dir/'server.key'),
        'EPP_CLIENT_CA':settings['EPP_LOAD_CA'],
        'CONTACT_AUTHINFO_KEY_HEX':os.urandom(32).hex(),
        'EPP_IDLE_TIMEOUT':'900','FRONTEND_DIST':str(root/'frontend/dist'),
        'EPP_LOAD_HOST':'localhost','EPP_LOAD_PORT':'1702',
        'EPP_LOAD_ADMIN_URL':'https://localhost:18082',
    })
    env_file = runtime/'backend.env'
    # EnvironmentFile — не shell; все значения здесь однострочные.
    env_file.write_text(''.join(f'{k}={json.dumps(v)}\n' for k,v in settings.items()))
    env_file.chmod(0o600)
    samples = []
    stopped = None
    pressure_count = 0
    health_bad = 0
    groups = {}
    context = ssl.create_default_context(cafile=settings['EPP_LOAD_CA'])
    initial_io = psi('io')['full']['avg10']
    deadline = time.monotonic() + 720
    metadata = {'commit':command(['git','rev-parse','HEAD']).stdout.strip(),
        'python':sys.version,'started_at':time.time(),'runtime_directory':str(runtime),
        'watchdog_cgroup':Path('/proc/self/cgroup').read_text().strip(),
        'fresh_database':True,'postgres_image':'postgres:17.4',
        'memory_abort_available_mib':1024,'memory_psi_full_avg10_abort':1.0,
        'io_psi_full_avg10_abort':max(20,initial_io+10),
        'io_psi_full_avg10_initial':initial_io,
        'watchdog_timeout_seconds':720,'hard_runtime_seconds':900,
        'data_budget_bytes':2*1024**3,'host_disk_reserve_bytes':10*1024**3,
        'units':{},'protective_stop':None}
    (output/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')

    def start_unit(name, cmd, memory='256M', cpu='50%', duration=900, auxiliary=False, input_text=None):
        args = ['systemd-run','--user',f'--unit={name}',
            f'--working-directory={root}',f'--property=EnvironmentFile={env_file}',
            f'--property=MemoryMax={memory}','--property=MemorySwapMax=0',
            f'--property=CPUQuota={cpu}','--property=TasksMax=128',
            '--property=LimitNOFILE=4096','--property=Nice=15','--property=CPUWeight=10',
            f'--property=RuntimeMaxSec={duration}','--property=TimeoutStopSec=5s']
        if auxiliary:
            args += ['--pipe','--wait','--collect']
        else:
            args += ['--property=RemainAfterExit=yes',
                f'--property=StandardOutput=append:{output/name}.log',
                f'--property=StandardError=append:{output/name}.log']
        result = command(args + cmd, input=input_text)
        if not auxiliary:
            path = group_path(name)
            if path is None:
                raise RuntimeError(f'Нет cgroup {name}')
            groups[name] = path
            actual = cgroup_data(path)
            assert actual['memory.swap.max'] == '0',actual
            assert actual['memory.max'] == str(int(memory[:-1])*1024**2),actual
            quota,period=map(int,actual['cpu.max'].split())
            assert abs(quota/period-int(cpu[:-1])/100)<.001,actual
            metadata['units'][name] = {'cgroup':str(path),'limits':actual}
        return result

    def sample(phase):
        nonlocal pressure_count,health_bad
        row = {'time':time.time(),'phase':phase,'available_mib':psutil.virtual_memory().available/1024**2,
               'swap_mib':psutil.swap_memory().used/1024**2,
               'swap_in_bytes':psutil.swap_memory().sin,'swap_out_bytes':psutil.swap_memory().sout,
               'cpu_percent':psutil.cpu_percent(),'memory_psi':psi('memory'),'io_psi':psi('io'),
               'cgroups':{name:cgroup_data(path) for name,path in groups.items()}}
        try:
            with urllib.request.urlopen(settings['EPP_LOAD_ADMIN_URL']+'/api/health',context=context,timeout=1) as response:
                row['health_ok'] = json.load(response).get('status')=='ok'
        except Exception as error:
            row['health_ok'] = False
            row['health_error'] = str(error)
        samples.append(row)
        with (output/'host-samples.jsonl').open('a') as f:
            f.write(json.dumps(row)+'\n')
        health_bad = 0 if row['health_ok'] else health_bad+1
        pressure_count = pressure_count+1 if (row['memory_psi']['full']['avg10']>1 or row['io_psi']['full']['avg10']>metadata['io_psi_full_avg10_abort']) else 0
        if row['available_mib'] < 1024:
            return 'host_available_memory_below_1gib'
        if pressure_count >= 3:
            return 'host_pressure_sustained'
        if health_bad >= 3:
            return 'external_health_failed_3_times'
        if time.monotonic()>deadline:
            return 'watchdog_deadline'
        if shutil.disk_usage(root).free < 10*1024**3:
            return 'host_disk_reserve'
        for name,cg in row['cgroups'].items():
            if cg.get('memory.events',{}).get('oom_kill',0):
                return f'oom_kill:{name}'
        return None

    def wait_generator(unit, directory):
        nonlocal stopped
        last_disk_check = 0
        while True:
            state = {}
            try:
                state = json.loads((directory/'state.json').read_text())
            except (OSError,ValueError):
                pass
            phase = f"{unit}:{state.get('phase','starting')}:{state.get('rate','')}"
            stopped = sample(phase)
            if time.monotonic()-last_disk_check>10:
                size = int(command(['docker','exec',CONTAINER,'du','-sb','/var/lib/postgresql/data']).stdout.split()[0])
                last_disk_check = time.monotonic()
                with (output/'data-size.jsonl').open('a') as f:
                    f.write(json.dumps({'time':time.time(),'bytes':size})+'\n')
                if size>2*1024**3:
                    stopped = 'test_data_budget'
            if stopped:
                raise RuntimeError(stopped)
            info = service_info(unit)
            if info.get('SubState') == 'exited':
                if info.get('ExecMainStatus') != '0':
                    raise RuntimeError(f'{unit}: {info}')
                return
            if info.get('ActiveState') in ['failed','inactive'] or not info:
                raise RuntimeError(f'{unit}: {info}')
            time.sleep(1)

    started_db = False
    try:
        command(['docker','run','-d','--name',CONTAINER,'--label','purpose=epp-bounded-stress',
            '--memory=768m','--memory-swap=768m','--cpus=0.75','--pids-limit=128',
            '--cpu-shares=128','--ulimit','nofile=4096:4096',
            '--device-read-bps=/dev/mapper/root:40mb','--device-write-bps=/dev/mapper/root:20mb',
            '--log-opt','max-size=10m','--log-opt','max-file=2',
            '-e','POSTGRES_DB=epp_stress','-e','POSTGRES_USER=epp_stress',
            '-e','POSTGRES_PASSWORD=local-stress-only','-p','127.0.0.1:55435:5432','postgres:17.4'])
        started_db = True
        # Дополнительный таймер остановит БД, даже если внешний watchdog завершится.
        command(['systemd-run','--user','--unit=epp-stress-expire','--on-active=15m',
                 '--timer-property=AccuracySec=1s','/usr/bin/docker','stop','-t','10',CONTAINER])
        pid = command(['docker','inspect','--format','{{.State.Pid}}',CONTAINER]).stdout.strip()
        cg = Path(f'/proc/{pid}/cgroup').read_text().strip().split('::',1)[1]
        groups[CONTAINER] = Path('/sys/fs/cgroup')/cg.lstrip('/')
        pg_limits = cgroup_data(groups[CONTAINER])
        assert pg_limits['memory.max'] == str(768*1024**2),pg_limits
        assert pg_limits['memory.swap.max'] == '0',pg_limits
        quota,period=map(int,pg_limits['cpu.max'].split())
        assert abs(quota/period-.75)<.001,pg_limits
        assert 'wbps=20971520' in pg_limits['io.max'],pg_limits
        metadata['units'][CONTAINER] = {'cgroup':str(groups[CONTAINER]),'limits':pg_limits}
        for _ in range(60):
            r = subprocess.run(['docker','exec',CONTAINER,'pg_isready','-h','127.0.0.1','-U','epp_stress','-d','epp_stress'],capture_output=True)
            if r.returncode==0:break
            time.sleep(.5)
        else:raise RuntimeError('PostgreSQL не готов')
        start_unit(BACKEND,[str(root/'backend/target/release/epp-registry-simulator')],memory='512M',cpu='75%')
        for _ in range(50):
            try:
                with urllib.request.urlopen(settings['EPP_LOAD_ADMIN_URL']+'/api/health',context=context,timeout=1) as response:
                    if json.load(response)['status']=='ok':break
            except OSError:time.sleep(.2)
        else:raise RuntimeError('Backend не готов')
        start_unit('epp-stress-admin',[str(root/'backend/target/release/registry-admin'),'create-admin',settings['EPP_LOAD_ADMIN_USER']],
            auxiliary=True,duration=60,input_text=settings['EPP_LOAD_ADMIN_PASSWORD']+'\n')
        start_unit('epp-stress-seed',[sys.executable,'client/load/provision.py'],auxiliary=True,duration=60)
        smoke = output/'smoke'
        smoke.mkdir()
        start_unit('epp-stress-smoke',[sys.executable,'client/load/open_loop.py','--output',str(smoke),
            '--workers','8','--rates','50','--seconds','5','--recovery-seconds','3'])
        wait_generator('epp-stress-smoke',smoke)
        smoke_result = json.loads((smoke/'verdict.json').read_text())
        if smoke_result['stop_reason'] != 'all_planned_rates_completed':
            raise RuntimeError(f'Контрольный прогон не прошёл: {smoke_result}')
        command(['systemctl','--user','stop','epp-stress-smoke'])
        metadata['smoke_passed'] = True
        (output/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        main_output = output/'main'
        main_output.mkdir()
        start_unit(GENERATOR,[sys.executable,'client/load/open_loop.py','--output',str(main_output)])
        (output/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        wait_generator(GENERATOR,main_output)
        print(json.dumps(json.loads((main_output/'verdict.json').read_text()),ensure_ascii=False),flush=True)
        time.sleep(2)
        final = command(['docker','exec',CONTAINER,'psql','-U','epp_stress','-d','epp_stress','-At','-c',
            "SELECT json_build_object('transactions',(SELECT count(*) FROM epp_transactions),'contacts',(SELECT count(*) FROM contacts),'domains',(SELECT count(*) FROM domains),'open_sessions',(SELECT count(*) FROM epp_sessions WHERE disconnected_at IS NULL),'failed_delivery',(SELECT count(*) FROM epp_transactions WHERE delivery_status='failed'),'unfinished',(SELECT count(*) FROM epp_transactions WHERE finished_at IS NULL));"]).stdout
        json.loads(final)
        (output/'database-final.json').write_text(final)
    except Exception as error:
        metadata['protective_stop'] = stopped or str(error)
        print(f'Остановка стенда: {metadata["protective_stop"]}',flush=True)
        raise
    finally:
        metadata['finished_at'] = time.time()
        metadata['last_unit_states'] = {unit:service_info(unit) for unit in [BACKEND,GENERATOR,'epp-stress-smoke']}
        for unit in [GENERATOR,'epp-stress-smoke',BACKEND]:
            subprocess.run(['systemctl','--user','stop',unit],capture_output=True)
        subprocess.run(['systemctl','--user','stop','epp-stress-expire.timer'],capture_output=True)
        if started_db:
            subprocess.run(['docker','stop','-t','10',CONTAINER],capture_output=True)
        states = {unit:service_info(unit) for unit in [BACKEND,GENERATOR,'epp-stress-smoke']}
        container_running = subprocess.run(['docker','inspect','--format','{{.State.Running}}',CONTAINER],capture_output=True,text=True).stdout.strip()=='true'
        subprocess.run(['systemctl','--user','reset-failed',BACKEND,GENERATOR,'epp-stress-smoke'],capture_output=True)
        metadata['cleanup_complete'] = not container_running and all(s.get('ActiveState') not in ['active','activating'] for s in states.values())
        metadata['post_stop_available_mib'] = psutil.virtual_memory().available/1024**2
        metadata['post_stop_swap_mib'] = psutil.swap_memory().used/1024**2
        (output/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        print('Backend, генератор и тестовый PostgreSQL остановлены.',flush=True)


if __name__ == '__main__':
    main()
