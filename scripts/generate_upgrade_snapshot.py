#!/usr/bin/env python3
"""Generate a cached AWS EKS and Kubernetes upgrade guidance snapshot."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
EKS_SNAPSHOT = ROOT / "tools" / "explorer" / "matrix.json"
OUTPUT = ROOT / "tools" / "upgrade" / "upgrade.json"
RELEASES_URL = "https://api.github.com/repos/kubernetes/kubernetes/releases?per_page=100"


def fetch_json(url: str) -> object:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "VenKube-upgrade-guidance/1.0",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, headers=headers), timeout=20) as response:
            return json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"could not fetch {url}: {error}") from error


def plain_release_text(body: str) -> list[str]:
    items = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^#{1,6}\s+", stripped):
            continue
        match = re.match(r"^[-*]\s+(.+)", stripped)
        if match:
            text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", match.group(1))
            text = re.sub(r"`([^`]+)`", r"\1", text)
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) >= 30 and text not in items:
                items.append(text)
        if len(items) == 8:
            break
    return items


def build_snapshot() -> dict:
    eks = json.loads(EKS_SNAPSHOT.read_text(encoding="utf-8"))
    releases = fetch_json(RELEASES_URL)
    if not isinstance(releases, list):
        raise RuntimeError("Kubernetes release API did not return a list")

    latest = {}
    highlights = {}
    release_urls = {}
    for release in releases:
        if not isinstance(release, dict):
            continue
        tag = release.get("tag_name")
        match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", str(tag))
        if not match:
            continue
        major, minor, patch = (int(value) for value in match.groups())
        if major != 1:
            continue
        key = f"1.{minor}"
        version_key = (minor, patch)
        if key not in latest or version_key > latest[key][0]:
            latest[key] = (version_key, f"{major}.{minor}.{patch}", release)
            highlights[key] = plain_release_text(str(release.get("body") or ""))
            release_urls[key] = release.get("html_url")

    eks_versions = []
    for record in eks.get("eksVersions", []):
        eks_versions.append({
            "version": record["version"],
            "releaseDate": record.get("releaseDate"),
            "standardSupportEnd": record.get("standardSupportEnd"),
            "extendedSupportEnd": record.get("extendedSupportEnd"),
            "phase": record.get("phase"),
        })

    kubernetes = []
    for key in sorted(latest, key=lambda value: tuple(map(int, value.split(".")))):
        _, version, release = latest[key]
        kubernetes.append({
            "minor": key,
            "latest": version,
            "releaseDate": release.get("published_at"),
            "url": release_urls[key],
            "highlights": highlights[key],
        })

    return {
        "generatedAt": str(__import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()),
        "sources": [
            {
                "name": "Amazon EKS Kubernetes release calendar",
                "url": "https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html",
            },
            {
                "name": "Kubernetes GitHub releases",
                "url": "https://github.com/kubernetes/kubernetes/releases",
            },
        ],
        "eksVersions": eks_versions,
        "kubernetes": kubernetes,
    }


def main() -> int:
    try:
        snapshot = build_snapshot()
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=OUTPUT.parent, delete=False) as output:
            json.dump(snapshot, output, indent=2)
            output.write("\n")
            temporary = Path(output.name)
        temporary.replace(OUTPUT)
        print(f"Generated upgrade guidance snapshot in {OUTPUT}")
        return 0
    except (RuntimeError, KeyError, OSError, json.JSONDecodeError) as error:
        print(f"Upgrade snapshot generation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
