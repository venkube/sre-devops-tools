"""Offline checks for the Markdown evidence adapters."""

import unittest

from scripts.extractors.markdown_sources import flux_compatibility, parse_markdown_records
from scripts.generate_matrix import _claim_for_version, _release_ranges, parse_range


EVIDENCE_URL = "https://example.org/source"
COMMIT = "a" * 40


def records(adapter, document, *tags):
    metadata = {
        tag.removeprefix("v").rsplit(".", 1)[0]: {"latest": tag}
        for tag in tags
    }
    return {
        record["line"]: record
        for record in parse_markdown_records(
            adapter, document, metadata, EVIDENCE_URL, COMMIT
        )
    }


class MarkdownSourceTests(unittest.TestCase):
    def test_flux_keeps_patch_minimums_scoped_to_the_named_minors(self):
        document = """This release is compatible with the following Kubernetes versions:

| Kubernetes version | Minimum required |
|---|---|
| \x601.35\x60 | \x60>= 1.34.0\x60 |
| \x601.36\x60 | \x60>= 1.36.1\x60 |
"""
        compatibility = parse_range(flux_compatibility(document))
        for version in ("1.35", "1.36.1", "1.36.9"):
            self.assertTrue(compatibility.matches(version), version)
        for version in ("1.34", "1.36", "1.36.0", "1.37"):
            self.assertFalse(compatibility.matches(version), version)

    def test_cloudnative_pg_keeps_tested_but_unsupported_versions_out_of_support(self):
        document = """## Support status of CloudNativePG releases

| Version | Currently supported | Release date | End of life | Supported Kubernetes versions | Tested, but not supported | Supported Postgres versions |
|---|---|---|---|---|---|---|
| 1.30.x | Yes | 29 Jun 2026 | ~ Mar 2027 | 1.34, 1.35, 1.36 | 1.37 | 15 - 18 |

## Old releases

| Version | Release date | End of life | Supported Kubernetes versions |
|---|---|---|---|
| 1.29.x | March 31, 2026 | September 29, 2026 | 1.33, 1.34, 1.35 |
"""
        releases = records("cloudnative-pg", document, "v1.30.1", "v1.29.2")
        self.assertEqual(releases["1.30"]["statedKubernetesRange"], "1.34 or 1.35 or 1.36")
        self.assertEqual(releases["1.29"]["eolDate"], "2026-09-29")

    def test_velero_does_not_turn_patch_tests_into_minor_tests(self):
        document = """### Velero compatibility matrix

| Velero version | Expected Kubernetes version compatibility | Tested on Kubernetes version |
|---|---|---|
| 1.19 | 1.18-latest | 1.35.4, 1.36.5, and 1.37.1 |
"""
        release = records("velero", document, "v1.19.0")["1.19"]
        release["overrides"] = {}
        ranges = _release_ranges(release, "Velero")
        self.assertEqual(_claim_for_version(release, "1.36", ranges), "stated")
        self.assertEqual(_claim_for_version(release, "1.36.5", ranges), "tested")
        self.assertEqual(_claim_for_version(release, "1.17", ranges), "needs-review")

    def test_opentelemetry_does_not_extend_patch_evidence_to_other_patches(self):
        document = """## Compatibility matrix

| OpenTelemetry Operator | Kubernetes | Cert-Manager | Prometheus-Operator |
|---|---|---|---|
| v0.164.0 | v1.25 to v1.37 | v1 | v0.94.2 |
| v0.163.0 | v1.25 to v1.37 | v1 | v0.94.2 |
"""
        releases = records("opentelemetry-operator", document, "v0.164.1", "v0.163.0")
        self.assertNotIn("0.164", releases)
        self.assertEqual(releases["0.163"]["statedKubernetesRange"], "v1.25 - v1.37")

    def test_metrics_server_keeps_ranges_and_caveat(self):
        document = """### Compatibility Matrix

Metrics Server | Metrics API group/version | Supported Kubernetes version
---------------|---------------------------|-----------------------------
0.5.x          | metrics.k8s.io/v1beta1     | *1.8+
0.3.x          | metrics.k8s.io/v1beta1     | 1.8-1.21

*Kubernetes versions lower than v1.16 require passing
"""
        with self.assertRaisesRegex(ValueError, "footnote"):
            records("metrics-server", document, "v0.5.0")
        document = document.rstrip() + " --authorization-always-allow-paths=/livez,/readyz\n"
        parsed = records("metrics-server", document, "v0.5.0", "v0.3.2", "v0.2.1")
        self.assertEqual(parsed["0.5.x"]["kubernetesRange"], "1.8+")
        self.assertIn("below v1.16", parsed["0.5.x"]["caveat"])
        self.assertEqual(parsed["0.3.x"]["kubernetesRange"], "1.8-1.21")
        self.assertEqual(parsed["0.3.x"]["claim"], "stated")
        self.assertEqual(parsed["0.3.x"]["sourceCommit"], COMMIT)
        self.assertEqual(parsed["0.2"]["claim"], "needs-review")

    def test_external_dns_keeps_union_and_bounded_comparison(self):
        document = """## Kubernetes version compatibility

| ExternalDNS                  | ≥ 0.10.x and ≤ 0.17.x | ≥ 0.18.x |
| ---------------------------- | -------------------- | -------- |
| Kubernetes 1.21              | :white_check_mark:   | :white_check_mark: |
| Kubernetes ≥ 1.22 and ≤ 1.32 | :white_check_mark:   | :x: |
| Kubernetes ≥ 1.33            | :x:                  | :white_check_mark: |
"""
        parsed = records("external-dns", document, "v0.17.2", "v0.18.0")
        self.assertEqual(parsed["0.17"]["kubernetesRange"], "1.21 or ≥ 1.22 and ≤ 1.32")
        self.assertEqual(parsed["0.18"]["kubernetesRange"], "1.21 or ≥ 1.33")
        with self.assertRaisesRegex(ValueError, "unexpected ExternalDNS status"):
            records("external-dns", document.replace(":x:", "maybe"), "v0.18.0")

    def test_kube_state_metrics_keeps_client_go_as_review_context(self):
        document = """#### Compatibility matrix

The maintainers will only support the latest release.

| kube-state-metrics | Kubernetes client-go Version |
| ------------------ | ----------------------------- |
| **v2.18.0**        | v1.34 |
| **v2.19.0**        | v1.35 |
| **main**           | v1.36 |
"""
        parsed = records("kube-state-metrics", document, "v2.18.1", "v2.19.0")
        self.assertNotIn("main", parsed)
        self.assertEqual(parsed["v2.18.0"]["latest"], "v2.18.1")
        self.assertEqual(parsed["v2.18.0"]["lifecycle"], "end-of-life")
        self.assertEqual(parsed["v2.19.0"]["lifecycle"], "active")
        self.assertIsNone(parsed["v2.19.0"]["kubernetesRange"])
        self.assertEqual(parsed["v2.19.0"]["claim"], "needs-review")
        self.assertIn("client-go v1.35", parsed["v2.19.0"]["caveat"])

    def test_controller_prefers_the_later_published_boundary(self):
        document = """## Supported Kubernetes versions
* AWS Load Balancer Controller v2.2.0~v2.3.1 requires Kubernetes 1.16-1.21
* AWS Load Balancer Controller v2.4.0+ requires Kubernetes 1.19+
* AWS Load Balancer Controller v2.5.0+ requires Kubernetes 1.22+
"""
        parsed = records(
            "aws-load-balancer-controller", document,
            "v2.2.4", "v2.3.2", "v2.4.1", "v2.5.0", "v3.7.0",
        )
        self.assertEqual(parsed["2.2"]["kubernetesRange"], "1.16-1.21")
        self.assertEqual(parsed["2.3"]["claim"], "needs-review")
        self.assertEqual(parsed["2.4"]["kubernetesRange"], "1.19+")
        self.assertEqual(parsed["2.5"]["kubernetesRange"], "1.22+")
        self.assertEqual(parsed["3.7"]["kubernetesRange"], "1.22+")

    def test_changed_sections_and_table_columns_fail_visibly(self):
        document = """### Compatibility Matrix

Metrics Server | Metrics API group/version | Kubernetes note
---------------|---------------------------|----------------
0.5.x          | metrics.k8s.io/v1beta1     | 1.8+
"""
        with self.assertRaisesRegex(ValueError, "metrics-server source .* columns"):
            records("metrics-server", document, "v0.5.0")
        with self.assertRaisesRegex(ValueError, "Markdown heading"):
            records("metrics-server", document.replace("Compatibility Matrix", "Release notes"), "v0.5.0")
