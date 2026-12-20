# Deployr releases

Publications are disabled by default. Keep `DEPLOYR_MODE` unset until the project owner approves a specific destination and the first release. Pull requests and manual **Package tests** runs have read-only permissions. They build a local candidate without signing or publishing.

Use the [local build steps](../README.md#try-a-local-build) to reproduce the candidate. CI caches pip and npm downloads, installs the locked npm dependency with scripts disabled and bundles it with its license. It runs `npm audit` at the high threshold and uses `pip-audit` on the dependencies installed by the wheel in a fresh environment. The upgrade test creates a temporary patch build outside `dist/`. CI checks for changes to tracked files before saving the candidate.

## Before activation

Only protected `prod` can publish packages and deploy Pages. GitHub requires a [manually dispatched workflow](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow) to exist on the repository's default branch. For a production-only setup, make `prod` the default branch after merging the workflows. Select `prod` for every manual run, including recovery.

1. Resolve the dashboard licensing and sensitive source findings with the owner. Include the approved notices and verify the destination URLs and the npm scope in the source and archives. Confirm PyPI control, two trusted npm owners, recovery access and MFA.
2. Protect `prod`. Require reviews and current package, version-label, installation and docs checks. Disallow direct pushes and bypasses. Use squash merges or merge commits so each reviewed PR has one first-parent revision. Protect release files and version tags. Restrict `pypi`, `npm` and `github-pages` environments to protected `prod`. Set Pages to GitHub Actions. Apply routine approval at merge time.
3. Configure [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) for the destination owner, repository, `release.yml` and environment `pypi`. No stored registry tokens are needed.
4. Run **Package tests** on the reviewed revision and rehearse a failed upload and recovery with `python -m pytest packaging/tests/release`. Review the action pins and registry scopes. Require the local public inspection to pass with `python packaging/build/artifacts.py --verify --public` on freshly built files.
5. After explicit owner approval, set these **repository variables** in Actions settings. Leave them out of application configuration.

| Variable | Required value |
| --- | --- |
| `DEPLOYR_DESTINATION` | Exact approved GitHub owner/repository |
| `DEPLOYR_FIRST_SHA` | Full SHA of the approved 2.0.0 merge on `prod`. Keep this fixed. |
| `DEPLOYR_NPM_PACKAGE` | Confirmed public scoped name matching `packaging/npm/package.json` |
| `DEPLOYR_LICENSE_APPROVED` | `yes` after approval and notice review |
| `DEPLOYR_MODE` | `bootstrap` initially, `active` only after the remaining setup |

## First release

Dispatch **Release** on `prod` while the approved SHA is at the tip. Keep merges paused during bootstrap. The workflow tests the merged revision, publishes to PyPI through OIDC and verifies a fresh installation. Expect it to stop at the first npm publication.

An authorized npm owner should download the recorded distribution artifact from that run into an empty directory. Check the artifact ID and digest against the commit's `deployr/publication` status. From the reviewed checkout, put the extracted files in `dist/`, run `python packaging/release/coordinator.py digest` and compare its output with the last field of that status. Verify the package name, version and checksums before publishing the single tested archive.

```sh
npm whoami --registry=https://registry.npmjs.org
npm publish dist/*.tgz --access public --ignore-scripts --registry=https://registry.npmjs.org
```

Dispatch **Release** again on `prod`. It checks the npm integrity value and fresh installation, creates the tag and generated GitHub release, and deploys the site. Confirm both registry links, installation and upgrade from an earlier release, preserved user data, versions, notices and published docs on clean systems before promotion.

Configure [npm Trusted Publishing](https://docs.npmjs.com/trusted-publishers/) for the same destination and workflow, environment `npm`. Schedule setup within two days of the first automated npm publication. After the owners confirm both publishers, recovery, a successful dry run and explicit approval to activate, set `DEPLOYR_MODE=active`.

## Routine releases and recovery

The PR may carry one of `release:patch` (default), `release:minor` or `release:major`. For a major change, add nonempty migration instructions to `packaging/release/notes/pr-<PR-number>.md` before merging. For example, PR #17 uses `packaging/release/notes/pr-17.md`. CI checks the file by PR number. Changes to these notes alone skip package publication. Docs-only changes deploy independently. Mixed changes deploy docs after package verification.

[GitHub's concurrency queue](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency) holds up to 100 waiting runs. Each run selects the oldest outstanding eligible revision from first-parent history. After a backlog or outage, dispatch **Release** on `prod` once per outstanding revision until the plan is empty. Use a fresh dispatch so the workflow reloads the current checkpoint.

The queue assigns each version from the last completed release. If two major changes merge after 2.0.0, they receive 3.0.0 and 4.0.0 in order. Each GitHub release includes the migration instructions from its own merged revision.

The commit status records the version, last completed step, original run, artifact ID, PR number for major releases and digest. Keep the original Actions artifact until completion. Recover before the repository retention period expires. If it expires or a checksum differs, stop and involve the owners. Never substitute a new archive for a partial release.

- Failed comparison, build or test blocks publication. Inspect the job summary and retry transient failures. Restore missing tooling or resolve a blocked revision with maintainers before continuing.
- After a partial upload, inspect the public files. Matching uploads are skipped. Retry after registry visibility recovers.
- After npm, tag, notes or site failures, resume the recorded release. Verify the release page and public links. No later version is allocated while that release remains incomplete.
- Disable automation by clearing `DEPLOYR_MODE` and cancelling any running publishers. For a defective published version, the owners can yank PyPI files, deprecate the npm version and merge a reviewed fix for a higher release.

## Revisions and provenance

CI runs on pull requests and on `prod` before activation. Once active, the release workflow calls the package checks for the selected merge.

A queued workflow triggered by merge B can service an earlier outstanding merge A. GitHub records B as the run's triggering SHA. The workflow definition and automatically generated provenance can therefore refer to B even when the archive was built from A. Verify the archived `release-manifest.json` field `base_revision`, artifact checksums, commit status and Git tag against A. A registry attestation alone cannot establish that correspondence. The publishing and clean-install jobs check out A, validate the recorded revision and verify the archive digest. Separate jobs advance publication status.

Pages follows the latest published tag through subsequent documentation changes, stopping before the next package merge. A serialized deployment rechecks that selection. A superseded docs-only run skips deployment. If docs changed while a release site was building, dispatch **Release** on `prod` again to resume at the site step.
