# Contributing to Relay

Start with [local setup](README.md#local-development-and-tests) and a disposable database. Use a short-lived branch. Describe the user-visible change, trade-offs and reproduction steps in your pull request.

- Add a failing test that exercises the behavior. Include permission checks and a failure path for new endpoints.
- Keep the CPU profile usable offline after dependency installation. Mark model or service tests explicitly.
- Review Alembic upgrades on an empty database and a previous schema. Document irreversible data transformations.
- Update the lockfile with uv or npm, run the checks in the README and test Compose if service boundaries changed.
- Use only synthetic content for examples. Screen captures must come from the real console with identifying information and credentials removed.
- Keep secrets out of issues, CI and Git history. Follow [security reporting](SECURITY.md) for sensitive findings.

Contributions are distributed under the project MIT license.
