const elements = {
  loginView: document.querySelector("#login-view"),
  workspace: document.querySelector("#workspace-view"),
  loginForm: document.querySelector("#login-form"),
  password: document.querySelector("#password-input"),
  loginError: document.querySelector("#login-error"),
  serviceStatus: document.querySelector("#service-status"),
  logout: document.querySelector("#logout-button"),
  course: document.querySelector("#course-select"),
  newCourse: document.querySelector("#new-course"),
  addCourse: document.querySelector("#add-course"),
  lecture: document.querySelector("#lecture-select"),
  newLecture: document.querySelector("#new-lecture"),
  addLecture: document.querySelector("#add-lecture"),
  fileInput: document.querySelector("#file-input"),
  import: document.querySelector("#import-button"),
  generate: document.querySelector("#generate-button"),
  materialCount: document.querySelector("#material-count"),
  materials: document.querySelector("#material-list"),
  count: document.querySelector("#card-count"),
  empty: document.querySelector("#empty-state"),
  flashcard: document.querySelector("#flashcard"),
  front: document.querySelector("#card-front"),
  back: document.querySelector("#card-back"),
  source: document.querySelector("#source-label"),
  progress: document.querySelector("#progress-label"),
  answer: document.querySelector("#answer"),
  reviewControls: document.querySelector("#review-controls"),
  showAnswer: document.querySelector("#show-answer"),
  gradeButtons: document.querySelector("#grade-buttons"),
  forgot: document.querySelector("#forgot"),
  recalled: document.querySelector("#recalled"),
  chart: document.querySelector("#chart-line"),
  stability: document.querySelector("#stability-label"),
  reviewTotal: document.querySelector("#review-total"),
  reviewAccuracy: document.querySelector("#review-accuracy"),
  studyDays: document.querySelector("#study-days"),
  reviewTrend: document.querySelector("#review-trend"),
  geminiNote: document.querySelector("#gemini-note"),
  export: document.querySelector("#export-button"),
  activity: document.querySelector("#activity-log"),
  activityStatus: document.querySelector("#activity-status"),
  toast: document.querySelector("#toast"),
};

const state = {
  authenticated: false,
  geminiConfigured: false,
  courses: [],
  cards: [],
  totalCards: 0,
  activeCard: null,
  toastTimer: null,
  jobTimer: null,
  seenJobs: new Set(),
};

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...options.headers,
    },
  });
  if (response.status === 401 && state.authenticated) {
    showLogin("Your session expired. Sign in again.");
  }
  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    throw new Error(typeof body === "object" ? body.detail || "Request failed." : body || "Request failed.");
  }
  return body;
}

function log(message, label = "NOW") {
  const row = document.createElement("p");
  const time = document.createElement("time");
  const text = document.createElement("span");
  time.textContent = label;
  text.textContent = message;
  row.append(time, text);
  elements.activity.prepend(row);
  while (elements.activity.children.length > 8) elements.activity.lastElementChild.remove();
}

function toast(message) {
  elements.toast.textContent = message;
  elements.toast.classList.add("visible");
  window.clearTimeout(state.toastTimer);
  state.toastTimer = window.setTimeout(() => elements.toast.classList.remove("visible"), 2800);
}

function showLogin(message = "") {
  state.authenticated = false;
  window.clearInterval(state.jobTimer);
  elements.workspace.hidden = true;
  elements.loginView.hidden = false;
  elements.logout.hidden = true;
  elements.serviceStatus.textContent = "Sign in required";
  elements.loginError.textContent = message;
}

function showWorkspace() {
  state.authenticated = true;
  elements.loginView.hidden = true;
  elements.workspace.hidden = false;
  elements.logout.hidden = false;
  elements.serviceStatus.innerHTML = '<span class="status-dot"></span> Private workspace';
}

function drawRetention(stability = 1) {
  const left = 58;
  const top = 28;
  const width = 442;
  const height = 240;
  const points = [];
  for (let i = 0; i <= 80; i += 1) {
    const elapsed = (i / 80) * 3;
    const recall = Math.exp(-elapsed / Math.max(stability, 0.1));
    const x = left + (elapsed / 3) * width;
    const y = top + (1 - recall) * height;
    points.push(`${i === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`);
  }
  elements.chart.setAttribute("d", points.join(" "));
  elements.stability.textContent = `${stability.toFixed(1)}d stability`;
}

function selectedCourse() {
  return state.courses.find((course) => String(course.id) === elements.course.value) || null;
}

function updateLibraryView() {
  const course = selectedCourse();
  const currentLecture = elements.lecture.value;
  elements.lecture.replaceChildren(new Option("All lectures", ""));
  if (course) {
    for (const lecture of course.lectures) {
      elements.lecture.add(new Option(lecture.title, String(lecture.id)));
    }
  }
  if ([...elements.lecture.options].some((option) => option.value === currentLecture)) {
    elements.lecture.value = currentLecture;
  }

  const lectureId = elements.lecture.value;
  const documents = course
    ? course.documents.filter((document) => !lectureId || String(document.lecture_id) === lectureId)
    : [];
  elements.materialCount.textContent = `${documents.length} ${documents.length === 1 ? "file" : "files"}`;
  elements.materials.replaceChildren();
  if (!documents.length) {
    const empty = document.createElement("p");
    empty.className = "empty-inline";
    empty.textContent = course ? "No materials in this selection yet." : "Create a course to start importing materials.";
    elements.materials.append(empty);
  } else {
    for (const documentInfo of documents) {
      const row = document.createElement("div");
      row.className = "material-row";
      const name = document.createElement("span");
      name.textContent = documentInfo.title;
      const kind = document.createElement("small");
      kind.textContent = documentInfo.kind.toUpperCase();
      row.append(name, kind);
      elements.materials.append(row);
    }
  }
}

async function refreshLibrary(preferredCourseId) {
  const response = await api("/api/library");
  state.courses = response.courses;
  const currentCourseId = preferredCourseId ?? elements.course.value;
  elements.course.replaceChildren(new Option("Select a course", ""));
  for (const course of state.courses) elements.course.add(new Option(course.name, String(course.id)));
  if (state.courses.some((course) => String(course.id) === currentCourseId)) {
    elements.course.value = currentCourseId;
  } else if (state.courses.length) {
    elements.course.value = String(state.courses[0].id);
  }
  updateLibraryView();
}

function renderCard() {
  const card = state.cards[0] || null;
  state.activeCard = card;
  const hasCard = Boolean(card);
  elements.empty.hidden = hasCard;
  elements.flashcard.hidden = !hasCard;
  elements.reviewControls.hidden = !hasCard;
  elements.count.textContent = `${state.totalCards} ${state.totalCards === 1 ? "card" : "cards"}`;
  if (!card) {
    drawRetention(1);
    return;
  }
  elements.source.textContent = card.source;
  elements.progress.textContent = `Next due · ${state.cards.length} in queue`;
  elements.front.textContent = card.front;
  elements.back.textContent = card.back;
  elements.answer.hidden = true;
  elements.showAnswer.hidden = false;
  elements.gradeButtons.hidden = true;
  drawRetention(card.stability_days);
}

async function refreshCards() {
  const response = await api("/api/cards");
  state.cards = response.cards;
  state.totalCards = response.total_count;
  renderCard();
}

async function refreshStats() {
  const stats = await api("/api/stats");
  elements.reviewTotal.textContent = String(stats.total_reviews);
  elements.reviewAccuracy.textContent = stats.recall_rate === null
    ? "—"
    : `${Math.round(stats.recall_rate)}%`;
  elements.studyDays.textContent = String(stats.study_days);
  const peak = Math.max(1, ...stats.daily_reviews.map((day) => day.reviews));
  elements.reviewTrend.replaceChildren();
  for (const day of stats.daily_reviews) {
    const row = document.createElement("div");
    row.className = "review-trend-row";
    row.setAttribute("role", "listitem");
    const date = new Date(`${day.date}T00:00:00Z`);
    const label = date.toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" });
    const dayLabel = document.createElement("span");
    dayLabel.textContent = label;
    const track = document.createElement("span");
    track.className = "review-trend-track";
    track.setAttribute("aria-hidden", "true");
    const bar = document.createElement("span");
    bar.className = "review-trend-bar";
    bar.style.width = `${(day.reviews / peak) * 100}%`;
    track.append(bar);
    const count = document.createElement("span");
    count.className = "review-trend-count";
    count.textContent = String(day.reviews);
    row.setAttribute("aria-label", `${label}: ${day.reviews} reviews`);
    row.append(dayLabel, track, count);
    elements.reviewTrend.append(row);
  }
}

async function refreshApp() {
  await refreshLibrary();
  await refreshCards();
  await refreshStats();
  state.jobTimer = window.setInterval(refreshJobs, 1800);
  await refreshJobs();
}

async function addCourse() {
  const name = elements.newCourse.value.trim();
  if (!name) return toast("Enter a course name first.");
  const course = await api("/api/courses", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
  elements.newCourse.value = "";
  await refreshLibrary(String(course.id));
  log(`Created course ${course.name}.`, "LIBRARY");
  toast("Course created");
}

async function addLecture() {
  const course = selectedCourse();
  const title = elements.newLecture.value.trim();
  if (!course) return toast("Create or select a course first.");
  if (!title) return toast("Enter a lecture title first.");
  await api(`/api/courses/${course.id}/lectures`, {
    method: "POST",
    body: JSON.stringify({ title }),
  });
  elements.newLecture.value = "";
  await refreshLibrary(String(course.id));
  log(`Added lecture ${title}.`, "LIBRARY");
  toast("Lecture added");
}

async function importMaterials() {
  const course = selectedCourse();
  const files = [...elements.fileInput.files];
  if (!course) return toast("Create or select a course first.");
  if (!files.length) return toast("Choose one or more files to import.");
  const lecture = course.lectures.find((item) => String(item.id) === elements.lecture.value);
  const lectureTitle = lecture?.title || elements.newLecture.value.trim() || "Untitled lecture";
  const form = new FormData();
  form.append("course_name", course.name);
  form.append("lecture_title", lectureTitle);
  for (const file of files) form.append("files", file);

  elements.import.disabled = true;
  elements.activityStatus.textContent = "Importing";
  try {
    const response = await api("/api/imports", { method: "POST", body: form });
    await refreshLibrary(String(response.course_id));
    elements.lecture.value = String(response.lecture_id);
    updateLibraryView();
    for (const job of response.jobs) log(`Queued ${job.filename} for import.`, "IMPORT");
    elements.fileInput.value = "";
    toast(`Queued ${response.jobs.length} file${response.jobs.length === 1 ? "" : "s"}`);
    await refreshJobs();
  } catch (error) {
    toast(error.message);
    log(error.message, "ERROR");
  } finally {
    elements.import.disabled = false;
    elements.activityStatus.textContent = "Ready";
  }
}

async function refreshJobs() {
  if (!state.authenticated) return;
  try {
    const { jobs } = await api("/api/jobs");
    const active = jobs.filter((job) => job.state === "queued" || job.state === "running");
    if (active.length) {
      elements.activityStatus.textContent = `Importing ${active.length}`;
      return;
    }
    elements.activityStatus.textContent = "Ready";
    const finished = jobs.filter((job) =>
      !state.seenJobs.has(job.id) && ["done", "skipped", "failed"].includes(job.state));
    if (finished.length) {
      for (const job of finished) {
        state.seenJobs.add(job.id);
        log(`${job.filename}: ${job.state}${job.message ? ` · ${job.message}` : ""}`, job.state === "failed" ? "ERROR" : "IMPORT");
      }
      await refreshLibrary();
    }
  } catch (error) {
    log(error.message, "ERROR");
  }
}

async function generateCards() {
  const course = selectedCourse();
  if (!course) return toast("Create or select a course first.");
  const lectureId = elements.lecture.value ? Number(elements.lecture.value) : null;
  elements.generate.disabled = true;
  elements.generate.textContent = "Generating…";
  elements.activityStatus.textContent = "Generating cards";
  try {
    const response = await api("/api/cards/generate", {
      method: "POST",
      body: JSON.stringify({ course_id: course.id, lecture_id: lectureId, count: 15 }),
    });
    await refreshCards();
    log(`Generated ${response.created} flashcards.`, "AI");
    toast(`${response.created} flashcards added`);
  } catch (error) {
    log(error.message, "ERROR");
    toast(error.message);
  } finally {
    elements.generate.disabled = false;
    elements.generate.textContent = "Generate flashcards";
    elements.activityStatus.textContent = "Ready";
  }
}

async function grade(recalled) {
  const card = state.activeCard;
  if (!card) return;
  elements.forgot.disabled = true;
  elements.recalled.disabled = true;
  try {
    await api(`/api/cards/${card.id}/review`, {
      method: "POST",
      body: JSON.stringify({ recalled }),
    });
    log(`${recalled ? "Recalled" : "Forgot"}: ${card.front}`, "REVIEW");
    await refreshCards();
    await refreshStats();
  } catch (error) {
    toast(error.message);
  } finally {
    elements.forgot.disabled = false;
    elements.recalled.disabled = false;
  }
}

async function exportDeck() {
  try {
    const response = await fetch("/api/export.csv", { credentials: "same-origin" });
    if (response.status === 401) return showLogin("Your session expired. Sign in again.");
    if (!response.ok) throw new Error("Could not export the deck.");
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "synaptiq-deck.csv";
    link.click();
    URL.revokeObjectURL(url);
    log("Exported the deck as a CSV file.", "EXPORT");
  } catch (error) {
    toast(error.message);
  }
}

elements.loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.loginError.textContent = "";
  try {
    await api("/api/login", {
      method: "POST",
      body: JSON.stringify({ password: elements.password.value }),
    });
    elements.password.value = "";
    showWorkspace();
    await refreshApp();
  } catch (error) {
    elements.loginError.textContent = error.message;
  }
});
elements.logout.addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  window.clearInterval(state.jobTimer);
  showLogin();
});
elements.course.addEventListener("change", () => {
  updateLibraryView();
  log(`Switched to ${selectedCourse()?.name || "no course"}.`, "LIBRARY");
});
elements.lecture.addEventListener("change", updateLibraryView);
elements.addCourse.addEventListener("click", () => addCourse().catch((error) => toast(error.message)));
elements.addLecture.addEventListener("click", () => addLecture().catch((error) => toast(error.message)));
elements.import.addEventListener("click", importMaterials);
elements.generate.addEventListener("click", generateCards);
elements.showAnswer.addEventListener("click", () => {
  elements.answer.hidden = false;
  elements.showAnswer.hidden = true;
  elements.gradeButtons.hidden = false;
});
elements.forgot.addEventListener("click", () => grade(false));
elements.recalled.addEventListener("click", () => grade(true));
elements.export.addEventListener("click", exportDeck);

async function start() {
  try {
    const session = await api("/api/session");
    state.geminiConfigured = session.gemini_configured;
    elements.geminiNote.textContent = state.geminiConfigured
      ? "Flashcard generation and media processing are enabled."
      : "Add GEMINI_API_KEY in the host settings to enable AI generation and media processing.";
    elements.generate.disabled = !state.geminiConfigured;
    if (!session.authenticated) return showLogin();
    showWorkspace();
    await refreshApp();
  } catch (error) {
    elements.serviceStatus.textContent = "Connection error";
    elements.loginError.textContent = error.message;
    showLogin(error.message);
  }
}

drawRetention(1);
start();
