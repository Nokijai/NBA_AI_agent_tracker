// Shared API and private S3 upload helpers used by pipeline.js.
window.postJson = async (path, payload) => {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body;
};

window.uploadFile = async (jobId, kind, file) => {
  const upload = await window.postJson("/api/upload-url", {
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
