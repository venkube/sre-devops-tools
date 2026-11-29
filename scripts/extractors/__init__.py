"""Collect compatibility evidence from configured public documentation and APIs."""

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
import re
from threading import Lock
from urllib.parse import quote, urldefrag, urlsplit

from .documentation import (
    parse_argocd, parse_aws_addon, parse_aws_addon_archive, parse_calico, parse_cert_manager, parse_cilium, parse_helm,
    parse_helm3_eol, parse_istio, parse_karpenter, parse_karpenter_archive, parse_keda,
)
from .eks import parse_eks_versions, parse_lifecycle_api
from .markdown_sources import (
    PARSERS, flux_compatibility, kyverno_compatibility, parse_kyverno_archive, parse_markdown_records,
)
from .parsing import PATCH_TAG, SourceError, minor_key, parse_json, parse_text, reported_date, version_key


EKS_SOURCES = ("eksLifecycleSource", "eksPlatformSource", "eksHistorySource")
MARKDOWN_ADAPTERS = frozenset(PARSERS)
ARCHIVE_READERS = {"argo-cd": parse_argocd, "calico": parse_calico, "cilium": parse_cilium}
ADAPTERS = MARKDOWN_ADAPTERS | ARCHIVE_READERS.keys() | {
    "aws-add-on", "cert-manager", "flux", "helm", "istio", "karpenter", "keda", "kyverno", "none"
}
PINNED_DOCUMENT = re.compile(r"https://github\.com/([^/]+/[^/]+)/blob/([0-9a-f]{40})/([^#?]+)(?:#[^?]+)?")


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
            if "archivePath" in component or "archiveCommits" in component:
                path = component.get("archivePath")
                commits = component.get("archiveCommits")
                if (not isinstance(path, str)
                        or not re.fullmatch(r"latest/ug/networking/[a-z0-9-]+\.adoc", path)
                        or not isinstance(commits, dict) or not commits
                        or not all(re.fullmatch(r"1\.\d+", minor) and isinstance(sha, str)
                                   and re.fullmatch(r"[0-9a-f]{40}", sha)
                                   for minor, sha in commits.items())):
                    raise SourceError(f"{identifier} requires an AWS docs path and pinned archive commits")
            continue
        metadata = component.get("metadata")
        _validate_source(metadata, f"{identifier} metadata")
        if metadata.get("type") not in ("lifecycle", "releases"):
            raise SourceError(f"Unknown release metadata format for {identifier}")
        if metadata["type"] == "lifecycle" and not isinstance(metadata.get("product"), str):
            raise SourceError(f"Missing lifecycle API product for {identifier}")
        if "pages" in metadata and (
            metadata["type"] != "releases" or type(metadata["pages"]) is not int
            or not 1 <= metadata["pages"] <= 4
        ):
            raise SourceError(f"{identifier} requires a release page count between 1 and 4")
        if adapter == "karpenter" and "archiveSource" in component:
            archive = component["archiveSource"]
            _validate_source(archive, f"{identifier} archive")
            if (metadata["type"] != "releases" or not isinstance(archive.get("line"), str)
                    or not re.fullmatch(r"\d+\.\d+", archive["line"])):
                raise SourceError("Karpenter's archive requires a release line and GitHub release metadata")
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
        if adapter in MARKDOWN_ADAPTERS or adapter == "kyverno":
            _validate_source(component.get("commitSource"), f"{identifier} document commits")
            template = component.get("rawUrl")
            if (not isinstance(template, str) or template.count("{commit}") != 1
                    or not _valid_url(template.replace("{commit}", "a" * 40))):
                raise SourceError(f"{identifier} requires an HTTPS rawUrl with one {{commit}} field")
        if "compatibilityArchives" in component:
            archives = component["compatibilityArchives"]
            if not isinstance(archives, list) or adapter not in MARKDOWN_ADAPTERS | {"kyverno"}:
                raise SourceError(f"Invalid compatibility archives for {identifier}")
            for source in archives:
                _validate_source(source, f"{identifier} archive")
                if not PINNED_DOCUMENT.fullmatch(source["url"]):
                    raise SourceError(f"{identifier} archives must link to pinned GitHub documents")


def _github_releases(content, as_of):
    return _published_releases(parse_json(content), as_of)


def _published_releases(rows, as_of):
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
    response = parse_json(fetch(component["commitSource"]["url"]))
    if not isinstance(response, list) or len(response) != 1 or not isinstance(response[0], dict):
        raise SourceError("Expected one GitHub document commit")
    return _markdown_at(component, fetch, response[0].get("sha"))


def _markdown_at(component, fetch, sha):
    source = component["source"]["url"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SourceError("Expected a full GitHub source commit SHA")
    path = component["rawUrl"].replace("{commit}", sha)
    document = parse_text(fetch(path))
    expected = re.fullmatch(r"https://github\.com/(.*?)/blob/[^/]+/(.*)", source)
    if not expected:
        raise SourceError("Expected a human-readable GitHub evidence link")
    evidence_url = f"https://github.com/{expected[1]}/blob/{sha}/{expected[2]}"
    return document, evidence_url, sha


def _kyverno_records(component, fetch, metadata):
    commits = parse_json(fetch(component["commitSource"]["url"]))
    if not isinstance(commits, list) or not commits or not all(isinstance(item, dict) for item in commits):
        raise SourceError("Expected Kyverno documentation commit history")
    records = {}
    for index, entry in enumerate(commits):
        document, url, sha = _markdown_at(component, fetch, entry.get("sha"))
        schedule = kyverno_compatibility(document)
        if schedule is None:
            if index == 0:
                raise SourceError(f"Missing current Kyverno support schedule: {url}")
            continue
        line, kubernetes = schedule
        if line not in metadata or line in records:
            continue
        records[line] = {
            **metadata[line],
            "line": line,
            "kubernetesRange": kubernetes,
            "claim": "stated",
            "evidenceUrl": url,
            "sourceCommit": sha,
            "caveat": "Kubernetes range from the upstream patch support schedule for this release.",
        }
    if not records:
        raise SourceError("Kyverno support schedule covers no published releases")
    return list(records.values())


def _with_compatibility_archives(component, fetch, metadata, records):
    by_line = {minor_key(record["line"]): record for record in records}
    for source in component.get("compatibilityArchives", []):
        url = source["url"]
        repo, sha, path = PINNED_DOCUMENT.fullmatch(url).groups()
        document = parse_text(fetch(f"https://raw.githubusercontent.com/{repo}/{sha}/{path}"))
        adapter = component["adapter"]
        if adapter == "kyverno":
            archived = parse_kyverno_archive(document, metadata, url, sha)
        else:
            archived = parse_markdown_records(adapter, document, metadata, url, sha)
        for record in archived:
            line = minor_key(record["line"])
            current = by_line.get(line)
            if record["claim"] != "needs-review" and (current is None or current["claim"] == "needs-review"):
                by_line[line] = record
    return list(by_line.values())


def _flux_records(component, raw_metadata, metadata):
    releases = {
        release["tag_name"]: release.get("body")
        for release in parse_json(raw_metadata)
        if not release["draft"] and not release["prerelease"]
    }
    records = []
    for line in sorted(metadata, key=version_key, reverse=True)[:8]:
        details = metadata[line]
        initial_tag = f"v{line}.0"
        tag = details["latest"]
        kubernetes = flux_compatibility(releases.get(tag) or "")
        if not kubernetes and details["releaseDate"]:
            tag = initial_tag
            kubernetes = flux_compatibility(releases.get(tag) or "")
        if not kubernetes:
            continue
        records.append({
            **details,
            "line": line,
            "kubernetesRange": kubernetes,
            "claim": "stated",
            "evidenceUrl": f"{component['source']['url']}/tag/{tag}#kubernetes-compatibility",
            "caveat": f"Upstream requirements are from Flux {tag}. Check the cluster patch where a minimum patch is listed.",
        })
    if not records:
        raise SourceError("Flux release notes contain no Kubernetes compatibility tables")
    return records


def _aws_addon_records_with_archive(component, fetch, eks_versions):
    source = component["source"]["url"]
    header = component["tableHeader"]
    records = {record["line"]: record for record in parse_aws_addon(fetch(source), source, header)}
    covered = {
        version for record in records.values() for version in record["kubernetesRange"].split(", ")
    }
    archives = {}
    for version, commit in component.get("archiveCommits", {}).items():
        if version in covered or (eks_versions is not None and version not in eks_versions):
            continue
        path = component["archivePath"]
        if commit not in archives:
            repo = "awsdocs/amazon-eks-user-guide"
            raw_url = f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"
            anchor = urlsplit(source).fragment
            url = f"https://github.com/{repo}/blob/{commit}/{path}#{anchor}"
            archives[commit] = parse_aws_addon_archive(fetch(raw_url), url, header, commit)
        record = next(
            (item for item in archives[commit] if version in item["kubernetesRange"].split(", ")), None
        )
        if record is None:
            raise SourceError(f"AWS add-on archive {commit} does not list EKS {version}")
        build = record["line"]
        versions = {version}
        if build in records:
            versions.update(records[build]["kubernetesRange"].split(", "))
        if not versions.issubset(record["kubernetesRange"].split(", ")):
            raise SourceError(f"No single AWS source covers the selected versions for {build}")
        records[build] = {
            **record, "kubernetesRange": ", ".join(sorted(versions, key=version_key, reverse=True))
        }
    return list(records.values())


def _component_records(component, fetch, as_of, *, eks_versions=None):
    source = component["source"]["url"]
    adapter = component.get("adapter", "none")
    if adapter == "none":
        return []
    if adapter == "aws-add-on":
        return _aws_addon_records_with_archive(component, fetch, eks_versions)
    metadata_config = component["metadata"]
    raw_metadata = fetch(metadata_config["url"])
    if metadata_config["type"] == "lifecycle":
        metadata = _component_lifecycle(raw_metadata, metadata_config["product"], as_of)
    elif metadata_config.get("pages", 1) > 1:
        rows = parse_json(raw_metadata)
        if not isinstance(rows, list):
            raise SourceError("Expected a GitHub releases list")
        for page in range(2, metadata_config["pages"] + 1):
            subsequent = parse_json(fetch(f"{metadata_config['url']}&page={page}"))
            if not isinstance(subsequent, list):
                raise SourceError("Expected a GitHub releases list")
            rows.extend(subsequent)
        metadata = _published_releases(rows, as_of)
    else:
        metadata = _github_releases(raw_metadata, as_of)
    if adapter == "flux":
        return _flux_records(component, raw_metadata, metadata)
    if adapter == "kyverno":
        return _with_compatibility_archives(component, fetch, metadata, _kyverno_records(component, fetch, metadata))
    if adapter in MARKDOWN_ADAPTERS:
        document, evidence_url, sha = _pinned_markdown(component, fetch)
        records = parse_markdown_records(adapter, document, metadata, evidence_url, sha)
        if component.get("compatibilityArchives"):
            records = _with_compatibility_archives(component, fetch, metadata, records)
        return records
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
        records = parse_karpenter(fetch(source), source, metadata, 8)
        if not component.get("archiveSource") or not eks_versions:
            return records
        covered = {
            version for record in records if record["kubernetesRange"]
            for version in record["kubernetesRange"].split(", ")
        }
        missing = eks_versions - covered
        if not missing:
            return records
        archive = component["archiveSource"]
        lines, build_archive = parse_karpenter_archive(
            fetch(archive["url"]), archive["url"], archive["line"], eks_versions, missing
        )
        if not lines:
            return records
        release_url = metadata_config["url"]
        for page in range(2, 9):
            if all(line in metadata and metadata[line]["releaseDate"] for line in lines):
                break
            raw_page = fetch(f"{release_url}&page={page}")
            if parse_json(raw_page) == []:
                break
            for line, details in _github_releases(raw_page, as_of).items():
                if line in lines:
                    entry = metadata.setdefault(line, details)
                    if version_key(details["latest"]) > version_key(entry["latest"]):
                        entry["latest"] = details["latest"]
                    entry["releaseDate"] = entry["releaseDate"] or details["releaseDate"]
        if lines - metadata.keys():
            raise SourceError("Missing published metadata for Karpenter archive lines")
        current = {record["line"] for record in records}
        records.extend(record for record in build_archive(metadata) if record["line"] not in current)
        return records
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
            return _component_records(component, cached_fetch, as_of, eks_versions=eks_window)
        except (SourceError, ValueError) as error:
            raise SourceError(f"{component['name']} ({component['source']['url']}): {error}") from error

    eks_sources = [config["settings"][key] for key in EKS_SOURCES]
    try:
        eks = parse_eks_versions(*(cached_fetch(source["url"]) for source in eks_sources), as_of=as_of)
    except SourceError as error:
        raise SourceError(f"Amazon EKS lifecycle and platform sources: {error}") from error

    eks_window = set(sorted((item["version"] for item in eks), key=version_key, reverse=True)[
        :config["settings"]["maxEksVersions"]
    ])
    with ThreadPoolExecutor(max_workers=6) as executor:
        release_sets = list(executor.map(collect_component, config["components"]))

    sources = {source["url"]: source for source in eks_sources}
    for component, records in zip(config["components"], release_sets):
        for src in component.get("compatibilityArchives", []):
            sources.setdefault(src["url"], {"name": src["name"], "url": src["url"]})
        for key in ("source", "metadata", "commitSource", "supportSource", "archiveSource"):
            if component.get(key):
                src = component[key]
                sources.setdefault(src["url"], {"name": src["name"], "url": src["url"]})
        if component.get("adapter") == "aws-add-on":
            for record in records:
                if record.get("sourceCommit"):
                    url = record["evidenceUrl"]
                    sources.setdefault(url, {"name": f"{component['name']} archived AWS documentation", "url": url})
    return {
        "eksVersions": eks,
        "components": {component["id"]: releases
                       for component, releases in zip(config["components"], release_sets)},
        "sources": list(sources.values()),
    }
