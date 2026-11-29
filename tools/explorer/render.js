import {
    claims,
    compareMatches,
    evidenceClaim,
    OLDEST_CAVEAT,
    phases,
    publicUrl,
    recordedBounds,
    releaseLifecycle,
    releaseValue,
    scopedEvidence,
    SNAPSHOT_CAVEAT,
} from "./evidence.js";

export function element(name, className, label) {
    const node = document.createElement(name);
    if (className) node.className = className;
    if (label !== undefined) node.textContent = label;
    return node;
}

export function button(className, label, handler) {
    const control = element("button", className, label);
    control.type = "button";
    control.addEventListener("click", handler);
    return control;
}

function status(label, type) {
    return element("span", `status-tag status-${type}`, label);
}

function claimStatus(claim) {
    return status(claims[claim], claim === "needs-review" ? "review" : claim);
}

function lifecycleStatus(release) {
    const type = release.lifecycle === "end-of-life" ? "eol" : release.lifecycle || "unknown";
    return status(releaseLifecycle(release), type);
}

function phaseStatus(version) {
    const type = version.phase === "end-of-support" ? "ended" : version.phase;
    return status(phases[version.phase], type);
}

function sourceLink(url, label) {
    const href = publicUrl(url);
    if (!href) return null;
    const link = element("a", "upstream-link", label);
    link.href = href;
    return link;
}

function evidenceLabel(component, version, release) {
    const label = `Evidence for ${component.name} on EKS ${version}`;
    return release ? `${label} · ${releaseValue(release)}` : label;
}

export function renderLifecycle(container, version) {
    const item = element("div", "lifecycle-version");
    item.append(phaseStatus(version));
    if (version.platformVersion) {
        item.append(element("code", "platform-build", version.platformVersion));
    }

    const dates = element("div", "lifecycle-dates");
    for (const [label, date] of [
        ["Released", version.releaseDate],
        ["Standard support ends", version.standardSupportEnd],
        ["Extended support ends", version.extendedSupportEnd],
    ]) {
        const field = element("span", "lifecycle-date");
        field.append(element("span", "lifecycle-label", label));
        if (date) {
            const time = element("time", null, date);
            time.dateTime = date;
            field.append(time);
        } else {
            field.append(element("span", null, "Not published"));
        }
        dates.append(field);
    }
    container.replaceChildren(item, dates);
}

function columnHead(text, className) {
    const head = element("th", className, text);
    head.scope = "col";
    return head;
}

function tableHeader(...heads) {
    const header = element("thead");
    const row = element("tr");
    row.append(...heads);
    header.append(row);
    return header;
}

function tableEmpty(columns) {
    const row = element("tr");
    const cell = element("td", "empty-state", "No components match the active filters.");
    cell.colSpan = columns;
    row.append(cell);
    const body = element("tbody");
    body.append(row);
    return body;
}

function matchCell(component, version, release, openEvidence, showLifecycle = false) {
    const cell = element("td", "matching-release");
    const control = button(
        release ? "release-value" : "release-value no-release",
        releaseValue(release) || "No published match",
        (event) => openEvidence(component, version, event.currentTarget),
    );
    control.setAttribute("aria-label", evidenceLabel(component, version));
    control.setAttribute("aria-haspopup", "dialog");
    cell.append(control);
    if (release?.line && release.line !== releaseValue(release)) {
        cell.append(element("span", "release-line", release.line));
    }
    if (showLifecycle && release?.lifecycle === "end-of-life") {
        cell.append(lifecycleStatus(release));
    }
    return cell;
}

function verdictCell(release, version) {
    const cell = element("td");
    const tags = element("div", "evidence-tags");
    tags.append(claimStatus(evidenceClaim(release, version)));
    if (release) tags.append(lifecycleStatus(release));
    cell.append(tags);
    return cell;
}

function boundsList({ newest, oldest }, className) {
    const list = element("dl", className);
    for (const [label, release] of [
        ["Newest compatible line", newest],
        ["Oldest recorded compatible line", oldest],
    ]) {
        list.append(element("dt", null, label));
        const value = element("dd");
        if (release) {
            value.append(element("code", null, release.line));
            if (release.lifecycle === "end-of-life") value.append(lifecycleStatus(release));
        } else {
            value.textContent = "None recorded";
        }
        list.append(value);
    }
    return list;
}

function historyPanel(component, selected, target, openEvidence) {
    const panel = element("div", "history-panel");
    panel.append(element("h3", "history-heading", `Recorded release history · ${component.name}`));
    const bounds = element("div", "history-bounds");
    for (const version of [selected, target].filter(Boolean)) {
        const group = element("section", "history-bound");
        group.append(
            element("h4", null, `EKS ${version}`),
            boundsList(recordedBounds(component, version), "history-bound-values"),
        );
        bounds.append(group);
    }
    panel.append(bounds, element("p", "history-note", OLDEST_CAVEAT));

    if (!component.releaseCycles.length) {
        panel.append(element("p", "empty-history", "No release lines recorded in this snapshot."));
        return panel;
    }

    const history = element("table", "history-table workbench-table");
    history.setAttribute("aria-label", `Recorded releases for ${component.name}`);
    const versions = [selected, target].filter(Boolean);
    history.append(tableHeader(
        columnHead("Release line"),
        columnHead("Latest patch / build"),
        columnHead("Published Kubernetes range"),
        columnHead("Lifecycle"),
        ...versions.map((version) => columnHead(`EKS ${version}`)),
        columnHead("Source"),
    ));
    const body = element("tbody");
    for (const release of component.releaseCycles) {
        const row = element("tr");
        const line = element("th");
        line.scope = "row";
        line.append(element("code", null, release.line));

        const lifecycle = element("td");
        lifecycle.append(lifecycleStatus(release));
        if (release.eolDate) {
            lifecycle.append(element("div", "release-line", `EOL ${release.eolDate}`));
        }

        row.append(
            line,
            element("td", "range-value", release.latest || "—"),
            element("td", "range-value", release.kubernetesRange || "Not published"),
            lifecycle,
        );

        for (const version of versions) {
            const cell = element("td");
            const control = button("history-evidence-button", undefined, (event) => {
                openEvidence(component, version, event.currentTarget, release);
            });
            control.setAttribute("aria-label", evidenceLabel(component, version, release));
            control.setAttribute("aria-haspopup", "dialog");
            control.append(claimStatus(evidenceClaim(release, version)));
            cell.append(control);
            row.append(cell);
        }

        const source = element("td");
        const link = sourceLink(release.evidenceUrl, "Upstream source");
        if (link) source.append(link);
        else source.textContent = "Not published";
        row.append(source);
        body.append(row);
    }
    history.append(body);
    const scroll = element("div", "history-scroll");
    scroll.append(history);
    panel.append(scroll);
    return panel;
}

export function renderCluster(container, components, selected, target, expanded, openEvidence) {
    const table = element("table", "workbench-table cluster-table");
    table.setAttribute("aria-label", "Component compatibility for the selected EKS version");
    table.classList.toggle("has-comparison", Boolean(target));

    const heads = [
        columnHead("Component"),
        columnHead("Matching release"),
        columnHead("Published Kubernetes range"),
        columnHead("Evidence and lifecycle"),
    ];
    if (target) heads.push(columnHead(`EKS ${target} matching release`), columnHead("Change summary"));
    heads.push(columnHead("Details"));
    table.append(tableHeader(...heads));

    const groups = new Map();
    for (const component of components) {
        if (!groups.has(component.category)) groups.set(component.category, []);
        groups.get(component.category).push(component);
    }

    if (!groups.size) table.append(tableEmpty(heads.length));
    let rowIndex = 0;
    for (const [category, members] of groups) {
        const group = element("tbody");
        const categoryRow = element("tr", "category-row");
        const heading = element("th", null, category);
        heading.scope = "rowgroup";
        heading.colSpan = heads.length;
        categoryRow.append(heading);
        group.append(categoryRow);

        for (const component of members) {
            const current = recordedBounds(component, selected).newest;
            const row = element("tr", "component-row");
            row.dataset.component = component.id;
            const name = element("th", "component-name", component.name);
            name.scope = "row";

            row.append(
                name,
                matchCell(component, selected, current, openEvidence),
                element("td", "range-value", current?.kubernetesRange || "—"),
                verdictCell(current, selected),
            );

            if (target) {
                const comparison = recordedBounds(component, target).newest;
                row.append(
                    matchCell(component, target, comparison, openEvidence, true),
                    element("td", "change-summary", compareMatches(current, comparison)),
                );
            }

            const historyRow = element("tr", "history-row");
            historyRow.id = `release-history-${rowIndex++}`;
            historyRow.hidden = !expanded.has(component.id);
            const historyCell = element("td");
            historyCell.colSpan = heads.length;
            historyRow.append(historyCell);

            const control = button("details-button", "Release history", () => {
                const isOpen = historyRow.hidden;
                historyRow.hidden = !isOpen;
                control.setAttribute("aria-expanded", String(isOpen));
                if (isOpen) {
                    expanded.add(component.id);
                    if (!historyCell.firstChild) {
                        historyCell.append(historyPanel(component, selected, target, openEvidence));
                    }
                } else {
                    expanded.delete(component.id);
                }
            });
            control.setAttribute("aria-label", `Release history for ${component.name}`);
            control.setAttribute("aria-expanded", String(!historyRow.hidden));
            control.setAttribute("aria-controls", historyRow.id);
            if (!historyRow.hidden) {
                historyCell.append(historyPanel(component, selected, target, openEvidence));
            }

            const details = element("td", "details-cell");
            details.append(control);
            row.append(details);
            group.append(row, historyRow);
        }
        table.append(group);
    }
    container.replaceChildren(table);
}

function matrixCell(component, version, openEvidence) {
    const { newest, oldest } = recordedBounds(component, version);
    const control = button("matrix-cell", undefined, (event) => {
        openEvidence(component, version, event.currentTarget);
    });
    control.dataset.component = component.id;
    control.dataset.eks = version;
    control.setAttribute("aria-haspopup", "dialog");
    const label = [evidenceLabel(component, version)];
    if (!newest) {
        control.append(element("span", "matrix-no-match", "Needs review"));
        label.push("Needs review");
    } else {
        const latest = element("span", "matrix-latest", releaseValue(newest));
        if (newest.lifecycle === "end-of-life") {
            latest.append(element("span", "matrix-warning", " EOL"));
        }
        control.append(latest);
        label.push(releaseValue(newest), claims[evidenceClaim(newest, version)], releaseLifecycle(newest));

        if (oldest !== newest) {
            const prior = element("span", "matrix-oldest", `oldest ${oldest.line}`);
            if (oldest.lifecycle === "end-of-life") {
                prior.append(element("span", "matrix-warning", " EOL"));
            }
            control.append(prior);
            label.push(`oldest ${oldest.line}`, releaseLifecycle(oldest));
        }
    }
    control.setAttribute("aria-label", label.join(" · "));
    return control;
}

export function renderMatrix(container, components, versions, selected, openEvidence) {
    const table = element("table", "workbench-table matrix-table");
    table.setAttribute("aria-label", "Compatibility across published EKS versions");
    const columns = [...versions].reverse();
    const dependency = columnHead("Component", "matrix-component");
    const headings = columns.map((version) => {
        const head = columnHead("", "matrix-heading");
        head.dataset.eks = version.version;
        head.classList.toggle("is-selected", selected === version.version);
        if (selected === version.version) head.setAttribute("aria-current", "true");
        head.append(
            element("span", "matrix-version", `EKS ${version.version}`),
            element("span", "matrix-phase", phases[version.phase]),
        );
        return head;
    });
    table.append(tableHeader(dependency, ...headings));

    if (!components.length) {
        table.append(tableEmpty(headings.length + 1));
    } else {
        const body = element("tbody");
        for (const component of components) {
            const row = element("tr");
            const heading = element("th", "matrix-component component-name", component.name);
            heading.scope = "row";
            row.append(heading);

            for (const { version } of columns) {
                const cell = element("td");
                cell.dataset.eks = version;
                cell.classList.toggle("is-selected", selected === version);
                cell.append(matrixCell(component, version, openEvidence));
                row.append(cell);
            }
            body.append(row);
        }
        table.append(body);
    }
    container.replaceChildren(table);
}

function field(list, label, value, code = false) {
    list.append(element("dt", null, label));
    const definition = element("dd");
    if (value instanceof Node) definition.append(value);
    else if (code) definition.append(element("code", null, value));
    else definition.textContent = value;
    list.append(definition);
}

export function renderEvidence(container, component, version, record) {
    const bounds = recordedBounds(component, version);
    const release = record || bounds.newest || component.releaseCycles[0];
    const evidence = scopedEvidence(release, version);
    const isMatch = release && evidence.claim !== "needs-review";
    const fields = element("dl", "evidence-fields");

    if (release) {
        field(fields, isMatch ? "Matching release" : "Recorded release", releaseValue(release), true);
        field(fields, "Release line", release.line, true);
    } else {
        field(fields, "Recorded release", "None recorded");
    }
    field(fields, "Published Kubernetes range", release?.kubernetesRange || "Not published", Boolean(release?.kubernetesRange));
    const ranges = [
        ["Published tested range", release?.testedKubernetesRange],
        ["Published supported range", release?.statedKubernetesRange],
    ];
    for (const [label, range] of ranges) {
        if (range && range !== release.kubernetesRange) field(fields, label, range, true);
    }
    field(fields, "Compatibility evidence", claimStatus(evidence.claim));
    if (evidence.isOverride) field(fields, "Public override scope", `EKS ${version}`);
    field(fields, "Release lifecycle", release ? lifecycleStatus(release) : "Unknown lifecycle");
    if (release?.releaseDate) field(fields, "Release date", release.releaseDate);
    if (release?.eolDate) field(fields, "End-of-life date", release.eolDate);
    field(fields, "Evidence review date", evidence.reviewDate || "Not published");
    field(fields, "Source commit", evidence.sourceCommit || "Not pinned", Boolean(evidence.sourceCommit));
    if (evidence.rationale) field(fields, "Review rationale", evidence.rationale);

    const content = [fields];
    if (!isMatch) {
        const subject = release ? "this release" : "this component";
        content.unshift(element("p", "evidence-intro", `This snapshot has no published compatibility evidence for ${subject} on EKS ${version}.`));
    }
    content.push(
        element("h3", "evidence-bounds-heading", "Recorded matching lines"),
        boundsList(bounds, "evidence-bounds"),
        element("p", "evidence-caveat", OLDEST_CAVEAT),
    );

    const link = sourceLink(
        evidence.url || component.source?.url,
        evidence.url ? "Open upstream source" : "Open component source",
    );
    if (link) {
        const source = element("p", "evidence-source");
        source.append(link);
        content.push(source);
    }
    if (evidence.caveat) content.push(element("p", "evidence-caveat", evidence.caveat));
    content.push(element("p", "evidence-caveat", SNAPSHOT_CAVEAT));
    container.replaceChildren(...content);
}
