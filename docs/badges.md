# Badges

Every badge in [README.md](../README.md) and [README.pt-BR.md](../README.pt-BR.md), where its value comes from and how it stays true. A badge that cannot be traced to a source is not used.

Last verified on **24 December 2026**, against `main` at `cd0f09a` and pull request [#29](https://github.com/kauand3v/startIN/pull/29).

- [Badges in use](#badges-in-use)
- [How the values were verified](#how-the-values-were-verified)
- [Update a badge](#update-a-badge)
- [Badges not used, and why](#badges-not-used-and-why)

## Badges in use

| Badge | Source | Meaning | Update mechanism | Verification status |
|---|---|---|---|---|
| **CI** | GitHub Actions, [`ci.yml`](../.github/workflows/ci.yml) on `main` | The last CI run on `main` passed or failed. It covers lint, format, automated tests, builds and both Compose stacks. | **Automatic.** GitHub draws it. | **Verified.** The workflow is active, its last run on `main` succeeded and the image loads. |
| **status: pre-alpha** | No version tag, no release, version `0.1.0` in `backend/pyproject.toml` | Not released, may change without notice, not recommended for production | By hand, with the first release | **Verified.** 0 tags, 0 releases |
| **Python 3.11 \| 3.12** | Test matrix of `ci.yml` | Versions the backend is tested on in CI. `pyproject.toml` allows 3.11 and newer. | By hand, when the matrix changes | **Verified** |
| **Next.js 16** | `frontend/package.json` (`^16.5.3`) | Major version of the Control Center's framework | By hand, on a major upgrade | **Verified** |
| **license: MIT** | [`LICENSE`](../LICENSE) | The Community Edition, the code in this repository, is under the MIT License | None needed | **Verified.** GitHub reports MIT for the repository |
| **documentation** | [`docs/`](README.md) | A link. It says nothing about coverage. | None needed | **Verified.** Target exists |
| **security: policy** | [`SECURITY.md`](../SECURITY.md) | A link to the policy. It does not say that the project was audited. | None needed | **Verified.** Target exists |

**Automated tests have no badge of their own.** They run inside CI, so the CI badge already covers them. A number of tests would go stale with the next pull request.

**Colour.** The static badges use the brand's ink and paper, and coral for the status, because it is a caution. None of them is green, so none can be read as a passing check. Only the CI badge reports success or failure.

## How the values were verified

```bash
# The CI badge: the workflow exists, is active, and what its last run on main said
gh api repos/kauand3v/startIN/actions/workflows --jq '.workflows[] | [.name, .path, .state] | @tsv'
gh api "repos/kauand3v/startIN/actions/workflows/ci.yml/runs?branch=main&per_page=1" \
  --jq '.workflow_runs[0] | [.head_sha, .status, .conclusion] | @tsv'

# Status: nothing has been released
gh api repos/kauand3v/startIN/tags --jq length
gh api repos/kauand3v/startIN/releases --jq length

# Versions
grep -n "python-version: \[" .github/workflows/ci.yml
grep -n '"next"' frontend/package.json

# License: what GitHub detects
gh api repos/kauand3v/startIN --jq .license.spdx_id
```

The six static badges are files in [`assets/badges/`](../assets/badges), so they have no address that can go down and call no third party. `test_docs.py` checks the address of the CI badge in the English README on every CI run.

The address of the CI badge was also opened in a browser on that date, and the image read *CI - passing*.

## Update a badge

1. Check the source with the commands above.
2. Change the value in `FILES`, at the end of [`scripts/brand/build.py`](../scripts/brand/build.py), and run the script.
3. Change the `alt` text in **both** READMEs.
4. Change the row and the date on this page.

## Badges not used, and why

| Badge | Why not | Add it when |
|---|---|---|
| Latest release | There is none | The first tag exists |
| Container image | `release.yml` is set up for GHCR and has never run. No image is published | An image can be pulled |
| Test coverage | Coverage is not measured in CI | CI measures and publishes it |
| Code quality | No external analysis is configured. Ruff, ESLint and the TypeScript check are part of CI | A service is configured |
| Providers | The four adapters are tested against simulated responses only. A badge would suggest live verification. The README has a table with the details instead | Runs with real accounts are part of the evidence |
| Downloads, stars, "production ready" | There is nothing to count and no evidence | Not planned |
