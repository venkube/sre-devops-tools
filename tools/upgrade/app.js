const byId = id => document.getElementById(id);
const source = byId("source-version");
const target = byId("target-version");
const status = byId("snapshot-status");
const error = byId("upgrade-error");
const summary = byId("upgrade-summary");
const highlights = byId("release-highlights");
const checklist = byId("upgrade-checklist");

let snapshot;

function numberFromEks(version) {
    return Number(version.replace(/^1\./, ""));
}

function dateLabel(value) {
    return value ? new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" }).format(new Date(value)) : "Not published";
}

function option(value) {
    const item = document.createElement("option");
    item.value = value.version;
    item.textContent = `EKS ${value.version.replace(/^1\./, "")}`;
    return item;
}

function setSummary(sourceRecord, targetRecord) {
    const minors = snapshot.kubernetes.filter(record =>
        numberFromEks(record.minor) > numberFromEks(sourceRecord.version) &&
        numberFromEks(record.minor) <= numberFromEks(targetRecord.version)
    );
    summary.replaceChildren(
        card("Upgrade path", `${sourceRecord.version} → ${targetRecord.version}`),
        card("Kubernetes minors", String(minors.length)),
        card("Target support", targetRecord.phase === "end-of-life" ? "End of life" : "Published lifecycle")
    );
}

function card(label, value) {
    const item = document.createElement("article");
    item.className = "summary-card";
    const title = document.createElement("span");
    title.textContent = label;
    const result = document.createElement("strong");
    result.textContent = value;
    item.append(title, result);
    return item;
}

function render() {
    const sourceRecord = snapshot.eksVersions.find(record => record.version === source.value);
    const targetRecord = snapshot.eksVersions.find(record => record.version === target.value);
    if (!sourceRecord || !targetRecord) return;
    if (numberFromEks(targetRecord.version) <= numberFromEks(sourceRecord.version)) {
        error.hidden = false;
        error.textContent = "Choose a target EKS version newer than the current version.";
        summary.replaceChildren();
        highlights.replaceChildren();
        checklist.replaceChildren();
        return;
    }
    error.hidden = true;
    setSummary(sourceRecord, targetRecord);

    const records = snapshot.kubernetes.filter(record =>
        numberFromEks(record.minor) > numberFromEks(sourceRecord.version) &&
        numberFromEks(record.minor) <= numberFromEks(targetRecord.version)
    );
    highlights.replaceChildren();
    for (const record of records) {
        const item = document.createElement("article");
        item.className = "release-item";
        const heading = document.createElement("h3");
        const link = document.createElement("a");
        link.href = record.url;
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = `Kubernetes ${record.latest}`;
        heading.append(link);
        item.append(heading);
        if (record.highlights.length) {
            const list = document.createElement("ul");
            for (const text of record.highlights) {
                const li = document.createElement("li");
                li.textContent = text;
                list.append(li);
            }
            item.append(list);
        } else {
            const paragraph = document.createElement("p");
            paragraph.textContent = "No concise highlights were available in the cached release notes.";
            item.append(paragraph);
        }
        highlights.append(item);
    }
    if (!records.length) {
        const paragraph = document.createElement("p");
        paragraph.textContent = "No Kubernetes release-notes cache entries cover this upgrade path.";
        highlights.append(paragraph);
    }

    const items = [
        `Review workload API usage removed or deprecated in Kubernetes ${sourceRecord.version} through ${targetRecord.version}.`,
        "Test manifests, controllers, admission policies, autoscalers, and observability agents in a non-production cluster.",
        "Verify add-on compatibility and published release support before changing the control plane.",
        "Create a rollback and node-rollout plan, including managed node groups or Fargate capacity.",
        `Confirm target standard support: ${dateLabel(targetRecord.standardSupportEnd)}.`,
        `Check target extended support end: ${dateLabel(targetRecord.extendedSupportEnd)}.`,
    ];
    checklist.replaceChildren(...items.map(text => {
        const item = document.createElement("li");
        item.textContent = text;
        return item;
    }));
}

async function init() {
    try {
        const snapshotUrl = new URL("./upgrade.json", import.meta.url);
        snapshotUrl.searchParams.set("v", String(Date.now()));
        const response = await fetch(snapshotUrl, { cache: "no-store" });
        if (!response.ok) throw new Error("Upgrade snapshot could not be loaded.");
        snapshot = await response.json();
        const records = [...snapshot.eksVersions].sort((left, right) => numberFromEks(left.version) - numberFromEks(right.version));
        source.replaceChildren(...records.map(option));
        target.replaceChildren(...records.map(option));
        const newest = records.at(-1);
        target.value = newest.version;
        const previous = records.filter(record => numberFromEks(record.version) < numberFromEks(newest.version)).at(-1);
        source.value = previous ? previous.version : newest.version;
        const timestamp = snapshot.builtAt || snapshot.generatedAt;
        const date = timestamp ? new Date(timestamp) : null;
        status.textContent = date && !Number.isNaN(date.valueOf())
            ? `Cached guidance updated ${new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }).format(date)}`
            : "Cached guidance snapshot";
        source.addEventListener("change", render);
        target.addEventListener("change", render);
        render();
    } catch (exception) {
        error.hidden = false;
        error.textContent = exception instanceof Error ? exception.message : "Upgrade guidance is unavailable.";
    }
}

init();
