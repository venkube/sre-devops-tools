import {
    claims,
    compareMatches,
    OLDEST_CAVEAT,
    phases,
    publicUrl,
    recordedBounds,
    releaseLifecycle,
    releaseValue,
    scopedEvidence,
    SNAPSHOT_CAVEAT,
} from "./evidence.js";

function escapeMarkdown(value) {
    return String(value).replace(/\r?\n|\r/g, " ").replace(/[\\`*_[\]<>|]/g, "\\$&");
}

function markdownLink(label, source) {
    const url = publicUrl(source);
    if (!url) return "";
    const safeUrl = url.replace(/[()|<>]/g, (character) => encodeURIComponent(character));
    return `[${escapeMarkdown(label)}](${safeUrl})`;
}

function tableRow(cells) {
    return `| ${cells.join(" | ")} |`;
}

function tableHeader(...labels) {
    return [tableRow(labels.map(escapeMarkdown)), tableRow(labels.map(() => "---"))];
}

function renderMatch(component, version, bounds) {
    const { newest, oldest } = bounds;
    if (!newest) {
        const recorded = component.releaseCycles[0];
        const evidence = scopedEvidence(recorded, version);
        if (!recorded) {
            return ["Needs review", markdownLink("Component source", component.source?.url)]
                .filter(Boolean).join(" · ");
        }
        return [
            "Needs review",
            escapeMarkdown(`Latest recorded ${releaseValue(recorded)} · ${releaseLifecycle(recorded)}`),
            markdownLink("Recorded source", evidence.url || component.source?.url),
        ].filter(Boolean).join(" · ");
    }

    const evidence = scopedEvidence(newest, version);
    const matchingRelease = releaseValue(newest);
    const oldestEvidence = scopedEvidence(oldest, version);
    const parts = [
        escapeMarkdown(matchingRelease),
        escapeMarkdown(claims[evidence.claim]),
        escapeMarkdown(releaseLifecycle(newest)),
        newest.kubernetesRange && escapeMarkdown(`Kubernetes ${newest.kubernetesRange}`),
        markdownLink("Evidence", evidence.url || component.source?.url),
        escapeMarkdown(`Newest line ${newest.line}`),
        escapeMarkdown(`Oldest recorded line ${oldest.line} (${releaseLifecycle(oldest)})`),
    ];
    if (evidence.isOverride) {
        parts.push(
            escapeMarkdown(`Public override for EKS ${version}`),
            evidence.caveat && escapeMarkdown(evidence.caveat),
        );
    }
    if (oldest !== newest) {
        if (oldest.kubernetesRange) {
            parts.push(escapeMarkdown(`Oldest Kubernetes range ${oldest.kubernetesRange}`));
        }
        parts.push(
            escapeMarkdown(claims[oldestEvidence.claim]),
            markdownLink("Oldest evidence", oldestEvidence.url || component.source?.url),
        );
    }
    return parts.filter(Boolean).join(" · ");
}

export function markdownExport({ snapshot, view, selected, target, components, search, category, readiness }) {
    const matrix = view === "matrix";
    const title = matrix ? "Full matrix" : target ? "Upgrade comparison" : "Cluster summary";
    const lines = [
        `# EKS Compatibility Explorer · ${title}`,
        "",
        `- Snapshot date: ${escapeMarkdown(snapshot.generatedAt.slice(0, 10))} UTC`,
        `- Selected EKS version: ${escapeMarkdown(selected.version)} (${phases[selected.phase]})`,
        `- Search: ${search ? escapeMarkdown(search) : "All components"}`,
        `- Category: ${category ? escapeMarkdown(category) : "All categories"}`,
    ];

    if (!matrix) {
        lines.push(`- Readiness: ${escapeMarkdown(readiness)} (selected EKS version)`);
        if (target) {
            lines.push(`- Comparison target: EKS ${escapeMarkdown(target.version)} (${phases[target.phase]})`);
        }
    }

    lines.push("", SNAPSHOT_CAVEAT, OLDEST_CAVEAT, "");

    if (matrix) {
        const versions = [...snapshot.eksVersions].reverse();
        lines.push(...tableHeader("Component", "Category", ...versions.map(
            ({ version, phase }) => `EKS ${version} (${phases[phase]})`,
        )));
        for (const component of components) {
            lines.push(tableRow([
                escapeMarkdown(component.name),
                escapeMarkdown(component.category),
                ...versions.map(({ version }) => renderMatch(component, version, recordedBounds(component, version))),
            ]));
        }
    } else {
        const headers = ["Component", "Category", `Matching release (EKS ${selected.version})`];
        if (target) {
            headers.push(`Target matching release (EKS ${target.version})`, "Change summary");
        }
        lines.push(...tableHeader(...headers));

        for (const component of components) {
            const current = recordedBounds(component, selected.version);
            const cells = [
                escapeMarkdown(component.name),
                escapeMarkdown(component.category),
                renderMatch(component, selected.version, current),
            ];
            if (target) {
                const comparison = recordedBounds(component, target.version);
                cells.push(
                    renderMatch(component, target.version, comparison),
                    compareMatches(current.newest, comparison.newest),
                );
            }
            lines.push(tableRow(cells));
        }
    }

    if (!components.length) lines.push("", "No components match the active filters.");
    return `${lines.join("\n")}\n`;
}
