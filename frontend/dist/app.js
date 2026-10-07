const showFileName = (inputId, labelId) => {
  const input = document.getElementById(inputId);
  const label = document.getElementById(labelId);
  input.addEventListener("change", () => {
    label.textContent = input.files[0]?.name ?? "No file selected";
  });
};

showFileName("video", "video-label");
showFileName("data", "data-label");

const videoInput = document.getElementById("video");
const dataInput = document.getElementById("data");
const analyseButton = document.getElementById("analyse");
const notice = document.getElementById("notice");
const result = document.getElementById("result");

const updateButton = () => {
  const ready = videoInput.files.length > 0 && dataInput.files.length > 0;
  analyseButton.disabled = !ready;
  analyseButton.textContent = ready ? "Upload and analyze possession" : "Select both files to analyze";
};

videoInput.addEventListener("change", updateButton);
dataInput.addEventListener("change", updateButton);

const postJson = async (path, payload) => {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body;
};

const uploadFile = async (jobId, kind, file) => {
  const upload = await postJson("/api/upload-url", {
    jobId,
    kind,
    filename: file.name,
  });
  const form = new FormData();
  for (const [key, value] of Object.entries(upload.fields)) form.append(key, value);
  form.append("file", file);
  const response = await fetch(upload.url, { method: "POST", body: form });
  if (!response.ok) throw new Error(`Could not upload ${file.name} (${response.status})`);
  return upload.key;
};

analyseButton.addEventListener("click", async () => {
  analyseButton.disabled = true;
  result.hidden = true;
  try {
    const jobId = crypto.randomUUID();
    notice.textContent = "Uploading your selected files to the private Team36 bucket…";
    const videoKey = await uploadFile(jobId, "video", videoInput.files[0]);
    const dataKey = await uploadFile(jobId, "data", dataInput.files[0]);
    notice.textContent = "AgentCore is analyzing the supplied deep-court data…";
    const job = await postJson("/api/analyze", { jobId, videoKey, dataKey });

    result.replaceChildren();
    const heading = document.createElement("h3");
    heading.textContent = "Possession analysis";
    result.append(heading);
    const summary = document.createElement("p");
    summary.textContent = job.analysis.summary;
    result.append(summary);
    const commentary = document.createElement("p");
    commentary.textContent = job.analysis.commentary;
    result.append(commentary);
    const status = document.createElement("p");
    status.className = "notice";
    status.textContent = `${job.note} Analysis artifact: ${job.analysisS3Uri}`;
    result.append(status);
    result.hidden = false;
    notice.textContent = "Analysis complete.";
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    updateButton();
  }
});
