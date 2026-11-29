"""Offline tests using intentionally synthetic data from example.com."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.generate_matrix import (
    build_snapshot,
    diff_snapshots,
    load_config,
    refresh,
    validate_snapshot,
)
from scripts.matrix_model import MatrixError, parse_range, range_matches, version_key


FIXTURES = Path(__file__).with_name("fixtures")
NOW = datetime(2026, 11, 1, 1, 2, 3, tzinfo=timezone.utc)


def upstream_fixture():
    return json.loads((FIXTURES / "upstream.json").read_text(encoding="utf-8"))


def config_fixture():
    source = {"name": "Synthetic fixture", "url": "https://example.com/fixture"}
    return {
        "settings": {"maxEksVersions": 4},
        "components": [
            {"id": "fixture-component", "name": "Synthetic component", "category": "Fixtures", "source": source},
            {"id": "empty-fixture", "name": "Empty fixture", "category": "Fixtures", "source": source},
        ],
        "overrides": [],
    }


def by_line(snapshot):
    releases = snapshot["components"][0]["releaseCycles"]
    return {record["line"]: record for record in releases}


class RangeTests(unittest.TestCase):
    def test_exact_bounded_and_open_ended_ranges(self):
        cases = [
            ("1.9", "1.9", True),
            ("1.9", "1.10", False),
            ("1.30.x", "1.30.42", True),
            ("1.28–1.32", "1.32", True),
            ("1.28-1.32", "1.30", True),
            ("1.28 - 1.32", "1.33", False),
            ("1.28 to 1.32", "1.27", False),
            (">=1.28 <1.32", "1.28", True),
            (">=1.28, <1.32", "1.32", False),
            ("≥ 1.28 and ≤ 1.32", "1.32", True),
            ("≥1.28", "1.36", True),
            ("1.28+", "1.27", False),
            ("1.28+", "1.36", True),
            ("<=1.32", "1.32", True),
            ("1.28 || 1.31", "1.29", False),
            ("1.28 || 1.31", "1.31", True),
        ]
        for expression, version, expected in cases:
            with self.subTest(expression=expression, version=version):
                self.assertEqual(range_matches(expression, version), expected)

    def test_build_and_prerelease_constraints_are_preserved(self):
        self.assertTrue(range_matches("1.31.4-eksbuild.12", "1.31.4-eksbuild.12"))
        self.assertFalse(range_matches("1.31.4-eksbuild.12", "1.31.4-eksbuild.2"))
        self.assertFalse(range_matches("1.31.4-eksbuild.12", "1.31"))
        self.assertTrue(range_matches(">=1.31.4-rc.2 <1.31.4", "1.31.4-rc.12"))
        self.assertFalse(range_matches(">=1.31.4-rc.2 <1.31.4", "1.31.4"))
        self.assertTrue(range_matches("1.31.4+build.12", "1.31.4+build.12"))
        self.assertFalse(range_matches("1.31.4+build.12", "1.31.4+build.2"))

    def test_invalid_and_contradictory_ranges_are_rejected(self):
        for expression in ("", "current", "1.30 backwards", ">=1.32 <1.31", "1.30 ||"):
            with self.subTest(expression=expression), self.assertRaises(MatrixError):
                parse_range(expression)

    def test_numeric_ordering_retains_version_labels(self):
        values = [
            "v1.10.0-eksbuild.12", "v1.9.99", "v1.10.0-eksbuild.2", "v1.10.0",
            "v1.10.0-rc.12", "v1.10.0-rc.2",
        ]
        self.assertEqual(sorted(values, key=version_key), [
            "v1.9.99", "v1.10.0-rc.2", "v1.10.0-rc.12", "v1.10.0",
            "v1.10.0-eksbuild.2", "v1.10.0-eksbuild.12",
        ])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.config = config_fixture()
        self.upstream = upstream_fixture()

    def build(self, previous=None):
        return build_snapshot(self.config, self.upstream, previous, now=NOW)

    def test_published_version_discovery_default_and_lifecycle(self):
        snapshot = self.build()
        validate_snapshot(snapshot)
        self.assertEqual(snapshot["generatedAt"], "2026-11-01T01:02:03Z")
        self.assertEqual(snapshot["defaultEksVersion"], "1.35")
        by_version = {record["version"]: record for record in snapshot["eksVersions"]}
        self.assertEqual(set(by_version), {"1.27", "1.31", "1.35", "1.36"})
        self.assertEqual(by_version["1.27"]["phase"], "end-of-support")
        self.assertEqual(by_version["1.31"]["phase"], "extended")
        self.assertEqual(by_version["1.36"]["phase"], "standard")
        self.assertEqual(by_version["1.35"]["platformVersion"], "eks.10")
        self.config["settings"]["maxEksVersions"] = 1
        self.assertEqual(self.build()["defaultEksVersion"], "1.36")

    def test_tested_stated_and_unknown_are_scoped_to_published_eks(self):
        snapshot = self.build()
        rows = by_line(snapshot)
        self.assertEqual(rows["v1.10"]["compatibility"], {
            "1.27": "needs-review", "1.31": "tested", "1.35": "tested", "1.36": "needs-review",
        })
        self.assertEqual(rows["v1.9"]["compatibility"]["1.31"], "stated")
        self.assertEqual(rows["v1.9"]["lifecycle"], "end-of-life")
        self.assertEqual(rows["v1.9"]["latest"], "v1.9.4-eksbuild.8")
        self.assertEqual(rows["v1.10"]["lifecycle"], "unknown")
        self.assertEqual(rows["v2.0"]["lifecycle"], "active")
        self.assertEqual(rows["v2.0"]["kubernetesRange"], None)
        self.assertEqual(set(rows["v2.0"]["compatibility"].values()), {"needs-review"})
        self.assertEqual(snapshot["components"][1]["releaseCycles"], [])

    def test_release_window_uses_numeric_order_and_retains_evidence_gaps(self):
        base = self.upstream["components"]["fixture-component"][1]
        self.upstream["components"]["fixture-component"] = [
            {**base, "line": f"1.{minor}", "latest": f"1.{minor}.7"} for minor in range(1, 12)
        ]
        result = by_line(self.build())
        self.assertEqual(set(result), {f"1.{minor}" for minor in range(4, 12)})
        self.assertEqual(result["1.11"]["latest"], "1.11.7")

    def test_release_window_keeps_older_evidence_for_a_missing_eks_version(self):
        base = self.upstream["components"]["fixture-component"][1]
        self.upstream["components"]["fixture-component"] = [
            {**base, "line": f"1.{minor}", "latest": f"1.{minor}.0",
             "kubernetesRange": "1.35" if minor >= 3 else "1.31"}
            for minor in range(1, 11)
        ]
        result = by_line(self.build())
        self.assertEqual(result["1.2"]["compatibility"]["1.31"], base["claim"])
        self.assertNotIn("1.1", result)

    def test_override_is_version_specific_and_preserves_lifecycle(self):
        self.config["overrides"] = [{
            "componentId": "fixture-component",
            "eksVersion": "1.35",
            "line": "v1.9",
            "claim": "tested",
            "rationale": "Synthetic fixture assertion.",
            "evidenceUrl": "https://example.com/fixture/override",
            "reviewDate": "2026-10-01",
            "caveat": "Test fixture only.",
        }]
        release = by_line(self.build())["v1.9"]
        self.assertEqual(release["compatibility"]["1.35"], "tested")
        self.assertEqual(release["compatibility"]["1.36"], "needs-review")
        self.assertEqual(release["lifecycle"], "end-of-life")
        self.assertEqual(release["overrides"]["1.35"]["reviewDate"], "2026-10-01")
        self.config["overrides"][0]["eksVersion"] = "1.99"
        with self.assertRaises(MatrixError):
            self.build()

    def test_complete_validation_rejects_inconsistent_mapping(self):
        snapshot = self.build()
        by_line(snapshot)["v2.0"]["compatibility"]["1.36"] = "tested"
        with self.assertRaises(MatrixError):
            validate_snapshot(snapshot)

    def test_snapshot_diffs_separate_source_hashes_and_compatibility(self):
        record = self.upstream["components"]["fixture-component"][1]
        record["evidenceUrl"] = f"https://example.com/blob/{record['sourceCommit']}/README.md"
        before = self.build()
        record["evidenceUrl"] = record["evidenceUrl"].replace(record["sourceCommit"], "b" * 40)
        record["sourceCommit"] = "b" * 40
        after = self.build(before)
        self.assertFalse(after["changes"]["compatibility"])
        self.assertTrue(after["changes"]["sourceHashes"])
        self.assertFalse(after["changes"]["metadata"])
        self.assertEqual(diff_snapshots(before, after), after["changes"])
        record["kubernetesRange"] = ">=1.31 <=1.36"
        change = self.build(after)["changes"]
        self.assertTrue(change["compatibility"])
        self.assertFalse(change["sourceHashes"])
        record["evidenceUrl"] += "#support"
        self.assertTrue(self.build(after)["changes"]["metadata"])


class ConfigurationAndRefreshTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.config = config_fixture()
        self.write_config()

    def write_config(self):
        for name, value in self.config.items():
            (self.directory / f"{name}.json").write_text(json.dumps(value), encoding="utf-8")

    def test_duplicate_component_and_invalid_window_are_rejected(self):
        self.config["components"].append(deepcopy(self.config["components"][0]))
        self.write_config()
        with self.assertRaises(MatrixError):
            load_config(self.directory)
        self.config["components"].pop()
        self.config["settings"]["maxEksVersions"] = 0
        self.write_config()
        with self.assertRaises(MatrixError):
            load_config(self.directory)

    def test_component_sources_must_be_public_http_urls(self):
        for url in ("javascript:alert(1)", "http://localhost/docs", "https://user:secret@example.com/"):
            with self.subTest(url=url):
                self.config["components"][0]["source"]["url"] = url
                self.write_config()
                with self.assertRaises(MatrixError):
                    load_config(self.directory)

    def test_override_requires_known_component_and_valid_review_date(self):
        override = {
            "componentId": "fixture-component", "eksVersion": "1.35", "line": "v1.9",
            "claim": "stated", "rationale": "Synthetic test.",
            "evidenceUrl": "https://example.com/fixture/override", "reviewDate": "2026-09-01",
            "caveat": "This evidence is synthetic.",
        }
        for key, invalid in (("componentId", "missing-fixture"), ("reviewDate", "2026-02-30")):
            with self.subTest(key=key):
                self.config["overrides"] = [{**override, key: invalid}]
                self.write_config()
                with self.assertRaisesRegex(MatrixError, key):
                    load_config(self.directory)

    def test_failed_refresh_preserves_last_valid_snapshot_byte_for_byte(self):
        path = self.directory / "matrix.json"
        previous = build_snapshot(config_fixture(), upstream_fixture(), now=NOW)
        path.write_text(json.dumps(previous), encoding="utf-8")
        expected = path.read_bytes()

        def fetch_failure(*_args, **_kwargs):
            raise MatrixError("upstream format changed")

        with self.assertRaisesRegex(MatrixError, "upstream format changed"):
            refresh(self.directory, path, collect=fetch_failure, now=NOW)
        self.assertEqual(path.read_bytes(), expected)

        def invalid_upstream(*_args, **_kwargs):
            result = upstream_fixture()
            result["eksVersions"][0]["releaseDate"] = "2024-02-31"
            return result

        with self.assertRaisesRegex(MatrixError, "releaseDate"):
            refresh(self.directory, path, collect=invalid_upstream, now=NOW)
        self.assertEqual(path.read_bytes(), expected)

    def test_successful_refresh_replaces_valid_snapshot(self):
        path = self.directory / "matrix.json"

        def collect(*_args, **_kwargs):
            return upstream_fixture()

        refresh(self.directory, path, collect=collect, now=NOW)
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(snapshot["generatedAt"], "2026-11-01T01:02:03Z")
        validate_snapshot(snapshot)
        refresh(self.directory, path, collect=collect, now=NOW.replace(day=2))
        reloaded = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(reloaded["generatedAt"], "2026-11-02T01:02:03Z")
        self.assertEqual(reloaded["changes"], {
            "previousGeneratedAt": snapshot["generatedAt"],
            "compatibility": [], "sourceHashes": [], "metadata": [],
        })


if __name__ == "__main__":
    unittest.main()
