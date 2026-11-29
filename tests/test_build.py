"""Offline integration tests for the static deployment layout."""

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
        for tool in ("explorer", "kubectl", "timezone", "slo", "example"):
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

        build(self.source, self.output)

        self.assertTrue((self.output / ".nojekyll").is_file())
        self.assertTrue((self.output / "_headers").is_file())
        self.assertTrue((self.output / "robots.txt").is_file())
        self.assertTrue((self.output / "sitemap.xml").is_file())
        self.assertTrue((self.output / "404.html").is_file())
        self.assertTrue((self.output / "index.html").is_file())
        for asset in ("index.html", "contact.css", "contact.js"):
            self.assertTrue((self.output / "contact" / asset).is_file())
        self.assertTrue((self.output / "explorer" / "app.js").is_file())
        for route in ("kubectl", "timezone", "slo", "example"):
            with self.subTest(route=route):
                self.assertTrue((self.output / "tools" / route / "index.html").is_file())
        self.assertEqual((self.output / "matrix.json").read_bytes(), self.snapshot.read_bytes())
        self.assertEqual((self.output / "explorer" / "matrix.json").read_bytes(), self.snapshot.read_bytes())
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
