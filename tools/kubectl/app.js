const commandGroups = [
    {
        name: "Context",
        commands: [
            {
                title: "Show the current context",
                command: "kubectl config current-context",
                description: "Confirm the active kubeconfig context before querying a cluster.",
            },
            {
                title: "List kubeconfig contexts",
                command: "kubectl config get-contexts",
                description: "See available contexts and their configured clusters and namespaces.",
            },
            {
                title: "List namespaces",
                command: "kubectl get namespaces",
                description: "Find the namespace you want to inspect.",
            },
            {
                title: "Check cluster version",
                command: "kubectl version",
                description: "Show the local kubectl version and the Kubernetes API server version.",
            },
        ],
    },
    {
        name: "Workloads",
        commands: [
            {
                title: "List pods",
                command: "kubectl get pods -n NAMESPACE -o wide",
                description: "See pod status, restart counts, IPs, and node placement in a namespace.",
            },
            {
                title: "Describe a pod",
                command: "kubectl describe pod POD -n NAMESPACE",
                description: "Inspect pod conditions, container states, and related events.",
            },
            {
                title: "Find pods by label",
                command: "kubectl get pods -n NAMESPACE -l app=APP_NAME",
                description: "Find pods using the app label. Change the label key if your workload uses a different one.",
            },
            {
                title: "List workload controllers",
                command: "kubectl get deployments,statefulsets,daemonsets -n NAMESPACE",
                description: "Review health summaries for Deployments, StatefulSets, and DaemonSets.",
            },
            {
                title: "Check deployment rollout",
                command: "kubectl rollout status deployment/DEPLOYMENT -n NAMESPACE --watch=false",
                description: "Get the current rollout status without waiting for it to finish.",
            },
        ],
    },
    {
        name: "Logs & events",
        commands: [
            {
                title: "Read recent pod logs",
                command: "kubectl logs POD -n NAMESPACE --tail=100",
                description: "Read up to 100 recent log lines from the default container.",
            },
            {
                title: "Read previous container logs",
                command: "kubectl logs POD -n NAMESPACE -c CONTAINER --previous --tail=100",
                description: "Read available logs from the container's previous instance after a restart.",
            },
            {
                title: "Read logs from all pod containers",
                command: "kubectl logs POD -n NAMESPACE --all-containers=true --since=15m --prefix",
                description: "Read logs from the past 15 minutes and label each line with its pod and container.",
            },
            {
                title: "List warning events",
                command: "kubectl events -n NAMESPACE --types=Warning",
                description: "Find recent Warning events such as failed scheduling or image pulls.",
            },
            {
                title: "Find events for a pod",
                command: "kubectl events -n NAMESPACE --for pod/POD",
                description: "Review recent Kubernetes events for a single pod.",
            },
        ],
    },
    {
        name: "Networking",
        commands: [
            {
                title: "List services",
                command: "kubectl get services -n NAMESPACE",
                description: "See service types, cluster addresses, and exposed ports.",
            },
            {
                title: "Describe a service",
                command: "kubectl describe service SERVICE -n NAMESPACE",
                description: "Inspect service selectors, ports, and backend endpoints.",
            },
            {
                title: "Find service endpoints",
                command: "kubectl get endpointslices -n NAMESPACE -l kubernetes.io/service-name=SERVICE",
                description: "Find the EndpointSlices linked to a service and inspect their backend addresses.",
            },
            {
                title: "List ingress rules",
                command: "kubectl get ingress -n NAMESPACE",
                description: "Check Ingress classes, hosts, and assigned addresses.",
            },
        ],
    },
    {
        name: "Capacity",
        commands: [
            {
                title: "List nodes",
                command: "kubectl get nodes -o wide",
                description: "Review node readiness, Kubernetes versions, and addresses.",
            },
            {
                title: "Check node CPU and memory",
                command: "kubectl top node",
                description: "Check recent CPU and memory usage per node. Requires a working Metrics API.",
            },
            {
                title: "Check pod CPU and memory",
                command: "kubectl top pod -n NAMESPACE --containers",
                description: "Check recent CPU and memory usage by container. Requires a working Metrics API.",
            },
        ],
    },
    {
        name: "Storage",
        commands: [
            {
                title: "List persistent volume claims",
                command: "kubectl get pvc -n NAMESPACE",
                description: "Check claim status, capacity, and associated storage classes.",
            },
            {
                title: "Describe a volume claim",
                command: "kubectl describe pvc CLAIM -n NAMESPACE",
                description: "Review a claim's binding status, requested capacity, and related events.",
            },
            {
                title: "List storage classes",
                command: "kubectl get storageclass",
                description: "See the cluster's storage provisioners, reclaim policies, and binding modes.",
            },
        ],
    },
];

const search = document.getElementById("command-search");
const categories = document.getElementById("command-categories");
const results = document.getElementById("command-results");
const count = document.getElementById("command-count");
const empty = document.getElementById("empty-results");
const clear = document.getElementById("clear-filters");
const copyStatus = document.getElementById("copy-status");
let category = "";
let currentCopy = 0;

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
}

function commandRow(entry) {
    const row = element("article", "kubectl-command");
    const description = element("div");
    description.append(
        element("h3", "", entry.title),
        element("p", "kubectl-command-description", entry.description),
    );

    const line = element("div", "kubectl-command-line");
    const copy = element("button", "product-button", "Copy");
    copy.type = "button";
    copy.setAttribute("aria-label", `Copy ${entry.title} command`);
    line.append(element("code", "", entry.command), copy);
    row.append(description, line);

    let feedbackTimer;
    let fallback;
    copy.addEventListener("click", async () => {
        const attempt = ++currentCopy;
        copyStatus.textContent = "";
        try {
            await navigator.clipboard.writeText(entry.command);
            if (attempt !== currentCopy) return;
            if (fallback) fallback.hidden = true;
            copy.textContent = "Copied";
            copy.dataset.copied = "true";
            copyStatus.textContent = `Copied command for ${entry.title}.`;
            clearTimeout(feedbackTimer);
            feedbackTimer = setTimeout(() => {
                copy.textContent = "Copy";
                delete copy.dataset.copied;
            }, 1800);
        } catch {
            if (attempt !== currentCopy) return;
            if (!fallback) {
                fallback = element("div", "kubectl-copy-fallback");
                const notice = element("p", "", "Clipboard access failed. Copy the selected command manually.");
                notice.setAttribute("role", "alert");
                const field = element("input");
                field.readOnly = true;
                field.value = entry.command;
                field.setAttribute("aria-label", "Command to copy manually");
                fallback.append(notice, field);
                row.append(fallback);
            }
            fallback.hidden = false;
            const field = fallback.querySelector("input");
            field.focus();
            field.select();
        }
    });

    return row;
}

const groups = commandGroups.map(({ name, commands }, index) => {
    const group = element("section", "kubectl-group");
    const heading = element("h2", "", name);
    heading.id = `kubectl-group-${index}`;
    group.setAttribute("aria-labelledby", heading.id);
    const list = element("div", "kubectl-command-list");
    const rows = commands.map((entry) => {
        const row = commandRow(entry);
        list.append(row);
        const searchable = [name, entry.title, entry.description, entry.command].join(" ").toLowerCase();
        return { row, searchable };
    });
    group.append(heading, list);
    results.append(group);
    return { name, group, rows };
});

const categoryButtons = ["", ...commandGroups.map(({ name }) => name)].map((name) => {
    const button = element("button", "product-button", name || "All commands");
    button.type = "button";
    button.addEventListener("click", () => {
        category = name;
        applyFilters();
    });
    categories.append(button);
    return { name, button };
});

function applyFilters() {
    const query = search.value.trim().toLowerCase();
    const terms = query ? query.split(/\s+/) : [];
    let total = 0;

    for (const { name, group, rows } of groups) {
        let shown = 0;
        for (const { row, searchable } of rows) {
            const matches = (!category || category === name) && terms.every((term) => searchable.includes(term));
            row.hidden = !matches;
            if (matches) shown += 1;
        }
        group.hidden = shown === 0;
        total += shown;
    }
    for (const { name, button } of categoryButtons) {
        button.setAttribute("aria-pressed", String(name === category));
    }

    count.textContent = total === 1 ? "1 command" : `${total} commands`;
    empty.hidden = total !== 0;
}

try {
    if (localStorage.getItem("eks-compatibility-theme") === "dark") {
        document.documentElement.dataset.theme = "dark";
    }
} catch {
    // Use the default theme when storage is unavailable.
}

search.disabled = false;
search.addEventListener("input", applyFilters);
clear.addEventListener("click", () => {
    category = "";
    search.value = "";
    applyFilters();
    search.focus();
});
applyFilters();
