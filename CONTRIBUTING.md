# Contributing

EPP Lab is a personal protocol lab under active development. For a substantial
change, open an issue first to agree on scope.

## Getting started

Follow [local setup](docs/development.md), then read the
[architecture](docs/architecture.md) and [protocol support](docs/protocol-support.md).

Keep changes focused. Describe the affected EPP command or admin behavior,
include a reproducible example where useful, and add tests for behavior changes.
Keep XML examples free of real credentials and personal information.

## Before opening a pull request

- Run the relevant [checks](docs/testing.md) and report the results.
- Update documentation when setup or supported behavior changes.
- Add user-visible changes to `CHANGELOG.md` under `Unreleased`.
- Do not commit `.env` files, private keys, session cookies or real registry data.
- Preserve committed Cargo and npm lockfiles; keep database migrations versioned.

A project license has not been selected yet; check the current license status
before proposing third-party code or redistributing the project.
