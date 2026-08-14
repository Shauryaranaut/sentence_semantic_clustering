const fileInput = document.querySelector("#fileInput");
const dropzone = document.querySelector("#dropzone");
const fileCard = document.querySelector("#fileCard");
const fileName = document.querySelector("#fileName");
const clearButton = document.querySelector("#clearButton");
const processButton = document.querySelector("#processButton");
const statusBox = document.querySelector("#status");
const errorBox = document.querySelector("#errorBox");
const results = document.querySelector("#results");
const resultsTitle = document.querySelector("#resultsTitle");
const clusterGrid = document.querySelector("#clusterGrid");
const downloadLink = document.querySelector("#downloadLink");

let selectedFile = null;

function setFile(file) {
  selectedFile = file || null;
  fileInput.value = "";
  fileCard.classList.toggle("hidden", !selectedFile);
  processButton.disabled = !selectedFile;
  errorBox.classList.add("hidden");
  if (selectedFile) {
    fileName.textContent = `${selectedFile.name} (${formatBytes(selectedFile.size)})`;
  }
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function showError(message) {
  errorBox.textContent = message;
  errorBox.classList.remove("hidden");
}

function setLoading(isLoading) {
  statusBox.classList.toggle("hidden", !isLoading);
  processButton.disabled = isLoading || !selectedFile;
  processButton.textContent = isLoading ? "Processing..." : "Process file";
}

function renderResults(data) {
  resultsTitle.textContent = `${data.sentenceCount} sentences grouped into ${data.clusterCount} clusters`;
  downloadLink.href = data.downloadUrl;
  clusterGrid.innerHTML = "";

  data.clusters.forEach((cluster) => {
    const card = document.createElement("article");
    card.className = "cluster-card";
    const items = cluster.items.map((item) => `
      <li>
        <p>${escapeHtml(item.sentence)}</p>
        <small>${escapeHtml(item.keywords)}</small>
      </li>
    `).join("");

    card.innerHTML = `
      <div class="cluster-top">
        <h3>${escapeHtml(cluster.label)}</h3>
        <span class="cluster-count">${cluster.count}</span>
      </div>
      <ul class="sentence-list">${items}</ul>
    `;
    clusterGrid.appendChild(card);
  });

  results.classList.remove("hidden");
  results.scrollIntoView({ behavior: "smooth", block: "start" });
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

fileInput.addEventListener("change", () => {
  setFile(fileInput.files[0]);
});

clearButton.addEventListener("click", () => {
  setFile(null);
  results.classList.add("hidden");
});

["dragenter", "dragover"].forEach((eventName) => {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.add("dragging");
  });
});

["dragleave", "drop"].forEach((eventName) => {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragging");
  });
});

dropzone.addEventListener("drop", (event) => {
  setFile(event.dataTransfer.files[0]);
});

processButton.addEventListener("click", async () => {
  if (!selectedFile) return;

  const form = new FormData();
  form.append("file", selectedFile);

  setLoading(true);
  errorBox.classList.add("hidden");
  try {
    const response = await fetch("/api/cluster", {
      method: "POST",
      body: form,
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "The file could not be processed.");
    }
    renderResults(data);
  } catch (error) {
    showError(error.message);
  } finally {
    setLoading(false);
  }
});
