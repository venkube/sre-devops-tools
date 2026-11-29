try {
    if (localStorage.getItem("eks-compatibility-theme") === "dark") {
        document.documentElement.dataset.theme = "dark";
    }
} catch {
    // Keep the default theme when storage is unavailable.
}

const releases = document.getElementById("landing-releases");
const status = document.getElementById("landing-calendar-status");
const releaseFormatter = new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
});

function releaseItem({ version, releaseDate }) {
    const item = document.createElement("li");
    const name = document.createElement("span");
    name.className = "landing-release-version";
    name.textContent = version;
    const date = document.createElement("time");
    date.dateTime = releaseDate;
    date.textContent = releaseFormatter.format(new Date(releaseDate));
    item.append(name, date);
    return item;
}

status.textContent = "Loading release dates…";
try {
    const response = await fetch(new URL("./explorer/matrix.json", import.meta.url));
    if (!response.ok) throw new Error(`Snapshot response HTTP ${response.status}`);

    const { eksVersions } = await response.json();
    const recent = eksVersions
        .filter(({ releaseDate }) => releaseDate)
        .sort((left, right) => left.releaseDate.localeCompare(right.releaseDate))
        .slice(-4);
    if (!recent.length) throw new Error("The snapshot contains no EKS release dates");

    releases.replaceChildren(...recent.map(releaseItem));
    releases.hidden = false;
    status.hidden = true;
} catch {
    status.textContent = "Release dates are available in the AWS release calendar.";
}
