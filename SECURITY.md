# Security policy

## Supported versions

startIN is **pre-alpha** and has no release. Fixes go to `main`, and only the latest `main` is supported.

## Report a vulnerability

> [!IMPORTANT]
> **Report vulnerabilities privately, through GitHub.** Do not put details of a vulnerability in a public issue, pull request or discussion.

### Private Vulnerability Reporting

This repository uses GitHub's [private vulnerability reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately). It was on when this page was last checked, on 29 December 2026.

1. Open the [private report form](https://github.com/kauand3v/startIN/security/advisories/new) and sign in to GitHub. You can also get there from the repository: open the **Security and quality** tab and click **Report a vulnerability**.
2. Fill in the form with [what helps in a report](#what-helps-in-a-report).
3. Click **Submit report**.

GitHub tells the maintainers and adds you to the private advisory it creates. Go on with the conversation there. The report is not public.

**If you do not see the "Report a vulnerability" button,** private reporting is not necessarily off. On a small screen, the **Security and quality** tab can be in the dropdown menu of the repository. If the button is not there either, private reporting may have been turned off, and this repository has no other private channel. [Open an issue](https://github.com/kauand3v/startIN/issues/new) that only says you have a security report and asks for a private way to send it. Leave out what is affected and how, and send the details once the owner has answered with a channel.

### What helps in a report

- **Description:** what the vulnerability is and where it is.
- **Impact:** what an attacker needs and what they get.
- **Steps to reproduce** it, on your own installation.
- **Affected versions and components:** the commit you tested, the part of startIN, and the settings that matter, such as `AUTH_MODE`, `ENVIRONMENT` and which features were on.
- **Evidence or a safe proof of concept,** when there is one. It should show the problem without doing damage or reaching other people's data. GitHub's form has a field for it: if you have none, say so there.
- **A possible mitigation,** if you know one.

Test only systems you own. Do not include real keys, prompts or personal data.

### Coordinated disclosure

Please do not publish details that would let somebody exploit the vulnerability until a fix is available and you have agreed with the maintainers, in the advisory, on a date for publishing those details.

There is no bug bounty, and no response time is promised.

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
