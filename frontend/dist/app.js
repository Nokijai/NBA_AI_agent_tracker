const showFileName = (inputId, labelId) => {
  const input = document.getElementById(inputId);
  const label = document.getElementById(labelId);
  input.addEventListener("change", () => {
    label.textContent = input.files[0]?.name ?? "No file selected";
  });
};

showFileName("video", "video-label");
showFileName("data", "data-label");

