// Synthetic records for browser behavior tests. These are never part of the site build.
const versions = Array.from({ length: 14 }, (_, index) => `1.${23 + index}`);
const source = { name: 'Synthetic evidence fixture', url: 'https://example.org/evidence' };
const commit = '0123456789abcdef0123456789abcdef01234567';

function record({ line, latest = null, range = null, matches = [], claim = 'needs-review',
  lifecycle = 'unknown', eolDate = null, published = true, caveat = null }) {
  return {
    line, latest, releaseDate: '2025-01-01', eolDate, kubernetesRange: range, claim, lifecycle,
    evidenceUrl: `${source.url}/${encodeURIComponent(line)}`,
    sourceCommit: published ? commit : null,
    reviewDate: published ? '2025-07-01' : null,
    caveat,
    compatibility: Object.fromEntries(versions.map(version => [
      version, matches.includes(version) ? claim : 'needs-review',
    ])),
  };
}

function component(id, name, category, releaseCycles) {
  return { id, name, category, source, releaseCycles };
}

const networking = component('sample-network', 'Sample Network', 'Networking', [
  record({ line: '4.0', latest: '4.0.1-rc.2+build.7', range: '>=1.36', matches: ['1.36'], claim: 'tested', lifecycle: 'active' }),
  record({ line: '3.8', latest: '3.8.11+build.23', range: '1.31 – 1.35', matches: versions.slice(8, 13), claim: 'tested', lifecycle: 'active' }),
  record({ line: '3.7', latest: '3.7.6', range: '1.30 – 1.32', matches: versions.slice(7, 10), claim: 'stated', lifecycle: 'active' }),
  record({ line: '3.1', latest: '3.1.29-eksbuild.12', range: '1.23 – 1.35', matches: versions.slice(0, 13), claim: 'stated', lifecycle: 'end-of-life', eolDate: '2025-05-03' }),
]);

const stated = component('sample-stated', 'Sample Stated', 'Observability', [
  record({ line: '2.0', latest: '2.0.4', range: '1.35', matches: ['1.35'], claim: 'stated', lifecycle: 'active' }),
]);

const expired = component('sample-expired', 'Sample Expired', 'Networking', [
  record({ line: '2.0', latest: '2.0.3', range: '1.35', matches: ['1.35'], claim: 'stated', lifecycle: 'end-of-life', eolDate: '2025-05-03' }),
]);

const missing = component('sample-review', 'Sample Review', 'Observability', [
  record({ line: '1.0', latest: '1.0.4', published: false, caveat: 'The fixture source publishes no Kubernetes range.' }),
]);

export const syntheticSnapshot = {
  schemaVersion: 1,
  generatedAt: '2025-07-18T12:00:00Z',
  defaultEksVersion: '1.35',
  sources: [source],
  eksVersions: versions.map((version, index) => ({
    version,
    platformVersion: `eks.${index + 8}`,
    releaseDate: '2024-06-01',
    standardSupportEnd: index < 9 ? '2025-06-01' : '2026-06-01',
    extendedSupportEnd: index < 4 ? '2025-07-01' : '2027-06-01',
    phase: index < 4 ? 'end-of-support' : index < 9 ? 'extended' : 'standard',
  })).reverse(),
  components: [
    networking, stated, expired, missing,
    ...Array.from({ length: 16 }, (_, index) => component(
      `example-item-${index + 1}`, `Example Item ${index + 1}`, 'Platform', [],
    )),
  ],
  changes: { compatibility: [], sourceHashes: [], metadata: [] },
};
