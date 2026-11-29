# Contributing

Open a GitHub issue for a reproducible bug or an evidence gap. Include the selected EKS version, component, release line, and upstream link where relevant. Use published sources. Keep cluster identifiers, credentials, and private organizational material out of reports, fixtures, and snapshots.

## Change evidence

1. Check the official component documentation, release notes, source repository, or support table for a version-specific statement. Record the published range exactly enough to preserve both bounds and any suffixes. Use “explicitly tested” only when the source identifies test coverage. Treat a lifecycle or patch release announcement as lifecycle or release metadata.
2. Prefer a parser for structured, recurring upstream evidence. Add a small offline fixture with the necessary fields and a format-drift case. Link to the source for the full table. If the parser cannot identify the expected structure, raise a descriptive error so generation preserves the last valid snapshot.
3. For a targeted exception, add a public override in `data/overrides.json` with the component ID, EKS version, line or release, claim, rationale, public evidence URL, review date, and relevant caveat. Cite a stable URL and a source revision when available. A copy of a fetched page alone does not establish testing or human review.
4. Regenerate and validate the snapshot. Review `changes` and check the specific row or matrix cell and the evidence drawer. Explain any change to compatibility, source hashes, metadata, or coverage in the PR.

Use synthetic values only in clearly labeled tests or demonstration fixtures. Preserve build identifiers, original release-line labels, and release lifecycle warnings even when the upstream line documents compatibility. Leave gaps as “needs review” until there is evidence for a claim.

## Test a change

```sh
python3 -m unittest discover -s tests -v
python3 scripts/build.py
npm ci
npx playwright install chromium
npm run test:browser
```

The browser suite serves the built site under a nested path and uses deterministic data for behavior, scrolling, and failure cases. A live refresh is a separate check and requires public network access.

## Review refresh PRs

Review each changed compatibility claim against its public source and scope. Review new EOL and EKS lifecycle dates, patch identifiers, and the retention window. Check whether source-commit updates changed the cited evidence, even when an automated diff reports the same resulting claim. Request changes or close the PR if evidence is ambiguous or incomplete. Merge the reviewed snapshot to `main` after the `python` and `browser` CI jobs pass.
