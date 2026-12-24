# Security policy

## Supported versions

startIN is **pre-alpha** and has no release. Fixes go to `main`, and only the latest `main` is supported.

## Report a vulnerability

> [!IMPORTANT]
> **There is no private channel for reports yet.** GitHub's private vulnerability reporting is turned off for this repository, and no security address has been published.

Until that changes:

1. **Do not put details of a vulnerability in a public issue**, pull request or discussion.
2. [Open an issue](https://github.com/kauand3v/startIN/issues/new) that only says you have a security report and asks for a private way to send it. Leave out what is affected and how.
3. Send the details once the owner has answered with a channel.

If the **Security** tab of the repository shows a "Report a vulnerability" button, the private channel has been turned on. Use it instead.

There is no bug bounty, and no response time is promised.

### What helps in a report

- The commit you tested, and the settings that matter: `AUTH_MODE`, `ENVIRONMENT` and which features were on.
- Steps to reproduce it, on your own installation.
- What an attacker needs and what they get.

Test only systems you own. Do not include real keys, prompts or personal data.

## Already known

These limits are documented. A report is still welcome if you can show that the effect is worse than described.

- Prompt injection is reduced and not eliminated.
- The Guardian finds known credential formats and configured patterns, and not intent.
- The Browser agent does not prevent DNS rebinding.
- Requests are not rate limited.
- PDF and image parsing runs in the backend process.
- `/docs` and `/openapi.json` are public.
- The shared development key has full rights over every tenant, and is refused in production.

The complete list, and how each protection works, is in [docs/security.md](docs/security.md#known-gaps).
