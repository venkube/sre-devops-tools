const STATUS_ORDER = ["EOL", "EXTENDED_SUPPORT", "EOL_SOON", "UPGRADE_AVAILABLE", "UNKNOWN", "OK"];
const STATUS_LABELS = {
  OK: "Up to date",
  UPGRADE_AVAILABLE: "Upgrade available",
  EOL_SOON: "EOL soon",
  EXTENDED_SUPPORT: "Extended support",
  EOL: "End of life",
  UNKNOWN: "Unknown",
};
const COLUMNS = [
  ["name", "Name"],
  ["service", "Service"],
  ["account_id", "Account"],
  ["region", "Region"],
  ["current_version", "Current"],
  ["latest_version", "Latest"],
  ["eol_date", "EOL date"],
  ["days_to_eol", "Days left"],
  ["status", "Status"],
  ["source", "Source"],
];
const SAMPLE = {
  schema_version: "1.0",
  scanned_at: "2026-12-13T08:00:00Z",
  resources: [
    { account_id: "111111111111", region: "us-east-1", service: "eks", name: "prod-cluster", current_version: "1.28", latest_version: "1.33", eol_date: "2025-11-26", days_to_eol: -382, status: "EOL" },
    { account_id: "111111111111", region: "us-east-1", service: "eks", name: "staging-cluster", current_version: "1.31", latest_version: "1.33", eol_date: "2026-11-26", days_to_eol: -17, status: "EXTENDED_SUPPORT" },
    { account_id: "111111111111", region: "eu-west-1", service: "rds", name: "orders-db", current_version: "13.14", latest_version: "16.4", eol_date: "2026-02-28", days_to_eol: -288, status: "EOL" },
    { account_id: "222222222222", region: "us-east-1", service: "rds", name: "analytics-pg", current_version: "15.5", latest_version: "16.4", eol_date: "2027-02-28", days_to_eol: 77, status: "EOL_SOON" },
    { account_id: "222222222222", region: "us-east-1", service: "lambda", name: "image-resizer", current_version: "python3.9", latest_version: "python3.13", eol_date: "2025-12-15", days_to_eol: -363, status: "EOL" },
    { account_id: "222222222222", region: "ap-south-1", service: "lambda", name: "billing-webhook", current_version: "nodejs20.x", latest_version: "nodejs22.x", eol_date: "2027-04-30", days_to_eol: 138, status: "EOL_SOON" },
    { account_id: "222222222222", region: "ap-south-1", service: "elasticache", name: "session-cache", current_version: "7.0", latest_version: "7.1", eol_date: null, days_to_eol: null, status: "UPGRADE_AVAILABLE" },
    { account_id: "111111111111", region: "us-east-1", service: "opensearch", name: "logs-search", current_version: "2.11", latest_version: "2.11", eol_date: null, days_to_eol: null, status: "OK" },
    { account_id: "111111111111", region: "us-east-1", service: "lambda", name: "auth-handler", current_version: "python3.13", latest_version: "python3.13", eol_date: "2029-06-30", days_to_eol: 930, status: "OK" },
    { account_id: "222222222222", region: "us-east-1", service: "rds", name: "legacy-mysql", current_version: "5.9", latest_version: null, eol_date: null, days_to_eol: null, status: "UNKNOWN" },
  ],
};

const $ = (id) => document.getElementById(id);
let resources = [];
let statusFilter = "";
let sortKey = "status";
let sortDirection = 1;

function node(tag, properties = {}, children = []) {
  const element = document.createElement(tag);
  Object.entries(properties).forEach(([key, value]) => {
    if (key.startsWith("aria-") || key.startsWith("data-")) {
      element.setAttribute(key, String(value));
    } else {
      element[key] = value;
    }
  });
  element.append(...children);
  return element;
}

function showError(message) {
  $("report-error").textContent = message;
  $("report-error").hidden = !message;
}

function loadReport(value, sourceLabel) {
  if (!value || typeof value !== "object" || !Array.isArray(value.resources)) {
    showError("This does not look like a VenKube report (missing resources).");
    return;
  }
  resources = value.resources;
  statusFilter = "";
  $("search").value = "";
  ["account-filter", "region-filter", "service-filter"].forEach((id) => { $(id).value = ""; });
  showError("");
  const scanned = value.scanned_at ? ` | Scanned ${new Date(value.scanned_at).toLocaleString()}` : "";
  $("report-meta").textContent = `${sourceLabel}${scanned} | ${resources.length} resources`;
  render(true);
}

function distinctValues(key) {
  return [...new Set(resources.map((resource) => resource[key]).filter(Boolean))].sort();
}

function fillFilter(id, key, label) {
  const select = $(id);
  const previous = select.value;
  select.replaceChildren(node("option", { value: "", textContent: label }));
  distinctValues(key).forEach((value) => select.append(node("option", { value, textContent: value })));
  select.value = previous;
}

function visibleResources() {
  const query = $("search").value.trim().toLocaleLowerCase();
  const account = $("account-filter").value;
  const region = $("region-filter").value;
  const service = $("service-filter").value;
  return resources.filter((resource) =>
    (!statusFilter || resource.status === statusFilter) &&
    (!account || resource.account_id === account) &&
    (!region || resource.region === region) &&
    (!service || resource.service === service) &&
    (!query ||
      String(resource.name || "").toLocaleLowerCase().includes(query) ||
      String(resource.resource_id || "").toLocaleLowerCase().includes(query)),
  );
}

function compareNullable(left, right) {
  if (left == null && right != null) return 1;
  if (left != null && right == null) return -1;
  if (left == null) return 0;
  if (typeof left === "number" && typeof right === "number") return left - right;
  return String(left).localeCompare(String(right), undefined, { numeric: true });
}

function sortedResources(rows) {
  return [...rows].sort((left, right) => {
    let order;
    if (sortKey === "status") {
      order = STATUS_ORDER.indexOf(left.status) - STATUS_ORDER.indexOf(right.status);
      if (order === 0) order = compareNullable(left.days_to_eol, right.days_to_eol);
    } else {
      order = compareNullable(left[sortKey], right[sortKey]);
    }
    return order * sortDirection;
  });
}

function renderStatusCards(counts) {
  $("status-cards").replaceChildren(...STATUS_ORDER.map((status) => {
    const button = node("button", {
      type: "button",
      className: "audit-status-card",
      "aria-pressed": String(statusFilter === status),
    }, [
      node("span", { className: "audit-status-count", textContent: counts[status] }),
      node("span", { className: "audit-status-label", textContent: STATUS_LABELS[status] }),
    ]);
    button.dataset.status = status;
    button.addEventListener("click", () => {
      statusFilter = statusFilter === status ? "" : status;
      render();
    });
    return button;
  }));
}

function renderHealth(counts) {
  const total = resources.length || 1;
  const healthyPercent = Math.round((counts.OK / total) * 100);
  $("health-percent").textContent = `${healthyPercent}%`;
  $("health-summary").textContent = counts.EOL + counts.EXTENDED_SUPPORT + counts.EOL_SOON
    ? `${counts.EOL + counts.EXTENDED_SUPPORT + counts.EOL_SOON} of ${resources.length} resources need attention soon.`
    : "Everything looks healthy.";

  const css = getComputedStyle(document.documentElement);
  const colorNames = {
    OK: "--audit-ok",
    UPGRADE_AVAILABLE: "--audit-upgrade",
    EOL_SOON: "--audit-soon",
    EXTENDED_SUPPORT: "--audit-extended",
    EOL: "--audit-eol",
    UNKNOWN: "--audit-unknown",
  };
  let offset = 0;
  const segments = [];
  [...STATUS_ORDER].reverse().forEach((status) => {
    const percent = (counts[status] / total) * 100;
    if (!percent) return;
    const end = offset + percent;
    segments.push(`${css.getPropertyValue(colorNames[status]).trim()} ${offset}% ${end}%`);
    offset = end;
  });
  $("health-donut").style.background = segments.length
    ? `conic-gradient(${segments.join(", ")})`
    : "var(--product-border)";
  $("health-donut").setAttribute("aria-label", `Health score: ${healthyPercent}% healthy`);
}

function sortCell(resource, key) {
  const value = resource[key];
  if (key === "days_to_eol") {
    if (value == null) return "—";
    return value < 0 ? `${Math.abs(value)} overdue` : String(value);
  }
  return value == null || value === "" ? "—" : String(value);
}

function renderTable() {
  $("table-head").replaceChildren(...COLUMNS.map(([key, label]) => {
    const button = node("button", {
      type: "button",
      textContent: `${label}${sortKey === key ? (sortDirection > 0 ? " ▲" : " ▼") : ""}`,
      "aria-label": `Sort by ${label}${sortKey === key ? (sortDirection > 0 ? ", ascending" : ", descending") : ""}`,
    });
    button.addEventListener("click", () => {
      sortDirection = sortKey === key ? -sortDirection : 1;
      sortKey = key;
      renderTable();
    });
    return node("th", { scope: "col" }, [button]);
  }));

  const rows = sortedResources(visibleResources());
  $("table-body").replaceChildren(...rows.map((resource) => {
    const cells = COLUMNS.map(([key]) => {
      const td = document.createElement("td");
      if (key === "name") td.className = "audit-name";
      if (["account_id", "current_version", "latest_version", "eol_date", "days_to_eol"].includes(key)) {
        td.classList.add("audit-mono");
      }
      if (key === "service" && resource[key]) {
        const service = node("span", { className: "audit-service", textContent: String(resource[key]) });
        td.append(service);
      } else if (key === "status") {
        const status = STATUS_LABELS[resource.status] ? resource.status : "UNKNOWN";
        const pill = node("span", {
          className: "audit-pill",
          textContent: STATUS_LABELS[status] || String(resource.status || "Unknown"),
        });
        pill.dataset.status = status;
        td.append(pill);
      } else {
        td.textContent = sortCell(resource, key);
      }
      return td;
    });
    return node("tr", {}, cells);
  }));
  $("result-count").textContent = `${rows.length} of ${resources.length} resources`;
  $("empty-results").hidden = rows.length > 0;
}

function render(full = false) {
  const counts = Object.fromEntries(STATUS_ORDER.map((status) => [status, 0]));
  resources.forEach((resource) => {
    if (Object.hasOwn(counts, resource.status)) counts[resource.status] += 1;
  });
  renderHealth(counts);
  renderStatusCards(counts);
  if (full) {
    fillFilter("account-filter", "account_id", "All accounts");
    fillFilter("region-filter", "region", "All regions");
    fillFilter("service-filter", "service", "All services");
  }
  renderTable();
}

function readReportFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      loadReport(JSON.parse(String(reader.result)), file.name);
    } catch (error) {
      showError(error instanceof SyntaxError ? "Could not read that file. Is it valid JSON?" : "Could not load that report.");
    }
  };
  reader.onerror = () => showError("The selected file could not be read.");
  reader.readAsText(file);
}

function exportCsv() {
  const keys = ["account_id", "region", "service", "name", "current_version", "latest_version", "eol_date", "days_to_eol", "status", "source"];
  const escapeCsv = (value) => {
    let text = value == null ? "" : String(value);
    if (/^[=+\-@]/.test(text)) text = `'${text}`;
    return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const csv = [keys.join(","), ...sortedResources(visibleResources()).map((resource) =>
    keys.map((key) => escapeCsv(resource[key])).join(","),
  )].join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = node("a", { href: url, download: "aws-audit.csv" });
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

$("upload-button").addEventListener("click", () => $("report-file").click());
$("report-file").addEventListener("change", (event) => readReportFile(event.target.files[0]));
$("sample-button").addEventListener("click", () => loadReport(SAMPLE, "Sample data"));
$("csv-button").addEventListener("click", exportCsv);

["search", "account-filter", "region-filter", "service-filter"].forEach((id) => {
  $(id).addEventListener(id === "search" ? "input" : "change", () => renderTable());
});

const dropZone = $("drop-zone");
["dragenter", "dragover"].forEach((eventName) => dropZone.addEventListener(eventName, (event) => {
  event.preventDefault();
  dropZone.classList.add("is-over");
}));
["dragleave", "drop"].forEach((eventName) => dropZone.addEventListener(eventName, (event) => {
  event.preventDefault();
  dropZone.classList.remove("is-over");
}));
dropZone.addEventListener("drop", (event) => readReportFile(event.dataTransfer.files[0]));

loadReport(SAMPLE, "Sample data");
