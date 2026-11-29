import { evidenceClaim, publicUrl, recordedBounds } from "./evidence.js";
import { markdownExport } from "./markdown.js";
import {
    button,
    element,
    renderCluster,
    renderEvidence,
    renderLifecycle,
    renderMatrix,
} from "./render.js";

const byId = (id) => document.getElementById(id);
const ui = {
    clusterButton: byId("view-cluster"),
    matrixButton: byId("view-matrix"),
    copy: byId("copy-markdown"),
    snapshotDate: byId("snapshot-date"),
    copyStatus: byId("copy-status"),
    copyError: byId("copy-error"),
    dataError: byId("data-error"),
    repository: byId("source-repository"),
    eks: byId("eks-select"),
    comparison: byId("comparison-select"),
    comparisonControl: byId("comparison-control"),
    search: byId("component-search"),
    category: byId("category-select"),
    readiness: byId("readiness-filters"),
    readinessControl: byId("readiness-control"),
    lifecycle: byId("eks-lifecycle"),
    clusterView: byId("cluster-view"),
    matrixView: byId("matrix-view"),
    cluster: byId("cluster-results"),
    matrix: byId("matrix-results"),
    scroll: byId("matrix-scroll"),
    earlier: byId("earlier-versions"),
    later: byId("later-versions"),
    dialog: byId("evidence-dialog"),
    evidenceTitle: byId("evidence-title"),
    evidence: byId("evidence-content"),
    close: byId("close-evidence"),
    theme: byId("theme-toggle"),
};

const readinessFilters = [
    { id: "all", label: "All components", includes: () => true },
    { id: "published", label: "Published evidence", includes: (release) => Boolean(release) },
    { id: "tested", label: "Explicitly tested", includes: (release, version) => evidenceClaim(release, version) === "tested" },
    { id: "review", label: "Needs review / EOL", includes: (release) => !release || release.lifecycle === "end-of-life" },
];

const readinessButtons = new Map();
const expanded = new Set();
let snapshot;
let view = new URLSearchParams(location.search).get("view") === "matrix" ? "matrix" : "cluster";
let readiness = "all";
let alignmentFrame;
let evidenceTrigger;
let copyAttempt = 0;

function setTheme(theme) {
    const dark = theme === "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    ui.theme.setAttribute("aria-pressed", String(dark));
}

function setupTheme() {
    try {
        setTheme(localStorage.getItem("eks-compatibility-theme"));
    } catch {
        setTheme("light");
    }

    ui.theme.addEventListener("click", () => {
        const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        setTheme(theme);
        try {
            localStorage.setItem("eks-compatibility-theme", theme);
        } catch {
            // Theme switching still works when the browser blocks storage.
        }
    });
}

function displayRepository(configured) {
    const pagesSuffix = ".github.io";
    const owner = location.hostname.endsWith(pagesSuffix)
        ? location.hostname.slice(0, -pagesSuffix.length)
        : "";
    const repository = location.pathname.split("/").filter(Boolean)[0];
    const href = publicUrl(configured) || (owner && repository
        ? `https://github.com/${owner}/${repository}`
        : "");

    if (href) {
        ui.repository.href = href;
        ui.repository.title = "Open source repository";
    }
}

function openEvidence(component, version, trigger, release) {
    evidenceTrigger = trigger;
    ui.evidenceTitle.textContent = `${component.name} · EKS ${version}`;
    renderEvidence(ui.evidence, component, version, release);
    ui.dialog.showModal();
    ui.close.focus();
}

function setupDialog() {
    ui.close.addEventListener("click", () => ui.dialog.close());
    ui.dialog.addEventListener("close", () => {
        const fallback = view === "matrix" ? ui.matrixButton : ui.clusterButton;
        (evidenceTrigger?.isConnected ? evidenceTrigger : fallback).focus({ preventScroll: true });
        evidenceTrigger = undefined;
    });
    ui.dialog.addEventListener("keydown", (event) => {
        if (event.key !== "Tab") return;

        const focusable = ui.dialog.querySelectorAll("a[href], button:not(:disabled)");
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });
}

function option(value, label) {
    const choice = element("option", null, label);
    choice.value = value;
    return choice;
}

function selectedVersion() {
    return snapshot.eksVersions.find(({ version }) => version === ui.eks.value);
}

function refreshComparison() {
    const selected = ui.eks.value;
    const target = ui.comparison.value;
    const choices = snapshot.eksVersions.map(({ version }) => {
        const choice = option(version, `EKS ${version}`);
        choice.disabled = version === selected;
        return choice;
    });
    ui.comparison.replaceChildren(option("", "None"), ...choices);
    ui.comparison.value = target === selected ? "" : target;
}

function baseComponents() {
    const search = ui.search.value.trim().toLocaleLowerCase();
    const category = ui.category.value;
    return snapshot.components.filter((component) => (
        (!category || component.category === category)
        && (!search || [component.name, component.id, component.category].some(
            (label) => label.toLocaleLowerCase().includes(search),
        ))
    ));
}

function componentsInCluster(components) {
    const version = ui.eks.value;
    const filter = readinessFilters.find(({ id }) => id === readiness);
    return components.filter((component) => filter.includes(recordedBounds(component, version).newest, version));
}

function setupReadiness() {
    for (const filter of readinessFilters) {
        const control = button("readiness-button", undefined, () => {
            readiness = filter.id;
            renderResults();
        });
        control.dataset.readiness = filter.id;
        const count = element("span", "readiness-count");
        control.append(element("span", "readiness-label", filter.label), count);
        readinessButtons.set(filter.id, { control, count });
        ui.readiness.append(control);
    }
}

function updateReadiness(components) {
    const version = ui.eks.value;
    const matches = components.map((component) => recordedBounds(component, version).newest);
    for (const filter of readinessFilters) {
        const { control, count } = readinessButtons.get(filter.id);
        count.textContent = String(matches.filter((release) => filter.includes(release, version)).length);
        control.setAttribute("aria-pressed", String(readiness === filter.id));
    }
}

function updateNavigation() {
    const max = ui.scroll.scrollWidth - ui.scroll.clientWidth;
    ui.earlier.disabled = ui.scroll.scrollLeft <= 1;
    ui.later.disabled = ui.scroll.scrollLeft >= max - 1;
}

function revealSelected() {
    cancelAnimationFrame(alignmentFrame);
    alignmentFrame = requestAnimationFrame(() => {
        if (view !== "matrix") return;

        const column = ui.matrix.querySelector("thead th.is-selected");
        const sticky = ui.matrix.querySelector("thead .matrix-component");
        if (!column || !sticky) return;

        const bounds = column.getBoundingClientRect();
        const left = sticky.getBoundingClientRect().right;
        const right = ui.scroll.getBoundingClientRect().left + ui.scroll.clientLeft + ui.scroll.clientWidth;
        if (bounds.left < left) {
            ui.scroll.scrollLeft += bounds.left - left;
        } else if (bounds.right > right) {
            ui.scroll.scrollLeft += Math.min(bounds.right - right, bounds.left - left);
        }
        updateNavigation();
    });
}

function scrollVersions(direction) {
    const sticky = ui.matrix.querySelector("thead .matrix-component");
    const width = ui.scroll.clientWidth - (sticky?.getBoundingClientRect().width || 0);
    ui.scroll.scrollBy({
        left: direction * Math.max(100, width),
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    });
}

function renderResults(reveal = false) {
    const components = baseComponents();
    const selected = ui.eks.value;

    if (view === "cluster") {
        updateReadiness(components);
        const target = ui.comparison.value;
        ui.copy.title = target ? "Copy upgrade comparison as Markdown" : "Copy cluster summary as Markdown";
        renderCluster(ui.cluster, componentsInCluster(components), selected, target, expanded, openEvidence);
    } else {
        ui.copy.title = "Copy full matrix as Markdown";
        renderMatrix(ui.matrix, components, snapshot.eksVersions, selected, openEvidence);
        if (reveal) revealSelected();
        else updateNavigation();
    }
}

function setView(next) {
    view = next;
    const cluster = view === "cluster";
    ui.clusterButton.setAttribute("aria-pressed", String(cluster));
    ui.matrixButton.setAttribute("aria-pressed", String(!cluster));
    ui.clusterView.hidden = !cluster;
    ui.matrixView.hidden = cluster;
    ui.comparisonControl.hidden = !cluster;
    ui.readinessControl.hidden = !cluster;
    if (snapshot) renderResults(true);
}

async function copyMarkdown() {
    const attempt = ++copyAttempt;
    const target = snapshot.eksVersions.find(({ version }) => version === ui.comparison.value);
    const components = baseComponents();
    const data = markdownExport({
        snapshot,
        view,
        selected: selectedVersion(),
        target: view === "cluster" ? target : null,
        components: view === "cluster" ? componentsInCluster(components) : components,
        search: ui.search.value.trim(),
        category: ui.category.value,
        readiness: readinessFilters.find(({ id }) => id === readiness).label,
    });
    ui.copyStatus.textContent = "";
    try {
        await navigator.clipboard.writeText(data);
        if (attempt !== copyAttempt) return;
        ui.copyError.hidden = true;
        ui.copyError.replaceChildren();
        ui.copyStatus.textContent = "Markdown copied.";
    } catch {
        if (attempt !== copyAttempt) return;
        const message = element("p", null, "Clipboard access failed. Copy the selected Markdown below, or retry Copy Markdown.");
        const manual = element("textarea", "manual-markdown");
        manual.id = "manual-markdown";
        manual.rows = 5;
        manual.value = data;
        manual.readOnly = true;
        manual.setAttribute("aria-label", "Markdown to copy manually");
        ui.copyError.replaceChildren(message, manual);
        ui.copyError.hidden = false;
        manual.focus();
        manual.select();
    }
}

function setupControls() {
    ui.clusterButton.addEventListener("click", () => setView("cluster"));
    ui.matrixButton.addEventListener("click", () => setView("matrix"));
    ui.eks.addEventListener("change", () => {
        renderLifecycle(ui.lifecycle, selectedVersion());
        refreshComparison();
        renderResults(true);
    });
    ui.comparison.addEventListener("change", () => renderResults());
    ui.search.addEventListener("input", () => renderResults());
    ui.category.addEventListener("change", () => renderResults());
    ui.copy.addEventListener("click", copyMarkdown);
    ui.earlier.addEventListener("click", () => scrollVersions(-1));
    ui.later.addEventListener("click", () => scrollVersions(1));
    ui.scroll.addEventListener("scroll", updateNavigation, { passive: true });
    window.addEventListener("resize", revealSelected);
}

function showSnapshot(data) {
    snapshot = data;
    const date = snapshot.generatedAt.slice(0, 10);
    const time = element("time", null, date);
    time.dateTime = snapshot.generatedAt;
    ui.snapshotDate.replaceChildren("Snapshot ", time);
    displayRepository(snapshot.repository);

    const choices = snapshot.eksVersions.map(({ version }) => option(version, `EKS ${version}`));
    ui.eks.replaceChildren(...choices);
    const defaultVersion = snapshot.eksVersions.find(({ version }) => version === snapshot.defaultEksVersion);
    ui.eks.value = (defaultVersion || snapshot.eksVersions[1] || snapshot.eksVersions[0]).version;
    refreshComparison();

    const categories = [...new Set(snapshot.components.map(({ category }) => category))];
    ui.category.replaceChildren(option("", "All categories"), ...categories.map((category) => option(category, category)));
    for (const control of [ui.eks, ui.search, ui.category, ui.copy]) control.disabled = false;
    ui.comparison.disabled = choices.length < 2;
    setupReadiness();
    renderLifecycle(ui.lifecycle, selectedVersion());
    setView(view);
}

async function loadSnapshot() {
    try {
        const response = await fetch(new URL("./matrix.json", import.meta.url));
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (data.schemaVersion !== 1 || !data.eksVersions?.length || !Array.isArray(data.components)) {
            throw new Error("Unexpected snapshot format");
        }
        showSnapshot(data);
    } catch (error) {
        ui.snapshotDate.textContent = "Snapshot unavailable";
        ui.dataError.textContent = `The compatibility snapshot could not load. Serve the project over HTTP and check that matrix.json is present. ${error.message}`;
        ui.dataError.hidden = false;
        for (const control of [ui.eks, ui.comparison, ui.search, ui.category, ui.copy]) control.disabled = true;
        snapshot = undefined;
    }
}

setupTheme();
setupDialog();
setupControls();
setView(view);
loadSnapshot();
