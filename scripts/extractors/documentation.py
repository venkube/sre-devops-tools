"""Readers for component compatibility tables and test matrices published as HTML."""

from datetime import datetime, timezone
import re

from .parsing import (
    MINOR, SourceError, html_document, minor_key, release_record, reported_date,
    require_table, table_rows, tables_with_header, version_key,
)


def _require_label(label, pattern):
    if not re.fullmatch(pattern, label):
        raise SourceError(f"Unexpected component release label: {label!r}")
    return label


def _require_release_metadata(metadata, label):
    try:
        return metadata[minor_key(label)]
    except KeyError as error:
        raise SourceError(f"No published release metadata found for {label}") from error


def _require_version_list(value):
    if not re.fullmatch(rf"v?{MINOR}(?:, v?{MINOR})*", value):
        raise SourceError(f"Expected a list of Kubernetes versions: {value!r}")
    return value


def parse_aws_addon(content, evidence_url, header):
    rows = require_table(html_document(content), ("Kubernetes version", header))
    versions_by_build = {}
    seen = set()
    for version, build in rows:
        if not re.fullmatch(MINOR, version) or version in seen:
            raise SourceError(f"Unexpected or duplicate EKS add-on minor: {version!r}")
        if not re.fullmatch(rf"v?{MINOR}\.[0-9]+-eksbuild\.[0-9]+", build):
            raise SourceError(f"Unexpected EKS add-on build: {build!r}")
        versions_by_build.setdefault(build, []).append(version)
        seen.add(version)
    return [
        release_record(build, {"latest": build}, evidence_url, ", ".join(versions), "stated",
                       caveat="AWS lists this EKS add-on build for the recorded EKS versions.")
        for build, versions in versions_by_build.items()
    ]


def parse_helm(content, evidence_url, metadata, major, support=None):
    document = html_document(content)
    if not any("maintains a release branch for the most recent minor release" in paragraph.text()
               for paragraph in document.descendants("p")):
        raise SourceError("Expected the Helm minor-branch maintenance policy")
    header = ("Helm Version", "Supported Kubernetes Versions")
    rows = require_table(document, header)
    current = max((line for line in metadata if line.startswith(f"{major}.")), key=version_key)
    records = []
    # The table can retain lines older than the release API's history window.
    for line, kubernetes_range in rows:
        _require_label(line, rf"v?{MINOR}\.x")
        if not minor_key(line).startswith(f"{major}."):
            continue
        current_line = minor_key(line) == current
        records.append(release_record(
            line, metadata.get(minor_key(line), {}), evidence_url, kubernetes_range, "stated",
            lifecycle="active" if current_line else "end-of-life",
            eolDate=support if current_line else None,
            caveat="Helm documents maximum client version skew and maintains its latest minor branch.",
        ))
    if not records or not any(minor_key(record["line"]) == current for record in records):
        raise SourceError(f"Helm {major}'s newest published minor is missing from the support table")
    return records


def parse_helm3_eol(content):
    document = html_document(content)
    dates = []
    for item in document.descendants("li"):
        match = re.match(r"Security fixes end ([A-Za-z]+ [0-9]{1,2})(?:st|nd|rd|th)(, [0-9]{4})", item.text())
        if match:
            dates.append(reported_date(match[1] + match[2]))
    if len(dates) != 1:
        raise SourceError("Expected one Helm 3 security-support end date")
    return dates[0]


def parse_keda(content, evidence_url, metadata):
    document = html_document(content)
    if not any("Kubernetes versions tested for each KEDA version" in paragraph.text()
               for paragraph in document.descendants("p")):
        raise SourceError("KEDA's Kubernetes testing statement was not found")
    rows = require_table(document, ("KEDA", "Kubernetes"))
    return [
        release_record(_require_label(line, rf"v?{MINOR}"),
                       _require_release_metadata(metadata, line), evidence_url, kubernetes_range, "tested")
        for line, kubernetes_range in rows
    ]


def parse_istio(content, evidence_url, metadata):
    header = (
        "Version", "Currently Supported", "Release Date", "End of Life",
        "Supported Kubernetes Versions", "Tested, but not supported", "Gateway API Version",
    )
    rows = require_table(html_document(content), header)
    result = []
    for line, maintained, release_date, eol_date, supported, tested, _ in rows:
        if line == "master" and maintained == "No, development only":
            continue
        _require_label(line, MINOR)
        if maintained not in ("Yes", "No"):
            raise SourceError(f"Unexpected Istio support flag: {maintained!r}")
        supported = _require_version_list(supported) if supported else None
        tested = _require_version_list(tested) if tested else None
        if not supported and not tested:
            compilation = None
        elif tested and supported:
            compilation = f"{supported} stated support; {tested} tested only"
        else:
            compilation = supported or tested
        record = release_record(
            line, metadata.get(line, {}), evidence_url, compilation,
            "tested" if tested else ("stated" if supported else "needs-review"),
            statedKubernetesRange=supported, testedKubernetesRange=tested,
            releaseDate=reported_date(release_date, optional=True),
            eolDate=reported_date(eol_date, optional=True),
            lifecycle="active" if maintained == "Yes" else "end-of-life",
            caveat="Istio lists stated support and separately lists versions tested without support.",
        )
        result.append(record)
    if not result:
        raise SourceError("No published Istio release lines found")
    return result


def parse_cert_manager(content, evidence_url, metadata):
    active_header = (
        "Release", "Release Date", "End of Life",
        "Supported Kubernetes / OpenShift Versions", "Tested Kubernetes Versions",
    )
    retired_header = (
        "Release", "Release Date", "EOL", "Compatible Kubernetes versions",
        "Compatible OpenShift versions",
    )
    document = html_document(content)
    active_tables = tables_with_header(document, active_header)
    if not active_tables:
        raise SourceError("cert-manager's supported releases table was not found")
    active = []
    for table in active_tables:
        if not table or any(len(row) != len(active_header) for row in table):
            raise SourceError("Unexpected cert-manager support table size")
        for line, released, eol, supported, tested in table:
            if released.startswith("~") and supported == tested == "TBD":
                continue
            _require_label(line, MINOR)
            parts = supported.split(" / ")
            if len(parts) != 2:
                raise SourceError(f"Missing Kubernetes/OpenShift split for cert-manager {line}")
            metadata_record = _require_release_metadata(metadata, line)
            active.append(release_record(
                line, metadata_record, evidence_url,
                parts[0], "tested", statedKubernetesRange=parts[0], testedKubernetesRange=tested,
                releaseDate=reported_date(released),
                eolDate=reported_date(eol, optional=True) or metadata_record["eolDate"],
                lifecycle="active",
            ))
    if not active:
        raise SourceError("No currently published cert-manager release lines found")
    retired = [
        release_record(
            _require_label(line, rf"{MINOR}(?: LTS)?"),
            metadata.get(minor_key(line), {}), evidence_url, kubernetes_range, "stated",
            releaseDate=reported_date(released), eolDate=reported_date(eol), lifecycle="end-of-life",
        )
        for line, released, eol, kubernetes_range, _ in require_table(document, retired_header)
    ]
    return active + retired


def parse_argocd(content, evidence_url, line, metadata):
    rows = require_table(html_document(content), ("Argo CD version", "Kubernetes versions"))
    matches = [row for row in rows if row[0] == line]
    if len(matches) != 1:
        raise SourceError(f"Expected a tested Kubernetes row for Argo CD {line}")
    return release_record(line, metadata, evidence_url, _require_version_list(matches[0][1]), "tested")


def parse_cilium(content, evidence_url, line, metadata):
    document = html_document(content)
    if not any(re.search(rf"Cilium {re.escape(line)}\.[0-9]+ documentation", title.text())
               for title in document.descendants("title")):
        raise SourceError(f"Cilium documentation version did not match {line}")
    if not any("Kubernetes versions listed are e2e tested" in paragraph.text()
               for paragraph in document.descendants("p")):
        raise SourceError("Cilium's Kubernetes testing policy was not found")
    rows = require_table(document, ("k8s Version", "k8s NetworkPolicy API", "CiliumNetworkPolicy"))
    if len(rows) != 1:
        raise SourceError("Expected one Cilium Kubernetes minor-version list")
    return release_record(
        line, metadata, evidence_url, _require_version_list(rows[0][0]), "tested",
        caveat="Cilium publishes end-to-end testing for this Kubernetes version list.",
    )


def parse_calico(content, evidence_url, line, metadata):
    document = html_document(content)
    subject = f"We test Calico v{line} against the following Kubernetes versions."
    paragraphs = [paragraph for paragraph in document.descendants("p") if paragraph.text().startswith(subject)]
    if len(paragraphs) != 1:
        raise SourceError(f"Calico's Kubernetes testing statement for {line} was not found")
    versions = next(paragraphs[0].siblings_after(), None)
    if versions is None or versions.tag != "ul":
        raise SourceError(f"Calico's Kubernetes testing list for {line} was not found")
    label = _require_version_list(", ".join(item.text() for item in versions.descendants("li")))
    return release_record(line, metadata, evidence_url, label, "tested")


def parse_karpenter(content, evidence_url, metadata, retained_lines):
    document = html_document(content)
    candidates = [table_rows(table) for table in document.descendants("table")]
    matrices = [rows for rows in candidates if rows and rows[0][0] == "Kubernetes"]
    if len(matrices) != 1:
        raise SourceError("Expected one Karpenter Kubernetes compatibility matrix")
    matrix = matrices[0]
    if (len(matrix) != 2 or len(matrix[0]) != len(matrix[1]) or matrix[1][0] != "karpenter"
            or len(matrix[0]) < 2):
        raise SourceError("Unexpected Karpenter Kubernetes compatibility matrix shape")
    requirements = {}
    for version, requirement in zip(matrix[0][1:], matrix[1][1:]):
        if not re.fullmatch(MINOR, version) or version in requirements:
            raise SourceError(f"Unexpected or duplicate Karpenter Kubernetes minor: {version!r}")
        minimum = re.fullmatch(rf">= ({MINOR}(?:\.[0-9]+)?)", requirement)
        only_line = re.fullmatch(rf"({MINOR})\.x", requirement)
        if minimum:
            key = version_key(minimum[1])
            requirements[version] = (requirement, key + (0,) if len(key) == 2 else key, None)
        elif only_line:
            requirements[version] = (requirement, None, version_key(only_line[1]))
        else:
            raise SourceError(f"Unexpected Karpenter release constraint: {requirement!r}")
    current_lts = {
        minor_key(_require_label(line, rf"v?{MINOR}")): reported_date(end, optional=True)
        for line, _, end in require_table(document, ("Version", "Released", "EOL"))
    }
    selected = sorted(metadata, key=version_key, reverse=True)[:retained_lines]
    if not selected:
        raise SourceError("No published Karpenter release lines found")
    as_of = datetime.now(timezone.utc).date().isoformat()
    results = []
    for index, line in enumerate(selected):
        release = metadata[line]
        patch = version_key(release["latest"])
        matches = [
            (version, label)
            for version, (label, minimum, only_line) in requirements.items()
            if (minimum is not None and patch >= minimum) or patch[:2] == only_line
        ]
        scope = ", ".join(version for version, _ in matches) or None
        caveat = (". ".join(f"Kubernetes {version} requires Karpenter {label}" for version, label in matches) + "."
                  if matches else "No row covers this release in Karpenter's current Kubernetes matrix.")
        end = current_lts.get(line)
        lifecycle = (
            "end-of-life" if end and end <= as_of
            else "active" if index == 0 or line in current_lts
            else "end-of-life"
        )
        results.append(release_record(
            f"v{line}.x", release, evidence_url, scope, "stated" if matches else "needs-review",
            caveat=caveat, lifecycle=lifecycle, eolDate=end,
        ))
    return results
