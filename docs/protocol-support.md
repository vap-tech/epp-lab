# Protocol support

This is an implementation inventory, not a claim of full RFC conformance.
The source and tests define the current behavior.

| Area | Implemented | Boundaries |
| --- | --- | --- |
| EPP session | Greeting, hello, login, logout | Object services must be negotiated at login |
| Contacts | `check`, `create`, `info`, `update`, `delete` | Sponsor/authInfo authorization, disclosure, status checks and association constraints apply |
| Domains | `check`, `create`, `info`, `update`, `delete` | Active configured zones, registration-period and contact-policy validation |
| Nameservers | Hostname-only `hostAttr` on domains | `hostObj` and `hostAddr` are rejected |
| Object secrets | Encrypted contact/domain authInfo | Requires `CONTACT_AUTHINFO_KEY_HEX` for these operations |
| Transport | EPP framing over TLS/mTLS | Client CA trust and registrar certificate registration are both needed |
| Extensions | Catalog/configuration infrastructure | No concrete extension implementations are registered by default |

Domain renew and transfer, standalone host object commands, and poll queue
operations are outside the currently implemented command set.

The admin UI exposes read-only contact and domain views. EPP object mutations
are performed through the protocol, not through those views. Zone configuration
is available through the admin UI/API; registrar and certificate provisioning
is available through authenticated API endpoints.

## Verification

Rust tests exercise parsing, registry rules, storage and API boundaries.
The Python smoke client exercises contact and domain lifecycles against a running
server. See [testing](testing.md) for prerequisites and commands, and
[the changelog](../CHANGELOG.md) for implementation history.
