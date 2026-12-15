# VenKube

VenKube is an open-source toolkit for infrastructure work. Each tool runs in the browser.

| Tool | Route | Use |
| --- | --- | --- |
| EKS Compatibility Explorer | `explorer/` | Browse published compatibility evidence by EKS version, compare two versions, or inspect the full matrix. Each match links to its upstream evidence and release lifecycle. |
| SLO and Error Budget Calculator | `tools/slo/` | Calculate allowed downtime or failed requests, remaining error budget, and burn rate. |
| Helpful kubectl commands | `tools/kubectl/` | Search, filter, and copy read-only `kubectl` command examples. |
| UTC to Timezone Converter | `tools/timezone/` | Convert a UTC date and time to a named time zone and see the local date, time, and UTC offset for that date. |

The Compatibility Explorer reads a bundled JSON snapshot and works without credentials, cluster access, an application server, or direct requests to upstream data sources. **Generated snapshot—not deployment approval.**

## Run locally

Use Python 3.10 or newer. Node.js 22 and npm are needed for browser tests.

```sh
python3 scripts/build.py
python3 -m http.server 8000 --directory public
```

Serve the files over HTTP so the browser can load ES modules and the snapshot. The checked-in snapshot makes the build reproducible offline. [VenKube](http://localhost:8000/) · [Compatibility Explorer](http://localhost:8000/explorer/) · [SLO and Error Budget Calculator](http://localhost:8000/tools/slo/) · [Helpful kubectl commands](http://localhost:8000/tools/kubectl/) · [UTC to Timezone Converter](http://localhost:8000/tools/timezone/)

## Refresh and test

```sh
# Fetch public sources and atomically update tools/explorer/matrix.json.
python3 scripts/generate_matrix.py

# Validate the snapshot and assemble the static deployment.
python3 scripts/build.py

# Offline generator and validation tests.
python3 -m unittest discover -s tests -v
node --test tests/slo-calculator.test.js

# Install the pinned browser test dependency and browser, then run offline tests.
npm ci
npx playwright install chromium
npm run test:browser
```

On Linux CI, use `npx playwright install --with-deps chromium` to include system prerequisites. To see generator or build options, pass `--help`. A network or parser error exits nonzero and preserves the previous snapshot. Inspect `changes` to distinguish compatibility changes, source-commit changes, and other metadata changes.

## Read the evidence

| Label | Meaning |
| --- | --- |
| Explicitly tested | The linked upstream source explicitly describes test coverage for the published version or range. |
| Stated support | The upstream source documents support or compatibility for the published version or range. |
| Needs review | This snapshot has no affirmative evidence for that component and EKS version. |
| Active, end-of-life, unknown | Lifecycle of the component release line, based on available metadata. |
| Standard support, extended support, end of support | Amazon EKS lifecycle phase, calculated from published dates at snapshot generation. |

A maintained release alone provides no compatibility evidence. An end-of-life line can still match a published Kubernetes range and carries an EOL warning. A blank or missing match means the snapshot lacks evidence sufficient to make a claim. Kubernetes compatibility statements can have EKS-specific, distribution-specific, installation, feature, or runtime caveats. Check the linked source for those conditions.

The newest matching release is the newest retained line with evidence covering the selected EKS version. The oldest recorded match is the oldest of those retained lines, with up to eight recent lines stored per component. It gives no guarantee about a minimum supported version or about intervening lines. An upgrade comparison reports changes in recorded matches between EKS versions. It has no knowledge of what is installed in a cluster.

The EKS selector uses published versions and defaults to the second-newest when available. `data/settings.json` controls the version window, and `data/components.json` defines the component roster. “Published range” includes the source bounds and suffixes. A review date or pinned source commit is shown only when available.

The AWS-managed add-on sources list builds for the versions covered by their tables. Archived AWS docs fill gaps for some older EKS versions. The snapshot keeps an older release when it supplies compatibility evidence for an EKS version missing from the recent lines. kube-state-metrics mappings use the listed release patch and client-go minor where upstream explicitly defines cluster support that way. Upstream conditional support dates stay undated when they cannot be represented as an exact date.

## Project layout

| Path | Contents |
| --- | --- |
| `index.html`, `landing.css`, `landing.js` | Toolkit landing page and catalog. |
| `product.css` | Shared navigation, typography, and button styles. |
| `tools/explorer/` | Compatibility Explorer and its checked-in snapshot. |
| `tools/aws-audit/`, `tools/slo/`, `tools/kubectl/`, `tools/timezone/` | Standalone browser utilities. |
| `data/` | Component and source definitions, EKS window, and public overrides. |
| `scripts/` | Source adapters, snapshot generation and validation, and static assembly. |
| `tests/` | Offline Python fixtures and Playwright browser tests. |
| `public/` | Generated deployment. The build maps the Explorer to `explorer/` and also serves its snapshot at `matrix.json` for existing consumers. |
| `.github/workflows/` | Tests, scheduled snapshot review PRs, and repository automation. |

To add a tool, create `tools/<name>/index.html`, keep its browser assets in the same directory, and add a catalog link in the root `index.html`. The build publishes it at `tools/<name>/`. Reference the shared stylesheet as `../../product.css` from the tool’s index and use relative URLs for tool assets and navigation. Include browser tests for the new route and its interactions.

## Publish with Cloudflare Pages

GitHub Pages publishing is not used. Cloudflare Pages should build directly from the repository and run the static build:

```text
Build command: python3 scripts/build.py
Build output directory: public
Root directory: /
```

To refresh public data on every deployment instead of publishing only the checked-in snapshot, use:

```text
Build command: python3 scripts/build.py --refresh
```

Refresh mode keeps the last valid snapshots if a source is temporarily unavailable, then stamps and assembles the static deployment. The weekly workflow remains useful for proposing reviewed snapshot updates to source control.

Features are controlled in `data/features.json`:

```json
{
  "eksCompatibilityExplorer": true,
  "awsVersionAudit": true,
  "sloCalculator": true,
  "kubectlToolkit": true,
  "timezoneConverter": true,
  "eksUpgradeGuidance": false
}
```

Set any key to `false` to remove that tool from the homepage, sitemap, deployed routes, and relevant refresh build. Set it to `true` to publish the feature.

After connecting the repository, deploy only through the Cloudflare Pages project. The `public/` directory is generated and not committed.

Each static build stamps deployed snapshots with `builtAt` and the Explorer displays that deployment timestamp. The source snapshot's `generatedAt` remains the upstream evidence refresh time. Snapshot JSON and JavaScript responses are revalidated rather than served as immutable cache entries.

GitHub Actions runs only offline Python tests and the Playwright browser suite. It does not publish or deploy the site. To require CI before merging, configure a `main` branch ruleset or branch protection rule that requires the `ci-success` job.

```sh
git init -b main
git add .
git commit -m "Add EKS Compatibility Explorer"
git remote add origin https://github.com/OWNER/REPO.git
git push -u origin main
```

The weekly refresh workflow fetches sources in a read-only job and uses a separate job to propose snapshot changes on `automation/refresh-snapshot`. Under **Settings → Actions → General**, enable **Allow GitHub Actions to create and approve pull requests** if your repository policy permits it. Only merge after reviewing the evidence and running the normal checks. GitHub can require maintainer approval to run PR checks on automation-created PRs. The same refresh and review process works manually by running the generator and opening a PR. Viewing the site and generating snapshots use public data and require no production secrets.

## Sources and licensing

MIT covers the newly authored code and documentation in this repository. The snapshot attributes upstream sources by name and URL and stores compatibility facts and release metadata. Third-party materials retain their upstream terms. Follow the linked upstream documentation and repositories for the complete evidence and any licensing or attribution terms that apply to reuse.

- Amazon EKS lifecycle and platform information comes from AWS documentation. AWS names and marks are owned by their respective owners. [AWS documentation](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html) · [AWS site terms](https://aws.amazon.com/terms/)
- Published lifecycle metadata comes from endoflife.date contributors. Credit those contributors and retain their MIT notice if redistributing substantial portions of the upstream MIT-licensed materials. [Amazon EKS metadata](https://endoflife.date/amazon-eks) · [endoflife.date license](https://github.com/endoflife-date/endoflife.date/blob/master/LICENSE)
- The snapshot and `data/components.json` identify official component evidence sources. They link to upstream documentation and repositories in place of reproducing support tables or release notes.
- Browser tests use Playwright under Apache-2.0. Workflow pins point to the respective GitHub Actions repositories, including create-pull-request under MIT. [Playwright license](https://github.com/microsoft/playwright/blob/main/LICENSE) · [GitHub Actions sources](https://github.com/actions) · [create-pull-request license](https://github.com/peter-evans/create-pull-request/blob/main/LICENSE)

See [CONTRIBUTING.md](CONTRIBUTING.md) for the evidence review process.
