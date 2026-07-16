# Security Policy

## Supported versions

Until stable releases are published, only the latest commit on the default branch receives security fixes.

## Reporting a vulnerability

Do not open a public issue for vulnerabilities involving arbitrary command execution, path traversal, uploaded files, credential exposure, authentication bypass, container escape or dependency compromise.

Use the repository's **Private vulnerability reporting / Security advisory** feature. If that feature is not yet enabled, contact the repository owner privately through the contact method listed on the final project page.

Please include:

- A concise description and potential impact.
- Affected commit/version and deployment mode.
- Reproduction steps or a minimal proof of concept.
- Whether secrets, uploaded media or host/container files can be accessed.
- Suggested mitigation, if known.

Do not include real API keys, OAuth tokens, private voice references or user media in the report.

## Deployment assumptions

- The web UI has no built-in authentication or multi-tenant isolation.
- The default Compose configuration binds services to loopback.
- Operators are responsible for authentication, TLS, network policy, backups and secret management when exposing the service.
- CLIProxyAPI auth files and private configuration must never be committed.
- Generated job directories may contain copyrighted or sensitive media and should be protected accordingly.
