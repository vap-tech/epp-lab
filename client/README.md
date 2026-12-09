# EPP test clients

Local Python/Bash clients for a running EPP Lab server. They are not deployed
as part of the backend.

Start with [local setup](../docs/development.md), then follow
[registrar provisioning and smoke testing](../docs/testing.md). That guide covers
admin authentication, CSRF, certificate registration and zone prerequisites.

The default `epp_smoke.py` run exercises:

```text
mTLS → greeting → login → hello → contact lifecycle → domain lifecycle → logout
```

```bash
python3 client/epp_smoke.py --help
```

Connection settings come from `EPP_HOST`, `EPP_PORT`, `EPP_SERVER_CA`,
`EPP_CLIENT_CERT` and `EPP_CLIENT_KEY`. Login uses `EPP_CLIENT_ID` and
`EPP_PASSWORD`. Set the host explicitly for local tests: the script's default
host points to a remote lab.

`run_integration.sh` loads an environment file selected by `EPP_CLIENT_ENV`
(default `/etc/epp-lab/client.env`) before running the smoke client. It can
also check `ADMIN_HEALTH_URL`.

`create_dev_registrar.sh` is a legacy helper that defaults to HTTP and does not
send admin session cookies or CSRF tokens. Use the authenticated provisioning
example in the testing guide with the current backend.
