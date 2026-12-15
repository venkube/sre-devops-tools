"""Offline integration tests for the static deployment layout."""

from datetime import datetime, timezone
import json
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
import unittest

from scripts.build import build
from scripts.generate_matrix import MatrixError, ROOT, SNAPSHOT_PATH


class BuildTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "source"
        self.output = self.source / "public"
        self.source.mkdir()
        for asset in ("index.html", "landing.css", "landing.js", "product.css", "theme.js", "robots.txt", "sitemap.xml", "404.html"):
            (self.source / asset).write_text(asset, encoding="utf-8")
        (self.source / "_headers").write_text("/* security headers */", encoding="utf-8")
        for tool in ("explorer", "aws-audit", "kubectl", "timezone", "slo", "upgrade", "example"):
            directory = self.source / "tools" / tool
            directory.mkdir(parents=True)
            (directory / "index.html").write_text(tool, encoding="utf-8")
        explorer = self.source / "tools" / "explorer"
        for asset in ("styles.css", "app.js", "evidence.js", "markdown.js", "render.js"):
            (explorer / asset).write_text(asset, encoding="utf-8")
        (self.source / "contact").mkdir()
        for asset in ("index.html", "contact.css", "contact.js"):
            (self.source / "contact" / asset).write_text(asset, encoding="utf-8")
        self.snapshot = self.source / SNAPSHOT_PATH
        copy2(ROOT / SNAPSHOT_PATH, self.snapshot)

    def test_assembles_routes_and_copies_only_public_assets(self):
        (self.source / "README.md").touch()
        (self.source / "tools" / "kubectl" / "notes.md").touch()

        build(self.source, self.output, now=datetime(2026, 12, 12, 10, 40, 39, tzinfo=timezone.utc))

        self.assertTrue((self.output / ".nojekyll").is_file())
        self.assertTrue((self.output / "_headers").is_file())
        self.assertTrue((self.output / "robots.txt").is_file())
        self.assertTrue((self.output / "sitemap.xml").is_file())
        self.assertTrue((self.output / "404.html").is_file())
        self.assertTrue((self.output / "index.html").is_file())
        for asset in ("index.html", "contact.css", "contact.js"):
            self.assertTrue((self.output / "contact" / asset).is_file())
        self.assertTrue((self.output / "explorer" / "app.js").is_file())
        for route in ("aws-audit", "kubectl", "timezone", "slo", "upgrade", "example"):
            with self.subTest(route=route):
                self.assertTrue((self.output / "tools" / route / "index.html").is_file())
        deployed = json.loads((self.output / "matrix.json").read_text(encoding="utf-8"))
        explorer = json.loads((self.output / "explorer" / "matrix.json").read_text(encoding="utf-8"))
        self.assertEqual(deployed, explorer)
        self.assertEqual(deployed["builtAt"], "2026-12-12T10:40:39Z")
        self.assertNotIn("builtAt", json.loads(self.snapshot.read_text(encoding="utf-8")))
        for path in ("README.md", "app.js", "tools/explorer", "tools/kubectl/notes.md"):
            with self.subTest(path=path):
                self.assertFalse((self.output / path).exists())

    def test_invalid_snapshot_preserves_previous_build(self):
        build(self.source, self.output)
        original = (self.output / "matrix.json").read_bytes()
        self.snapshot.write_text("{}", encoding="utf-8")
        (self.source / "index.html").write_text("changed homepage", encoding="utf-8")

        with self.assertRaises(MatrixError):
            build(self.source, self.output)

        self.assertEqual((self.output / "index.html").read_text(encoding="utf-8"), "index.html")
        self.assertEqual((self.output / "matrix.json").read_bytes(), original)

    def test_disabled_feature_removes_homepage_card_route_and_sitemap(self):
        (self.source / "data").mkdir()
        (self.source / "data" / "features.json").write_text(
            '{"eksUpgradeGuidance": false}',
            encoding="utf-8",
        )
        (self.source / "index.html").write_text(
            "before<!-- feature:eksUpgradeGuidance:start -->"
            '<li><a href="./tools/upgrade/">Upgrade</a></li>'
            "<!-- feature:eksUpgradeGuidance:end -->after",
            encoding="utf-8",
        )
        (self.source / "sitemap.xml").write_text(
            '<urlset><url><loc>https://venkube.com/tools/upgrade/</loc></url></urlset>',
            encoding="utf-8",
        )

        build(self.source, self.output)

        self.assertEqual((self.output / "index.html").read_text(encoding="utf-8"), "beforeafter")
        self.assertFalse((self.output / "tools" / "upgrade").exists())
        self.assertNotIn("/tools/upgrade/", (self.output / "sitemap.xml").read_text(encoding="utf-8"))

    def test_all_tools_can_be_disabled_from_feature_config(self):
        (self.source / "data").mkdir()
        (self.source / "data" / "features.json").write_text(
            json.dumps({
                "eksCompatibilityExplorer": False,
                "awsVersionAudit": False,
                "sloCalculator": False,
                "kubectlToolkit": False,
                "timezoneConverter": False,
                "eksUpgradeGuidance": False,
            }),
            encoding="utf-8",
        )
        (self.source / "index.html").write_text(
            "".join(
                f"<!-- feature:{feature}:start -->{feature}<!-- feature:{feature}:end -->"
                for feature in (
                    "eksCompatibilityExplorer",
                    "awsVersionAudit",
                    "sloCalculator",
                    "kubectlToolkit",
                    "timezoneConverter",
                    "eksUpgradeGuidance",
                )
            ),
            encoding="utf-8",
        )
        (self.source / "sitemap.xml").write_text(
            "".join(
                f'<url><loc>https://venkube.com{route}</loc></url>'
                for route in (
                    "/explorer/",
                    "/tools/aws-audit/",
                    "/tools/slo/",
                    "/tools/kubectl/",
                    "/tools/timezone/",
                    "/tools/upgrade/",
                )
            ),
            encoding="utf-8",
        )

        build(self.source, self.output)

        self.assertEqual((self.output / "index.html").read_text(encoding="utf-8"), "")
        self.assertFalse((self.output / "explorer").exists())
        for route in ("aws-audit", "slo", "kubectl", "timezone", "upgrade"):
            self.assertFalse((self.output / "tools" / route).exists())
        self.assertEqual((self.output / "sitemap.xml").read_text(encoding="utf-8"), "")

    def test_disabled_aws_audit_removes_homepage_card_route_and_sitemap(self):
        (self.source / "data").mkdir()
        (self.source / "data" / "features.json").write_text(
            '{"awsVersionAudit": false}',
            encoding="utf-8",
        )
        (self.source / "index.html").write_text(
            "before<!-- feature:awsVersionAudit:start -->"
            '<li><a href="./tools/aws-audit/">AWS Audit</a></li>'
            "<!-- feature:awsVersionAudit:end -->after",
            encoding="utf-8",
        )
        (self.source / "sitemap.xml").write_text(
            '<urlset><url><loc>https://venkube.com/tools/aws-audit/</loc></url></urlset>',
            encoding="utf-8",
        )

        build(self.source, self.output)

        self.assertEqual((self.output / "index.html").read_text(encoding="utf-8"), "beforeafter")
        self.assertFalse((self.output / "tools" / "aws-audit").exists())
        self.assertNotIn("/tools/aws-audit/", (self.output / "sitemap.xml").read_text(encoding="utf-8"))
