"""Сценарии Locust для EPP Lab. Настройки берутся только из EPP_LOAD_*.

Содержимое XML и учётные данные не включаются в метрики.
"""
import os
import socket
import ssl
import struct
import sys
import time
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

import gevent
from locust import HttpUser, User, constant, task
from locust.exception import StopUser

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import epp_smoke as protocol


class EppClient:
    def __init__(self, environment):
        self.environment = environment
        self.sock = None

    def record(self, name, start, response=None, error=None):
        self.environment.events.request.fire(
            request_type="EPP", name=name,
            response_time=(time.perf_counter() - start) * 1000,
            response_length=len(response.encode()) if response else 0,
            exception=error, context={},
        )

    def read(self):
        def exact(size):
            data = bytearray()
            while len(data) < size:
                chunk = self.sock.recv(size - len(data))
                if not chunk:
                    raise EOFError("EPP: соединение закрыто")
                data.extend(chunk)
            return bytes(data)
        size = struct.unpack('>I', exact(4))[0]
        if not 4 < size <= 1048576:
            raise ValueError(f"EPP: неверный размер кадра {size}")
        return exact(size - 4).decode()

    def connect(self):
        start = time.perf_counter()
        try:
            context = self.environment.epp_tls_context
            raw = socket.create_connection(
                (os.environ['EPP_LOAD_HOST'], int(os.environ['EPP_LOAD_PORT'])),
                timeout=10,
            )
            self.sock = raw
            self.sock = context.wrap_socket(raw, server_hostname=os.environ['EPP_LOAD_HOST'])
            greeting = self.read()
            if ET.fromstring(greeting).find(f'{{{protocol.EPP_NS}}}greeting') is None:
                raise ValueError('EPP: нет приветствия')
            self.record('connect+mTLS+greeting', start, greeting)
        except Exception as error:
            self.record('connect+mTLS+greeting', start, error=error)
            self.close()
            raise
        self.command('login')

    def command(self, name, contact=None, domain=None, verify=None):
        start = time.perf_counter()
        try:
            trid = f'load-{uuid.uuid4().hex}'
            payload = protocol.command_xml(
                name, trid, contact, domain,
                client_id=os.environ['EPP_LOAD_CLIENT_ID'],
                password=os.environ['EPP_LOAD_PASSWORD'],
            )
            self.sock.sendall(protocol.frame(payload))
            response = self.read()
            root = ET.fromstring(response)
            expected = '1000'  # Текущее поведение EPP Lab, включая logout.
            code = protocol.response_code(response)
            if code != expected:
                raise ValueError(f'{name}: код {code}, ожидался {expected}')
            returned = root.findtext(f'.//{{{protocol.EPP_NS}}}clTRID')
            if returned != trid:
                raise ValueError(f'{name}: несовпадение clTRID')
            if verify:
                verify(root)
            self.record(name, start, response)
            return response
        except Exception as error:
            self.record(name, start, error=error)
            raise

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None


def value(namespace, tag, expected):
    def verify(root):
        actual = root.findtext(f'.//{{{namespace}}}{tag}')
        if actual != expected:
            raise ValueError(f'{tag}: {actual!r}, ожидалось {expected!r}')
    return verify


def available(namespace, tag, identifier, expected):
    def verify(root):
        node = root.find(f'.//{{{namespace}}}{tag}')
        if node is None or node.text != identifier or node.get('avail') != str(int(expected)):
            raise ValueError('Неверный результат проверки доступности')
    return verify


class EppUser(User):
    abstract = True
    wait_time = constant(0)

    def on_start(self):
        self.client = EppClient(self.environment)
        self.ready = False
        try:
            self.client.connect()
            self.ready = True
        except Exception:
            self.client.close()
            raise StopUser()

    def on_stop(self):
        if self.client.sock:
            try:
                self.client.command('logout')
            except Exception:
                pass
            self.client.close()
        self.ready = False

    def failed(self):
        self.client.close()
        self.ready = False
        raise StopUser()


class ReadUser(EppUser):
    @task
    def reads(self):
        contact = protocol.ContactFixture('LOAD-SEED', 'unused')
        domain = protocol.DomainFixture('load-seed.com', 'unused', 'unused')
        try:
            self.client.command('contact:check', contact=contact,
                verify=available(protocol.CONTACT_NS, 'id', contact.contact_id, False))
            self.client.command('contact:info', contact=contact,
                verify=value(protocol.CONTACT_NS, 'id', contact.contact_id))
            self.client.command('domain:check', domain=domain,
                verify=available(protocol.DOMAIN_NS, 'name', domain.name, False))
            self.client.command('domain:info', domain=domain,
                verify=value(protocol.DOMAIN_NS, 'name', domain.name))
        except Exception:
            self.failed()


class WriteUser(EppUser):
    @task
    def lifecycle(self):
        token = uuid.uuid4().hex[:16]
        contact = protocol.ContactFixture('L' + token, 'test-' + token)
        domain = protocol.DomainFixture('load-' + token + '.com', 'test-' + token, 'updated-' + token)
        try:
            self.client.command('contact:create', contact=contact)
            self.client.command('contact:info', contact=contact,
                verify=value(protocol.CONTACT_NS, 'email', contact.initial_email))
            self.client.command('contact:update-email', contact=contact)
            self.client.command('contact:info', contact=contact,
                verify=value(protocol.CONTACT_NS, 'email', contact.updated_email))
            self.client.command('domain:create', domain=domain)
            self.client.command('domain:info', domain=domain,
                verify=value(protocol.DOMAIN_NS, 'name', domain.name))
            self.client.command('domain:update', domain=domain)
            self.client.command('domain:info', domain=domain,
                verify=value(protocol.DOMAIN_NS, 'hostName', domain.updated_nameserver))
            self.client.command('domain:delete', domain=domain)
            self.client.command('domain:check', domain=domain,
                verify=available(protocol.DOMAIN_NS, 'name', domain.name, True))
            self.client.command('contact:delete', contact=contact)
            self.client.command('contact:check', contact=contact,
                verify=available(protocol.CONTACT_NS, 'id', contact.contact_id, True))
        except Exception:
            self.failed()


class ChurnUser(User):
    wait_time = constant(0)

    @task
    def session(self):
        client = EppClient(self.environment)
        start = time.perf_counter()
        error = None
        try:
            client.connect()
            client.command('logout')
        except Exception as exc:
            error = exc
        finally:
            client.close()
        self.environment.events.request.fire(
            request_type='SESSION', name='complete session',
            response_time=(time.perf_counter() - start) * 1000,
            response_length=0, exception=error, context={},
        )


class IdleUser(EppUser):
    @task
    def idle(self):
        gevent.sleep(2)


class AdminUser(HttpUser):
    wait_time = constant(1)
    host = os.environ.get('EPP_LOAD_ADMIN_URL', 'https://localhost:18080')
    fixed_count = 2

    def on_start(self):
        self.ready = False
        self.client.verify = os.environ['EPP_LOAD_CA']
        with self.client.post('/api/auth/login', json={
            'username': os.environ['EPP_LOAD_ADMIN_USER'],
            'password': os.environ['EPP_LOAD_ADMIN_PASSWORD'],
        }, catch_response=True) as response:
            if response.status_code != 200 or not response.json().get('authenticated'):
                response.failure('Не удалось войти в панель')
                raise StopUser()
        self.ready = True

    @task
    def browse(self):
        for path in ['/api/health', '/api/contacts', '/api/domains', '/api/epp/transactions']:
            with self.client.get(path, catch_response=True) as response:
                if response.status_code != 200:
                    response.failure(f'HTTP {response.status_code}')
                else:
                    try:
                        response.json()
                    except ValueError:
                        response.failure('Ответ не является JSON')


class ApiUser(AdminUser):
    """Нагрузка API без пауз; авторизация выполняется только при старте."""
    fixed_count = 0
    wait_time = constant(0)


class HealthUser(HttpUser):
    """Проверка отзывчивости runtime параллельно с частыми EPP-входами."""
    host = AdminUser.host
    fixed_count = 1
    wait_time = constant(0.1)

    def on_start(self):
        self.client.verify = os.environ['EPP_LOAD_CA']

    @task
    def health(self):
        with self.client.get('/api/health', catch_response=True) as response:
            if response.status_code != 200 or response.json().get('status') != 'ok':
                response.failure('Health недоступен при нагрузке входами')
