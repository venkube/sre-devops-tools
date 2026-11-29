"""Collect compatibility evidence from configured public documentation and APIs."""

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
import re
from threading import Lock
from urllib.parse import quote, urldefrag, urlsplit

from .documentation import (
    parse_argocd, parse_aws_addon, parse_calico, parse_cert_manager, parse_cilium, parse_helm,
    parse_helm3_eol, parse_istio, parse_karpenter, parse_keda,
)
from .eks import parse_eks_versions, parse_lifecycle_api
from .markdown_sources import parse_markdown_records
from .parsing import PATCH_TAG, SourceError, parse_json, parse_text, reported_date, version_key


EKS_SOURCES = ("eksLifecycleSource", "eksPlatformSource", "eksHistorySource")
MARKDOWN_ADAPTERS = frozenset(
    ("metrics-server", "external-dns", "kube-state-metrics", "aws-load-balancer-controller")
)
ARCHIVE_READERS = {"argo-cd": parse_argocd, "calico": parse_calico, "cilium": parse_cilium}
ADAPTERS = MARKDOWN_ADAPTERS | ARCHIVE_READERS.keys() | {
    "aws-add-on", "cert-manager", "helm", "istio", "karpenter", "keda", "none"
}


def _valid_url(value):
    try:
        parsed = urlsplit(value)
        return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username
    except (ValueError, AttributeError, TypeError):
        return False


def _validate_source(value, label):
    if (not isinstance(value, dict) or not isinstance(value.get("name"), str)
            or not value["name"].strip() or not _valid_url(value.get("url"))):
        raise SourceError(f"{label} requires a source name and HTTPS URL")


def validate_source_config(config):
    """Check adapter-specific configuration before starting network requests."""
    for key in EKS_SOURCES:
        _validate_source(config["settings"].get(key), f"settings.{key}")
    for component in config["components"]:
        identifier = component["id"]
        adapter = component.get("adapter", "none")
        if not isinstance(adapter, str) or adapter not in ADAPTERS:
            raise SourceError(f"Unknown source adapter for {identifier}: {adapter!r}")
        if adapter == "none":
            continue
        _validate_source(component.get("source"), identifier)
        if adapter == "aws-add-on":
            if not isinstance(component.get("tableHeader"), str) or not component["tableHeader"].strip():
                raise SourceError(f"{identifier} requires its published add-on table header")
            continue
        metadata = component.get("metadata")
        _validate_source(metadata, f"{identifier} metadata")
        if metadata.get("type") not in ("lifecycle", "releases"):
            raise SourceError(f"Unknown release metadata format for {identifier}")
        if metadata["type"] == "lifecycle" and not isinstance(metadata.get("product"), str):
            raise SourceError(f"Missing lifecycle API product for {identifier}")
        if adapter == "helm":
            if component.get("major") not in (3, 4):
                raise SourceError(f"Invalid Helm major version for {identifier}")
            if component.get("supportSource") is not None:
                _validate_source(component["supportSource"], f"{identifier} support schedule")
        if adapter in ARCHIVE_READERS:
            template = component.get("versionedUrl")
            if (not isinstance(template, str) or template.count("{line}") != 1
                    or not _valid_url(template.replace("{line}", "1.2"))):
                raise SourceError(f"{identifier} requires an HTTPS versionedUrl with one {{line}} field")
        if adapter in MARKDOWN_ADAPTERS:
            _validate_source(component.get("commitSource"), f"{identifier} document commits")
            template = component.get("rawUrl")
            if (not isinstance(template, str) or template.count("{commit}") != 1
                    or not _valid_url(template.replace("{commit}", "a" * 40))):
                raise SourceError(f"{identifier} requires an HTTPS rawUrl with one {{commit}} field")


def _github_releases(content, as_of):
    rows = parse_json(content)
    if not isinstance(rows, list) or not rows:
        raise SourceError("Expected a nonempty GitHub releases response")
    releases = {}
    for release in rows:
        if (not isinstance(release, dict) or type(release.get("draft")) is not bool
                or type(release.get("prerelease")) is not bool
                or not isinstance(release.get("tag_name"), str)):
            raise SourceError("Unexpected GitHub release object")
        if release["draft"] or release["prerelease"]:
            continue
        tag = release["tag_name"]
        match = PATCH_TAG.fullmatch(tag)
        if not match:
            continue
        published_at = release.get("published_at")
        if not isinstance(published_at, str):
            raise SourceError(f"Missing GitHub publication date for {tag}")
        published = reported_date(published_at.split("T", 1)[0])
        if published > as_of:
            continue
        line = f"{match[1]}.{match[2]}"
        candidate = releases.setdefault(line, {"latest": tag, "releaseDate": None})
        if version_key(tag) > version_key(candidate["latest"]):
            candidate["latest"] = tag
        if match[3] == "0":
            candidate["releaseDate"] = published
    if not releases:
        raise SourceError("No published stable release tags in GitHub release history")
    return releases


def _component_lifecycle(content, product, as_of):
    release_data = {}
    for line, release in parse_lifecycle_api(content, product).items():
        released = reported_date(release.get("releaseDate"))
        if released > as_of:
            continue
        newest = release.get("latest")
        latest = newest.get("name") if isinstance(newest, dict) else None
        status = release.get("isEol")
        if type(status) is not bool or not isinstance(latest, str):
            raise SourceError(f"Unexpected lifecycle metadata for {product} {line}")
        release_data[line] = {
            "latest": latest,
            "releaseDate": released,
            "eolDate": reported_date(release.get("eolFrom"), optional=True),
            "lifecycle": "end-of-life" if status else "active",
        }
    if not release_data:
        raise SourceError(f"No published {product} lifecycle entries")
    return release_data


def _pinned_markdown(component, fetch):
    source = component["source"]["url"]
    response = parse_json(fetch(component["commitSource"]["url"]))
    if not isinstance(response, list) or len(response) != 1 or not isinstance(response[0], dict):
        raise SourceError("Expected one GitHub document commit")
    sha = response[0].get("sha")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SourceError("Expected a full GitHub source commit SHA")
    path = component["rawUrl"].replace("{commit}", sha)
    document = parse_text(fetch(path))
    expected = re.fullmatch(r"https://github\.com/(.*?)/blob/[^/]+/(.*)", source)
    if not expected:
        raise SourceError("Expected a human-readable GitHub evidence link")
    evidence_url = f"https://github.com/{expected[1]}/blob/{sha}/{expected[2]}"
    return document, evidence_url, sha


def _component_records(component, fetch, as_of):
    source = component["source"]["url"]
    adapter = component.get("adapter", "none")
    if adapter == "none":
        return []
    if adapter == "aws-add-on":
        return parse_aws_addon(fetch(source), source, component["tableHeader"])
    metadata_config = component["metadata"]
    raw_metadata = fetch(metadata_config["url"])
    if metadata_config["type"] == "lifecycle":
        metadata = _component_lifecycle(raw_metadata, metadata_config["product"], as_of)
    else:
        metadata = _github_releases(raw_metadata, as_of)
    if adapter in MARKDOWN_ADAPTERS:
        document, evidence_url, sha = _pinned_markdown(component, fetch)
        return parse_markdown_records(adapter, document, metadata, evidence_url, sha)
    if adapter in ARCHIVE_READERS:
        parser = ARCHIVE_READERS[adapter]
        records = []
        for line in sorted(metadata, key=version_key, reverse=True)[:8]:
            archived = component["versionedUrl"].replace("{line}", quote(line, safe=""))
            try:
                records.append(parser(fetch(archived), archived, line, metadata[line]))
            except (SourceError, ValueError) as error:
                raise SourceError(f"{archived}: {error}") from error
        return records
    if adapter == "helm":
        support = component.get("supportSource")
        support_date = parse_helm3_eol(fetch(support["url"])) if support else None
        return parse_helm(fetch(source), source, metadata, component["major"], support_date)
    if adapter == "keda":
        return parse_keda(fetch(source), source, metadata)
    if adapter == "istio":
        return parse_istio(fetch(source), source, metadata)
    if adapter == "cert-manager":
        return parse_cert_manager(fetch(source), source, metadata)
    if adapter == "karpenter":
        return parse_karpenter(fetch(source), source, metadata, 8)
    raise SourceError(f"Source adapter implementation missing: {adapter}")


def collect(config, fetch):
    """Return upstream facts for snapshot assembly. Any failed reader aborts the refresh."""
    validate_source_config(config)
    as_of = datetime.now(timezone.utc).date().isoformat()
    seen = {}
    lock = Lock()

    def cached_fetch(url):
        fetch_url = urldefrag(url).url
        with lock:
            result = seen.get(fetch_url)
            if result is None:
                result = seen[fetch_url] = Future()
                first_caller = True
            else:
                first_caller = False
        if first_caller:
            try:
                result.set_result(fetch(fetch_url))
            except Exception as error:
                result.set_exception(error)
        return result.result()

    def collect_component(component):
        try:
            return _component_records(component, cached_fetch, as_of)
        except (SourceError, ValueError) as error:
            raise SourceError(f"{component['name']} ({component['source']['url']}): {error}") from error

    eks_sources = [config["settings"][key] for key in EKS_SOURCES]
    try:
        eks = parse_eks_versions(*(cached_fetch(source["url"]) for source in eks_sources), as_of=as_of)
    except SourceError as error:
        raise SourceError(f"Amazon EKS lifecycle and platform sources: {error}") from error

    with ThreadPoolExecutor(max_workers=6) as executor:
        release_sets = list(executor.map(collect_component, config["components"]))

    sources = {source["url"]: source for source in eks_sources}
    for component in config["components"]:
        for key in ("source", "metadata", "commitSource", "supportSource"):
            if component.get(key):
                src = component[key]
                sources.setdefault(src["url"], {"name": src["name"], "url": src["url"]})
    return {
        "eksVersions": eks,
        "components": {component["id"]: releases
                       for component, releases in zip(config["components"], release_sets)},
        "sources": list(sources.values()),
    }
