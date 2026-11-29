"""Offline synthetic fixtures for public-document parser contracts."""

import json
import unittest

from scripts.extractors.documentation import parse_aws_addon, parse_helm, parse_istio, parse_keda
from scripts.extractors.eks import CALENDAR_HEADER, PLATFORM_HEADER, parse_eks_calendar, parse_eks_versions
from scripts.extractors.parsing import SourceError


PUBLIC_URL = "https://example.org/fixture"


def table(headers, rows):
    """Mimic upstream HTML where optional table end tags are omitted."""
    header = "<thead><tr>" + "".join(f"<th>{label}" for label in headers)
    body = "<tbody>" + "".join("<tr>" + "".join(f"<td>{value}" for value in row) for row in rows)
    return f"<table>{header}{body}</table>".encode()


class ExtractorTests(unittest.TestCase):
    def test_aws_calendar_takes_precedence_and_future_versions_are_excluded(self):
        calendar = table(CALENDAR_HEADER, [
            ("1.9", "May 1, 2025", "June 9, 2025", "July 5, 2026", "July 5, 2027"),
            ("1.10", "May 1, 2030", "June 7, 2030", "July 5, 2031", "July 5, 2032"),
        ])
        platform = table(PLATFORM_HEADER, [
            ("1.9.1", "eks.9", "Note", "June 13, 2025"),
            ("1.9.1", "eks.10", "Note", "June 14, 2025"),
        ])
        history = json.dumps({
            "schema_version": "1.2.1",
            "result": {"name": "amazon-eks", "releases": [
                {"name": "1.8", "releaseDate": "2024-06-09", "eolFrom": "2025-07-05", "eoesFrom": None},
                {"name": "1.9", "releaseDate": "2025-06-12", "eolFrom": "2026-07-05", "eoesFrom": "2027-07-05"},
            ]},
        }).encode()
        published = parse_eks_versions(calendar, platform, history, as_of="2025-11-01")

        self.assertEqual([version["version"] for version in published], ["1.8", "1.9"])
        self.assertIsNone(published[0]["extendedSupportEnd"])
        self.assertIsNone(published[0]["platformVersion"])
        self.assertEqual(published[1]["releaseDate"], "2025-06-09")
        self.assertEqual(published[1]["platformVersion"], "eks.10")

    def test_aws_calendar_header_changes_fail_visibly(self):
        content = table(
            ("Kubernetes version", "Lifecycle changed"),
            [("1.9", "June 9, 2025")],
        )
        with self.assertRaisesRegex(SourceError, "End of standard support"):
            parse_eks_calendar(content)

    def test_aws_addon_claim_is_scoped_to_the_exact_build_and_minors(self):
        content = table(("Kubernetes version", "CoreDNS version"), [
            ("1.12", "v1.2.4-eksbuild.12"),
            ("1.11", "v1.2.4-eksbuild.2"),
            ("1.9", "v1.2.4-eksbuild.12"),
        ])
        records = parse_aws_addon(content, PUBLIC_URL, "CoreDNS version")
        self.assertEqual(records[0]["line"], "v1.2.4-eksbuild.12")
        self.assertEqual(records[0]["latest"], "v1.2.4-eksbuild.12")
        self.assertEqual(records[0]["kubernetesRange"], "1.12, 1.9")
        self.assertEqual(records[0]["claim"], "stated")
        self.assertEqual(records[0]["lifecycle"], "unknown")
        with self.assertRaisesRegex(SourceError, "duplicate"):
            parse_aws_addon(content.replace(b"<td>1.9", b"<td>1.12"), PUBLIC_URL, "CoreDNS version")

    def test_helm_minified_table_preserves_descending_published_range(self):
        content = b"<p>The Helm project maintains a release branch for the most recent minor release.</p>"
        content += table(("Helm Version", "Supported Kubernetes Versions"), [
            ("4.10.x", "1.12.x - 1.9.x"),
            ("4.9.x", "1.11.x - 1.8.x"),
        ])
        metadata = {"4.9": {"latest": "v4.9.4"}, "4.10": {"latest": "v4.10.1"}}
        records = parse_helm(content, PUBLIC_URL, metadata, 4)
        self.assertEqual(records[0]["kubernetesRange"], "1.12.x - 1.9.x")
        self.assertEqual(records[0]["latest"], "v4.10.1")
        self.assertEqual(records[1]["claim"], "stated")
        self.assertEqual(records[1]["lifecycle"], "end-of-life")

    def test_istio_keeps_tested_only_and_stated_support_separate(self):
        content = table((
            "Version", "Currently Supported", "Release Date", "End of Life",
            "Supported Kubernetes Versions", "Tested, but not supported", "Gateway API Version",
        ), [("1.9", "No", "Jun 9, 2024", "July 5, 2025", "1.12, 1.13", "1.10, 1.11", "v1.2")])
        record, = parse_istio(content, PUBLIC_URL, {"1.9": {"latest": "1.9.4"}})
        self.assertEqual(record["statedKubernetesRange"], "1.12, 1.13")
        self.assertEqual(record["testedKubernetesRange"], "1.10, 1.11")
        self.assertEqual(record["eolDate"], "2025-07-05")
        self.assertEqual(record["lifecycle"], "end-of-life")

    def test_keda_requires_the_upstream_testing_statement(self):
        content = table(("KEDA", "Kubernetes"), [("v2.10", "v1.9 - v1.12")])
        metadata = {"2.10": {"latest": "2.10.0"}}
        with self.assertRaisesRegex(SourceError, "testing statement"):
            parse_keda(content, PUBLIC_URL, metadata)
        content = b"<p>This shows the Kubernetes versions tested for each KEDA version.</p>" + content
        record, = parse_keda(content, PUBLIC_URL, metadata)
        self.assertEqual(record["claim"], "tested")
        self.assertEqual(record["kubernetesRange"], "v1.9 - v1.12")
