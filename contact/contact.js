try {
  if (localStorage.getItem("eks-compatibility-theme") === "dark") {
    document.documentElement.dataset.theme = "dark";
  }
} catch {
  // Keep the default theme when storage is unavailable.
}
